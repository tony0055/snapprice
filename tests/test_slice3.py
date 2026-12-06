import unittest
import sys
from pathlib import Path
from unittest.mock import patch

FINAL_PROJECT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FINAL_PROJECT_DIR))

import app as app_module
from backend_test_support import setup_api
import app as app_module
from app import app
from jev_service import JevService


def listing(product_id, title, lprice, mall_name="몰A"):
    return {
        "product_id": product_id,
        "title": title,
        "lprice": lprice,
        "mall_name": mall_name,
        "link": f"https://example.com/{product_id}",
        "image": "",
        "category1": "테스트",
        "category2": "", "shipping_known": True, "shipping_fee": 0, "quantity_known": True,
        "quantity": JevService()._parse_quantity(title, "single")
    }


OFFERS_HTML = """
<div class="diff_item">
  <div class="d_mall"><img alt="11번가"></div>
  <span class="ship">(무료배송)</span>
  <span class="prc_c">102,660</span>
  <a class="priceCompareBuyLink" href="https://prod.danawa.com/bridge/loadingBridge.html?x=1">구매</a>
</div>
<div class="diff_item">
  <div class="d_mall"><img alt="롯데ON"></div>
  <span class="ship">(배송비 3,000원)</span>
  <span class="prc_c">107,590</span>
  <span class="prc_t">100,060</span>
  <span class="card_line">100,060원 롯데카드</span>
  <a class="priceCompareBuyLink" href="https://prod.danawa.com/bridge/loadingBridge.html?x=2">구매</a>
</div>
"""


class TestSnapPriceSlice3(unittest.TestCase):
    """SnapPrice Vertical Slice 3 (규격 정규화 · 스마트 추천 · 공유) 테스트"""

    def setUp(self):
        setup_api(self, app_module)
        self.jev = JevService()

    def test_parse_measure_normalizes_volume_units(self):
        self.assertEqual(self.jev._parse_measure("제주 삼다수 2L 무라벨"), ("ml", 2000.0))
        self.assertEqual(self.jev._parse_measure("동원샘물 500ml x 20병"), ("ml", 500.0))
        self.assertEqual(self.jev._parse_measure("곰곰 닭가슴살 1.5kg"), ("g", 1500.0))

    def test_parse_measure_ignores_non_volume_units(self):
        self.assertEqual(self.jev._parse_measure("애플워치 시리즈 9 GPS 41mm"), (None, 0.0))
        self.assertEqual(self.jev._parse_measure("아이폰 18 프로 2TB"), (None, 0.0))

    def test_spec_mismatch_listings_are_excluded(self):
        target = {
            "product_name": "제주 삼다수",
            "brand": "제주특별자치도개발공사",
            "variant": "2L 무라벨",
            "search_keyword": "제주 삼다수 2L",
            "category": "식품 > 생수/음료 > 생수"
        }
        raw_items = [
            listing("1", "제주 삼다수 2L x 6개", 4770),
            listing("2", "제주 삼다수 500ml x 20병", 7900),
            listing("3", "제주 삼다수 2L 단품", 1260),
        ]

        result = self.jev.filter_and_rank_products(target, raw_items)
        blocked_titles = [item["title"] for item in result["sample_blocked"]]

        self.assertEqual(result["target_spec"], "2L")
        self.assertIn("제주 삼다수 500ml x 20병", blocked_titles)
        self.assertEqual(result["clean_count"], 2)

    def test_listing_without_shared_token_is_blocked(self):
        target = {
            "product_name": "에어팟 프로 2세대",
            "brand": "Apple",
            "search_keyword": "에어팟 프로 2",
            "category": "디지털/가전 > 이어폰"
        }
        raw_items = [
            listing("1", "APPLE 에어팟 프로2 맥세이프 USB-C MTJV3KH/A", 204990),
            listing("2", "아즈라 세드나이어핏 맥스 스탠다드", 19800),
        ]

        result = self.jev.filter_and_rank_products(target, raw_items)

        self.assertEqual(result["clean_count"], 1)
        self.assertEqual(result["best_deal"]["lprice"], 204990)
        self.assertIn("일치하는 단어 없음", result["sample_blocked"][0]["reason"])

    def test_market_floor_guard_blocks_price_outliers(self):
        target = {
            "product_name": "MX Master 3S",
            "brand": "로지텍",
            "search_keyword": "로지텍 MX Master 3S",
            "category": "디지털/가전 > PC주변기기 > 마우스"
        }
        raw_items = [
            listing("1", "로지텍 MX Master 3S", 114110),
            listing("2", "로지텍 MX Master 3S 정품", 128990),
            listing("3", "로지텍 MX Master 3S For Mac", 139000),
            listing("4", "로지텍 MX Master 3S 리퍼", 144791),
            listing("5", "로지텍 MX Master 3S 슬라이딩 패드", 1700),
        ]

        result = self.jev.filter_and_rank_products(target, raw_items)

        self.assertEqual(result["clean_count"], 4)
        self.assertEqual(result["best_deal"]["lprice"], 114110)
        self.assertIn("본품 가격대", result["sample_blocked"][0]["reason"])

    def test_bulk_deals_report_unit_savings(self):
        target = {
            "product_name": "제주 삼다수",
            "brand": "제주특별자치도개발공사",
            "search_keyword": "제주 삼다수 2L",
            "category": "식품 > 생수/음료 > 생수"
        }
        raw_items = [
            listing("1", "제주 삼다수 2L 단품", 1200),
            listing("2", "제주 삼다수 2L x 6개", 4800),
        ]

        result = self.jev.filter_and_rank_products(target, raw_items)
        bulk = result["bulk_deals"]

        self.assertEqual(result["reference_unit_price"], 1200)
        self.assertEqual(len(bulk), 1)
        self.assertEqual(bulk[0]["quantity"], 6)
        self.assertEqual(bulk[0]["unit_price"], 800)
        self.assertAlmostEqual(bulk[0]["savings_pct"], 33.3, places=1)

    def test_substitutes_compare_on_normalized_volume_basis(self):
        target = {
            "product_name": "제주 삼다수",
            "brand": "제주특별자치도개발공사",
            "variant": "2L 무라벨",
            "search_keyword": "제주 삼다수 2L",
            "category": "식품 > 생수/음료 > 생수"
        }
        candidates = [
            listing("1", "동원샘물 무라벨 생수 500ml", 180),
            listing("2", "제주특별자치도개발공사 제주 삼다수 2L", 1260),
        ]

        result = self.jev.score_substitutes(target, candidates, reference_unit_price=1260)
        titles = [item["title"] for item in result["items"]]

        self.assertEqual(len(result["items"]), 1)
        self.assertIn("동원샘물 무라벨 생수 500ml", titles)
        self.assertEqual(result["items"][0]["comparison_basis"], "100ml당 (배송 포함)")
        self.assertAlmostEqual(result["items"][0]["savings_pct"], 42.9, places=1)

    def test_substitutes_drop_untrustworthy_price_gaps(self):
        target = {
            "product_name": "제주 삼다수",
            "brand": "제주특별자치도개발공사",
            "search_keyword": "제주 삼다수 2L",
            "category": "식품 > 생수/음료 > 생수"
        }
        candidates = [listing("1", "생수 사은 증정용 2L", 50)]

        result = self.jev.score_substitutes(target, candidates, reference_unit_price=1260)

        self.assertEqual(result["items"], [])

    def test_derive_generic_query_uses_category_leaf(self):
        self.assertEqual(
            self.jev.derive_generic_query({
                "product_name": "MX Master 3S 무선 마우스",
                "brand": "로지텍 (Logitech)",
                "category": "디지털/가전 > PC주변기기 > 마우스"
            }),
            "마우스"
        )

    def test_derive_generic_query_strips_brand_without_category(self):
        self.assertEqual(
            self.jev.derive_generic_query({
                "product_name": "로지텍 MX Master 3S",
                "brand": "로지텍",
                "category": ""
            }),
            "MX Master 3S"
        )

    def test_api_recommend_reports_retired_provider(self):
        with patch.object(app_module.shopping_service, "search_products") as search:
            response=self.client.post('/api/recommend',json={'product_name':'생수','category':'생수'})
        self.assertEqual(response.status_code,503)
        self.assertEqual(response.json['code'],'provider_unavailable')
        search.assert_not_called()

    def test_api_recommend_requires_product_context(self):
        resp = self.client.post("/api/recommend", json={})
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.get_json()["status"], "error")

    def test_api_prices_reports_retired_provider(self):
        with patch.object(app_module.shopping_service, "search_products") as search:
            response=self.client.post('/api/prices',json={'product_name':'삼다수','search_keyword':'삼다수 2L'})
        self.assertEqual(response.status_code,503)
        search.assert_not_called()

    def test_validate_naver_key_reports_real_authentication_result(self):
        with patch.object(app_module.shopping_service, 'validate_naver_credentials') as mocked:
            resp = self.client.post('/api/validate-naver-key', json={'naver_client_id':'wrong-id','naver_client_secret':'wrong-secret'})
        self.assertEqual(resp.status_code, 403)
        mocked.assert_not_called()

    def test_exact_phrase_match_outranks_sibling_products(self):
        target = {
            "product_name": "코카콜라 제로",
            "brand": "코카콜라 (Coca-Cola)",
            "variant": "355ml 캔",
            "search_keyword": "코카콜라 제로 355ml",
            "category": "식품 > 음료 > 탄산음료"
        }
        raw_items = [
            listing("1", "코카콜라 닥터페퍼 제로 355ml 1개", 600),
            listing("2", "코카콜라음료 스프라이트 제로 355ml", 660),
            listing("3", "코카콜라음료 코카콜라 제로 355ml", 830),
            listing("4", "코카콜라 제로 업소용 355ml x 1캔", 980),
        ]

        result = self.jev.filter_and_rank_products(target, raw_items)

        self.assertEqual(result["exact_match_count"], 2)
        self.assertEqual(result["best_deal"]["lprice"], 830)
        self.assertTrue(result["best_deal"]["exact_match"])
        self.assertFalse(result["top_items"][2]["exact_match"])

    def test_ranking_uses_shipping_inclusive_total_price(self):
        target = {
            "product_name": "코카콜라 제로",
            "brand": "코카콜라 (Coca-Cola)",
            "search_keyword": "코카콜라 제로 355ml",
            "category": "식품 > 음료 > 탄산음료"
        }
        raw_items = [
            {
                **listing("1", "코카콜라 제로 355ml 업소용", 980),
                "shipping_fee": 3000,
                "shipping_known": True,
                "shipping_text": "배송비 3,000원"
            },
            {
                **listing("2", "코카콜라 제로 355ml 무료배송", 1500),
                "shipping_fee": 0,
                "shipping_known": True,
                "shipping_text": "무료배송"
            },
        ]

        result = self.jev.filter_and_rank_products(target, raw_items)

        self.assertEqual(result["best_deal"]["lprice"], 1500)
        self.assertEqual(result["best_deal"]["total_price"], 1500)
        self.assertEqual(result["top_items"][1]["total_price"], 3980)

    def test_unknown_shipping_is_not_assumed_free(self):
        target = {
            "product_name": "코카콜라 제로",
            "brand": "코카콜라 (Coca-Cola)",
            "search_keyword": "코카콜라 제로 355ml",
            "category": "식품 > 음료 > 탄산음료"
        }

        result = self.jev.filter_and_rank_products(
            target, [{**listing("1", "코카콜라 제로 355ml", 830), "shipping_known": False, "shipping_fee": None}]
        )
        best = result["best_deal"]

        self.assertFalse(best["shipping_known"])
        self.assertIsNone(best["total_price"])

    def test_source_policy_limits_collection(self):
        from shopping_service import ShoppingService

        self.assertEqual(ShoppingService(sources="naver").enabled_sources, {"naver"})
        self.assertEqual(ShoppingService(sources="").enabled_sources, {"naver"})

    def test_classify_link_separates_mall_and_comparison_pages(self):
        from shopping_service import ShoppingService

        service = ShoppingService()
        self.assertEqual(
            service._classify_link("https://prod.danawa.com/bridge/loadingBridge.html?a=1"), "mall"
        )
        self.assertEqual(
            service._classify_link("https://prod.danawa.com/info/?pcode=123"), "compare"
        )
        self.assertEqual(service._classify_link("https://smartstore.naver.com/x"), "mall")
        self.assertEqual(service._classify_link(""), "unknown")

    def test_parse_offers_returns_mall_level_purchase_prices(self):
        from shopping_service import ShoppingService

        offers = ShoppingService()._parse_offers_html(OFFERS_HTML)

        self.assertEqual(len(offers), 2)
        self.assertEqual(offers[0]["mall_name"], "11번가")
        self.assertEqual(offers[0]["total_price"], 102660)
        self.assertFalse(offers[0]["is_conditional"])
        self.assertEqual(offers[0]["link_kind"], "mall")

        lotte = offers[1]
        self.assertEqual(lotte["mall_name"], "롯데ON")
        self.assertEqual(lotte["total_price"], 110590)
        self.assertTrue(lotte["is_conditional"])
        self.assertEqual(lotte["card_price"], 100060)
        self.assertIn("롯데카드", lotte["card_label"])

    def test_extract_pcode_from_comparison_link(self):
        from shopping_service import ShoppingService

        service = ShoppingService()
        self.assertEqual(
            service.extract_pcode("https://prod.danawa.com/info/?pcode=17159984&k=x"), "17159984"
        )
        self.assertIsNone(service.extract_pcode("https://example.com/item"))

    def test_retired_price_api_does_not_fetch_comparison_offers(self):
        with patch.object(app_module.shopping_service, 'search_products') as search, patch.object(app_module.shopping_service,'fetch_offers') as offers:
            response=self.client.post('/api/prices',json={'product_name':'MX Master 3S'})
        self.assertEqual(response.status_code,503)
        search.assert_not_called(); offers.assert_not_called()

    def test_index_page_renders_slice3_surfaces(self):
        html_content = self.client.get('/').data.decode('utf-8')
        self.assertIn('SnapPrice', html_content)
        self.assertIn('<main', html_content)


if __name__ == "__main__":
    unittest.main()
