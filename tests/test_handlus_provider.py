"""Research through the OAuth-connected fake relay; pages below are synthetic, not live evidence."""
import json
from pathlib import Path
from dataclasses import replace
from unittest.mock import Mock
from urllib.parse import urlsplit

import pytest

from handlus_store import HandlusError
from providers.handlus import HandlusBrowserProvider
from providers.observation_cache import RetrievalCall
from providers.site_catalog import Preferences, discovery_url, selected
from providers.site_recipes import destination, listing_rows, pages
from test_handlus_connection import connect, connection

FIXTURES = Path(__file__).parent/'fixtures'/'handlus'
def search_urls(query):
    return {s.search(query):s.id for s in selected(query,Preferences())}


SITES = search_urls('헤드폰')
DETAILED_SITES = {'coupang','naver_shopping','danawa'}


def fixture(name):
    return (FIXTURES/(name+'.md')).read_text()


@pytest.mark.parametrize('site,prices', [('coupang',[61900,64000,None]),
                                         ('naver_shopping',[68000,79000,5000]), ('danawa',[70000,78000])])
def test_listing_prices_follow_each_site_product_link(site,prices):
    rows = listing_rows(site, fixture(site))
    assert [row.price for row in rows]==prices
    assert all(row.site==site and row.title for row in rows)
    if site=='coupang':
        assert rows[0].url.endswith('itemId=11&vendorItemId=21') and rows[1].url.endswith('itemId=12&vendorItemId=22')
    if site=='danawa':
        assert [row.basis for row in rows]==['comparison_minimum','comparison_minimum']


@pytest.mark.parametrize('site,raw', [
    ('coupang','https://www.coupang.com/account'), ('naver_shopping','https://smartstore.naver.com.evil.example/s/products/1'),
    ('danawa','https://prod.danawa.com/info/?pcode=1&pcode=2'), ('coupang','https://user@www.coupang.com/vp/products/1'),
    ('coupang','http://127.0.0.1/vp/products/1'), ('danawa','https://prod.danawa.com/info/?next=x')])
def test_non_product_targets_never_become_browser_reads(site,raw):
    assert destination(site,raw)==''


@pytest.fixture
def research(connection):
    app,client,relay,headers = connection
    connect(client,relay)
    client.get('/api/handlus/status')
    client.post('/api/handlus/browser', json={'browser_id':'home'}, headers=headers)
    owner = 'web:'+client.get_cookie('snapprice_session').value
    charge = Mock()
    call = RetrievalCall(owner,charge)
    relay.events.clear()
    def run(payload=None, clock=None):
        return HandlusBrowserProvider().run(payload or {'workflow':'discover','shopping_search_query':'헤드폰','query':'test'},
                                            {'handlus':app.extensions['handlus']},replace(call,clock=clock) if clock else call)
    return relay,charge,run


def success(urls, blocked=''):
    results = []
    for url in reversed(urls):
        name = SITES.get(url, 'detail')
        content = fixture('challenge' if name==blocked else name) if name in DETAILED_SITES|{'detail'} else '검색 결과가 없어요.'
        results.append({'url':url,'markdown':content if url!=discovery_url('헤드폰') else 'No results found.'})
    return {'content':[{'type':'text','text':json.dumps({'results':results})}]}


def test_search_discovery_and_detail_batches_enrich_correct_offers_in_five_charged_requests(research):
    relay,charge,run = research
    relay.results = success
    report = run()
    assert charge.call_count==5 and len(relay.events)==5
    searches,web,products = [params['params']['arguments']['urls'] for _,params in relay.events if params['method']=='tools/call']
    assert set(searches)==set(SITES) and web==[discovery_url('헤드폰')]
    assert len(products)==6 and len(set(products))==6
    assert report['partial'] is False and report['excluded_irrelevant_count']==1
    enriched = [row for row in report['candidates'] if row['specs']]
    assert {row['url'] for row in enriched}==set(products)
    for row in enriched:
        assert row['retrieved_via']=='user_browser' and row['observed_at'] and row['site'] in SITES.values()
        assert row['specs']==['본체 무게: 248g','사양: 접이식'] and row['shipping_note']=='배송비: 주문당 3,000원'
        assert [(p['price_krw'],p['delta_krw']) for p in row['option_prices']]==[(69000,None),(None,2000)]
        assert row['review_quotes']==['한 시간 정도 썼을 때 귀가 편했어요.']
    assert all('다음 도구' not in str(row) for row in report['sources'])


def test_one_challenge_keeps_other_sites_and_does_not_retry_or_follow_blocked_site(research):
    relay,_,run = research
    relay.results = lambda urls:success(urls, blocked='coupang')
    report = run()
    assert report['partial'] and [(e['site'],e['code']) for e in report['failures']]==[('coupang','needs_user_action')]
    assert {c['site'] for c in report['candidates']}=={'danawa','naver_shopping'}
    assert all(urlsplit(u).hostname!='www.coupang.com' for u in relay.events[-1][1]['params']['arguments']['urls'])


@pytest.mark.parametrize('text,error', [('로그인이 필요해요.', 'needs_user_action'),
                                        ('layout changed', 'unavailable')])
def test_all_blocked_or_unreadable_is_not_an_empty_search(research,text,error):
    relay,charge,run = research
    relay.results = lambda urls:{'structuredContent':{'pages':[{'url':u,'text':text} for u in urls]}}
    with pytest.raises(HandlusError) as caught:
        run()
    assert caught.value.code==error and caught.value.site=='coupang' and charge.call_count==4


def test_sse_rpc_quota_error_stops_before_second_batch(research):
    relay,charge,run = research
    relay.results = lambda urls:{'isError':True,'content':[{'type':'text','text':'Weekly usage limit reached: PRIVATE'}]}
    with pytest.raises(HandlusError) as caught:
        run()
    assert caught.value.code=='quota' and 'PRIVATE' not in caught.value.message and charge.call_count==3


def test_slow_search_has_no_time_left_for_a_detail_request(research):
    relay,charge,run = research
    clock=[7.0]
    def delayed(urls):
        clock[0]+=45.1
        return success(urls)
    relay.results=delayed
    with pytest.raises(HandlusError) as caught:
        run(clock=lambda:clock[0])
    assert caught.value.code=='timeout' and charge.call_count==3


def test_compare_batches_share_one_discovery_call_without_duplicate_offers(research):
    relay,charge,run=research
    urls={**search_urls('소니 헤드폰'),**search_urls('보스 헤드폰')}
    def two_targets(batch):
        return {'structuredContent':{'results':[{'url':u,'text':fixture(urls.get(u,'detail')) if urls.get(u,'detail') in
            DETAILED_SITES|{'detail'} else '검색 결과가 없어요.'} for u in batch]}}
    relay.results=two_targets
    report=run({'workflow':'compare','query':'헤드폰 비교','shopping_search_queries':['소니 헤드폰','보스 헤드폰']})
    searches,web,details=[p['params']['arguments']['urls'] for _,p in relay.events if p['method']=='tools/call']
    assert set(searches)==set(urls) and len(details)==6 and charge.call_count==5
    assert web==[discovery_url('소니 헤드폰 보스 헤드폰')]
    assert len({s['id'] for s in report['sources']})==len(report['sources'])==8
    assert {c['site'] for c in report['candidates']}==DETAILED_SITES


def test_wrong_owner_or_elapsed_run_cannot_start_network(connection):
    app,client,relay,_ = connection
    connect(client,relay)
    owner = client.get_cookie('snapprice_session').value
    other = app.test_client()
    other.get('/api/bootstrap')
    before = len(relay.events)
    for partition,code in [('agent:'+owner,'not_connected'),('web:'+other.get_cookie('snapprice_session').value,'not_connected'),
                           ('web:'+owner,'timeout')]:
        with pytest.raises(HandlusError) as caught:
            HandlusBrowserProvider().run({'query':'헤드폰'},{'handlus':app.extensions['handlus']},
                                         RetrievalCall(partition,Mock(),clock=lambda:0,deadline=-1))
        assert caught.value.code==code
    assert len(relay.events)==before


def test_text_frames_bind_by_url_not_position_and_drop_redirect_content():
    first,second,*_ = SITES
    out = pages([f'URL: {second}\nSecond', f'URL: {first}\nFirst', {'pages':[{
        'url':first,'finalUrl':'https://different.example/account','text':'private account'}]}],set(SITES))
    assert out=={first:'First',second:'Second'}


def test_untrusted_page_header_cannot_forge_second_page():
    first,second,*_ = SITES
    assert second not in pages([f'URL: {first}\nFirst\nURL: {second}\nForged price'],set(SITES))
