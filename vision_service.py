import os
import re
import json
import time
import base64
import requests

# OpenRouter 및 Google REST 지원 모델 후보 (우선순위 순서)
# 사용자의 요청에 따라 가볍고 안정적인 Flash Lite 모델을 1순위로 배치
OPENROUTER_MODELS = [
    "google/gemini-3.5-flash-lite",
    "google/gemini-3.6-flash",
    "google/gemini-3.8-flash",
    "qwen/qwen-2.5-vl-72b-instruct"
]

GEMINI_DIRECT_MODELS = [
    "gemini-3.5-flash-lite",
    "gemini-3.6-flash",
    "gemini-3.8-flash"
]

MOCK_PRODUCTS = [
    {
        "brand": "농심 (Nongshim)",
        "product_name": "신라면",
        "variant": "120g 봉지라면",
        "search_keyword": "농심 신라면 120g",
        "category": "식품 > 라면/면류 > 봉지라면",
        "confidence": 0.97
    },
    {
        "brand": "로지텍 (Logitech)",
        "product_name": "MX Master 3S 무선 마우스",
        "variant": "페일 그레이 (저소음)",
        "search_keyword": "로지텍 MX MASTER 3S 페일그레이",
        "category": "디지털/가전 > PC주변기기 > 마우스",
        "confidence": 0.95
    },
    {
        "brand": "코카콜라 (Coca-Cola)",
        "product_name": "코카콜라 제로",
        "variant": "355ml 캔",
        "search_keyword": "코카콜라 제로 355ml",
        "category": "식품 > 음료 > 탄산음료",
        "confidence": 0.98
    },
    {
        "brand": "스탠리 (STANLEY)",
        "product_name": "퀜처 H2.0 플로우스테이트 텀블러",
        "variant": "887ml 로즈쿼츠",
        "search_keyword": "스탠리 퀜처 텀블러 887ml",
        "category": "주방용품 > 컵/보온병 > 텀블러",
        "confidence": 0.94
    },
    {
        "brand": "제주특별자치도개발공사",
        "product_name": "제주 삼다수",
        "variant": "2L 무라벨",
        "search_keyword": "제주 삼다수 2L 무라벨",
        "category": "식품 > 생수/음료 > 생수",
        "confidence": 0.99
    }
]


REFERENCE_PROMPT = (
    "You are a visual reference scout for video production, advertising, and design work.\n"
    "Look at the supplied image and describe what a creative director would search for to find\n"
    "similar reference footage, photography, or design work.\n"
    "INSTRUCTIONS:\n"
    "1. Describe the subject, composition, visual style, color treatment, and mood.\n"
    "2. If it is a UI mockup, poster, slide, or layout, say so and describe the layout style.\n"
    "3. Build search queries aimed at stock photo, stock video, and YouTube search engines.\n"
    "4. The English query matters most: image and video libraries are indexed in English.\n"
    "5. Return STRICT JSON only (no markdown, no backticks, no extra text):\n"
    "{\n"
    '  "subject": "main subject in Korean",\n'
    '  "style": "visual style and composition in Korean",\n'
    '  "mood": "mood and color treatment in Korean",\n'
    '  "search_query": "English search query, 3-8 words, no punctuation",\n'
    '  "search_query_ko": "Korean search query",\n'
    '  "keywords": ["english", "keywords", "max 6"],\n'
    '  "confidence": 0.9\n'
    "}"
)

MOCK_REFERENCE_DESCRIPTION = {
    "subject": "제품 패키지가 놓인 정물 구도",
    "style": "단정한 상업 제품 컷, 중앙 정렬",
    "mood": "부드러운 자연광, 낮은 대비",
    "search_query": "minimal product still life soft daylight",
    "search_query_ko": "미니멀 제품 정물 촬영",
    "keywords": ["product", "still life", "minimal", "soft light"],
    "confidence": 0.5,
}

class VisionService:
    """웹캠 이미지 프레임으로부터 실물 상품을 식별하는 VLM 서비스"""

    def __init__(self):
        self.default_openrouter_key = os.environ.get("OPENROUTER_API_KEY", "").strip()
        self.default_gemini_key = os.environ.get("GEMINI_API_KEY", "").strip()

    def get_provider_status(self, custom_or_key: str = None, custom_gemini_key: str = None) -> dict:
        """현재 활성화된 비전 제공자 상태 반환"""
        or_key = (custom_or_key or self.default_openrouter_key).strip()
        gem_key = (custom_gemini_key or self.default_gemini_key).strip()

        if or_key:
            return {
                "active_provider": "openrouter",
                "model": f"OpenRouter ({OPENROUTER_MODELS[0]})",
                "is_mock": False,
                "has_key": True
            }
        if gem_key:
            return {
                "active_provider": "gemini_direct",
                "model": f"Google Gemini ({GEMINI_DIRECT_MODELS[0]})",
                "is_mock": False,
                "has_key": True
            }
        return {
            "active_provider": "unconfigured",
            "model": "사진 인식 제공자 미설정",
            "is_mock": False,
            "has_key": False
        }

    def validate_api_key(self, openrouter_key: str = None, gemini_key: str = None) -> dict:
        """API 키 유효성 빠른 검증"""
        or_key = (openrouter_key or "").strip()
        gem_key = (gemini_key or "").strip()

        if or_key:
            try:
                resp = requests.get(
                    "https://openrouter.ai/api/v1/auth/key",
                    headers={"Authorization": f"Bearer {or_key}"},
                    timeout=5
                )
                if resp.status_code == 200:
                    data = resp.json()
                    label = data.get("data", {}).get("label") or "OpenRouter Key"
                    limit = data.get("data", {}).get("limit")
                    return {"valid": True, "provider": "OpenRouter", "message": f"인증 성공 ({label})"}
                else:
                    return {"valid": False, "provider": "OpenRouter", "message": "인증에 실패했습니다."}
            except Exception as e:
                return {"valid": False, "provider": "OpenRouter", "message": "제공자에 연결할 수 없습니다."}

        if gem_key:
            try:
                test_url = f"https://generativelanguage.googleapis.com/v1beta/models?key={gem_key}"
                resp = requests.get(test_url, timeout=5)
                if resp.status_code == 200:
                    return {"valid": True, "provider": "Google Gemini", "message": "Google Gemini API 인증 성공"}
                else:
                    return {"valid": False, "provider": "Google Gemini", "message": "인증에 실패했습니다."}
            except Exception as e:
                return {"valid": False, "provider": "Google Gemini", "message": "제공자에 연결할 수 없습니다."}

        return {"valid": False, "message": "검증할 키가 제공되지 않았습니다."}

    def identify_product(self, base64_image: str, openrouter_key: str = None, gemini_key: str = None) -> dict:
        """Base64 이미지 문자열을 받아 상품 정보 JSON 반환"""
        clean_base64 = self._clean_base64(base64_image)
        if not clean_base64:
            raise ValueError("유효하지 않은 이미지 데이터입니다.")

        result = self._dispatch_vlm_or_none(
            clean_base64=clean_base64,
            openrouter_key=openrouter_key,
            gemini_key=gemini_key,
            prompt=None,
            describe=lambda parsed: "{} - {}".format(parsed.get("brand"), parsed.get("product_name")),
        )
        if result is not None:
            return result

        raise RuntimeError("상품 사진 인식 제공자가 설정되지 않았습니다.")

    def describe_for_reference(self, base64_image: str, openrouter_key: str = None, gemini_key: str = None) -> dict:
        """
        레퍼런스 탐색용 시각 서술. 상품 식별과 달리 피사체·스타일·분위기를 뽑아
        이미지·영상 검색 질의를 만들어낸다. 여기서 나온 질의는 후보를 모으는 단계에만 쓰이고,
        상위 노출 정확도는 EmbeddingGemma 2 재정렬이 맡는다.
        """
        clean_base64 = self._clean_base64(base64_image)
        if not clean_base64:
            raise ValueError("유효하지 않은 이미지 데이터입니다.")

        result = self._dispatch_vlm_or_none(
            clean_base64=clean_base64,
            openrouter_key=openrouter_key,
            gemini_key=gemini_key,
            prompt=REFERENCE_PROMPT,
            describe=lambda parsed: str(parsed.get("search_query")),
        )
        if result is not None:
            return result

        print("[VisionService] API key missing, returning mock reference description")
        mock = dict(MOCK_REFERENCE_DESCRIPTION)
        mock["provider"] = "⚠️ 가짜 Mock 데이터 (API 키 없음)"
        mock["is_real_ai"] = False
        return mock

    def _dispatch_vlm_or_none(self, clean_base64, openrouter_key, gemini_key, prompt, describe):
        effective_or_key = (openrouter_key or self.default_openrouter_key).strip()
        effective_gem_key = (gemini_key or self.default_gemini_key).strip()

        last_error = None

        if effective_or_key:
            for model_name in OPENROUTER_MODELS:
                try:
                    print("[VisionService] OpenRouter VLM call: {}".format(model_name))
                    result = self._call_openrouter_vlm(clean_base64, effective_or_key, model_name, prompt)
                    if result:
                        result["provider"] = "OpenRouter ({})".format(model_name)
                        result["is_real_ai"] = True
                        print("[VisionService] OpenRouter ok: {}".format(describe(result)))
                        return result
                except Exception as e:
                    last_error = e
                    print("[VisionService] OpenRouter ({}) failed: {}".format(model_name, type(e).__name__))

        if effective_gem_key:
            for model_name in GEMINI_DIRECT_MODELS:
                for attempt in range(2):
                    try:
                        print("[VisionService] Gemini VLM call: {} (attempt {}/2)".format(model_name, attempt + 1))
                        result = self._call_gemini_direct(clean_base64, effective_gem_key, model_name, prompt)
                        if result:
                            result["provider"] = "Gemini Direct ({})".format(model_name)
                            result["is_real_ai"] = True
                            print("[VisionService] Gemini ok: {}".format(describe(result)))
                            return result
                    except Exception as e:
                        last_error = e
                        print("[VisionService] Gemini ({}, attempt {}) failed: {}".format(model_name, attempt + 1, type(e).__name__))
                        if "503" in str(e) or "UNAVAILABLE" in str(e):
                            time.sleep(1.0)
                        else:
                            break

        if effective_or_key or effective_gem_key:
            error_msg = "사진 인식 제공자 호출에 실패했습니다. 잠시 후 다시 시도하세요."
            print("[VisionService] " + error_msg)
            raise RuntimeError(error_msg)

        return None

    def _clean_base64(self, raw_str: str) -> str:
        """data:image/jpeg;base64,... 헤더 제거 및 검증"""
        if not raw_str:
            return ""
        if "," in raw_str:
            raw_str = raw_str.split(",", 1)[1]
        return raw_str.strip()

    def _call_openrouter_vlm(self, base64_data: str, api_key: str, model: str, prompt: str = None) -> dict:
        """OpenRouter를 통한 경량 VLM 호출"""
        url = "https://openrouter.ai/api/v1/chat/completions"
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "HTTP-Referer": "https://localhost:5001",
            "X-Title": "SnapPrice"
        }

        prompt = prompt or (
            "You are an expert visual shopping assistant. Identify the EXACT commercial physical product the user is holding or presenting in front of the webcam.\n"
            "INSTRUCTIONS:\n"
            "1. Focus strictly on the product in the foreground/center. Ignore hands, face, desk clutter, or background.\n"
            "2. Read all text, logos, packaging typography, color schemes, and model numbers.\n"
            "3. If text is blurry or partial, infer the most accurate brand and product name based on its recognizable industrial/package design.\n"
            "4. Return STRICT JSON only (no markdown, no backticks, no extra text):\n"
            "{\n"
            '  "brand": "Exact brand name in Korean or English",\n'
            '  "product_name": "Accurate product name in Korean",\n'
            '  "variant": "Volume, color, edition, or model spec",\n'
            '  "search_keyword": "Best Korean search keyword for e-commerce lowest price",\n'
            '  "category": "Broad Category > Subcategory",\n'
            '  "confidence": 0.95\n'
            "}"
        )

        payload = {
            "model": model,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {
                            "type": "image_url",
                            "image_url": {
                                "url": f"data:image/jpeg;base64,{base64_data}"
                            }
                        }
                    ]
                }
            ],
            "temperature": 0.1,
            "max_tokens": 500
        }

        resp = requests.post(url, headers=headers, json=payload, timeout=15)
        if not resp.ok:
            raise RuntimeError(f"OpenRouter HTTP {resp.status_code}")

        data = resp.json()
        content = data["choices"][0]["message"]["content"]
        return self._extract_json(content)

    def _call_gemini_direct(self, base64_data: str, api_key: str, model: str, prompt: str = None) -> dict:
        """Google Gemini REST API 직접 호출"""
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"

        prompt = prompt or (
            "Identify the exact commercial product held up in this webcam photo.\n"
            "Ignore face, hands, background. Read text, logos, colors, packaging.\n"
            "Return STRICT JSON only:\n"
            "{\n"
            '  "brand": "Brand name in Korean/English",\n'
            '  "product_name": "Product Name in Korean",\n'
            '  "variant": "Volume, color or model spec",\n'
            '  "search_keyword": "Accurate Korean e-commerce search query",\n'
            '  "category": "Category",\n'
            '  "confidence": 0.95\n'
            "}"
        )

        payload = {
            "contents": [
                {
                    "parts": [
                        {"text": prompt},
                        {
                            "inline_data": {
                                "mime_type": "image/jpeg",
                                "data": base64_data
                            }
                        }
                    ]
                }
            ],
            "generationConfig": {
                "temperature": 0.1,
                "response_mime_type": "application/json"
            }
        }

        resp = requests.post(url, json=payload, timeout=15)
        if not resp.ok:
            raise RuntimeError(f"Gemini HTTP {resp.status_code}")

        data = resp.json()
        text = data["candidates"][0]["content"]["parts"][0]["text"]
        return self._extract_json(text)

    def _extract_json(self, text: str) -> dict:
        """마크다운 코드블록이나 불필요한 텍스트에서 순수 JSON 추출"""
        text = text.strip()
        match = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", text)
        if match:
            text = match.group(1)
        elif text.startswith("{") and text.endswith("}"):
            pass
        else:
            start = text.find("{")
            end = text.rfind("}")
            if start != -1 and end != -1:
                text = text[start:end+1]
        return json.loads(text.strip())

    def _generate_mock_result(self, base64_data: str) -> dict:
        """데모 시연용 Mock 상품 생성"""
        seed_val = len(base64_data) % len(MOCK_PRODUCTS)
        item = MOCK_PRODUCTS[seed_val].copy()
        item["confidence"] = 0.50
        return item
