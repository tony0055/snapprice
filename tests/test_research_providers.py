"""Provider boundary tests use explicit mocks; actual API proof is separate."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch,Mock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from providers.common import public_url,decode_response
from providers.youtube import YouTubeProvider
from providers.gemini import GeminiProvider
from research_service import ResearchError


def response(data,status=200):
    return Mock(status_code=status,content=json.dumps(data).encode(),json=lambda:data)

class Providers(unittest.TestCase):
    def test_public_links(self):
        for value in ('javascript:alert(1)','http://127.0.0.1/a','http://localhost/a','https://user:pass@example.com','http://169.254.169.254','http://[::1]/','https://example.com:8080'):
            self.assertEqual(public_url(value),'')
        self.assertEqual(public_url('https://example.com/a'),'https://example.com/a')
    @patch.dict(os.environ,{'YOUTUBE_API_KEY':'test-only'})
    @patch('providers.youtube.requests.get')
    def test_youtube_metadata_only(self,get):
        get.return_value=response({'items':[{'id':{'videoId':'abcdefghijk'},'snippet':{'title':'헤드폰 리뷰','channelTitle':'review','publishedAt':'2026-10-01','description':'사용 후기','thumbnails':{'medium':{'url':'https://i.ytimg.com/a.jpg'}}}},{'id':{'videoId':'bad/id'},'snippet':{'title':'bad'}}]})
        out=YouTubeProvider().run({'query':'headphones','search_query':'경량 헤드폰'},None)
        self.assertEqual(len(out['candidates']),1)
        self.assertEqual(out['candidates'][0]['price_krw'],None)
        self.assertEqual(out['sources'][0]['evidence_kind'],'video_metadata')
        self.assertIn('경량 헤드폰',get.call_args.kwargs['params']['q'])
        self.assertIn('확인하지 않았어요',out['candidates'][0]['reason'])
    @patch.dict(os.environ,{'GEMINI_API_KEY':'test-only'})
    @patch('providers.gemini.requests.post')
    def test_gemini_selects_server_facts_without_paid_tools(self,post):
        def selection(value): return response({'candidates':[{'content':{'parts':[{'text':value}]}}]})
        report={'sources':[{'id':'yt-a','title':'헤드폰 리뷰','evidence_kind':'video_metadata'},{'id':'yt-b','title':'헤드폰 비교','evidence_kind':'video_metadata'}],
                'candidates':[{'id':'yt-a','source_ids':['yt-a'],'evidence_kind':'video_metadata'},{'id':'yt-b','source_ids':['yt-b'],'evidence_kind':'video_metadata'}]}
        payload={'query':'headphones','budget_krw':None,'priorities':'','workflow':'reviews'}
        post.return_value=selection(json.dumps({'fact_ids':['f2','invented'],'summary':'모델이 쓴 문장'}))
        out=GeminiProvider().summarize(payload,report,None)
        self.assertEqual(out['findings'],[{'text':'‘헤드폰 비교’ 영상의 제목을 확인했어요. 영상 내용은 확인하지 않았어요.','fact_ids':['f2'],'source_ids':['yt-b']}])
        self.assertNotIn('모델이 쓴 문장',out['summary'])
        sent=post.call_args.kwargs['json']; self.assertNotIn('tools',sent)
        self.assertNotIn('thinkingConfig',sent['generationConfig'])
        self.assertIn('gemini-3.5-flash-lite:generateContent',post.call_args.args[0])
        with patch.dict(os.environ,{'SNAPPRICE_RESEARCH_MODEL':'gemini-3.8-flash'}):
            GeminiProvider().summarize(payload,report,None)
            self.assertIn('gemini-3.8-flash:generateContent',post.call_args.args[0])
        post.return_value=selection('invalid')
        fallback=GeminiProvider().summarize(payload,report,None)
        self.assertEqual([f['fact_ids'] for f in fallback['findings']],[['f1'],['f2']])
        post.reset_mock()
        empty=GeminiProvider().summarize(payload,{'sources':[],'candidates':[]},None)
        post.assert_not_called(); self.assertEqual(empty['findings'],[])
    def test_auth_quota_errors_are_sanitized(self):
        for status,code in ((403,'blocked'),(429,'quota'),(500,'unavailable'),(504,'timeout')):
            with self.assertRaises(ResearchError) as error: decode_response(response({'secret':'do not expose'},status))
            self.assertEqual(error.exception.code,code)
            self.assertNotIn('secret',error.exception.message)
        banned=response({'error':'upstream_forbidden','message':'rCode=403 secret body'},502)
        with self.assertRaises(ResearchError) as error: decode_response(banned,frozenset({'upstream_forbidden'}))
        self.assertEqual(error.exception.code,'upstream_restricted'); self.assertNotIn('secret',error.exception.message)
        with self.assertRaises(ResearchError) as error: decode_response(banned)
        self.assertEqual(error.exception.code,'unavailable')

if __name__=='__main__':unittest.main()

class CoupangBoundary(unittest.TestCase):
    @patch('providers.coupang.requests.get')
    def test_positive_cap_excludes_while_omitted_and_explicit_no_cap_do_not(self,get):
        from providers.coupang import CoupangProvider
        get.return_value=response({'items':[
            {'title':'무선 헤드폰 priced','price':100000,'url':'https://link.coupang.com/priced'},
            {'title':'무선 헤드폰 unknown','url':'https://link.coupang.com/unknown'}]})
        capped=CoupangProvider().run({'query':'무선 헤드폰','budget_krw':50000},None)
        self.assertEqual(capped['excluded_over_budget_count'],1)
        self.assertEqual([c['name'] for c in capped['candidates']],['무선 헤드폰 unknown'])
        self.assertIsNone(capped['candidates'][0]['price_krw'])
        self.assertEqual(capped['candidates'][0]['budget_fit'],'unverified')
        self.assertEqual(capped['rejected_candidates'][0]['code'],'over_budget')
        for payload in ({'query':'무선 헤드폰'},{'query':'무선 헤드폰','budget_krw':None},{'query':'무선 헤드폰','budget_krw':0}):
            unset=CoupangProvider().run(payload,None)
            self.assertEqual(unset['excluded_over_budget_count'],0,payload)
            self.assertEqual(len(unset['candidates']),2,payload)

    @patch('providers.coupang.requests.get')
    def test_fixed_proxy_budget_affiliate_and_unknown_checkout(self,get):
        from providers.coupang import CoupangProvider
        get.return_value=response({'items':[{'title':'무선 헤드폰 under','price':90000,'url':'https://link.coupang.com/a','image_url':'https://ads-partners.coupang.com/a','is_free_shipping':True},{'title':'무선 헤드폰 over','price':300000,'url':'https://link.coupang.com/b'},{'title':'unsafe','price':100,'url':'http://127.0.0.1'}]})
        result=CoupangProvider().run({'query':'무선 헤드폰','budget_krw':100000},None)
        self.assertEqual(len(result['candidates']),1)
        self.assertEqual(result['excluded_over_budget_count'],1)
        candidate=result['candidates'][0]
        self.assertTrue(candidate['affiliate']);self.assertTrue(candidate['free_shipping_claim'])
        self.assertNotIn('order_total_krw',candidate)
        self.assertIn('수수료',result['affiliate_disclosure'])
        self.assertEqual(get.call_args.args[0],'https://k-skill-proxy.nomadamas.org/v1/coupang/products/search')
        self.assertEqual(get.call_args.kwargs['params']['limit'],8)
        CoupangProvider().run({'query':'headphones'*30,'budget_krw':None},None)
        self.assertEqual(len(get.call_args.kwargs['params']['keyword']),100)
    @patch.dict(os.environ,{'GEMINI_API_KEY':'test-only'})
    @patch('providers.gemini.requests.post')
    def test_planner_budget_and_parent_candidates(self,post):
        from providers.gemini import GeminiProvider
        post.return_value=response({'candidates':[{'content':{'parts':[{'text':'{"search_query":"경량 헤드폰","shopping_search_query":"무선 헤드폰","budget_krw":300000,"criteria":["가벼움"]}'}]}}]})
        parent={'query':'headphone','report':{'effective_budget_krw':300000,'candidates':[{'name':'existing A','source_ids':['a']} ]}}
        result=GeminiProvider().plan({'query':'이 중 가벼운 것','budget_krw':None,'priorities':''},parent)
        self.assertEqual(result['budget_krw'],300000)
        self.assertEqual(result['shopping_search_query'],'무선 헤드폰')
        prompt=post.call_args.kwargs['json']['contents'][0]['parts'][0]['text']
        self.assertIn('existing A',prompt);self.assertIn('source_ids',prompt)

class RegistryFlow(unittest.TestCase):
    def test_explicit_budget_precedence_and_ai_failure_does_not_retry(self):
        from providers import ProviderRegistry
        from research_store import ResearchStore
        from storage import Store
        with tempfile.TemporaryDirectory() as temp:
            registry=ProviderRegistry(ResearchStore(Store(temp+'/db')),None)
            planner=Mock(id='gemini',capabilities=['plan','summarize'])
            planner.configured.return_value=True
            planner.plan.return_value={'search_query':'headphones','budget_krw':300000,'criteria':[]}
            planner.summarize.return_value={'summary':'grounded in supplied metadata','uncertainties':[],'follow_up_questions':[],'model':'test'}
            search=Mock(id='kskill_coupang',capabilities=['discover'],label='search')
            search.configured.return_value=True
            search.run.return_value={'summary':'actual provided list','candidates':[],'sources':[{'id':'c1'}],'uncertainties':[],'provider':'kskill_coupang'}
            registry.providers=[planner,search]
            payload={'query':'30만원 이하','workflow':'discover','budget_krw':100000,'priorities':''}
            result=registry.research(payload,None,Mock(),Mock())
            self.assertEqual(search.run.call_args.args[0]['budget_krw'],100000)
            self.assertEqual(result['query_plan']['budget_origin'],'form')
            planner.summarize.reset_mock();planner.plan.side_effect=ResearchError('provider_busy','busy',503)
            result=registry.research(payload,None,Mock(),Mock())
            planner.summarize.assert_not_called()
            self.assertTrue(result['partial']);self.assertEqual(result['provider_errors'][0]['code'],'provider_busy')


class ProductRelevance(unittest.TestCase):
    @patch('providers.coupang.requests.get')
    def test_popular_fallback_rejected_and_provenance_preserved(self,get):
        from providers.coupang import CoupangProvider
        get.return_value=response({'items':[{'title':'물티슈 100매','price':10000,'url':'https://link.coupang.com/a'},{'title':'세탁 세제','price':20000,'url':'https://link.coupang.com/b'},{'title':'무선 헤드셋 노이즈캔슬링','price':90000,'url':'https://link.coupang.com/c'}]})
        result=CoupangProvider().run({'query':'출퇴근용 착용감 편한 헤드폰','search_query':'헤드폰 출퇴근 착용감','shopping_search_query':'무선 헤드폰','budget_krw':100000},None)
        self.assertEqual(get.call_args.kwargs['params']['keyword'],'무선 헤드폰')
        self.assertEqual([c['name'] for c in result['candidates']],['무선 헤드셋 노이즈캔슬링'])
        self.assertEqual(result['excluded_irrelevant_count'],2)
        self.assertEqual(len(result['sources']),3)
        self.assertEqual(sum(s.get('excluded',False) for s in result['sources']),2)
        self.assertEqual(len(result['rejected_candidates']),2)
    def test_model_query_requires_model_not_only_brand(self):
        from providers.coupang import matches_product_query
        self.assertTrue(matches_product_query('소니 WH-1000XM6 블랙','소니 WH1000XM6'))
        self.assertFalse(matches_product_query('소니 디지털 카메라','소니 WH1000XM6'))
        self.assertFalse(matches_product_query('물티슈','무선 헤드폰'))
