import json
import os
import re
from concurrent.futures import ThreadPoolExecutor
from decision_service import safe_url
from typing import Any, Dict, List, Optional, Tuple
import requests


class JevService:
    """
    TypeSafe AI Jev System 1 (~typesafe/jev-latest) 연동 및 낚시 매물 스크리닝 서비스
    - Noul (참/거짓): 타깃 상품과 일치하는 진짜 본품인가? (낚시 매물/부속품 여부 판별)
    - Choice (선택): 포장 규격 분류 (single, bundle, box, accessory)
    - Score (0~5점): 가성비 대체재 적합도 평가
    - Python Engine: 수량(quantity) 파싱, 단위당 단가(unit_price), 용량 환산 단가 계산
    """

    OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
    JEV_MODEL = "~typesafe/jev-latest"

    JEV_MAX_WORKERS = 8
    PHRASE_TOKEN_LIMIT = 3
    PHRASE_GAP_TOLERANCE = 5
    MIN_OUTLIER_GAP_RATIO = 5.0
    MAX_OUTLIER_SHARE = 0.4
    MIN_SAMPLES_FOR_OUTLIER = 4
    SUBSTITUTE_PROMOTE_SCORE = 3.5
    MAX_TRUSTED_SAVINGS_PCT = 80.0
    SPEC_TOLERANCE_LOW = 0.6
    SPEC_TOLERANCE_HIGH = 1.67

    # 낚시/악세서리/부속품 감지 휴리스틱 키워드
    ACCESSORY_KEYWORDS = [
        "케이스", "스트랩", "필름", "강화유리", "시계줄", "밴드", "충전기", "충전",
        "거치대", "홀더", "파우치", "커버", "스탠드", "박스만", "공박스", "빈병",
        "공병", "디스펜서", "펌프", "호환", "교체형", "교체용", "보호", "가드",
        "키트", "줄이기", "핀툴", "악세서리", "액세서리", "부품", "소모품", "바이트",
        "스티커", "키링", "열쇠고리", "도어 포켓", "세척 솔", "브러쉬", "트레이",
        "젤리", "범퍼", "파츠", "큐빅", "미니어처", "미니어쳐", "납골당", "마그넷",
        "모형", "소품", "장식", "부자재", "골라담기",
        "번호이동", "기기변경", "개통", "요금제",
        "이어팁", "폼팁", "이어캡", "이어후크", "마우스피트",
        "이어버드 단품", "유닛 단품", "병뚜긍", "물병걸이"
    ]

    TOKEN_STOPWORDS = {"정품", "공식", "새상품", "무료배송", "당일발송", "최신", "신상품"}

    BOX_KEYWORDS = ["박스", "box", "100개입", "50개입", "20병", "40병", "60병", "18병"]
    BUNDLE_KEYWORDS = [
        "세트", "번들", "묶음", "팩", "1+1", "2+1",
        "2개", "3개", "4개", "5개", "6병", "12병"
    ]

    # '2L', '500ml', '1.5kg' 등 용량/중량 표기 추출 (mm, TB 같은 비용량 단위는 제외)
    MEASURE_PATTERN = re.compile(r"(\d+(?:[.,]\d+)?)\s*(ml|리터|l|kg|g)(?![a-z가-힣])", re.IGNORECASE)

    def __init__(self):
        self.default_openrouter_key = os.environ.get("OPENROUTER_API_KEY", "")

    def filter_and_rank_products(
        self,
        target_info: Dict[str, Any],
        raw_items: List[Dict[str, Any]],
        openrouter_key: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        쇼핑몰 원시 매물 리스트(30~50건)를 Jev System 1으로 스크리닝하여
        진짜 본품만 추출하고 단위가격 기준으로 최저가 Top 10 랭킹 반환
        """
        api_key = self.default_openrouter_key if openrouter_key is None else openrouter_key
        target_name = target_info.get("product_name") or target_info.get("search_keyword", "")
        target_brand = target_info.get("brand", "")
        target_category = target_info.get("category", "")

        use_remote_jev = bool(api_key and not api_key.startswith("mock-"))

        evaluated = self._evaluate_all(
            target_name=target_name,
            target_brand=target_brand,
            target_category=target_category,
            raw_items=raw_items,
            api_key=api_key if use_remote_jev else None,
            target_tokens=self._target_tokens(target_info)
        )

        target_kind, target_value = self._parse_measure(self._target_text(target_info))
        self._apply_spec_match_guard(evaluated, target_kind, target_value)
        self._apply_market_floor_guard(evaluated)

        phrase_tokens = self._phrase_tokens(target_info)
        for item in evaluated:
            item["exact_match"] = not any(word in item.get("title", "") for word in ("중고", "리퍼", "렌탈", "구독", "옵션 선택", "랜덤")) and not item.get("condition_unknown", False) and self._is_phrase_match(item.get("title", ""), phrase_tokens) and (not target_kind or (item["measure_kind"] == target_kind and abs(item["measure_value"] - target_value) < 0.01))

        clean_items = [item for item in evaluated if item["is_real_product"]]
        blocked_items = [item for item in evaluated if not item["is_real_product"]]

        # 정제된 본품 정렬 (1순위: 상품명 정확 일치, 2순위: 배송비 포함 실구매 단가, 3순위: 상품 단가)
        clean_items.sort(key=lambda x: (not x.get("exact_match", False), x["unit_total_price"] is None, x["unit_total_price"] or float("inf"), x["unit_price"]))

        total_count = len(raw_items)
        blocked_count = len(blocked_items)
        clean_count = len(clean_items)
        fishing_ratio = round((blocked_count / total_count * 100), 1) if total_count > 0 else 0.0

        top_10 = clean_items[:10]
        best_deal = top_10[0] if top_10 else None
        reference_unit_price = self._reference_unit_price(clean_items)

        # 낚시 매물 중 대표 사례 5개 추출 (사용자에게 필터링 쾌감 제공)
        sample_blocked = [
            {
                "title": b["title"],
                "lprice": b["lprice"],
                "mall_name": b["mall_name"],
                "reason": b["filter_reason"]
            }
            for b in blocked_items[:5]
        ]

        engine_name = "제목 규칙 비교 · 원격 Jev 보조 사용 가능" if use_remote_jev else "제목 규칙 비교 (AI 검증 아님)"

        return {
            "target_product": target_name,
            "target_brand": target_brand,
            "target_spec": self._measure_label(target_kind, target_value),
            "total_candidates": total_count,
            "blocked_count": blocked_count,
            "clean_count": clean_count,
            "fishing_ratio": fishing_ratio,
            "engine": engine_name,
            "best_deal": best_deal,
            "top_items": top_10,
            "sample_blocked": sample_blocked,
            "reference_unit_price": reference_unit_price,
            "reference_product_price": self._reference_product_price(clean_items),
            "exact_match_count": sum(1 for item in clean_items if item.get("exact_match")),
            "bulk_deals": self._build_bulk_deals(clean_items, reference_unit_price)
        }

    def score_substitutes(
        self,
        target_info: Dict[str, Any],
        raw_items: List[Dict[str, Any]],
        reference_unit_price: int,
        openrouter_key: Optional[str] = None,
        limit: int = 4
    ) -> Dict[str, Any]:
        """
        동종 카테고리 후보 매물을 Jev `Score`(0~5)로 평가하여
        기준 단가보다 저렴한 가성비 대체재만 승격(>= 3.5)시켜 반환.
        타깃과 후보 모두 용량 표기가 있으면 100ml/100g 환산 단가로 비교한다.
        """
        api_key = self.default_openrouter_key if openrouter_key is None else openrouter_key
        use_remote_jev = bool(api_key and not api_key.startswith("mock-"))
        target_name = target_info.get("product_name") or target_info.get("search_keyword", "")
        target_brand = target_info.get("brand", "")
        target_category = target_info.get("category", "")

        evaluated = self._evaluate_all(
            target_name=target_name,
            target_brand=target_brand,
            target_category=target_category,
            raw_items=raw_items,
            api_key=api_key if use_remote_jev else None
        )

        target_kind, target_value = self._parse_measure(self._target_text(target_info))
        reference_normalized = self._normalized_price(reference_unit_price, target_kind, target_value)
        brand_tokens = self._brand_tokens(target_brand)

        candidates = []
        for item in evaluated:
            if not item["is_real_product"] or not item.get("quantity_known") or not item.get("unit_total_price"):
                continue
            if self._matches_brand(item["title"], brand_tokens):
                continue

            basis_label, target_price, candidate_price = self._comparison_basis(
                reference_unit_price=reference_unit_price,
                reference_normalized=reference_normalized,
                target_kind=target_kind,
                item=item
            )
            if target_price <= 0 or candidate_price <= 0 or candidate_price >= target_price:
                continue

            savings = round((target_price - candidate_price) / target_price * 100, 1)
            if savings > self.MAX_TRUSTED_SAVINGS_PCT:
                continue

            score, reason = self._score_substitute(
                target_name=target_name,
                target_category=target_category,
                item=item,
                savings=savings,
                basis_label=basis_label,
                target_price=target_price,
                candidate_price=candidate_price,
                api_key=api_key if use_remote_jev else None
            )
            if score < self.SUBSTITUTE_PROMOTE_SCORE:
                continue

            candidates.append({
                **item,
                "substitute_score": round(score, 1),
                "substitute_reason": reason,
                "comparison_basis": basis_label,
                "savings_pct": savings
            })

        candidates.sort(key=lambda x: (-x["substitute_score"], x["unit_price"]))
        return {
            "engine": "Jev Score (~typesafe/jev-latest)" if use_remote_jev else "Jev Score (Local Heuristic Engine)",
            "reference_unit_price": reference_unit_price,
            "target_spec": self._measure_label(target_kind, target_value),
            "promote_threshold": self.SUBSTITUTE_PROMOTE_SCORE,
            "evaluated_count": len(evaluated),
            "items": candidates[:limit]
        }

    def derive_generic_query(self, target_info: Dict[str, Any]) -> str:
        category = (target_info.get("category") or "").strip()
        if category:
            leaf = category.split(">")[-1].split("/")[0].strip()
            if len(leaf) >= 2:
                return leaf

        name = (target_info.get("product_name") or target_info.get("search_keyword") or "").strip()
        for token in self._brand_tokens(target_info.get("brand", "")):
            name = re.sub(re.escape(token), " ", name, flags=re.IGNORECASE)
        name = re.sub(r"\s+", " ", name).strip()
        return name or (target_info.get("search_keyword") or "").strip()

    def _target_text(self, target_info: Dict[str, Any]) -> str:
        parts = [
            target_info.get("search_keyword", ""),
            target_info.get("product_name", ""),
            target_info.get("variant", "")
        ]
        return " ".join(part for part in parts if part)

    def _phrase_tokens(self, target_info: Dict[str, Any]) -> List[str]:
        source = target_info.get("product_name") or target_info.get("search_keyword") or ""
        tokens = [token for token in re.split(r"[^0-9A-Za-z가-힣]+", source) if len(token) >= 2]
        return tokens

    def _is_phrase_match(self, title: str, phrase_tokens: List[str]) -> bool:
        """
        상품명 토큰이 제목에서 서로 인접해 등장하는지 확인한다.
        '코카콜라 닥터페퍼 제로'처럼 같은 제조사의 다른 제품라인이 토큰을 모두 포함하면서도
        본품이 아닌 경우를 걸러내기 위해 토큰 사이 간격을 제한한다.
        """
        if not phrase_tokens:
            return False

        haystack = title.lower()
        head = phrase_tokens[0].lower()
        starts = [i for i in range(len(haystack)) if haystack.startswith(head, i)]

        for start in starts:
            cursor = start + len(head)
            matched = True
            for token in phrase_tokens[1:]:
                found = haystack.find(token.lower(), cursor)
                if found < 0 or found - cursor > self.PHRASE_GAP_TOLERANCE:
                    matched = False
                    break
                cursor = found + len(token)
            if matched:
                return True
        return False

    def _target_tokens(self, target_info: Dict[str, Any]) -> List[str]:
        source = " ".join(
            part for part in (
                target_info.get("search_keyword", ""),
                target_info.get("product_name", "")
            ) if part
        )
        tokens = re.split(r"[^0-9A-Za-z가-힣]+", source)
        unique = []
        for token in tokens:
            if len(token) < 2 or token.lower() in self.TOKEN_STOPWORDS:
                continue
            if token.lower() not in {existing.lower() for existing in unique}:
                unique.append(token)
        return unique

    def _evaluate_all(
        self,
        target_name: str,
        target_brand: str,
        target_category: str,
        raw_items: List[Dict[str, Any]],
        api_key: Optional[str],
        target_tokens: Optional[List[str]] = None
    ) -> List[Dict[str, Any]]:
        def evaluate(item: Dict[str, Any]) -> Dict[str, Any]:
            is_real, package_type, reason = self._evaluate_item(
                target_name=target_name,
                target_brand=target_brand,
                target_category=target_category,
                item=item,
                api_key=api_key,
                target_tokens=target_tokens
            )
            title = item.get("title", "")
            quantity = self._parse_quantity(title, package_type)
            explicit = item.get("quantity")
            if isinstance(explicit, int) and not isinstance(explicit, bool) and 1 <= explicit <= 1000:
                quantity = explicit
            explicit_quantity = isinstance(explicit, int) and not isinstance(explicit, bool) and 1 <= explicit <= 1000
            ambiguous = bool(re.search(r"선택|옵션|랜덤|구매\s*시|[0-9]\s*[~～/]\s*[0-9]|\d+\s*개\s*/", title))
            quantity_known = (explicit_quantity and item.get("quantity_known", True)) or (not ambiguous and bool(re.search(r"(?:\d+\s*(?:개|병|캔|봉|팩|포|입|ea|대)|단품|단일|\d+\s*\+\s*\d+)", title, re.I)))
            if item.get("quantity_known") is False:
                quantity_known = False
            lprice = item.get("lprice", 0)
            unit_price = int(round(lprice / quantity)) if quantity > 0 and lprice > 0 else lprice
            measure_kind, measure_value = self._parse_measure(title)
            shipping_fee = item.get("shipping_fee")
            shipping_known = bool(item.get("shipping_known"))
            shipping_known = shipping_known and isinstance(shipping_fee, int) and shipping_fee >= 0
            total_price = lprice + shipping_fee if shipping_known else None
            unit_total_price = int(round(total_price / quantity)) if quantity > 0 and total_price is not None and total_price > 0 else total_price
            return {
                **item,
                "is_real_product": is_real,
                "package_type": package_type,
                "quantity": quantity,
                "quantity_known": quantity_known,
                "estimated_total": lprice,
                "link": safe_url(item.get("link")),
                "image": safe_url(item.get("image")),
                "unit_price": unit_price,
                "total_price": total_price,
                "unit_total_price": unit_total_price,
                "shipping_known": shipping_known,
                "measure_kind": measure_kind,
                "measure_value": measure_value,
                "measure_label": self._measure_label(measure_kind, measure_value),
                "normalized_price": self._normalized_price(unit_price, measure_kind, measure_value),
                "normalized_total_price": self._normalized_price(unit_total_price, measure_kind, measure_value),
                "filter_reason": reason
            }

        if not raw_items:
            return []

        # 원격 Jev는 매물당 1회 호출이므로 병렬 처리로 수백 ms 응답을 유지
        if api_key:
            with ThreadPoolExecutor(max_workers=self.JEV_MAX_WORKERS) as pool:
                return list(pool.map(evaluate, raw_items))
        return [evaluate(item) for item in raw_items]

    def _evaluate_item(
        self,
        target_name: str,
        target_brand: str,
        target_category: str,
        item: Dict[str, Any],
        api_key: Optional[str] = None,
        target_tokens: Optional[List[str]] = None
    ) -> Tuple[bool, str, str]:
        """
        단일 매물에 대해 Jev 원격 API 또는 로컬 엔진을 통해 (본품여부, 포장규격, 판별이유) 반환
        """
        if api_key:
            try:
                result = self._call_remote_jev(
                    target_name=target_name,
                    item_title=item.get("title", ""),
                    item_price=item.get("lprice", 0),
                    api_key=api_key
                )
                if result is not None:
                    return result
            except Exception as e:
                print("[JevService] 원격 분류 실패; 제목 규칙으로 비교")

        return self._local_heuristic_evaluate(
            target_name=target_name,
            target_brand=target_brand,
            target_category=target_category,
            item=item,
            target_tokens=target_tokens
        )

    def _call_remote_jev(
        self,
        target_name: str,
        item_title: str,
        item_price: int,
        api_key: str
    ) -> Optional[Tuple[bool, str, str]]:
        """
        OpenRouter Jev (~typesafe/jev-latest) 호출
        비-자기회귀 초고속 분류 프롬프트 구성
        """
        prompt = (
            f"You are Jev System One, an ultra-fast non-autoregressive decision engine.\n"
            f"Target Product: {target_name}\n"
            f"Listing Title: {item_title}\n"
            f"Listing Price: {item_price} KRW\n\n"
            f"Decide:\n"
            f"1. is_exact_product (Noul: true if this listing is the actual target main product, false if it is an accessory, case, strap, film, part, or dummy box)\n"
            f"2. package_type (Choice: 'single', 'bundle', 'box', or 'accessory')\n"
            f"3. reason (Brief Korean explanation)\n\n"
            f"Output strictly in JSON format:\n"
            f'{{"is_exact_product": true/false, "package_type": "single"|"bundle"|"box"|"accessory", "reason": "..."}}'
        )

        parsed = self._request_jev_json(prompt, api_key, max_tokens=150)
        if parsed is None:
            return None
        return (
            bool(parsed.get("is_exact_product", False)),
            str(parsed.get("package_type", "single")),
            str(parsed.get("reason", "Jev 판별 완료"))
        )

    def _call_remote_jev_score(
        self,
        target_name: str,
        target_category: str,
        item_title: str,
        basis_label: str,
        target_price: float,
        candidate_price: float,
        api_key: str
    ) -> Optional[Tuple[float, str]]:
        prompt = (
            f"You are Jev System One, an ultra-fast non-autoregressive decision engine.\n"
            f"Target Product: {target_name}\n"
            f"Target Category: {target_category}\n"
            f"Comparison Basis: {basis_label}\n"
            f"Target Price ({basis_label}): {target_price} KRW\n"
            f"Candidate Listing: {item_title}\n"
            f"Candidate Price ({basis_label}): {candidate_price} KRW\n\n"
            f"Score how well this candidate works as a cheaper substitute for the target "
            f"(Score primitive, 0.0 to 5.0; 5.0 means same product type, same usable spec, clearly cheaper, trustworthy).\n"
            f"Output strictly in JSON format:\n"
            f'{{"substitute_fit": 0.0, "reason": "..."}}'
        )

        parsed = self._request_jev_json(prompt, api_key, max_tokens=120)
        if parsed is None:
            return None
        try:
            score = float(parsed.get("substitute_fit", 0.0))
        except (TypeError, ValueError):
            return None
        return max(0.0, min(score, 5.0)), str(parsed.get("reason", "Jev Score 평가 완료"))

    def _request_jev_json(self, prompt: str, api_key: str, max_tokens: int) -> Optional[Dict[str, Any]]:
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "HTTP-Referer": "https://snapprice.local",
            "X-Title": "SnapPrice Jev Screener"
        }
        payload = {
            "model": self.JEV_MODEL,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.0,
            "max_tokens": max_tokens
        }

        resp = requests.post(self.OPENROUTER_URL, headers=headers, json=payload, timeout=2.5)
        if resp.status_code != 200:
            return None

        content = resp.json()["choices"][0]["message"]["content"]
        json_match = re.search(r"\{.*\}", content, re.DOTALL)
        if not json_match:
            return None
        return json.loads(json_match.group(0))

    def _local_heuristic_evaluate(
        self,
        target_name: str,
        target_brand: str,
        target_category: str,
        item: Dict[str, Any],
        target_tokens: Optional[List[str]] = None
    ) -> Tuple[bool, str, str]:
        """
        로컬 고도화 휴리스틱 Jev 엔진
        - 악세서리/부속품 키워드 대조 (타깃 자체가 해당 품목이면 제외)
        - 검색어와 공통 토큰이 전혀 없는 매물 탈락
        - 단품/번들/박스 포장 분류
        """
        title = item.get("title", "")
        title_lower = title.lower()
        target_text = f"{target_name} {target_brand} {target_category}"

        for kw in self.ACCESSORY_KEYWORDS:
            if kw in title and kw not in target_text:
                return False, "accessory", f"낚시 부속품 키워드 감지 ('{kw}')"

        if target_tokens and not any(token.lower() in title_lower for token in target_tokens):
            return False, "accessory", f"타깃 상품명과 일치하는 단어 없음 ('{target_tokens[0]}' 미포함)"

        package_type = "single"
        if any(w in title_lower for w in self.BOX_KEYWORDS):
            package_type = "box"
        elif any(w in title_lower for w in self.BUNDLE_KEYWORDS):
            package_type = "bundle"

        return True, package_type, "제목 규칙상 부속품 징후 없음; 동일 상품·옵션 확인 필요"

    def _apply_spec_match_guard(
        self,
        evaluated: List[Dict[str, Any]],
        target_kind: Optional[str],
        target_value: float
    ) -> None:
        """
        타깃 용량과 다른 규격의 매물을 비교 대상에서 제외한다.
        규격이 다르면 개당 단가 비교 자체가 성립하지 않아(500ml vs 2L) 잘못된 최저가를 만든다.
        """
        if not target_kind or target_value <= 0:
            return

        target_label = self._measure_label(target_kind, target_value)
        low = target_value * 0.999
        high = target_value * 1.001

        for item in evaluated:
            if not item["is_real_product"]:
                continue
            if item["measure_kind"] != target_kind or item["measure_value"] <= 0:
                continue
            if low <= item["measure_value"] <= high:
                continue
            item["is_real_product"] = False
            item["package_type"] = "spec_mismatch"
            item["filter_reason"] = f"타깃과 다른 규격 ({item['measure_label']} vs {target_label})"

    def _apply_market_floor_guard(self, evaluated: List[Dict[str, Any]]) -> None:
        """
        본품 가격대와 배수로 벌어진 하위 매물을 부속품으로 재분류.
        중간값 대비 비율은 묶음 매물이 섞이면 기준가가 부풀어 정상 최저가까지 잘라내므로,
        단가를 오름차순 정렬한 뒤 하위 구간에서 가장 큰 배수 격차를 경계로 삼는다.
        """
        priced = [
            item for item in evaluated
            if item["is_real_product"] and item["unit_price"] > 0
        ]
        if len(priced) < self.MIN_SAMPLES_FOR_OUTLIER:
            return

        ordered = sorted(priced, key=lambda item: item["unit_price"])
        max_cut_index = int(len(ordered) * self.MAX_OUTLIER_SHARE)
        if max_cut_index < 1:
            return

        cut_index = 0
        gap_ratio = 1.0
        for index in range(1, max_cut_index + 1):
            ratio = ordered[index]["unit_price"] / ordered[index - 1]["unit_price"]
            if ratio > gap_ratio:
                cut_index = index
                gap_ratio = ratio

        if gap_ratio < self.MIN_OUTLIER_GAP_RATIO:
            return

        threshold = ordered[cut_index]["unit_price"]
        for item in ordered[:cut_index]:
            item["is_real_product"] = False
            item["package_type"] = "accessory"
            item["filter_reason"] = (
                f"본품 가격대({int(threshold):,}원~)보다 {gap_ratio:.0f}배 이상 싼 부속품 추정 매물"
            )

    def _reference_unit_price(self, clean_items: List[Dict[str, Any]]) -> int:
        single_prices = [
            item["unit_total_price"] for item in clean_items
            if item.get("quantity", 1) == 1 and item.get("quantity_known") and item.get("exact_match") and (item["unit_total_price"] or 0) > 0
        ]
        if single_prices:
            return min(single_prices)
        all_prices = [item["unit_total_price"] for item in clean_items if item.get("quantity_known") and item.get("exact_match") and (item["unit_total_price"] or 0) > 0]
        return min(all_prices) if all_prices else 0

    def _reference_product_price(self, clean_items: List[Dict[str, Any]]) -> int:
        single_prices = [
            item["unit_price"] for item in clean_items
            if item.get("quantity", 1) == 1 and item["unit_price"] > 0
        ]
        if single_prices:
            return min(single_prices)
        all_prices = [item["unit_price"] for item in clean_items if item["unit_price"] > 0]
        return min(all_prices) if all_prices else 0

    def _build_bulk_deals(
        self,
        clean_items: List[Dict[str, Any]],
        reference_unit_price: int,
        limit: int = 4
    ) -> List[Dict[str, Any]]:
        bulk_items = [item for item in clean_items if item.get("quantity", 1) >= 2 and item.get("unit_total_price") and item.get("exact_match")]
        bulk_items.sort(key=lambda x: x["unit_total_price"])
        return [
            {**item, "savings_pct": self._savings_pct(reference_unit_price, item["unit_total_price"])}
            for item in bulk_items[:limit]
        ]

    def _comparison_basis(
        self,
        reference_unit_price: int,
        reference_normalized: float,
        target_kind: Optional[str],
        item: Dict[str, Any]
    ) -> Tuple[str, float, float]:
        if (
            target_kind
            and item["measure_kind"] == target_kind
            and reference_normalized > 0
            and item["normalized_total_price"] > 0
        ):
            return f"100{target_kind}당 (배송 포함)", reference_normalized, item["normalized_total_price"]
        return "개당 (배송 포함)", float(reference_unit_price), float(item["unit_total_price"])

    def _score_substitute(
        self,
        target_name: str,
        target_category: str,
        item: Dict[str, Any],
        savings: float,
        basis_label: str,
        target_price: float,
        candidate_price: float,
        api_key: Optional[str]
    ) -> Tuple[float, str]:
        if api_key:
            try:
                remote = self._call_remote_jev_score(
                    target_name=target_name,
                    target_category=target_category,
                    item_title=item.get("title", ""),
                    basis_label=basis_label,
                    target_price=round(target_price, 1),
                    candidate_price=round(candidate_price, 1),
                    api_key=api_key
                )
                if remote is not None:
                    return remote
            except Exception as e:
                print("[JevService] 원격 점수 실패; 제목 규칙으로 비교")

        return self._local_substitute_score(
            target_category=target_category,
            item=item,
            savings=savings,
            basis_label=basis_label
        )

    def _local_substitute_score(
        self,
        target_category: str,
        item: Dict[str, Any],
        savings: float,
        basis_label: str
    ) -> Tuple[float, str]:
        score = 2.0 + min(max(savings, 0.0), 50.0) / 50.0 * 2.0

        leaf_category = target_category.split(">")[-1].split("/")[0].strip()
        if leaf_category and leaf_category in item.get("title", ""):
            score += 1.0

        reason = f"{basis_label} {savings}% 저렴한 동종 카테고리 대안"
        if item.get("quantity", 1) >= 2:
            reason = f"{item['quantity']}개 묶음으로 {basis_label} {savings}% 저렴"
        return min(score, 5.0), reason

    def _savings_pct(self, reference_unit_price: int, unit_price: int) -> float:
        if reference_unit_price <= 0 or not unit_price or unit_price <= 0:
            return 0.0
        return round((reference_unit_price - unit_price) / reference_unit_price * 100, 1)

    def _parse_measure(self, text: str) -> Tuple[Optional[str], float]:
        for raw_value, raw_unit in self.MEASURE_PATTERN.findall(text or ""):
            try:
                value = float(raw_value.replace(",", "."))
            except ValueError:
                continue
            if value <= 0:
                continue

            unit = raw_unit.lower()
            if unit == "ml":
                return "ml", value
            if unit in ("l", "리터"):
                return "ml", value * 1000
            if unit == "g":
                return "g", value
            if unit == "kg":
                return "g", value * 1000
        return None, 0.0

    def _measure_label(self, measure_kind: Optional[str], measure_value: float) -> str:
        if not measure_kind or measure_value <= 0:
            return ""
        if measure_kind == "ml":
            return f"{measure_value / 1000:g}L" if measure_value >= 1000 else f"{measure_value:g}ml"
        return f"{measure_value / 1000:g}kg" if measure_value >= 1000 else f"{measure_value:g}g"

    def _normalized_price(
        self,
        unit_price: int,
        measure_kind: Optional[str],
        measure_value: float
    ) -> float:
        if not measure_kind or measure_value <= 0 or not unit_price or unit_price <= 0:
            return 0.0
        return round(unit_price / measure_value * 100, 2)

    def _brand_tokens(self, brand: str) -> List[str]:
        tokens = re.split(r"[^0-9A-Za-z가-힣]+", brand or "")
        return [token for token in tokens if len(token) >= 2]

    def _matches_brand(self, title: str, brand_tokens: List[str]) -> bool:
        title_lower = title.lower()
        return any(token.lower() in title_lower for token in brand_tokens)

    def _parse_quantity(self, title: str, package_type: str) -> int:
        """
        상품 제목에서 수량(개수/병수)을 파싱하여 정수 반환
        예: '500ml x 20병' -> 20, '1+1' -> 2, '3개입' -> 3
        """
        nested = re.search(r"(\d+)\s*개입\s*[xX*]\s*(\d+)\s*(?:팩|봉|묶음|박스)", title)
        if nested:
            return min(1000, int(nested[1]) * int(nested[2]))
        # 1. 'x 20병', '*20개', 'x12' 패턴
        x_match = re.search(r"[xX*]\s*(\d+)(병|개|캔|봉|팩|포|입|ea)?", title)
        if x_match:
            try:
                qty = int(x_match.group(1))
                if 1 < qty <= 1000:
                    return qty
            except ValueError:
                pass

        # 2. '1+1', '2+1' 증정 패턴
        plus_match = re.search(r"\d+(?:\s*\+\s*\d+)+", title)
        if plus_match:
            try:
                return sum(int(n) for n in re.findall(r"\d+", plus_match.group(0)))
            except ValueError:
                pass

        # 3. '20개입', '6병', '10팩' 패턴
        count_match = re.search(r"(\d+)\s*(개입|병|캔|봉|팩|포|개|입|box)", title)
        if count_match:
            try:
                qty = int(count_match.group(1))
                if 1 < qty <= 1000:
                    return qty
            except ValueError:
                pass

        return 1
