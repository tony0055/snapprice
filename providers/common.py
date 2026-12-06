"""Public-link, failure-kind and response bounds for untrusted provider output."""
import ipaddress
from typing import Literal
from urllib.parse import urlsplit
from research_service import ResearchError

FailureKind = Literal['blocked', 'upstream_restricted', 'quota', 'timeout', 'invalid_response', 'unavailable']
FAILURES = {
    'blocked': ('검색 제공자가 요청을 거절했어요.', 503),
    'upstream_restricted': ('검색 제공자의 상위 서비스가 이용을 제한했어요.', 503),
    'quota': ('검색 제공자의 사용 한도에 도달했어요.', 503),
    'timeout': ('검색 제공자가 제한 시간 안에 응답하지 않았어요.', 504),
    'invalid_response': ('검색 결과 형식을 확인할 수 없어요.', 502),
    'unavailable': ('검색 제공자에 연결하지 못했어요.', 502),
}


def failure(kind: FailureKind):
    """A sanitized provider failure: fixed message, never upstream text."""
    message, status = FAILURES[kind]
    return ResearchError(kind, message, status)


def status_failure(status):
    if status in (401, 403):
        return failure('blocked')
    if status == 429:
        return failure('quota')
    if status in (408, 504):
        return failure('timeout')
    return failure('unavailable')


def public_url(value):
    if not isinstance(value,str) or len(value)>4096 or any(ord(c)<33 for c in value): return ''
    try:
        p=urlsplit(value)
        if p.scheme not in ('https','http') or not p.hostname or p.username or p.password or '\\' in value: return ''
        host=p.hostname.lower().rstrip('.')
        if host=='localhost' or host.endswith(('.local','.localhost','.internal')) or '.' not in host: return ''
        try:
            if not ipaddress.ip_address(host).is_global: return ''
        except ValueError: pass
        if p.port not in (None,80,443): return ''
        return value
    except ValueError: return ''

def clean(value,limit=1000):
    return ''.join(c for c in value if ord(c)>=32 or c=='\n')[:limit] if isinstance(value,str) else ''


def budget_cap(value):
    """A positive integer is a cap; omitted, null and explicit 0 (no cap) all mean no exclusion by price."""
    return value if type(value) is int and 0 < value <= 100_000_000 else None


def json_body(response):
    try:
        result = response.json()
    except ValueError:
        return None
    return result if isinstance(result, dict) else None


def decode_response(response, restricted=frozenset()):
    """Decode a JSON object; `restricted` allowlists upstream error codes that mean a provider-side ban."""
    if len(response.content) > 2_000_000: raise failure('invalid_response')
    if response.status_code != 200:
        body = json_body(response) if restricted else None
        if body is not None and body.get('error') in restricted: raise failure('upstream_restricted')
        raise status_failure(response.status_code)
    result = json_body(response)
    if result is None: raise failure('invalid_response')
    return result


class Trace:
    """Sources, kept candidates and inspected rejections of one provider run."""
    def __init__(self):
        self.sources = []; self.candidates = []; self.rejected = []

    def keep(self, source, candidate):
        self.sources.append(source); self.candidates.append(candidate)

    def reject(self, source, code, reason):
        self.sources.append({**source, 'excluded': True, 'exclusion_reason': reason})
        self.rejected.append({'id': source['id'], 'name': source['title'], 'code': code, 'reason': reason, 'source_ids': [source['id']]})

    def count(self, code):
        return sum(item['code'] == code for item in self.rejected)
