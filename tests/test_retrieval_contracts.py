"""Retrieval adapter contracts with fake time and network: cache, budget, deadline, typed fields, matching."""
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock, patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import requests
from providers.coupang import CoupangProvider
from providers.danawa import DanawaProvider
from providers.matching import ListingText, judge_listing, matches_product_query, parse_anchor
from providers.observation_cache import ObservationCache, RetrievalCall
from providers.youtube import YouTubeProvider, metadata_signals
from research_service import ResearchError
from test_danawa_provider import Response, page
from test_research_providers import response

T0 = datetime(2026, 12, 5, 9, 0, tzinfo=timezone.utc)


class Clock:
    def __init__(self):
        self.now = 1000.0; self.wall = T0

    def advance(self, seconds):
        self.now += seconds; self.wall += timedelta(seconds=seconds)


def vacuum(seq, name, **extra):
    """A row shaped like the live 무선청소기 sample: the compound never appears literally."""
    return {'productSeq': seq, 'productName': name, 'minPriceNumber': 300000, 'totalPrice': 300000, 'shopCount': 64,
            'cmpnyWriteCount': 1592, 'cmpnyWriteDisplayScore': 4.9, 'makerName': 'LG전자', 'brandName': '오브제컬렉션',
            'modelName': 'AX920BWE, AX920', 'makeDate': '24.04', 'categoryNameList': ['생활가전', '청소기', '핸디/스틱청소기'],
            'summary': {'desc': ['핸디스틱<b>청소기</b>', '<b>무선</b>', '흡입전용', '[흡입구]', '스마트인버터모터']}, 'adultYN': 'N', **extra}


def water():
    """Live 생수 2L shape: selected 30-pack bundle carries capacity and Danawa's own unit price text."""
    return {'productSeq': '16764425', 'productName': '스파클 <b>생수</b> 무라벨 <b>2L</b>', 'minPriceNumber': 13260,
            'totalPrice': 15760, 'postIncludedMinPriceHtml': '<strong>15,760</strong>원', 'shopCount': 145,
            'cmpnyWriteCount': 0, 'cmpnyWriteDisplayScore': 4.8, 'makerName': '스파클', 'brandName': '', 'modelName': '',
            'makeDate': '21.08', 'categoryNameList': ['식품', '생수/음료/주류', '생수'], 'summary': {'desc': ['<b>생수</b>', '<b>2L</b>', '페트']},
            'bundleName': '30개', 'hasBundleUnitPrice': True, 'unitPrice': '22원/100ml', 'adultYN': 'N',
            'bundleList': [{'productSeq': '16764329', 'bundleName': '6개', 'totalCapacity': '12000.0', 'unit': 'ml'},
                           {'productSeq': '16764425', 'bundleName': '30개', 'totalCapacity': '60000.000000000000000000', 'unit': 'ml'}]}


def danawa(query, call=None, budget=None):
    return DanawaProvider().run({'query': query, 'shopping_search_query': query, 'product_anchor_query': query, 'budget_krw': budget}, None, call)


class ObservationCacheContract(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.cache = ObservationCache(clock=lambda: self.clock.now)

    def call(self, owner, charge=None, deadline=None):
        return RetrievalCall(owner, charge or Mock(), self.cache, deadline, lambda: self.clock.now, lambda: self.clock.wall)

    def test_cache_partitions_owner_and_preserves_observation_time(self):
        with patch('providers.danawa.requests.get', return_value=Response(page([vacuum('1', '코드제로 A9')]))) as get:
            first = danawa('무선청소기', self.call('owner-a'))
            self.clock.advance(120)
            charge = Mock()
            again = danawa('  무선청소기 ', self.call('owner-a', charge))
            other = danawa('무선청소기', self.call('owner-b'))
            self.clock.advance(181)
            expired = danawa('무선청소기', self.call('owner-a'))
        self.assertEqual(get.call_count, 3)
        charge.assert_not_called()
        self.assertEqual(first['candidates'][0]['observed_at'], '2026-12-05T09:00:00Z')
        self.assertEqual((again['candidates'][0]['observed_at'], again['candidates'][0]['observation_origin']), ('2026-12-05T09:00:00Z', 'cache'))
        self.assertTrue(any('처음 조회한 시각' in u for u in again['uncertainties']))
        self.assertEqual((other['candidates'][0]['observed_at'], other['observations'][0]['origin']), ('2026-12-05T09:02:00Z', 'live'))
        self.assertEqual(expired['observations'][0]['origin'], 'live')

    def test_cache_is_bounded_and_never_stores_empty_or_failed_results(self):
        cache = ObservationCache(capacity=2, clock=lambda: self.clock.now)
        for key in ('a', 'b', 'c'):
            cache.put(key, [{'k': key}], 'T')
        self.assertIsNone(cache.get('a'))
        cache.get('c')[0][0]['k'] = 'mutated by a reader'
        self.assertEqual(cache.get('c'), ([{'k': 'c'}], 'T'))
        codes = []
        for reply in (Response(page([])), Response('', 403)):
            with patch('providers.danawa.requests.get', return_value=reply):
                with self.assertRaises(ResearchError) as error:
                    danawa('무선청소기', self.call('owner-a'))
            codes.append(error.exception.code)
        with patch('providers.danawa.requests.get', return_value=Response(page([vacuum('1', '코드제로 A9')]))) as get:
            report = danawa('무선청소기', self.call('owner-a'))
        self.assertEqual(codes, ['provider_empty', 'blocked'])
        self.assertEqual((get.call_count, report['observations'][0]['origin']), (1, 'live'))

    def test_each_outbound_attempt_charges_once_and_honors_deadline(self):
        charge = Mock()
        replies = [Response(page([])), Response(page([vacuum('1', '코드제로 A9')]))]
        with patch('providers.danawa.requests.get', side_effect=replies) as get:
            report = danawa('LG 코드제로 무선청소기', self.call('owner-a', charge, deadline=self.clock.now + 7))
        self.assertEqual((get.call_count, charge.call_count), (2, 2))
        first, broader = [c.kwargs['params']['query'] for c in get.call_args_list]
        self.assertEqual(first, 'LG 코드제로 무선청소기'); self.assertNotEqual(broader, first)
        self.assertEqual(get.call_args.kwargs['timeout'], (5, 7))
        self.assertEqual(report['search_queries'], [broader])
        with patch('providers.danawa.requests.get') as get:
            with self.assertRaises(ResearchError) as late:
                danawa('무선청소기', self.call('owner-c', charge, deadline=self.clock.now))
            refused = Mock(side_effect=ResearchError('rate_limited', 'limit', 429))
            with self.assertRaises(ResearchError) as limited:
                danawa('무선청소기', self.call('owner-c', refused))
        get.assert_not_called()
        self.assertEqual((late.exception.code, limited.exception.code), ('timeout', 'rate_limited'))

    def test_transport_failures_are_sanitized_kinds(self):
        from curl_cffi.requests.exceptions import ConnectionError as CurlConnectionError, Timeout as CurlTimeout
        for error, code in ((CurlTimeout('slow secret'), 'timeout'), (CurlConnectionError('reset secret'), 'unavailable')):
            with patch('providers.danawa.requests.get', side_effect=error):
                with self.assertRaises(ResearchError) as raised:
                    danawa('무선청소기')
            self.assertEqual(raised.exception.code, code); self.assertNotIn('secret', raised.exception.message)
        cases = ((response({'error': 'upstream_forbidden', 'message': 'rCode=403'}, 502), 'upstream_restricted'),
                 (response({'items': [], 'upstream': {'response_code': '403'}}), 'upstream_restricted'),
                 (response({'unexpected': True}), 'invalid_response'))
        for reply, code in cases:
            with patch('providers.coupang.requests.get', return_value=reply):
                with self.assertRaises(ResearchError) as raised:
                    CoupangProvider().run({'query': '무선 헤드폰'}, None)
            self.assertEqual(raised.exception.code, code)
        with patch('providers.coupang.requests.get', side_effect=requests.Timeout('secret')):
            with self.assertRaises(ResearchError) as raised:
                CoupangProvider().run({'query': '무선 헤드폰'}, None)
        self.assertEqual(raised.exception.code, 'timeout')


class TypedObservations(unittest.TestCase):
    def test_danawa_projects_literal_fields_and_missing_is_null(self):
        bare = {'productSeq': '9', 'productName': '샤오미 무선청소기 G10', 'categoryNameList': ['청소기'], 'adultYN': 'N'}
        with patch('providers.danawa.requests.get', return_value=Response(page([vacuum('1', 'LG전자 코드제로 A9 AX920BWE'), bare]))):
            listed, missing = danawa('무선청소기')['candidates']
        self.assertEqual({k: listed[k] for k in ('maker', 'brand', 'model', 'make_date', 'shop_count', 'rating', 'review_count', 'price_krw', 'price_basis', 'shipping_included_price_krw')},
                         {'maker': 'LG전자', 'brand': '오브제컬렉션', 'model': 'AX920BWE, AX920', 'make_date': '24.04', 'shop_count': 64, 'rating': 4.9,
                          'review_count': 1592, 'price_krw': 300000, 'price_basis': 'comparison_minimum', 'shipping_included_price_krw': 300000})
        self.assertEqual(listed['specs'], ['핸디스틱청소기', '무선', '흡입전용', '스마트인버터모터'])
        for key in ('maker', 'brand', 'model', 'shop_count', 'rating', 'review_count', 'price_krw', 'shipping_included_price_krw', 'pack_size', 'pack_total_capacity', 'unit_price_text'):
            self.assertIsNone(missing[key], key)
        self.assertEqual(missing['cons'], [])

    def test_danawa_pack_and_shipping_included_price_come_from_the_selected_bundle(self):
        with patch('providers.danawa.requests.get', return_value=Response(page([water()]))):
            candidate = danawa('생수 2L')['candidates'][0]
        self.assertEqual(candidate['title'], '스파클 생수 무라벨 2L')
        self.assertEqual((candidate['pack_size'], candidate['pack_label']), (30, '30개'))
        self.assertEqual(candidate['pack_total_capacity'], {'amount': 60000, 'unit': 'ml'})
        self.assertEqual((candidate['price_krw'], candidate['shipping_included_price_krw'], candidate['unit_price_text']), (13260, 15760, '22원/100ml'))
        self.assertEqual((candidate['review_count'], candidate['rating'], candidate['cons']), (0, None, ['다나와 사용자 리뷰 없음']))

    def test_live_shaped_vacuums_match_the_compound_and_rejections_carry_reasons(self):
        rows = [vacuum(str(i), f'코드제로 A{i}') for i in range(1, 5)]
        rows.append(vacuum('8', '한일전기 HC-670WT', summary={'desc': ['핸디스틱청소기', '유선(5m)', '흡입전용']}))
        rows.append(vacuum('9', '코드제로 A9 교체용 배터리', categoryNameList=['생활가전', '청소기', '청소기 액세서리']))
        rows.append(vacuum('10', '다이슨 V8 호환 배터리', categoryNameList=['생활가전', '청소기']))
        rows.append(vacuum('11', '코드제로 A9', minPriceNumber=900000))
        with patch('providers.danawa.requests.get', return_value=Response(page(rows))):
            report = danawa('무선청소기', budget=500000)
        self.assertEqual(len(report['candidates']), 4)
        codes = {r['name']: (r['code'], r['reason']) for r in report['rejected_candidates']}
        self.assertEqual(codes['한일전기 HC-670WT'], ('contradicted', '요청한 무선 제품과 달리 유선으로 표기돼 있어 제외했어요.'))
        self.assertEqual(codes['코드제로 A9 교체용 배터리'][0], 'accessory')
        self.assertEqual(codes['다이슨 V8 호환 배터리'][0], 'accessory')
        self.assertEqual(codes['코드제로 A9'], ('over_budget', '다나와 최저가가 예산 상한을 넘어요.'))
        self.assertEqual((report['excluded_irrelevant_count'], report['excluded_over_budget_count']), (3, 1))
        self.assertEqual(sum(s.get('excluded', False) for s in report['sources']), 4)

    def test_product_anchor_handles_alias_model_and_requested_accessory(self):
        self.assertTrue(matches_product_query('샤오미 G10 무선청소기', 'Xiaomi G10'))
        for wrong in ('샤오미 G10S 무선청소기', '샤오미 V9 무선청소기', '삼성 G10 무선청소기'):
            self.assertFalse(matches_product_query(wrong, 'Xiaomi G10'), wrong)
        self.assertFalse(matches_product_query('샤오미 G10 교체용 필터 2개입', '샤오미 G10'))
        self.assertTrue(matches_product_query('샤오미 G10 교체용 필터 2개입', '샤오미 G10 필터'))
        self.assertTrue(matches_product_query('아이패드 에어 + 케이스', '아이패드 에어'))
        self.assertFalse(matches_product_query('아이패드 에어 케이스 블랙', '아이패드 에어'))
        self.assertTrue(matches_product_query('스파클 생수 2L', '생수 2L'))
        self.assertFalse(matches_product_query('스파클 생수 12L', '생수 2L'))
        self.assertTrue(matches_product_query('다이슨 무선 청소기 V8', '청소기를'))
        anchor = parse_anchor('유선 청소기')
        self.assertIsNone(judge_listing(anchor, ListingText('유무선 겸용 청소기')))
        self.assertEqual(judge_listing(anchor, ListingText('코드제로 청소기', details=('무선',))).code, 'contradicted')


class VideoMetadata(unittest.TestCase):
    def test_video_disclosure_signals_quote_only_metadata(self):
        description = '이 영상은 유료 광고 포함입니다. 쿠팡 파트너스 활동의 일환으로 일정액의 수수료를 제공받습니다.\n협찬 문의: mail'
        signals = metadata_signals({'title': '헤드폰 리뷰 #광고', 'description': description})
        self.assertEqual([(s['kind'], s['field']) for s in signals], [('sponsorship_text', 'title'), ('sponsorship_text', 'description'), ('affiliate_text', 'description')])
        self.assertTrue(all(s['excerpt'] in (description if s['field'] == 'description' else '헤드폰 리뷰 #광고') for s in signals))
        for denial in ('협찬 아님, 내돈내산 후기', '이 영상은 협찬을 받지 않았습니다', '협찬이라면 밝힐게요', '광고 문의는 메일로', ''):
            self.assertEqual(metadata_signals({'title': '헤드폰 리뷰', 'description': denial}), [], denial)

    @patch.dict(os.environ, {'YOUTUBE_API_KEY': 'test-only'})
    def test_used_video_sources_carry_signals_and_observation_time(self):
        items = [{'id': {'videoId': 'abcdefghijk'}, 'snippet': {'title': '무선 헤드폰 리뷰', 'description': '제품을 제공받아 작성한 &quot;솔직&quot; 리뷰'}},
                 {'id': {'videoId': 'bcdefghijkl'}, 'snippet': {'title': '물티슈 언박싱', 'description': ''}}]
        call = RetrievalCall('owner-a', Mock(), ObservationCache(), wall=lambda: T0)
        with patch('providers.youtube.requests.get', return_value=response({'items': items})) as get:
            out = YouTubeProvider().run({'query': '무선 헤드폰', 'product_anchor_query': '무선 헤드폰'}, None, call)
            YouTubeProvider().run({'query': '무선 헤드폰', 'product_anchor_query': '무선 헤드폰'}, None, call)
        self.assertEqual(get.call_count, 2)
        used, excluded = out['sources']
        self.assertEqual(used['metadata_signals'], [{'kind': 'sponsorship_text', 'field': 'description', 'excerpt': '제품을 제공받아 작성한 "솔직" 리뷰'}])
        self.assertEqual((used['observed_at'], excluded['excluded']), ('2026-12-05T09:00:00Z', True))
        self.assertNotIn('metadata_signals', excluded)


if __name__ == '__main__':
    unittest.main()
