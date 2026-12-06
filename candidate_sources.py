"""Local k-skill JSON interoperability; no fetching or provider verification."""
import json

from agent_contract import (AgentError, MAX_REQUEST_BYTES, integer, object_fields,
                            text, url, validate_request)
from decision_service import safe_url

SOURCES = ('kskill-naver', 'kskill-coupang')
_COMMON_FIELDS = {'product_id', 'title', 'price', 'price_text', 'url', 'image_url',
                  'review_count', 'score', 'quantity', 'seller', 'observed_at'}
_SOURCE_FIELDS = {
    'kskill-naver': _COMMON_FIELDS | {'rank', 'mall_name', 'category', 'purchase_count', 'is_ad', 'source'},
    'kskill-coupang': _COMMON_FIELDS | {'is_rocket', 'is_free_shipping'},
}


def _fail(code):
    raise AgentError(code, '후보 데이터의 필드와 값을 확인해주세요.')


def _offer(row, source, index, warnings):
    if not isinstance(row, dict):
        _fail('row_not_object')
    if 'title' not in row or 'price' not in row:
        _fail('missing_title_or_price')
    title = text(row['title'], 1, 500)
    if type(row['price']) is not int:
        _fail('price_not_integer')
    if not 1 <= row['price'] <= 100000000:
        _fail('price_out_of_range')
    quantity = row.get('quantity')
    if quantity is not None:
        quantity = integer(quantity, 1, 1000)
    seller = row.get('seller', row.get('mall_name', '') if source == 'kskill-naver' else '')
    seller = text(seller, 0, 240)
    raw_url = row.get('url', '')
    raw_url = text(raw_url, 0, 2048)
    link = safe_url(raw_url)
    if link:
        try:
            link = url(link)
        except AgentError:
            link = ''
    if raw_url and not link:
        warnings.append(f'row_{index}:unsafe_url_removed')
    if set(row) - _SOURCE_FIELDS[source]:
        warnings.append(f'row_{index}:unsupported_fields_ignored')
    if source == 'kskill-coupang':
        if row.get('is_free_shipping') is True:
            warnings.append(f'row_{index}:free_shipping_scope_unverified')
        if row.get('is_rocket') is True:
            warnings.append(f'row_{index}:rocket_delivery_unverified')
    # Source IDs may collide or be instructions. An input-position namespace is
    # sufficient for this request, without trusting or echoing product_id.
    return {
        'offer_id': f'{source}-{index + 1}', 'title': title,
        'price_krw': row['price'], 'quantity': quantity,
        'shipping': {'fee_krw': None, 'scope': 'unknown'},
        'url': link, 'seller': seller, 'observed_at': row.get('observed_at'),
        'attributes': {}, 'evidence': {},
    }


def prepare_candidates(payload, *, source, target_name, quantity=1, budget_krw=0):
    """Return validated supplied input and import diagnostics, never live facts.

    k-skill documents neither pack quantity nor a complete order shipping rule.
    Explicit caller quantity/seller/observed_at extensions are accepted and
    validated; other metadata and instructions are discarded. Missing quantities
    stay null. `quantity` above is the user's desired quantity, not a pack size.
    All-invalid input raises AgentError; rejected indexes are zero-based.
    """
    if not isinstance(source, str) or source not in SOURCES:
        _fail('unsupported_source')
    try:
        encoded = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode('utf-8')
    except (TypeError, ValueError, OverflowError, RecursionError):
        _fail('invalid_input')
    if len(encoded) > MAX_REQUEST_BYTES:
        raise AgentError('request_too_large', '요청은 256KiB 이하여야 합니다.', 413)
    object_fields(payload, ('items', 'query', 'meta'), ('items',))
    if not isinstance(payload['items'], list) or not 1 <= len(payload['items']) <= 100:
        _fail('invalid_items')
    if 'meta' in payload and not isinstance(payload['meta'], dict):
        _fail('invalid_meta')
    if 'query' in payload and not isinstance(payload['query'], (str, dict)):
        _fail('invalid_query')
    if isinstance(payload.get('query'), str):
        text(payload['query'], 0, 240)
    base = {
        'mode': 'supplied', 'target': {'kind': 'product', 'name': text(target_name, 1, 240)},
        'constraints': {'quantity': integer(quantity, 1, 100),
                        'budget_krw': integer(budget_krw, 0, 10000000),
                        'priority': 'lowest_total'},
    }
    offers, warnings, rejected = [], ['shipping_unknown'], []
    for index, row in enumerate(payload['items']):
        row_warnings = []
        try:
            offer = _offer(row, source, index, row_warnings)
            normalized = validate_request({**base, 'offers': [offer]})['offers'][0]
        except AgentError as error:
            rejected.append({'index': index, 'code': error.code})
            continue
        offers.append(normalized)
        warnings.extend(row_warnings)
    if not offers:
        _fail('no_valid_candidates')
    if any(offer['quantity'] is None for offer in offers):
        warnings.append('quantity_unknown')
    if any(offer['observed_at'] is None for offer in offers):
        warnings.append('observed_at_unknown')
    return {'request': validate_request({**base, 'offers': offers}),
            'warnings': warnings, 'imported_count': len(offers), 'rejected': rejected}
