import html
import hashlib
from decision_service import safe_url
import os
import re
import threading
import time
from typing import Any, Dict, List, Optional, Set, Tuple
import requests
from bs4 import BeautifulSoup


class ShoppingService:
    """
    공식 네이버 API 상품 검색. 다나와는 명시적 소스 설정에서만 사용.

    소스 구성 (D05):
    - 네이버 쇼핑 검색 API: Client ID/Secret이 있을 때만 사용하는 1차 공식 소스
    - 다나와 실시간 메타서치: 명시적 로컬 설정에서만 사용
      (최저가순 `priceASC` + 인기정확도순 `saveDESC`을 결합 수집)
    - 제공자 실패/미설정/빈 결과는 예시로 대체하지 않음
    """

    DANAWA_SEARCH_URL = "https://search.danawa.com/dsearch.php"
    NAVER_SEARCH_URL = "https://openapi.naver.com/v1/search/shop.json"
    DANAWA_OFFERS_URL = "https://prod.danawa.com/info/ajax/getAllPriceCompareMallList.ajax.php"
    DANAWA_SOURCE_LABEL = "실시간 다중 판매처 메타서치 (쿠팡, 11번가, G마켓, SSG 등)"
    NAVER_SOURCE_LABEL = "네이버 쇼핑 검색 API"

    DEFAULT_HEADERS = {
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
        "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
        "Referer": "https://www.danawa.com/"
    }

    SHIPPING_FEE_PATTERN = re.compile(r"배송비\s*([\d,]+)")
    CACHE_TTL_SECONDS = 180
    CACHE_MAX_ENTRIES = 256
    MIN_REQUEST_INTERVAL_SECONDS = 0.4

    def __init__(self, sources: Optional[str] = None):
        self.session = requests.Session()
        self.session.headers.update(self.DEFAULT_HEADERS)
        self.enabled_sources = self._resolve_sources(sources)
        self._cache: Dict[str, Tuple[float, Dict[str, Any]]] = {}
        self._cache_lock = threading.Lock()
        self._throttle_lock = threading.Lock()
        self._last_request_at = 0.0

    def _resolve_sources(self, sources: Optional[str]) -> Set[str]:
        """
        배포 환경에서 수집 소스를 제한할 수 있게 한다.
        SNAPPRICE_SOURCES=naver 로 두면 공식 API만 사용하고 공개 페이지 수집은 꺼진다.
        """
        raw = sources if sources is not None else os.environ.get("SNAPPRICE_SOURCES", "naver")
        resolved = {token.strip().lower() for token in raw.split(",") if token.strip()}
        return resolved or {"naver"}

    def _throttle(self) -> None:
        with self._throttle_lock:
            elapsed = time.monotonic() - self._last_request_at
            if elapsed < self.MIN_REQUEST_INTERVAL_SECONDS:
                time.sleep(self.MIN_REQUEST_INTERVAL_SECONDS - elapsed)
            self._last_request_at = time.monotonic()

    def _cache_get(self, key: str) -> Optional[Dict[str, Any]]:
        with self._cache_lock:
            entry = self._cache.get(key)
            if not entry:
                return None
            stored_at, payload = entry
            if time.monotonic() - stored_at > self.CACHE_TTL_SECONDS:
                self._cache.pop(key, None)
                return None
            return payload

    def _cache_put(self, key: str, payload: Dict[str, Any]) -> None:
        with self._cache_lock:
            if len(self._cache) >= self.CACHE_MAX_ENTRIES:
                oldest = min(self._cache, key=lambda k: self._cache[k][0])
                self._cache.pop(oldest, None)
            self._cache[key] = (time.monotonic(), payload)

    def search_products(
        self,
        query: str,
        display: int = 40,
        sort: str = "asc",
        naver_client_id: Optional[str] = None,
        naver_client_secret: Optional[str] = None,
        **kwargs
    ) -> Dict[str, Any]:
        """
        네이버 쇼핑 API(키 보유 시) + 다나와 실시간 메타서치를 병합하여
        전 판매처 매물을 최저가순으로 수집
        """
        query_clean = query.strip()
        if not query_clean:
            return {"source": "empty", "query": "", "total": 0, "items": [], "is_mock": False}

        credential_scope = hashlib.sha256(f"{naver_client_id or chr(0)}:{naver_client_secret or chr(0)}".encode()).hexdigest()
        cache_key = f"{query_clean}|{display}|{sort}|{credential_scope}"
        cached = self._cache_get(cache_key)
        if cached is not None:
            return {**cached, "cache_hit": True}

        all_items: List[Dict[str, Any]] = []
        seen: Set[Tuple[str, int]] = set()
        sources: List[str] = []

        attempted = False
        failed = False
        if "naver" in self.enabled_sources and naver_client_id and naver_client_secret:
            attempted = True
            try:
                naver_items = self._search_naver(
                    query=query_clean,
                    display=min(max(display, 10), 100),
                    sort=sort,
                    client_id=naver_client_id,
                    client_secret=naver_client_secret
                )
                if self._merge_items(all_items, seen, naver_items):
                    sources.append(self.NAVER_SOURCE_LABEL)
            except Exception as error:
                failed = True

        if "danawa" in self.enabled_sources:
            attempted = True
            try:
                danawa_items = self._search_danawa(query_clean)
                if self._merge_items(all_items, seen, danawa_items):
                    sources.append(self.DANAWA_SOURCE_LABEL)
            except Exception as error:
                failed = True

        if all_items:
            payload = {
                "source": " + ".join(sources),
                "query": query_clean,
                "total": len(all_items),
                "items": self._select_candidates(all_items, display),
                "is_mock": False,
                "source_status": "ok",
                "cache_hit": False,
                "collected_at": time.time()
            }
            self._cache_put(cache_key, payload)
            return payload

        return {"source": "naver" if "naver" in self.enabled_sources else "none", "source_status": "error" if failed else "empty" if attempted else "unconfigured", "query": query_clean, "total": 0, "items": [], "is_mock": False}

    def validate_naver_credentials(self, client_id: str, client_secret: str) -> Dict[str, Any]:
        if not client_id or not client_secret:
            return {"valid": False, "message": "네이버 Client ID와 Secret을 모두 입력해주세요."}

        try:
            resp = requests.get(
                self.NAVER_SEARCH_URL,
                headers={
                    "X-Naver-Client-Id": client_id,
                    "X-Naver-Client-Secret": client_secret
                },
                params={"query": "생수", "display": 1},
                timeout=5.0
            )
        except requests.RequestException as error:
            return {"valid": False, "message": "네이버 API에 연결할 수 없습니다."}

        if resp.status_code == 200 and isinstance(resp.json().get("items"), list):
            return {"valid": True, "message": "네이버 쇼핑 API 인증에 성공했습니다!"}
        if resp.status_code in (401, 403):
            return {"valid": False, "message": "인증 실패: Client ID 또는 Secret이 올바르지 않습니다."}
        if resp.status_code == 429:
            return {"valid": False, "message": "네이버 API 일일 호출 한도를 초과했습니다."}
        return {"valid": False, "message": f"네이버 API 오류 (HTTP {resp.status_code})"}

    def _select_candidates(self, items: List[Dict[str, Any]], display: int) -> List[Dict[str, Any]]:
        """
        전역 최저가순으로 잘라내면 정확도순에서 수집한 진짜 본품이 통째로 밀리므로,
        각 정렬 소스의 자기 순위를 보존한 라운드로빈으로 후보를 선별한다.
        """
        if len(items) <= display:
            return sorted(items, key=lambda x: x["lprice"])

        buckets: Dict[str, List[Dict[str, Any]]] = {}
        for item in items:
            buckets.setdefault(item.get("rank_source", "default"), []).append(item)
        for bucket in buckets.values():
            bucket.sort(key=lambda x: x.get("source_rank", 0))

        selected: List[Dict[str, Any]] = []
        depth = 0
        while len(selected) < display:
            advanced = False
            for key in sorted(buckets):
                bucket = buckets[key]
                if depth < len(bucket):
                    selected.append(bucket[depth])
                    advanced = True
                    if len(selected) >= display:
                        break
            if not advanced:
                break
            depth += 1

        selected.sort(key=lambda x: x["lprice"])
        return selected

    def _merge_items(
        self,
        dest: List[Dict[str, Any]],
        seen: Set[Tuple[str, int]],
        items: List[Dict[str, Any]]
    ) -> int:
        """소스 간 중복 매물을 제거하면서 병합하고 추가된 건수를 반환"""
        added = 0
        for item in items:
            key = (re.sub(r"\s+", "", item.get("title", "")).lower()[:40], item.get("lprice", 0))
            if key in seen:
                continue
            seen.add(key)
            dest.append(item)
            added += 1
        return added

    def _search_naver(
        self,
        query: str,
        display: int,
        sort: str,
        client_id: str,
        client_secret: str
    ) -> List[Dict[str, Any]]:
        self._throttle()
        resp = requests.get(
            self.NAVER_SEARCH_URL,
            headers={
                "X-Naver-Client-Id": client_id,
                "X-Naver-Client-Secret": client_secret
            },
            params={"query": query, "display": display, "sort": sort},
            timeout=5.0
        )
        if resp.status_code != 200:
            raise RuntimeError(f"Shopping provider HTTP {resp.status_code}")

        items = []
        for raw in resp.json().get("items", []):
            try:
                lprice = int(raw.get("lprice", 0))
            except (TypeError, ValueError):
                continue
            if lprice <= 0:
                continue

            title = html.unescape(re.sub(r"<[^>]+>", "", raw.get("title", ""))).strip()
            if not title:
                continue

            items.append({
                "condition_unknown": str(raw.get("productType", "1")) not in ("1", "2", "3"),
                "product_type": str(raw.get("productType", "")),
                "product_id": str(raw.get("productId") or f"naver_{len(items) + 1}"),
                "title": re.sub(r"\s+", " ", title),
                "lprice": lprice,
                "mall_name": raw.get("mallName") or "네이버 쇼핑",
                "link": safe_url(raw.get("link")),
                "image": safe_url(raw.get("image")),
                "category1": raw.get("category1", "네이버 쇼핑"),
                "category2": raw.get("category2", ""),
                "shipping_fee": None,
                "shipping_known": False,
                "shipping_text": "배송비 별도 확인",
                "link_kind": "mall",
                "rank_source": "1_naver",
                "source_rank": len(items)
            })
        return items

    def _search_danawa(self, query: str) -> List[Dict[str, Any]]:
        items: List[Dict[str, Any]] = []
        seen: Set[Tuple[str, int]] = set()

        for sort_key in ("priceASC", "saveDESC"):
            self._throttle()
            resp = self.session.get(
                self.DANAWA_SEARCH_URL,
                params={"query": query, "tab": "main", "sort": sort_key},
                timeout=5.0
            )
            if resp.status_code != 200:
                continue
            parsed = self._parse_danawa_html(resp.text, max_items=25)
            for rank, item in enumerate(parsed):
                item["rank_source"] = f"2_danawa_{sort_key}"
                item["source_rank"] = rank
            self._merge_items(items, seen, parsed)

        return items

    def _parse_danawa_html(self, html_content: str, max_items: int = 25) -> List[Dict[str, Any]]:
        """다나와 검색 결과 HTML 파싱"""
        soup = BeautifulSoup(html_content, "html.parser")
        items = []

        raw_elements = soup.select(".product_list .prod_item")
        for it in raw_elements:
            if "product_list_cover" in it.get("class", []):
                continue

            name_el = it.select_one(".prod_name a")
            price_el = it.select_one(".price_sect strong")
            if not name_el or not price_el:
                continue

            title = name_el.text.strip()
            title = re.sub(r"\s+", " ", title)

            price_raw = price_el.text.strip().replace(",", "").replace("원", "")
            try:
                lprice = int(price_raw)
            except ValueError:
                continue

            if lprice <= 0:
                continue

            # 판매처 (몰 이름) 파싱
            mall_name = "가격비교 최저가"
            mall_img = it.select_one(".mall_icon img, .mall_img img")
            if mall_img and mall_img.get("alt"):
                mall_name = mall_img.get("alt").strip()
            else:
                d_mall = it.select_one(".d_mall, .mall_name")
                if d_mall and d_mall.text.strip():
                    mall_name = d_mall.text.strip()

            # 친숙한 브랜드명 매핑
            if "G마켓" in mall_name or "gmarket" in mall_name.lower():
                mall_name = "G마켓"
            elif "쿠팡" in mall_name or "coupang" in mall_name.lower():
                mall_name = "쿠팡"
            elif "11번가" in mall_name:
                mall_name = "11번가"
            elif "옥션" in mall_name:
                mall_name = "옥션"
            elif "SSG" in mall_name or "신세계" in mall_name:
                mall_name = "SSG.COM"
            elif "롯데" in mall_name:
                mall_name = "롯데ON"
            elif "이마트" in mall_name:
                mall_name = "이마트몰"
            elif "스마트스토어" in mall_name or "네이버" in mall_name:
                mall_name = "네이버 스마트스토어"

            img_el = it.select_one(".thumb_image img")
            image_url = ""
            if img_el:
                image_url = img_el.get("data-original") or img_el.get("src") or ""
                if image_url.startswith("//"):
                    image_url = "https:" + image_url

            link = name_el.get("href", "#")
            if link.startswith("//"):
                link = "https:" + link

            prod_id = it.get("id") or f"prod_{len(items)+1}"
            shipping_fee, shipping_known, shipping_text = self._parse_shipping(it)
            link_kind = self._classify_link(link)

            items.append({
                "product_id": str(prod_id),
                "title": title,
                "lprice": lprice,
                "mall_name": mall_name,
                "link": safe_url(link),
                "image": image_url,
                "category1": "실시간 쇼핑",
                "category2": "전체",
                "shipping_fee": shipping_fee,
                "shipping_known": shipping_known,
                "shipping_text": shipping_text,
                "link_kind": link_kind
            })

            if len(items) >= max_items:
                break

        return items

    def extract_pcode(self, link: str) -> Optional[str]:
        matched = re.search(r"pcode=(\d+)", link or "")
        return matched.group(1) if matched else None

    def fetch_offers(self, pcode: str, limit: int = 10) -> List[Dict[str, Any]]:
        """
        가격비교 상품(pcode)의 쇼핑몰별 실제 오퍼를 수집한다.
        검색 결과 행은 판매처가 특정되지 않으므로, 실제 구매 가능한 판매처와 배송비 포함
        실구매가를 얻으려면 이 호출이 필요하다. 카드 전용가는 일반가와 분리해 표시한다.
        """
        if "danawa" not in self.enabled_sources or not pcode:
            return []

        cache_key = f"offers|{pcode}|{limit}"
        cached = self._cache_get(cache_key)
        if cached is not None:
            return cached.get("offers", [])

        self._throttle()
        resp = self.session.post(
            self.DANAWA_OFFERS_URL,
            data={"pcode": pcode},
            headers={
                "Referer": f"https://prod.danawa.com/info/?pcode={pcode}",
                "X-Requested-With": "XMLHttpRequest"
            },
            timeout=6.0
        )
        if resp.status_code != 200:
            return []

        offers = self._parse_offers_html(resp.text, limit=limit)
        self._cache_put(cache_key, {"offers": offers})
        return offers

    def _parse_offers_html(self, html_content: str, limit: int = 10) -> List[Dict[str, Any]]:
        soup = BeautifulSoup(html_content, "html.parser")
        offers: List[Dict[str, Any]] = []

        for row in soup.select(".diff_item"):
            price_node = row.select_one(".prc_c")
            if not price_node:
                continue
            price = self._to_int(price_node.text)
            if price <= 0:
                continue

            logo = row.select_one(".d_mall img, img[alt]")
            mall_name = (logo.get("alt") or "").strip() if logo else ""
            if not mall_name:
                continue

            shipping_fee, shipping_known, shipping_text = self._parse_offer_shipping(row)
            link_node = row.select_one("a.priceCompareBuyLink[href], a[href*='bridge']")
            link = link_node.get("href", "") if link_node else ""
            if link.startswith("//"):
                link = "https:" + link

            card_node = row.select_one(".prc_t")
            card_price = self._to_int(card_node.text) if card_node else 0
            card_label = ""
            if card_price > 0:
                card_line = row.select_one(".card_line, .card_prc")
                raw = re.sub(r"\s+", " ", card_line.text.strip()) if card_line else ""
                card_name = re.search(r"([가-힣A-Za-z]+카드)", raw)
                card_label = f"{card_name.group(1)} 조건가" if card_name else "카드 조건가"

            offers.append({
                "mall_name": mall_name,
                "price": price,
                "shipping_fee": shipping_fee,
                "shipping_known": shipping_known,
                "shipping_text": shipping_text,
                "total_price": price + shipping_fee if shipping_known else None,
                "card_price": card_price,
                "card_label": card_label,
                "is_conditional": bool(card_price > 0),
                "link": safe_url(link),
                "link_kind": self._classify_link(link)
            })

        offers.sort(key=lambda x: (x["total_price"] is None, x["total_price"] or float("inf")))
        return offers[:limit]

    def _parse_offer_shipping(self, row) -> Tuple[int, bool, str]:
        node = row.select_one(".ship")
        if not node:
            return 0, False, "배송비 별도 확인"
        text = re.sub(r"[\s()]+", "", node.text.strip())
        if "무료배송" in text:
            return 0, True, "무료배송"
        matched = self.SHIPPING_FEE_PATTERN.search(text)
        if matched:
            return int(matched.group(1).replace(",", "")), True, f"배송비 {matched.group(1)}원"
        return 0, False, text or "배송비 별도 확인"

    def _to_int(self, text: str) -> int:
        digits = re.sub(r"[^0-9]", "", text or "")
        return int(digits) if digits else 0

    def _classify_link(self, link: str) -> str:
        """
        아웃링크가 판매처로 바로 가는지(mall), 가격비교 페이지로 가는지(compare) 구분한다.
        다나와 검색 결과의 '가격비교' 행은 판매처가 특정되지 않아 구매 버튼 문구를 달리해야 한다.
        """
        if not link or link == "#":
            return "unknown"
        if "/bridge/" in link:
            return "mall"
        if "danawa.com" in link:
            return "compare"
        return "mall"

    def _parse_shipping(self, element) -> Tuple[Optional[int], bool, str]:
        """
        배송비를 (금액, 확인여부, 표시문구)로 반환한다.
        가격비교 행처럼 배송비가 노출되지 않는 경우 금액을 0으로 가정하지 않고 '미확인'으로 둔다.
        """
        node = element.select_one(".ship_sect")
        if not node:
            return None, False, "배송비 별도 확인"

        text = re.sub(r"\s+", " ", node.text.strip())
        if "무료" in text:
            return 0, True, "무료배송"

        matched = self.SHIPPING_FEE_PATTERN.search(text.replace(" ", ""))
        if matched:
            try:
                return int(matched.group(1).replace(",", "")), True, text
            except ValueError:
                pass
        return None, False, text or "배송비 별도 확인"

