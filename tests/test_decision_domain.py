import sys
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from jev_service import JevService
from shopping_service import ShoppingService
from vision_service import VisionService

class DomainTests(unittest.TestCase):
    def setUp(self):
        self.jev = JevService()
        self.jev.default_openrouter_key = ''
    def rank(self, *items):
        return self.jev.filter_and_rank_products({'product_name':'신라면','search_keyword':'농심 신라면 120g'}, list(items))
    def item(self, title='농심 신라면 120g 5개입', price=4000, shipping=0):
        return dict(title=title,lprice=price,mall_name='테스트',shipping_known=shipping is not None,shipping_fee=shipping)
    def test_pin_shipping_and_quantity(self):
        r=self.rank(self.item(shipping=3000))['top_items'][0]
        self.assertEqual((r['quantity'],r['total_price'],r['unit_total_price']), (5,7000,1400))
    def test_unknown_shipping(self):
        r=self.rank(self.item(shipping=None))['top_items'][0]
        self.assertIsNone(r['total_price'])
        self.assertIsNone(r['unit_total_price'])
    def test_no_fallback(self):
        r=ShoppingService(sources='naver').search_products('신라면')
        self.assertEqual(r['items'],[])
        self.assertFalse(r['is_mock'])
    def test_no_vision_mock(self):
        v=VisionService();v.default_openrouter_key='';v.default_gemini_key=''
        with self.assertRaises(RuntimeError): v.identify_product('YWJj')
    def test_blocked_stay_blocked(self):
        self.assertEqual(self.rank(self.item(title='신라면 미니어처 키링'))['top_items'],[])
    def test_decision_budget_and_unknown(self):
        from decision_service import build_decision
        r=build_decision(self.rank(self.item(),self.item(price=2000,shipping=None)), {'quantity':3,'budget':3000,'priority':'balanced'})
        self.assertIsNone(r['recommended_id'])
        self.assertEqual({i['budget_fit'] for i in r['items']},{'over','unknown'})
    def test_repeated_shipping_unknown(self):
        from decision_service import build_decision
        r=build_decision(self.rank(self.item(shipping=3000)),{'quantity':8,'budget':0,'priority':'balanced'})['items'][0]
        self.assertEqual((r['packs_needed'],r['received_quantity'],r['overbuy']), (2,10,2))
        self.assertIsNone(r['order_total'])
    def test_unknown_quantity(self):
        from decision_service import build_decision
        r=build_decision(self.rank(self.item(title='농심 신라면 120g')),{'quantity':1,'budget':0,'priority':'balanced'})
        self.assertIsNone(r['items'][0]['quantity'])
        self.assertIsNone(r['recommended_id'])
    def test_nested_bundle(self):
        self.assertEqual(self.jev._parse_quantity('신라면 120g 5개입 x 4팩','bundle'),20)
    def test_spec_guard(self):
        self.assertEqual(self.rank(self.item(title='신라면 150g 1개'))['top_items'],[])

    def test_explicit_empty_key_disables_remote(self):
        self.jev.default_openrouter_key='secret-test-key'
        with patch.object(self.jev, '_call_remote_jev', side_effect=AssertionError('remote forbidden')) as remote:
            self.jev.filter_and_rank_products({'product_name':'신라면'},[self.item()],openrouter_key='')
        remote.assert_not_called()
    def test_sample_is_explicit_and_copy_isolated(self):
        from sample_data import get_sample
        from decision_service import build_decision
        for name in ('ramen','sunscreen','headphones'):
            sample=get_sample(name)
            r=self.jev.filter_and_rank_products(sample['target_info'],sample['raw_items'],openrouter_key='')
            d=build_decision(r, {'quantity':1,'budget':500000,'priority':'balanced'})
            self.assertIsNotNone(d['recommended_id'])
            self.assertTrue(all(not i['link'] for i in d['items']))
            sample['raw_items'].clear()
            self.assertTrue(get_sample(name)['raw_items'])
    def test_provider_empty_error_and_cache_scope(self):
        service=ShoppingService(sources='naver')
        with patch.object(service,'_search_naver',return_value=[]) as remote:
            self.assertEqual(service.search_products('x',naver_client_id='a',naver_client_secret='b')['source_status'],'empty')
        with patch.object(service,'_search_naver',side_effect=RuntimeError('secret-url')):
            result=service.search_products('y',naver_client_id='a',naver_client_secret='b')
            self.assertEqual(result['source_status'],'error')
            self.assertNotIn('secret-url',str(result))
        with patch.object(service,'_search_naver',return_value=[self.item()]) as remote:
            first=service.search_products('z',naver_client_id='a',naver_client_secret='b')
            cached=service.search_products('z',naver_client_id='a',naver_client_secret='b')
            service.search_products('z',naver_client_id='a',naver_client_secret='different')
            self.assertEqual(remote.call_count,2)
            self.assertTrue(cached['cache_hit'])
            self.assertEqual(first['collected_at'],cached['collected_at'])
    def test_safe_urls(self):
        from decision_service import safe_url
        for url in ('javascript:alert(1)','data:image/svg+xml,x','https://user:pass@example.com/x','https://[broken'):
            self.assertEqual(safe_url(url),'')
        self.assertEqual(safe_url('https://example.com/x'),'https://example.com/x')
    def test_budget_is_delivered_payment(self):
        from decision_service import build_decision
        d=build_decision(self.rank(self.item(price=4000,shipping=3000)),{'quantity':1,'budget':6000,'priority':'balanced'})
        self.assertEqual(d['items'][0]['budget_fit'],'over')
        self.assertIsNone(d['recommended_id'])
    def test_model_mismatch_is_not_recommended(self):
        from sample_data import get_sample
        from decision_service import build_decision
        s=get_sample('headphones');s['raw_items']=[s['raw_items'][-1]]
        d=build_decision(self.jev.filter_and_rank_products(s['target_info'],s['raw_items'],openrouter_key=''),{'quantity':1,'budget':500000,'priority':'balanced'})
        self.assertIsNone(d['recommended_id'])

    def test_live_review_candidate_respects_lower_bound_and_priority(self):
        from decision_service import build_decision
        r=self.rank(self.item(price=4000,shipping=None),self.item(title='농심 신라면 120g 20개입',price=12000,shipping=None))
        p={'quantity':1,'budget':20000,'priority':'balanced'}
        balanced=build_decision(r,p)
        unit=build_decision(r,{**p,'priority':'unit_value'})
        self.assertEqual(balanced['recommendation_kind'],'check_shipping')
        self.assertIsNone(balanced['recommended_id'])
        self.assertEqual(balanced['items'][0]['quantity'],5)
        self.assertEqual(unit['items'][0]['quantity'],20)
        self.assertEqual(unit['review_first_id'],unit['items'][0]['id'])
        none=build_decision(r,{**p,'budget':1000})
        self.assertEqual(none['recommendation_kind'],'none')
        self.assertIsNone(none['review_first_id'])
    def test_used_items_never_confirmed(self):
        from decision_service import build_decision
        r=self.rank({**self.item(),'condition_unknown':True})
        self.assertIsNone(build_decision(r,{'quantity':1,'budget':10000})['recommended_id'])

    def test_ambiguous_quantity_is_not_verified(self):
        from decision_service import build_decision
        for title in ('신라면 120g 1개/2개 옵션 선택','신라면 120g 1~5개','신라면 120g 2개 구매 시 할인'):
            with self.subTest(title=title):
                d=build_decision(self.rank(self.item(title=title)),{'quantity':1,'budget':30000})
                self.assertIsNone(d['items'][0]['quantity'])
                self.assertIsNone(d['recommended_id'])
        self.assertEqual(self.jev._parse_quantity('신라면 120g 1+1+1','bundle'),3)

if __name__=='__main__': unittest.main()
