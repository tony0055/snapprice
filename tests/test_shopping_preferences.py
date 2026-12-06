"""Offline provider scenarios. Fixtures are not live shopping evidence."""
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from providers import ProviderRegistry
from providers.coupang import CoupangProvider
from test_research_providers import response


def payload(query, budget=1000000):
    return {'query':query,'budget_krw':budget,'priorities':'','workflow':'discover'}


def listings():
    return [{'title':'태블릿 PC '+name,'price':price,'url':'https://shop.example/'+name} for name,price in [('basic',150000),('mid',600000),('upper',950000),('over',1100000),('unknown',None)]]


def run(query, budget=1000000, context=None):
    registry=ProviderRegistry(Mock(),None)
    planner=Mock(id='gemini',capabilities=['plan','summarize'])
    planner.plan.return_value={'search_query':'태블릿 PC','shopping_search_query':'태블릿 PC','budget_krw':None,'criteria':[]}
    planner.summarize.return_value={'summary':'fixture','uncertainties':[],'follow_up_questions':[],'model':'fixture'}
    registry.providers=[planner,CoupangProvider()]
    with patch('providers.coupang.requests.get',return_value=response({'items':listings()})):
        return registry.research(payload(query,budget),context,Mock(),Mock())

class ShoppingPreferenceScenarios(unittest.TestCase):
    def test_explicit_near_budget_changes_actual_order(self):
        neutral=run('태블릿 PC')
        near=run('태블릿 PC 싼거 말고 최대한 예산과 비슷하게 품질 좋게 찾아줘')
        self.assertEqual(neutral['candidates'][0]['price_krw'],150000)
        self.assertEqual(near['candidates'][0]['price_krw'],950000)
        self.assertNotIn(1100000,[c['price_krw'] for c in near['candidates']])

if __name__=='__main__': unittest.main()

from providers.preferences import effective_policy, search_queries, rank_candidates
from providers.coupang import matches_product_query

class PolicyBoundaries(unittest.TestCase):
    def test_negation_separates_quality_from_spending(self):
        for question in ['싼거 말고 품질 좋게 예산은 다 안써도 돼','품질 좋게, 예산을 다 쓸 필요는 없어','예산 가까이 비싼거 말고','싼건 말고 품질']:
            policy=effective_policy(payload(question))
            self.assertEqual(policy['spending_intent'],'balanced',question)
        self.assertTrue(effective_policy(payload('싼거 말고 품질 좋게 예산 다 안써도'))['quality_priority'])
        self.assertEqual(effective_policy(payload('가장 저렴한 태블릿'))['spending_intent'],'cheapest')
    def test_semantic_intent_is_validated_against_current_user_evidence(self):
        question='태블릿에 예산을 넉넉히 활용해줘'
        policy=effective_policy(payload(question),plan={'decision_policy':{'spending_intent':'near_budget','evidence':'예산을 넉넉히 활용해줘'}})
        self.assertEqual(policy['spending_intent'],'near_budget')
        neutral=effective_policy(payload('태블릿'),plan={'decision_policy':{'spending_intent':'near_budget','evidence':'태블릿'}})
        self.assertEqual(neutral['spending_intent'],'balanced')
        negated=effective_policy(payload('예산을 다 쓸 필요는 없어'),plan={'decision_policy':{'spending_intent':'near_budget','evidence':'예산을 다 쓸 필요는 없어'}})
        self.assertEqual(negated['spending_intent'],'balanced')
    def test_budget_spans_ranges_models_and_explicit_zero(self):
        parent={'report':{'effective_budget_krw':100000}}
        self.assertEqual(effective_policy(payload('백만원',900000),parent)['budget_ceiling_krw'],900000)
        for question,expected in [('백만원 이하',1000000),('예산 60만원',600000),('100만 이하',1000000),('1,000,000원',1000000),
                                  ('이십만원',200000),('십오만원',150000),('이백삼십만원',2300000),('예산이십만원',200000),
                                  ('샤오미 G10',None),('삼성 S24 256GB',None),('15',None),('버전 3',None),('15%',None)]:
            self.assertEqual(effective_policy(payload(question,None))['budget_ceiling_krw'],expected)
        for question in ('5만원~8만원','5~8만원','5만원에서 8만원','5만원 이상 8만원 이하'):
            policy=effective_policy(payload(question,None),parent)
            self.assertEqual((policy['budget_floor_krw'],policy['budget_ceiling_krw']),(50000,80000),question)
        explicit=effective_policy(payload('백만원',0),parent)
        self.assertEqual((explicit['budget_ceiling_krw'],explicit['budget_origin']),(None,'form'))
        self.assertEqual(effective_policy({'query':'태블릿'},parent)['budget_ceiling_krw'],100000)
        self.assertIsNone(effective_policy(payload('5만원 또는 8만원',None),parent)['budget_ceiling_krw'])
        self.assertIsNone(effective_policy(payload('태블릿',None),plan={'budget_krw':123456})['budget_ceiling_krw'])
        self.assertIsNone(effective_policy(payload('태블릿',None),plan={'budget_krw':True})['budget_ceiling_krw'])
    def test_multiturn_retains_policy_and_explicit_override_clears_stale_price_criteria(self):
        previous=run('태블릿 PC 예산과 비슷하게 품질 좋게')
        previous['decision_policy']['criteria']=['싼것 제외','예산에 가깝게']
        context={'query':'태블릿 PC','report':previous}
        follow=run('다른 색상',None,context)
        self.assertEqual(follow['decision_policy']['spending_intent'],'near_budget')
        self.assertEqual(follow['effective_budget_krw'],1000000)
        override=run('이번엔 최대한 싸게 60만원 이하',None,context)
        self.assertEqual(override['decision_policy']['spending_intent'],'cheapest')
        self.assertEqual(override['effective_budget_krw'],600000)
        self.assertEqual(override['decision_policy']['criteria'],[])
        self.assertEqual(override['candidates'][0]['price_krw'],150000)
    def test_planner_failure_uses_body_category_and_honest_unknown_budget(self):
        p=payload('학교 수업용 패드 싼거 말고 예산과 비슷하게 품질 좋게',None)
        policy=effective_policy(p)
        queries=search_queries(p,None,None,policy)
        self.assertEqual(queries[0],'태블릿')
        self.assertLessEqual(len(queries),3)
        registry=ProviderRegistry(Mock(),None);registry.providers=[CoupangProvider()]
        with patch('providers.coupang.requests.get',return_value=response({'items':listings()})):
            report=registry.research(p,None,Mock(),Mock())
        self.assertTrue(report['candidates'])
        self.assertIsNone(report['effective_budget_krw'])
        self.assertEqual(report['candidates'][0]['price_krw'],150000)

class RetrievalAndRanking(unittest.TestCase):
    def test_neutral_cheapest_near_budget_cap_unknown_and_suitability(self):
        for question,expected in [('태블릿',600000),('태블릿 최대한 싸게',150000),('태블릿 예산에 가깝게',950000)]:
            products=listings();products[0],products[1]=products[1],products[0]
            report={'candidates':[{'id':str(i),'name':p['title'],'price_krw':p['price'],'price_basis':'listing_display','source_ids':[str(i)],'evidence_kind':'shopping_listing'} for i,p in enumerate(products)],'sources':[{'id':str(i)} for i in range(5)],'uncertainties':[]}
            rank_candidates(report,effective_policy(payload(question)))
            self.assertEqual(report['candidates'][0]['price_krw'],expected)
            self.assertNotIn(1100000,[c['price_krw'] for c in report['candidates']])
            self.assertTrue(report['sources'][3]['excluded'])
        report={'candidates':[{'id':'near','name':'태블릿 950','price_krw':950000,'source_ids':['near'],'evidence_kind':'shopping_listing'},{'id':'suitable','name':'태블릿 펜 포함','price_krw':600000,'source_ids':['suitable'],'evidence_kind':'shopping_listing'}],'sources':[{'id':'near'},{'id':'suitable'}],'uncertainties':[]}
        for candidate,source in zip(report['candidates'],report['sources'],strict=True):
            source.update(title=candidate['name'],evidence_kind='shopping_listing')
        rank_candidates(report,effective_policy(payload('태블릿 펜 필요 예산에 가깝게 품질 우선')))
        self.assertEqual(report['candidates'][0]['id'],'suitable')
        self.assertEqual(report['candidates'][0]['criterion_evidence'][0]['source_ids'],['suitable'])
        self.assertEqual(report['candidates'][0]['quality_evidence'],'unverified')
    def test_body_aliases_accessories_and_model_constraints(self):
        self.assertTrue(matches_product_query('Apple 아이패드 에어 256GB','태블릿 PC'))
        self.assertTrue(matches_product_query('삼성 갤럭시탭 S10 FE','태블릿 PC'))
        self.assertFalse(matches_product_query('아이패드 에어 케이스','태블릿 PC'))
        self.assertFalse(matches_product_query('아이패드 10세대','아이패드 에어'))
        self.assertFalse(matches_product_query('마우스패드','태블릿 PC'))
    def test_product_anchor_handles_alias_model_and_requested_accessory(self):
        from providers.matching import matches_product_query
        from providers.preferences import compared_items
        product=payload('샤오미 무선청소기 G10 실사용 후기 리뷰',None)
        anchor=search_queries(product,{'shopping_search_query':'청소기'},None,effective_policy(product))[0]
        self.assertTrue(matches_product_query('Xiaomi G10 cordless vacuum',anchor))
        for title in ('Xiaomi G10S vacuum','샤오미 V9 무선청소기','샤오미 G10 청소기 교체용 필터'):
            self.assertFalse(matches_product_query(title,anchor),title)
        requested=payload('샤오미 G10 필터 찾아줘',None)
        anchor=search_queries(requested,{'shopping_search_query':'청소기'},None,effective_policy(requested))[0]
        self.assertTrue(matches_product_query('샤오미 G10 청소기 교체용 필터',anchor))
        self.assertEqual(compared_items('다이슨 V12랑 LG 코드제로 A9 중에 뭐가 나아?'),['다이슨 V12','LG 코드제로 A9'])
    def test_each_bounded_request_charged_partial_failure_and_source_integrity(self):
        registry=ProviderRegistry(Mock(),None)
        planner=Mock(id='gemini',capabilities=['plan','summarize'])
        planner.plan.return_value={'shopping_search_query':'태블릿 PC','search_query':'태블릿','shopping_search_leads':['아이패드 에어','갤럭시탭 S','태블릿 프로','태블릿 PC'],'criteria':[],'budget_krw':None}
        planner.summarize.return_value={'summary':'fixture','uncertainties':[],'follow_up_questions':[],'model':'fixture'}
        registry.providers=[planner,CoupangProvider()]; charge=Mock()
        first=[{'title':'태블릿 PC 128GB','price':150000,'url':'https://shop.example/p?itemId=1&utm_source=a'}, {'title':'태블릿 PC 케이스','price':990000,'url':'https://shop.example/case'}]
        third=[{'title':'태블릿 PC 128GB','price':150000,'url':'https://shop.example/p?utm_source=b&itemId=1'}, {'title':'태블릿 PC 256GB','price':950000,'url':'https://shop.example/p?itemId=2'}, {'title':'태블릿 PC over','price':1100000,'url':'https://shop.example/over'}]
        with patch('providers.coupang.requests.get',side_effect=[response({'items':first}),response({},503),response({'items':third})]) as get:
            report=registry.research(payload('태블릿 예산과 비슷하게 품질 좋게'),None,Mock(),charge)
        self.assertEqual(get.call_count,3)
        self.assertEqual(charge.call_count,5) # plan + 3 searches + summary
        self.assertEqual([call.kwargs['params']['limit'] for call in get.call_args_list],[8,8,8])
        self.assertTrue(report['partial'])
        self.assertEqual([c['price_krw'] for c in report['candidates']],[950000,150000])
        self.assertEqual(len(report['candidates'][1]['source_ids']),2)
        ids=[s['id'] for s in report['sources']]
        self.assertEqual(len(set(ids)),len(ids))
        self.assertTrue(all(set(c['source_ids'])<=set(ids) for c in report['candidates']))
        self.assertEqual(sum(s.get('excluded',False) for s in report['sources']),2)
        self.assertEqual(planner.summarize.call_args.args[1]['candidates'][0]['price_krw'],950000)
    def test_malformed_planner_fields_do_not_override_server_cap(self):
        for plan in [{}, {'criteria':42,'budget_krw':'1100000','decision_policy':[],'shopping_search_leads':{}}, {'criteria':[1,None,{}],'budget_krw':True,'decision_policy':{'spending_intent':'expensive','quality_priority':'yes'}}]:
            p=payload('태블릿',600000);policy=effective_policy(p,plan=plan)
            self.assertEqual(policy['budget_ceiling_krw'],600000)
            self.assertEqual(policy['spending_intent'],'balanced')
            self.assertTrue(search_queries(p,plan,None,policy))
    def test_quota_stops_additional_external_requests(self):
        from research_service import ResearchError
        registry=ProviderRegistry(Mock(),None);registry.providers=[CoupangProvider()]
        charge=Mock(side_effect=[None,ResearchError('rate_limited','limit',429)])
        with patch('providers.coupang.requests.get',return_value=response({'items':listings()})) as get:
            report=registry.research(payload('태블릿 예산과 비슷하게 품질 우선'),None,Mock(),charge)
        self.assertEqual(get.call_count,1)
        self.assertTrue(report['partial'])
        self.assertEqual(report['provider_errors'][0]['code'],'rate_limited')
