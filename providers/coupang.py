"""k-skill public proxy adapter for Coupang Partners product search."""
import os
from urllib.parse import urlsplit, parse_qsl, urlencode
import requests
from providers.common import Trace, budget_cap, clean, decode_response, failure, public_url
from providers import matching
from providers.matching import ListingText, judge_listing, parse_anchor, rejection_reason
from providers.observation_cache import Request, observe

SEARCH_URL = 'https://k-skill-proxy.nomadamas.org/v1/coupang/products/search'
SETTINGS = (('limit', 8),)
TIMEOUT = (5, 25)
# Allowlisted proxy error codes for a Coupang-side ban; anything else stays a generic failure.
RESTRICTED = frozenset({'upstream_forbidden'})
DISCLOSURE = '쿠팡 파트너스 제휴 링크가 포함되어 있어요. 구매하면 링크 제공자가 수수료를 받을 수 있어요.'


def matches_product_query(title, query):
    """Kept here for existing importers; the matching module owns the rule."""
    return matching.matches_product_query(title, query)


class CoupangProvider:
    id='kskill_coupang'; label='쿠팡 상품 검색 · k-skill'; capabilities=['discover','compare']; config_keys=[]
    def configured(self): return os.getenv('SNAPPRICE_DISABLE_COUPANG','0')!='1'

    def fetch(self, query, timeout):
        try:
            response = requests.get(SEARCH_URL, params={'keyword': query, **dict(SETTINGS)}, timeout=timeout)
        except requests.Timeout:
            raise failure('timeout') from None
        except requests.RequestException:
            raise failure('unavailable') from None
        result = decode_response(response, RESTRICTED)
        if not isinstance(result.get('items'), list): raise failure('invalid_response')
        upstream = result.get('upstream') if isinstance(result.get('upstream'), dict) else {}
        code = str(upstream.get('response_code', '0'))
        if code == '403': raise failure('upstream_restricted')
        if code != '0': raise failure('unavailable')
        return result['items']

    def run(self, payload, context, call=None):
        query=payload.get('shopping_search_query') or payload.get('search_query') or ((context['query']+' '+payload['query']) if context else payload['query'])
        observation = observe(call, Request(self.id, query[:100], SETTINGS, TIMEOUT), self.fetch)
        anchor = parse_anchor(payload.get('product_anchor_query') or query)
        cap = budget_cap(payload.get('budget_krw')); trace = Trace()
        for i, item in enumerate(observation.items[:8]):
            if not isinstance(item, dict): continue
            url = public_url(item.get('url')); name = clean(item.get('title'), 300)
            if not url or not name: continue
            ident = 'coupang-'+str(payload.get('query_index',0)+1)+'-'+str(i+1); price = item.get('price')
            price = price if type(price) is int and 0 < price <= 1_000_000_000 else None
            source = {'id': ident, 'title': name, 'url': url, 'listing_identity': listing_identity(url), 'provider': self.id, 'affiliate': True,
                      'evidence_kind': 'shopping_listing', 'observed_at': observation.observed_at, 'observation_origin': observation.origin}
            rejection = judge_listing(anchor, ListingText(name))
            if rejection is not None:
                trace.reject(source, rejection.code, rejection_reason(rejection)); continue
            if cap is not None and price is not None and price > cap:
                trace.reject(source, 'over_budget', '표시 상품가가 예산 상한을 넘어요.'); continue
            free = item.get('is_free_shipping') is True
            trace.keep(source, {'id': ident, 'name': name, 'title': name, 'listing_identity': source['listing_identity'],
                'reason': '검색어에 따른 실제 상품 목록이에요. 세부 옵션과 제품 적합성은 확인이 필요해요.',
                'price_krw': price, 'price_basis': 'listing_display', 'price_note': '조회 시점 표시 상품가 · 판매 옵션과 최종 결제액은 따로 확인해 주세요',
                'url': url, 'thumbnail': public_url(item.get('image_url')), 'pros': [], 'cons': [], 'source_ids': [ident],
                'affiliate': True, 'evidence_kind': 'shopping_listing', 'budget_fit': 'unverified',
                'specs': [], 'maker': None, 'shop_count': None, 'rating': None, 'review_count': None,
                'observed_at': observation.observed_at, 'observation_origin': observation.origin,
                'is_rocket': item.get('is_rocket') is True, 'free_shipping_claim': free,
                'shipping_note': '검색 제공자의 무료배송 표시 · 실제 주문 조건 확인 필요' if free else '배송비 미확인'})
        over = trace.count('over_budget'); irrelevant = len(trace.rejected) - over
        return {'summary': f'k-skill의 쿠팡 상품 검색으로 후보 {len(trace.candidates)}개를 모았어요. 요청 품목과 제목이 맞지 않는 {irrelevant}개와 표시 상품가 기준 예산 초과 {over}개는 제외했어요. 예산과 표시 가격을 비교하고 옵션과 배송 조건을 확인해 주세요.',
            'candidates': trace.candidates, 'sources': trace.sources,
            'uncertainties': ['검색 결과는 쿠팡 일부 상품이고 전체 시장의 최저가를 보장하지 않아요.', '표시 가격과 배송 표시는 조회 시점 정보이고 주문 결제액은 확인하지 않았어요.'],
            'follow_up_questions': [], 'provider': self.id, 'search_queries': [query[:100]], 'affiliate_disclosure': DISCLOSURE,
            'observations': [{'query': query[:100], 'observed_at': observation.observed_at, 'origin': observation.origin, 'count': len(observation.items)}],
            'excluded_over_budget_count': over, 'excluded_irrelevant_count': irrelevant, 'rejected_candidates': trace.rejected}


def listing_identity(url):
    """Drop tracking only; retain item/vendor option IDs and other meaningful query fields."""
    parsed=urlsplit(url)
    tracking={'utm_source','utm_medium','utm_campaign','utm_content','utm_term','lptag','subid','traceid','clickid','requestid','wptime','pagekey','sourceType'}
    query=urlencode(sorted((k,v) for k,v in parse_qsl(parsed.query,keep_blank_values=True) if k.lower() not in {key.lower() for key in tracking}))
    return parsed.scheme+'://'+parsed.netloc+parsed.path+('?' + query if query else '')
