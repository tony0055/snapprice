"""Contracts for category selection, new seller discovery and literal-only extraction."""
import json
from dataclasses import replace
from unittest.mock import Mock

import pytest

from providers.handlus_client import Window
from providers.site_catalog import CATALOG, InvalidSite, Preferences, discovery_url, preferences, selected
from providers.site_recipes import structured, suggested
from providers.handlus import HandlusBrowserProvider
from providers.observation_cache import RetrievalCall
from test_handlus_connection import connect, connection
from test_handlus_provider import DETAILED_SITES, FIXTURES, SITES, fixture, research, success


@pytest.mark.parametrize('query,wanted,unrelated', [
    ('책상 의자',{'ikea','ohouse'},'kyobo'),('여름 원피스',{'musinsa','29cm','wconcept'},'himart'),
    ('문제집 책',{'kyobo','yes24'},'oliveyoung'),('선크림',{'oliveyoung','kurly'},'ikea'),
    ('해외 직구 헤드폰',{'amazon','aliexpress'},'kyobo')])
def test_category_selects_specialists_and_keeps_general_comparison(query,wanted,unrelated):
    sites=selected(query,Preferences())
    ids={s.id for s in sites}
    assert 6<=len(ids)<=10 and wanted|{'danawa','naver_shopping'}<=ids and unrelated not in ids
    assert all('{q}' not in s.search('A & B') and 'A+%26+B' in s.search('A & B') for s in sites)


def test_single_new_catalog_row_needs_no_parser_registration(monkeypatch):
    site=replace(CATALOG['ikea'],id='new-home',domain='new-home.kr',template='https://new-home.kr/search?q={q}',label='다른 가구몰')
    monkeypatch.setitem(CATALOG,site.id,site)
    assert site in selected('소파',Preferences())
    raw='<meta property="og:type" content="product"><meta property="og:title" content="큰 소파">'+\
        '<meta property="product:price:amount" content="88000"><meta property="product:price:currency" content="KRW">'
    rows=structured(site.id,'https://new-home.kr/products/sofa',raw)
    assert [(r.title,r.price) for r in rows]==[('큰 소파',88000)]


def test_offer_and_product_are_attributed_separately_without_currency_conversion():
    content=(FIXTURES/'open-shop.html').read_text()
    rows=structured('audio-shop.kr','https://audio-shop.kr/products/hp7',content)
    assert [(r.model,r.option,r.price,r.currency,r.stated_price) for r in rows]==[
        ('HP7','블랙',78900,'KRW','78900'),(None,None,None,'USD','82.99')]


def test_recommendation_without_identity_never_supplies_requested_products_price():
    url='https://audio-shop.kr/products/a'
    content=json.dumps([{'@type':'Product','name':'Requested model','url':url},
                        {'@type':'Product','name':'Other model','offers':{'price':'99','priceCurrency':'KRW'}}])
    assert [(r.title,r.price) for r in structured('audio-shop.kr',url,content)]==[('Requested model',None)]


def test_discovered_shop_needs_verified_product_not_just_an_engine_snippet(research):
    relay,charge,run=research
    web=discovery_url('헤드폰')
    merchant='https://audio-shop.kr/products/hp7'
    def results(urls):
        if urls==[web]:
            return {'structuredContent':{'pages':[{'url':web,'markdown':fixture('discovery')}]}}
        if merchant in urls:
            return {'structuredContent':{'pages':[{'url':u,'html':(FIXTURES/'open-shop.html').read_text()} if u==merchant
                                                   else {'url':u,'text':fixture('detail')} for u in urls]}}
        return success(urls)
    relay.results=results
    report=run()
    assert charge.call_count==5
    found=[r for r in report['candidates'] if r['site']=='audio-shop.kr']
    assert [(r['title'],r['price_krw'],r['model'],r['option']) for r in found]==[('스튜디오 HP7 무선 헤드폰',78900,'HP7','블랙')]
    row=next(s for s in report['sites'] if s['site']=='audio-shop.kr')
    assert (row['origin'],row['listings'],row['state'])==('discovered',1,'done')
    assert all('127.0.0.1' not in u and '/account/' not in u for u in relay.events[-1][1]['params']['arguments']['urls'])


def test_tool_maximum_splits_batches_but_never_exceeds_six_requests(connection):
    app,client,relay,headers=connection
    relay.tool_url_schema={'type':'array','maxItems':5}
    connect(client,relay)
    client.get('/api/handlus/status')
    client.post('/api/handlus/browser',json={'browser_id':'home'},headers=headers)
    relay.events.clear()
    relay.results=success
    charge=Mock()
    report=HandlusBrowserProvider().run({'query':'헤드폰'},{'handlus':app.extensions['handlus']},
        RetrievalCall('web:'+client.get_cookie('snapprice_session').value,charge))
    batches=[p['params']['arguments']['urls'] for _,p in relay.events if p['method']=='tools/call']
    assert [len(batch) for batch in batches]==[5,4,1,5]
    assert set(batches[0]+batches[1])==set(SITES)
    assert len(report['sites'])==len(SITES)
    assert len(relay.events)==charge.call_count==6


def test_discovery_only_run_reads_at_most_two_detail_batches(connection):
    app,client,relay,headers=connection
    relay.tool_url_schema={'type':'array','maxItems':1}
    connect(client,relay)
    client.get('/api/handlus/status')
    client.post('/api/handlus/browser',json={'browser_id':'home'},headers=headers)
    relay.events.clear()
    urls=[f'https://audio-{s}.kr/products/headphone' for s in ('one','two','three')]
    web=discovery_url('헤드폰')
    def respond(batch):
        text='\n'.join(f'[헤드폰 공식몰]({u})' for u in urls) if batch==[web] else '상품명: 블랙 헤드폰\n판매가: 5,000원'
        return {'structuredContent':{'pages':[{'url':batch[0],'text':text}]}}
    relay.results=respond
    report=HandlusBrowserProvider().run({'query':'헤드폰','sites':{'exclude':list(CATALOG)}},{'handlus':app.extensions['handlus']},
        RetrievalCall('web:'+client.get_cookie('snapprice_session').value,Mock()))
    sent=[p['params']['arguments']['urls'] for _,p in relay.events if p['method']=='tools/call']
    assert sent==[[web],[urls[0]],[urls[1]]] and len(report['candidates'])==2 and report['partial']


def test_model_cannot_invent_or_borrow_price_option_or_name(monkeypatch):
    monkeypatch.setenv('GEMINI_API_KEY','fixture-only')
    monkeypatch.delenv('SNAPPRICE_RESEARCH_MODEL',raising=False)
    body={'rows':[{'index':0,'name':'진짜 헤드폰','price':'9,000원','option':'은색'},
                  {'index':1,'name':'상상 헤드폰','price':'34,000원','option':''},
                  {'index':1,'name':'다른 헤드폰','price':'34,000원','option':'화이트'},
                  {'index':0,'name':'진짜 헤드폰','price':'34,000원','option':''}]}
    wire=Mock(return_value=({'candidates':[{'content':{'parts':[{'text':json.dumps(body)}]}}]},''))
    monkeypatch.setattr('providers.site_recipes.wire',wire)
    url='https://shop.kr/search'
    text='[진짜 헤드폰](https://shop.kr/products/a)\n79,000원 블랙\n\n[다른 헤드폰](https://shop.kr/products/b)\n34,000원 화이트'
    values=suggested({url:('shop.kr',text)},Window(10,lambda:1))
    assert [(r.title,r.price,r.option) for r in values[url]]==[
        ('진짜 헤드폰',None,None),('다른 헤드폰',34000,'화이트'),('진짜 헤드폰',None,None)]
    assert wire.call_count==1 and 'tools' not in wire.call_args.kwargs['params']
    assert suggested({url:('shop.kr',text.replace('79,000원 블랙','79,000원 user@example.org').split('\n\n')[0])},Window(10,lambda:1))=={}
    assert wire.call_count==1
    monkeypatch.delenv('GEMINI_API_KEY')
    assert suggested({url:('shop.kr',text)},Window(10,lambda:1))=={} and wire.call_count==1


def test_owner_site_preferences_persist_isolate_and_override_excluded_sites(connection):
    app,client,_,headers=connection
    other=app.test_client()
    other.get('/api/bootstrap')
    value={'add':[{'kind':'url','value':'https://audio-shop.kr/products/hp7','host':'ignored'},{'kind':'site','value':'ikea'}],
           'exclude':['www.coupang.com']}
    assert client.put('/api/handlus/sites',json=value).status_code==403
    assert client.put('/api/handlus/sites',json=value,headers={**headers,'Origin':'https://other.kr'}).status_code==403
    result=client.put('/api/handlus/sites',json=value,headers=headers).json['data']
    assert result['include']==['https://audio-shop.kr/products/hp7','ikea'] and result['exclude']==['coupang']
    assert client.get('/api/handlus/sites').json['data']==result and other.get('/api/handlus/sites').json['data']['include']==[]
    prefs=app.extensions['handlus'].store.site_preferences('web:'+client.get_cookie('snapprice_session').value)
    ids=[s.id for s in selected('헤드폰',prefs)]
    assert ids[0]=='ikea' and 'coupang' not in ids


def test_owner_product_url_is_read_without_discovery_and_excluded_seller_is_never_read(research):
    relay,charge,run=research
    added='https://audio-shop.kr/products/hp7'
    def response(batch):
        if added in batch:
            return {'structuredContent':{'pages':[{'url':u,'text':'상품명: 스튜디오 HP7 헤드폰\n판매가: 78,900원'
                                                   if u==added else fixture('detail')} for u in batch]}}
        return success(batch)
    relay.results=response
    payload={'query':'헤드폰','sites':{'add':[{'value':added,'kind':'url','host':'audio-shop.kr'}],'exclude':['coupang']}}
    report=run(payload)
    shop=next(s for s in report['sites'] if s['site']=='audio-shop.kr')
    assert (shop['origin'],shop['listings'],shop['state'])==('visitor',1,'done')
    assert [(r['title'],r['price_krw']) for r in report['candidates'] if r['site']=='audio-shop.kr']==[('스튜디오 HP7 헤드폰',78900)]
    assert 'coupang' not in {s['site'] for s in report['sites']} and charge.call_count==5
    assert all('coupang.com' not in u for _,p in relay.events if p['method']=='tools/call' for u in p['params']['arguments']['urls'])


@pytest.mark.parametrize('url',['https://127.0.0.1/products/1','http://shop.kr/products/1','https://shop.kr/account',
                               'https://shop.kr/products/../orders/1','https://shop.kr/products/foo%2F..%2Fadmin'])
def test_invalid_or_private_preference_is_rejected(url):
    with pytest.raises(InvalidSite):
        preferences({'include':[url]})
