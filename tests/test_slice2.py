import unittest
import sys
from pathlib import Path

# final_project 경로 추가
FINAL_PROJECT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FINAL_PROJECT_DIR))

from backend_test_support import setup_api
import app as app_module
from app import app
from shopping_service import ShoppingService
from jev_service import JevService


class TestSnapPriceSlice2(unittest.TestCase):
    """SnapPrice Vertical Slice 2 (네이버 쇼핑 & Jev System 1 필터링) 테스트"""

    def setUp(self):
        self.app = app
        setup_api(self, app_module)
        self.shopping_service = ShoppingService()
        self.jev_service = JevService()

    def test_shopping_service_live_search(self):
        """ShoppingService 실시간 다중 쇼핑몰 메타서치 및 스키마 검증"""
        from unittest.mock import patch
        self.shopping_service.enabled_sources = {"naver"}
        expected = [{"product_id":"1", "title":"애플워치 시리즈9", "lprice":389000,"mall_name":"테스트"}]
        with patch.object(self.shopping_service, "_search_naver", return_value=expected) as upstream:
            result = self.shopping_service.search_products(query="애플워치 시리즈9", display=30, naver_client_id="test", naver_client_secret="test")
        upstream.assert_called_once()
        self.assertEqual(result["items"], expected)
        self.assertFalse(result["is_mock"])

    def test_jev_service_quantity_parsing(self):
        """JevService 수량(단위) 정규식 파싱 검증"""
        # 1. 'x 20병' 패턴
        qty1 = self.jev_service._parse_quantity("제주삼다수 500ml x 20병", "box")
        self.assertEqual(qty1, 20)

        # 2. '1+1' 기획 패턴
        qty2 = self.jev_service._parse_quantity("신라면 블랙 1+1 묶음팩", "bundle")
        self.assertEqual(qty2, 2)

        # 3. '6병' 패턴
        qty3 = self.jev_service._parse_quantity("제주삼다수 2L 6병", "bundle")
        self.assertEqual(qty3, 6)

        # 4. 단품 패턴
        qty4 = self.jev_service._parse_quantity("Apple 정품 애플워치 시리즈 9 GPS 41mm", "single")
        self.assertEqual(qty4, 1)

    def test_jev_service_filter_fishing_items(self):
        """JevService의 악세서리 낚시 매물 차단 및 본품 선별 검증"""
        raw_items = [
            {"product_id": "1", "title": "애플워치9/SE 실리콘 스포츠 스트랩 밴드", "lprice": 2900, "mall_name": "몰A"},
            {"product_id": "2", "title": "애플워치 액정보호 강화유리 필름 1매", "lprice": 1200, "mall_name": "몰B"},
            {"product_id": "3", "title": "Apple 정품 애플워치 시리즈 9 GPS 41mm 알루미늄", "lprice": 389000, "mall_name": "몰C"},
            {"product_id": "4", "title": "Apple 정품 애플워치 SE 2세대 40mm 스타라이트", "lprice": 299000, "mall_name": "몰D"},
            {"product_id": "5", "title": "애플워치 공박스 박스만 판매 (정품 패키지)", "lprice": 15000, "mall_name": "몰E"}
        ]

        target_info = {
            "product_name": "Apple Watch Series 9",
            "brand": "Apple",
            "category": "디지털/가전"
        }

        res = self.jev_service.filter_and_rank_products(target_info, raw_items)

        self.assertEqual(res["total_candidates"], 5)
        # 3개(스트랩, 필름, 공박스)는 낚시 매물로 차단되어야 함
        self.assertEqual(res["blocked_count"], 3)
        # 2개(시리즈 9, SE)는 본품으로 통과되어야 함
        self.assertEqual(res["clean_count"], 2)
        self.assertEqual(len(res["top_items"]), 2)

        # 1위는 299,000원의 SE 또는 389,000원의 시리즈 9
        best = res["best_deal"]
        self.assertIsNotNone(best)
        self.assertEqual(best["lprice"], 299000)
        self.assertEqual(best["unit_price"], 299000)

    def test_api_health_slice2(self):
        """GET /api/health에 현재 슬라이스 정보 반영 검증"""
        resp = self.client.get("/api/health")
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertIn("shopping", data["capabilities"])
        self.assertFalse(data["capabilities"]["shopping"])
        self.assertEqual(data["capabilities"]["shopping_status"],"retired")
        self.assertTrue(data["capabilities"]["demo"])

    def test_api_prices_endpoint_success(self):
        """POST /api/prices 정상 요청 시 Top 10 및 Jev 통계 반환 검증"""
        resp = self.client.post(
            "/api/prices",
            json={
                "demo": True, "demo_id": "ramen"
            }
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertEqual(data["status"], "success")

        price_data = data["data"]
        self.assertIn("best_deal", price_data)
        self.assertIn("top_items", price_data)
        self.assertIn("blocked_count", price_data)
        self.assertIn("fishing_ratio", price_data)
        self.assertIn("sample_blocked", price_data)
        self.assertTrue(price_data["is_demo"])
        self.assertLessEqual(len(price_data["top_items"]), 10)

    def test_api_prices_missing_query(self):
        """POST /api/prices 키워드 누락 시 400 에러 검증"""
        resp = self.client.post("/api/prices", json={})
        self.assertEqual(resp.status_code, 400)
        data = resp.get_json()
        self.assertEqual(data["status"], "error")

    def test_api_validate_naver_key_missing(self):
        """POST /api/validate-naver-key 필수값 누락 시 400 에러 검증"""
        resp = self.client.post("/api/validate-naver-key", json={"naver_client_id": "abc"})
        self.assertEqual(resp.status_code, 403)


if __name__ == "__main__":
    unittest.main()
