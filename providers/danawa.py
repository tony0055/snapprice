"""Danawa price-comparison search: public catalog page, no key, no sample fallback.

The page sits behind Akamai, which refuses clients whose TLS/HTTP fingerprint is not a browser's
(python-requests and plain curl get 403 while Chrome gets 200), so requests go through curl_cffi
with Chrome impersonation. The CA bundle is passed explicitly so an empty SSL_CERT_FILE cannot break it.
"""
import json
import os
import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import certifi
from curl_cffi import requests
from research_service import ResearchError
from providers.common import Trace, budget_cap, clean, failure, public_url, status_failure
from providers.matching import Anchor, ListingText, judge_listing, parse_anchor, rejection_reason
from providers.observation_cache import Request, observe
from providers.preferences import category, compared_items

SEARCH_URL = 'https://search.danawa.com/dsearch.php'
SETTINGS = (('tab', 'main'), ('sort', 'saveDESC'))
TIMEOUT = (5, 20)
MAX_BYTES = 6_000_000
HEADERS = {
    'Accept-Language': 'ko-KR,ko;q=0.9',
    'Referer': 'https://www.danawa.com/',
}
PUSH = re.compile(r'self\.__next_f\.push\(\[1,("(?:[^"\\]|\\.)*")\]\)')
TAG = re.compile(r'<[^>]+>')
PACK = re.compile(r'(\d{1,4})개')
# The listed comparison minimum before seller conditions (shipping, options, card discounts).
PRICE_BASIS = 'comparison_minimum'


@dataclass(frozen=True)
class Group:
    """One searched product group: its anchor, cap, public ID prefix and how many listings to keep."""
    anchor: Anchor
    cap: int | None
    prefix: str
    limit: int


def parse_products(html):
    """Read the product array React Query dehydrates into the search page.

    A genuine no-result page still carries "products":[]; a page without that array changed shape.
    """
    payload = ''.join(json.loads(chunk) for chunk in PUSH.findall(html))
    start = payload.find('"products":[')
    if start < 0:
        raise ValueError('products array missing')
    products, _ = json.JSONDecoder().raw_decode(payload, start + len('"products":'))
    if not isinstance(products, list):
        raise ValueError('products is not a list')
    return products


def text(value, limit=300):
    return re.sub(r'\s+', ' ', TAG.sub('', clean(value, limit * 2))).strip()[:limit]


def literal(value, limit):
    return text(value, limit) or None


def specs(product):
    desc = product.get('summary', {}).get('desc', []) if isinstance(product.get('summary'), dict) else []
    out = [text(item, 40) for item in desc if isinstance(item, str) and not item.startswith('[')]
    return [item for item in out if item][:4]


def krw(value):
    return value if type(value) is int and 0 < value <= 1_000_000_000 else None


def count(value):
    return value if type(value) is int and value >= 0 else None


def rating(product, reviews):
    try:
        score = float(product.get('cmpnyWriteDisplayScore'))
    except (TypeError, ValueError):
        return None
    return score if reviews and 0 < score <= 5 else None


def shipping_included(product, price):
    """Danawa's shipping-included lowest price (totalPrice / postIncludedMinPriceHtml), when stated."""
    total = product.get('totalPrice')
    if type(total) is not int:
        digits = re.sub(r'\D', '', text(product.get('postIncludedMinPriceHtml'), 40))
        total = int(digits) if digits else None
    total = krw(total)
    return total if total is not None and (price is None or total >= price) else None


def pack(product):
    """Literal pack facts of the selected option: bundle label, count, total capacity, Danawa's unit price text."""
    label = literal(product.get('bundleName'), 40)
    size = PACK.fullmatch(label or '')
    bundles = product.get('bundleList') if isinstance(product.get('bundleList'), list) else []
    selected = next((b for b in bundles if isinstance(b, dict) and b.get('productSeq') == product.get('productSeq')), {})
    capacity = None
    try:
        amount = Decimal(str(selected.get('totalCapacity') or ''))
    except InvalidOperation:
        amount = None
    if selected.get('unit') in ('ml', 'g', '개') and amount is not None and amount > 0 and amount == amount.to_integral_value():
        capacity = {'amount': int(amount), 'unit': selected['unit']}
    return {'pack_label': label, 'pack_size': int(size[1]) if size and int(size[1]) > 0 else None,
            'pack_total_capacity': capacity, 'unit_price_text': literal(product.get('unitPrice'), 40)}


def project(product, observation):
    """Typed, literal fields of one upstream row; missing is None, never zero. None for unusable rows."""
    if not isinstance(product, dict) or product.get('adultYN') == 'Y':
        return None
    seq = re.sub(r'\D', '', str(product.get('productSeq', '')))
    title = text(product.get('productName'))
    if not seq or not title:
        return None
    price = krw(product.get('minPriceNumber'))
    reviews = count(product.get('cmpnyWriteCount'))
    return {'title': title, 'url': f'https://prod.danawa.com/info/?pcode={seq}', 'specs': specs(product),
            'categories': ' '.join(text(c, 40) for c in product.get('categoryNameList', []) if isinstance(c, str)),
            'maker': literal(product.get('makerName'), 60), 'brand': literal(product.get('brandName'), 60),
            'model': literal(product.get('modelName'), 120), 'make_date': literal(product.get('makeDate'), 20),
            'shop_count': count(product.get('shopCount')), 'rating': rating(product, reviews), 'review_count': reviews,
            'price_krw': price, 'price_basis': PRICE_BASIS, 'shipping_included_price_krw': shipping_included(product, price),
            **pack(product), 'thumbnail': public_url(product.get('imageUrl') or ''),
            'observed_at': observation.observed_at, 'observation_origin': observation.origin}


def pros(listing):
    out = [f"판매처 {listing['shop_count']}곳 가격 비교"] if listing['shop_count'] else []
    if listing['rating'] is not None:
        out.append(f"다나와 사용자 평점 {listing['rating']:g} · 리뷰 {listing['review_count']:,}건")
    return out + listing['specs']


class DanawaProvider:
    id = 'danawa'; label = '다나와 가격비교'; capabilities = ['discover', 'compare']; config_keys = []

    def configured(self):
        return os.getenv('SNAPPRICE_DISABLE_DANAWA', '0') != '1'

    def fetch(self, query, timeout):
        try:
            response = requests.get(SEARCH_URL, params={'query': query[:100], **dict(SETTINGS)}, headers=HEADERS,
                impersonate='chrome', verify=certifi.where(), timeout=timeout)
        except requests.exceptions.Timeout:
            raise failure('timeout') from None
        except requests.RequestsError:
            raise failure('unavailable') from None
        if response.status_code != 200:
            raise status_failure(response.status_code)
        if len(response.content) > MAX_BYTES:
            raise failure('invalid_response')
        try:
            return parse_products(response.text)
        except (ValueError, TypeError):
            raise failure('invalid_response') from None

    def search(self, query, anchor, call):
        """Try the query, then a broader category; each attempt is one outbound request unless cached."""
        attempts = list(dict.fromkeys(q for q in (query, category(anchor) or ' '.join(anchor.split()[-2:])) if q))
        for attempt in attempts:
            observation = observe(call, Request(self.id, attempt[:100], SETTINGS, TIMEOUT), self.fetch)
            if observation.items:
                return observation, attempt
        return observation, query

    def run(self, payload, context, call=None):
        query = payload.get('shopping_search_query') or payload.get('search_query') or payload['query']
        anchor = payload.get('product_anchor_query') or query
        items = compared_items(payload.get('query', '')) if payload.get('workflow') == 'compare' else []
        groups = [(item, item, 3) for item in items] or [(query, anchor, 8)]
        index = payload.get('query_index', 0) + 1
        cap = budget_cap(payload.get('budget_krw'))
        trace = Trace(); observations = []
        for group, (group_query, group_anchor, limit) in enumerate(groups):
            observation, searched = self.search(group_query, group_anchor, call)
            observations.append({'query': searched[:100], 'observed_at': observation.observed_at, 'origin': observation.origin, 'count': len(observation.items)})
            self.collect(observation, Group(parse_anchor(group_anchor), cap, f'{index}-{group + 1}', limit), trace)
        if not any(o['count'] for o in observations):
            raise ResearchError('provider_empty', '다나와에서 이 검색어로 찾은 상품이 없어요. 제품 종류를 더 일반적인 말로 적어 주세요.', 404)
        over = trace.count('over_budget'); irrelevant = len(trace.rejected) - over
        uncertainties = ['다나와 가격비교 목록 일부이고 최저가는 조회 시점 기준이에요. 배송비, 옵션, 카드 할인은 판매처에서 확인해 주세요.']
        if any(o['origin'] == 'cache' for o in observations):
            uncertainties.append('5분 안에 조회한 같은 검색 결과를 다시 사용했어요. 표시한 조회 시각은 처음 조회한 시각이에요.')
        return {'summary': f'다나와 가격비교에서 후보 {len(trace.candidates)}개를 찾았어요. 품목이 맞지 않는 {irrelevant}개와 최저가 기준 예산 초과 {over}개는 제외했어요.',
            'candidates': trace.candidates, 'sources': trace.sources, 'uncertainties': uncertainties,
            'follow_up_questions': [], 'provider': self.id, 'search_queries': [o['query'] for o in observations], 'observations': observations,
            'rejected_candidates': trace.rejected, 'excluded_over_budget_count': over, 'excluded_irrelevant_count': irrelevant}

    def collect(self, observation, group, trace):
        kept = 0; cap = group.cap
        for i, product in enumerate(observation.items[:24]):
            listing = project(product, observation)
            if listing is None:
                continue
            ident = f'danawa-{group.prefix}-{i + 1}'
            source = {'id': ident, 'title': listing['title'], 'url': listing['url'], 'listing_identity': listing['url'], 'provider': self.id,
                      'evidence_kind': 'shopping_listing', 'observed_at': listing['observed_at'], 'observation_origin': listing['observation_origin']}
            details = (*listing['specs'], listing['maker'] or '', listing['brand'] or '', listing['model'] or '')
            rejection = judge_listing(group.anchor, ListingText(listing['title'], listing['categories'], details))
            if rejection is not None:
                trace.reject(source, rejection.code, rejection_reason(rejection))
                continue
            price = listing['price_krw']
            if cap is not None and price is not None and price > cap:
                trace.reject(source, 'over_budget', '다나와 최저가가 예산 상한을 넘어요.')
                continue
            fields = {k: v for k, v in listing.items() if k != 'categories'}
            trace.keep(source, {**fields, 'id': ident, 'name': listing['title'], 'listing_identity': listing['url'],
                'reason': '다나와 가격비교 검색 결과예요. 세부 옵션과 제품 적합성은 확인이 필요해요.',
                'price_note': '다나와 조회 시점 최저가 · 판매처별 배송비와 옵션은 따로 확인해 주세요',
                'pros': pros(listing), 'cons': ['다나와 사용자 리뷰 없음'] if listing['review_count'] == 0 else [],
                'source_ids': [ident], 'evidence_kind': 'shopping_listing',
                'budget_fit': 'within' if cap is not None and price is not None else 'unverified'})
            kept += 1
            if kept >= group.limit:
                break
