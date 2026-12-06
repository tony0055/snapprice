"""No-network adapter around the shared decision contract."""
import json
try:
    from ._core.agent_contract import AgentError, MAX_REQUEST_BYTES
    from ._core.agent_engine import decide
except ModuleNotFoundError as exc:
    if exc.name != 'snapprice._core':
        raise
    # Source checkout; wheels always use the private namespace above.
    from agent_contract import AgentError, MAX_REQUEST_BYTES
    from agent_engine import decide

MESSAGES = {
    'invalid_input': '요청 JSON과 필수 필드를 확인해주세요.',
    'request_too_large': '요청은 256KiB 이하로 줄여주세요.',
    'unsupported_mode': '로컬 도구는 mode=supplied 후보 비교만 지원합니다.',
    'internal_error': '로컬 판단을 완료하지 못했습니다.',
    'input_unavailable': '입력 파일을 읽을 수 없습니다.',
}

def failure(code):
    return {'status': 'error', 'code': code, 'message': MESSAGES[code], 'request_id': ''}

def parse_request(raw):
    if len(raw) > MAX_REQUEST_BYTES:
        raise AgentError('request_too_large', MESSAGES['request_too_large'])
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError('Duplicate key')
            result[key] = value
        return result
    def constant(value):
        raise ValueError('Non-finite number')
    return json.loads(raw, object_pairs_hook=pairs, parse_constant=constant)

def capabilities():
    return {'status': 'success', 'data': {
        'toolkit_version': '1.0.0', 'schema_version': '1.0', 'policy_version': 'kr-purchase-1',
        'backend': 'local', 'modes': ['supplied'], 'kinds': ['product', 'service'],
        'service_modes': ['supplied'], 'limits': {'request_bytes': MAX_REQUEST_BYTES, 'offers': 100, 'rules': 20},
        'search_configured': False, 'search_verified': False, 'network_access': False,
        'persistence': False, 'telemetry': False, 'idempotency': False}}

def evaluate(payload):
    try:
        encoded = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode('utf-8')
        if len(encoded) > MAX_REQUEST_BYTES:
            return failure('request_too_large')
        if not isinstance(payload, dict) or 'mode' not in payload:
            return failure('invalid_input')
        if payload['mode'] == 'search':
            return failure('unsupported_mode')
        return {'status': 'success', 'data': decide(payload)}
    except AgentError as exc:
        return failure(exc.code if exc.code in MESSAGES else 'invalid_input')
    except (ValueError, TypeError, RecursionError):
        return failure('invalid_input')

class LocalBridge:
    def call(self, path, payload=None, idempotency_key=None):
        if idempotency_key is not None:
            return failure('invalid_input')
        if path == '/api/v1/capabilities':
            return capabilities()
        if path == '/api/v1/decisions':
            return evaluate(payload)
        return failure('invalid_input')
