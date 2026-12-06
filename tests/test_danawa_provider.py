import json
import unittest
from unittest.mock import patch

from providers.danawa import DanawaProvider, parse_products
from providers.preferences import compared_items, keyword_query
from research_service import ResearchError


def page(products):
    flight = json.dumps('{"queries":[{"state":{"data":{"products":' + json.dumps(products, ensure_ascii=False) + '}}}]}', ensure_ascii=False)
    return '<html><script>self.__next_f.push([1,' + flight + '])</script></html>'


def product(seq, name, price, **extra):
    return {'productSeq': seq, 'productName': name, 'minPriceNumber': price, 'shopCount': 12, 'cmpnyWriteCount': 5,
            'cmpnyWriteDisplayScore': '4.6', 'categoryNameList': ['헤드폰/이어폰', '헤드폰'], 'summary': {'desc': ['<b>무선</b>헤드폰', '[배터리]', '30시간']},
            'imageUrl': 'https://img.danuri.io/a.jpg', 'adultYN': 'N', **extra}


class Response:
    def __init__(self, text, status=200):
        self.text = text; self.status_code = status; self.content = text.encode()


class DanawaProviderTest(unittest.TestCase):
    def run_with(self, products, budget=None, status=200):
        with patch('providers.danawa.requests.get', return_value=Response(page(products), status)):
            return DanawaProvider().run({'query': '무선 헤드폰', 'shopping_search_query': '무선 헤드폰', 'product_anchor_query': '무선 헤드폰', 'budget_krw': budget, 'query_index': 0}, None)

    def test_parses_dehydrated_products(self):
        self.assertEqual(parse_products(page([product('1', 'A', 1000)]))[0]['productSeq'], '1')

    def test_budget_and_relevance_exclusions_keep_server_reasons(self):
        report = self.run_with([product('1', 'SONY WH-CH520', 68000), product('2', 'BOSE QC', 400000), product('3', '마우스패드', 9000, categoryNameList=['PC주변기기'], summary={})], budget=100000)
        self.assertEqual([c['name'] for c in report['candidates']], ['SONY WH-CH520'])
        self.assertEqual(report['candidates'][0]['url'], 'https://prod.danawa.com/info/?pcode=1')
        self.assertIn('판매처 12곳 가격 비교', report['candidates'][0]['pros'])
        reasons = {s['title']: s.get('exclusion_reason') for s in report['sources'] if s.get('excluded')}
        self.assertEqual(reasons['BOSE QC'], '다나와 최저가가 예산 상한을 넘어요.')
        self.assertIn('BOSE QC', reasons); self.assertIn('마우스패드', reasons)

    def test_compatible_accessories_are_not_candidates(self):
        report = self.run_with([product('1', '소니 WH-1000XM5 쿨링 젤 이어패드', 19000, categoryNameList=['헤드폰/이어폰', '주변용품']), product('2', '소니 WH-1000XM5 무선 헤드폰', 399000), product('3', '헤드폰 멀티스탠드 일체형', 99000)])
        self.assertEqual([c['name'] for c in report['candidates']], ['소니 WH-1000XM5 무선 헤드폰', '헤드폰 멀티스탠드 일체형'])

    def test_conversational_question_becomes_search_keywords_and_compared_items(self):
        question = '소니 WH-1000XM5랑 보스 QC 울트라 중에 뭐가 나아?'
        self.assertEqual(keyword_query(question), '소니 WH-1000XM5 보스 QC 울트라')
        self.assertEqual(compared_items(question), ['소니 WH-1000XM5', '보스 QC 울트라'])
        self.assertEqual(compared_items('갤럭시 버즈3 vs 에어팟 프로2'), ['갤럭시 버즈3', '에어팟 프로2'])
        self.assertEqual(compared_items('무선 헤드폰 추천해줘'), [])

    def test_upstream_failure_and_empty_results_are_errors_not_samples(self):
        for status, code in ((503, 'unavailable'), (403, 'blocked'), (429, 'quota')):
            with self.assertRaises(ResearchError) as failed:
                self.run_with([], status=status)
            self.assertEqual(failed.exception.code, code)
        with self.assertRaises(ResearchError) as empty:
            self.run_with([])
        self.assertEqual(empty.exception.code, 'provider_empty')

    def test_changed_payload_is_not_provider_empty(self):
        changed = '<html><script>self.__next_f.push([1,"{\\"items\\":[]}"])</script></html>'
        for html in (changed, '<html>no flight data</html>'):
            with patch('providers.danawa.requests.get', return_value=Response(html)):
                with self.assertRaises(ResearchError) as error:
                    DanawaProvider().run({'query': '무선 헤드폰', 'product_anchor_query': '무선 헤드폰'}, None)
            self.assertEqual(error.exception.code, 'invalid_response')


if __name__ == '__main__':
    unittest.main()
