import unittest
import base64
import sys
from pathlib import Path

# 프로젝트 루트 및 final_project 경로 추가
FINAL_PROJECT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FINAL_PROJECT_DIR))

from backend_test_support import setup_api
import app as app_module
from app import app
from vision_service import VisionService


class TestSnapPriceSlice1(unittest.TestCase):
    """SnapPrice Vertical Slice 1 단위 및 통합 테스트"""

    def setUp(self):
        self.app = app
        setup_api(self, app_module)
        self.vision_service = VisionService()

        # 1x1 투명 픽셀 샘플 Base64 이미지
        self.sample_base64 = "data:image/jpeg;base64,/9j/4AAQSkZJRgABAQEASABIAAD/2wBDAP//////////////////////////////////////////////////////////////////////////////////////wgALCAABAAEBAREA/8QAFBABAAAAAAAAAAAAAAAAAAAAAP/aAAgBAQABPxA="

    def test_vision_service_provider_status(self):
        """비전 서비스 프로바이더 상태 구조 검증"""
        status = self.vision_service.get_provider_status()
        self.assertIn("active_provider", status)
        self.assertIn("model", status)
        self.assertIn("is_mock", status)

    def test_vision_service_identify_product_mock(self):
        service = VisionService()
        service.default_openrouter_key = ''
        service.default_gemini_key = ''
        with self.assertRaises(RuntimeError):
            service.identify_product(self.sample_base64)

    def test_vision_service_invalid_base64(self):
        """유효하지 않은 Base64 입력 시 ValueError 검증"""
        with self.assertRaises(ValueError):
            self.vision_service.identify_product("")

    def test_api_health_endpoint(self):
        """GET /api/health 엔드포인트 응답 검증"""
        resp = self.client.get("/api/health")
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertEqual(data["status"], "ok")
        self.assertEqual(data["service"], "SnapPrice")

    def test_index_page_render(self):
        """GET / 메인 페이지 렌더링 검증"""
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        html_content = resp.data.decode("utf-8")
        self.assertIn("SnapPrice", html_content)
        self.assertIn("SnapPrice", html_content)
        self.assertIn("<main", html_content)

    def test_api_scan_endpoint_success(self):
        import io
        from PIL import Image
        image = io.BytesIO()
        Image.new('RGB', (2, 2)).save(image, format='PNG')
        raw = base64.b64encode(image.getvalue()).decode()
        from unittest.mock import patch
        with patch.dict('os.environ', {'GEMINI_API_KEY': 'fixture-key'}), patch.object(app_module.vision_service, 'identify_product', return_value={'product_name':'테스트 상품','is_real_ai':True}) as provider:
            resp = self.client.post('/api/scan', json={'image': raw})
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.json['data']['is_real_ai'])
        provider.assert_called_once()

    def test_api_scan_endpoint_missing_image(self):
        """POST /api/scan 이미지 누락 시 400 에러 검증"""
        resp = self.client.post(
            "/api/scan",
            json={}
        )
        self.assertEqual(resp.status_code, 400)
        data = resp.get_json()
        self.assertEqual(data["status"], "error")


if __name__ == "__main__":
    unittest.main()
