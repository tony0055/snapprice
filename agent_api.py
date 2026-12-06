"""Machine Bearer boundary and human session adapter around the shared pure engine."""
import hashlib
import json
import os
import re
import secrets
import time
from flask import g, jsonify, request
from werkzeug.exceptions import RequestEntityTooLarge
from agent_store import AgentStore
MAX_REQUEST = 256 * 1024

def register_agent_api(app, store, guard, shopping, engine=None):
    repository = AgentStore(store)
    app.extensions['agent_store'] = repository
    configured = app.config.get('AGENT_TOKENS', os.getenv('SNAPPRICE_AGENT_TOKENS') or '{}')
    try:
        tokens = json.loads(configured) if isinstance(configured, str) else configured
        if not isinstance(tokens, dict) or len(tokens) > 100:
            raise ValueError()
        for client, token in tokens.items():
            if not isinstance(client, str) or not re.fullmatch('[A-Za-z0-9_.-]{1,64}', client):
                raise ValueError()
            if not isinstance(token, str) or not 32 <= len(token) <= 256 or (not token.isascii()) or (not token.isprintable()) or (' ' in token):
                raise ValueError()
        if len(set(tokens.values())) != len(tokens):
            raise ValueError()
    except (ValueError, TypeError):
        raise RuntimeError('Invalid SNAPPRICE_AGENT_TOKENS configuration') from None
    credentials = [(repository.digest(client), hashlib.sha256(token.encode()).digest()) for client, token in tokens.items()]
    call_limit = int(app.config.get('AGENT_RATE_PER_MIN', os.getenv('SNAPPRICE_AGENT_RATE_PER_MIN', '30')))
    search_limit = int(app.config.get('AGENT_SEARCH_PER_MIN', os.getenv('SNAPPRICE_AGENT_SEARCH_PER_MIN', '5')))
    if call_limit < 1 or search_limit < 1:
        raise RuntimeError('Agent limits must be positive')

    def fail(code, message, status, retry=None):
        response = jsonify(status='error', code=code, message=message, request_id=g.get('request_id', ''))
        if retry:
            response.headers['Retry-After'] = str(retry)
        if status == 401:
            response.headers['WWW-Authenticate'] = 'Bearer'
        return (response, status)

    def authenticate():
        header = request.headers.get('Authorization', '')
        supplied = header[7:] if header.startswith('Bearer ') and len(header) <= 263 else ''
        digest = hashlib.sha256(supplied.encode()).digest()
        identity = None
        for client, expected in credentials:
            if secrets.compare_digest(digest, expected):
                identity = client
        if identity is None:
            allowed, _, retry = guard.check_and_consume('agent-auth:' + (request.remote_addr or 'unknown'), paid=False)
            if not allowed:
                return fail('rate_limited', '요청 한도에 도달했습니다.', 429, retry)
            return fail('unauthorized', '유효한 서비스 인증이 필요합니다.', 401)
        event = repository.admit(identity, 'request', call_limit)
        if event is None:
            return fail('rate_limited', '서비스 호출 한도에 도달했습니다.', 429, 60)
        g.agent_client = identity
        g.agent_event = event
        return None
    app.extensions['agent_authenticate'] = authenticate

    def read_payload():
        request.max_content_length = MAX_REQUEST
        if request.content_length is not None and request.content_length > MAX_REQUEST:
            raise RequestEntityTooLarge()
        if not request.is_json:
            raise ValueError('json')
        raw = request.get_data(cache=True)
        if len(raw) > MAX_REQUEST:
            raise RequestEntityTooLarge()

        def duplicates(pairs):
            output = {}
            for key, value in pairs:
                if key in output:
                    raise ValueError('duplicate')
                output[key] = value
            return output
        data = json.loads(raw, object_pairs_hook=duplicates, parse_constant=lambda value: (_ for _ in ()).throw(ValueError('nonfinite')))
        if not isinstance(data, dict):
            raise ValueError('object')
        return data

    def search(query):
        from agent_contract import AgentError
        raise AgentError('provider_unavailable', '이전 상품 검색 API가 종료됐습니다. /api/v1/research/runs를 이용해주세요.', 503)

    def run(human=False):
        from agent_contract import AgentError, validate_request
        from agent_engine import decide
        started = time.monotonic()
        reservation = None
        outcome = 'invalid_input'
        example = False
        mode = 'unknown'
        try:
            try:
                payload = read_payload()
            except (ValueError, UnicodeError, RecursionError):
                return fail('invalid_input', '유효한 JSON 객체가 필요합니다.', 400)
            normalized = validate_request(payload)
            example = normalized.get('example', False)
            mode = normalized['mode']
            if not human:
                key = request.headers.get('Idempotency-Key')
                if key is not None:
                    if not 1 <= len(key) <= 128 or not key.isascii() or any((ord(c) < 33 or ord(c) > 126 for c in key)):
                        return fail('invalid_input', '멱등성 키 형식을 확인해주세요.', 400)
                    fingerprint = hashlib.sha256(json.dumps(normalized, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode()).hexdigest()
                    state, value = repository.reserve(g.agent_client, key, fingerprint)
                    if state == 'replay':
                        outcome = 'replay'
                        response = jsonify(status='success', data=value)
                        response.headers['Idempotency-Replayed'] = 'true'
                        return response
                    if state != 'claimed':
                        outcome = state
                        return fail(state, '같은 키의 요청을 확인하거나 잠시 후 다시 시도해주세요.', 429 if state == 'rate_limited' else 409, 1 if state == 'request_in_progress' else 60 if state == 'rate_limited' else None)
                    reservation = value
            packet = (engine or decide)(normalized, search=search)
            if reservation:
                repository.complete(reservation, packet)
            outcome = 'success'
            if human:
                snapshot = human_snapshot(normalized, packet)
                store.comparison(g.session['id'], snapshot)
                packet = {**packet, 'comparison_id': snapshot['comparison_id']}
            return jsonify(status='success', data=packet)
        except RequestEntityTooLarge:
            outcome = 'request_too_large'
            raise
        except AgentError as exc:
            outcome = exc.code
            return fail(exc.code, exc.message, exc.status, 60 if exc.status == 429 else None)
        except Exception:
            outcome = 'upstream_error'
            raise
        finally:
            if reservation and outcome != 'success':
                repository.release(reservation)
            if g.get('agent_event'):
                repository.record(g.agent_event, outcome, (time.monotonic() - started) * 1000, example, mode)

    @app.post('/api/v1/decisions')
    def machine_decision():
        return run()

    @app.post('/api/decisions')
    def human_decision():
        return run(human=True)

    @app.get('/api/v1/capabilities')
    def capabilities():
        repository.record(g.agent_event, 'success', 0, mode='capabilities')
        return jsonify(status='success', data={'schema_version': '1.0', 'policy_version': 'kr-purchase-1', 'modes': ['supplied'], 'deprecated_modes': ['search'], 'kinds': ['product', 'service'], 'service_modes': ['supplied'], 'limits': {'request_bytes': MAX_REQUEST, 'offers': 100, 'rules': 20, 'per_minute': call_limit, 'search_per_minute': search_limit}, 'search_configured': False, 'search_status': 'retired', 'search_verified': False})

def human_snapshot(payload, packet):
    items = []
    originals = {item['offer_id']: item for item in payload.get('offers', [])}
    for offer in packet['shortlist']:
        raw = originals.get(offer['offer_id'], {})
        total = offer.get('order_total_krw')
        unit = offer.get('unit_cost')
        items.append({**offer, 'kind': payload['target']['kind'], 'budget_period': payload['constraints']['budget_period'], 'rules': payload['constraints']['rules'], 'id': offer['offer_id'], 'mall_name': offer.get('seller', ''), 'link': offer.get('url', ''), 'lprice': raw.get('price_krw'), 'shipping_known': total is not None, 'total_price': total, 'order_total': total, 'unit_total_price': unit['numerator_krw'] / unit['denominator_units'] if unit else None, 'estimated_total': offer.get('lower_bound_krw'), 'quantity_known': offer.get('quantity') is not None})
    headlines = {'ready': '입력 조건을 만족하는 후보가 있어요', 'needs_verification': '확인할 조건이 남아 있어요', 'no_match': '현재 조건에 맞는 후보가 없어요'}
    return {'query': payload['target']['name'], 'checked_at': packet['created_at'], 'is_demo': packet['is_example'], 'decision_packet': packet, 'decision_request': payload, 'decision': {'items': items, 'headline': headlines[packet['status']]}}
