"""Fixed-origin public OAuth client and bounded Streamable HTTP transport for Handlus."""
from __future__ import annotations

import base64
import hashlib
import json
import re
import secrets
import time
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from threading import Lock
from typing import Literal, TypeAlias
from urllib.parse import urlencode, urlsplit

import certifi
from curl_cffi import CurlOpt, requests

from handlus_store import Grant, HandlusError, HandlusStore, Registration

ISSUER = 'https://api.handlus.com'
RESOURCE = ISSUER + '/mcp'
MAX_BYTES = 2_000_000
VERSIONS = ('2025-11-25', '2025-06-18', '2025-03-26')
QUOTA = re.compile(r'weekly.{0,45}(?:limit|quota)|(?:limit|quota).{0,30}(?:week|exceeded)|주간.{0,25}(?:한도|제한)', re.I)
Json: TypeAlias = str | float | int | bool | None | list['Json'] | dict[str,'Json']
Packet: TypeAlias = dict[str,Json]


@dataclass(frozen=True, slots=True)
class Window:
    end: float
    clock: Callable[[], float] = time.monotonic
    charge: Callable[[], None] | None = None

    def remaining(self) -> float:
        remaining = self.end - self.clock()
        if remaining < 0.002:
            raise HandlusError('timeout')
        return remaining


def messages(response: requests.Response) -> Iterator[Packet]:
    """Yield SSE data frames as they arrive, not after the upstream closes the stream."""
    if 'text/event-stream' in response.headers.get('Content-Type', '').lower():
        size = 0
        parts = []
        for line in response.iter_lines():
            size += len(line)+1
            if size > MAX_BYTES:
                raise HandlusError('unavailable')
            if not line and parts:
                yield json.loads(b'\n'.join(parts))
                parts = []
            if line.startswith(b'data:'):
                parts.append(line[5:].lstrip(b' '))
    else:
        data = bytearray()
        for chunk in response.iter_content():
            if len(data) + len(chunk) > MAX_BYTES:
                raise HandlusError('unavailable')
            data.extend(chunk)
        yield json.loads(data) if data else {}


def wire(url: str, window: Window, *, method: Literal['GET','POST'] = 'POST', params: Mapping[str,Json] | None = None,
         form: bool = False, headers: dict[str,str] | None = None, rpc_id: int | None = None) -> tuple[Packet, str]:
    remaining = window.remaining()
    options = {CurlOpt.TIMEOUT_MS: int(remaining*1000), CurlOpt.MAXFILESIZE_LARGE: MAX_BYTES, CurlOpt.CAINFO:certifi.where()}
    if window.charge:
        window.charge()
    try:
        with requests.Session(curl_options=options, trust_env=False) as http, http.stream(
            method, url, data=urlencode(params or {}) if form else None,
            json=dict(params) if params is not None and not form else None,
            headers={'Content-Type':'application/x-www-form-urlencoded', **(headers or {})} if form else headers,
            allow_redirects=False, timeout=remaining,
        ) as response:
            status = response.status_code
            if status in (401, 403):
                raise HandlusError('expired')
            if status == 429:
                raise HandlusError('quota')
            if status in (408, 504):
                raise HandlusError('timeout')
            if status not in (200, 201, 202, 204, 400):
                raise HandlusError('unavailable')
            for item in messages(response):
                window.remaining()
                if not isinstance(item, dict):
                    raise HandlusError('unavailable')
                if status == 400:
                    raise HandlusError('expired' if item.get('error') == 'invalid_grant' else 'unavailable')
                if rpc_id is None or (type(item.get('id')) is int and item['id'] == rpc_id):
                    return item, response.headers.get('Mcp-Session-Id', '')
    except requests.exceptions.Timeout:
        raise HandlusError('timeout') from None
    except (requests.RequestsError, ValueError, RecursionError):
        raise HandlusError('unavailable') from None
    raise HandlusError('unavailable')


def required(data: Mapping[str,Json], key: str) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not 0 < len(value) <= 8192 or not value.isprintable():
        raise HandlusError('unavailable')
    return value


class OAuth:
    def __init__(self, store: HandlusStore) -> None:
        self.store = store
        self.register_lock = Lock()

    def registration(self, redirect: str, window: Window) -> Registration:
        with self.register_lock:
            if cached := self.store.registration(redirect):
                return cached
            resource, _ = wire(ISSUER+'/.well-known/oauth-protected-resource/mcp', window, method='GET')
            metadata, _ = wire(ISSUER+'/.well-known/oauth-authorization-server', window, method='GET')
            issuers, methods = resource.get('authorization_servers'), metadata.get('code_challenge_methods_supported')
            if (resource.get('resource') != RESOURCE or not isinstance(issuers,list) or ISSUER not in issuers
                    or metadata.get('issuer') != ISSUER or not isinstance(methods,list) or 'S256' not in methods):
                raise HandlusError('unavailable')
            def endpoint(key: str) -> str:
                url = required(metadata, key)
                parts = urlsplit(url)
                if parts.scheme != 'https' or parts.netloc != 'api.handlus.com' or parts.fragment or '\\' in url:
                    raise HandlusError('unavailable')
                return url
            authorize, token, revoke = (endpoint(k+'_endpoint') for k in ('authorization','token','revocation'))
            client, _ = wire(endpoint('registration_endpoint'), window, params={
                'client_name': 'SnapPrice', 'redirect_uris': [redirect], 'response_types': ['code'],
                'grant_types': ['authorization_code','refresh_token'], 'token_endpoint_auth_method': 'none', 'scope': 'mcp'})
            reg = Registration(redirect, required(client, 'client_id'), authorize, token, revoke)
            self.store.register(reg)
            return reg

    def start(self, owner: str, redirect: str) -> str:
        reg = self.registration(redirect, Window(time.monotonic()+12))
        state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(48)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b'=').decode()
        self.store.pending(owner, redirect, (state, verifier))
        return reg.authorize+'?'+urlencode(dict(client_id=reg.client, redirect_uri=redirect, response_type='code',
            state=state, scope='mcp', resource=RESOURCE, code_challenge=challenge, code_challenge_method='S256'))

    def tokens(self, reg: Registration, params: Mapping[str,str], window: Window) -> Grant:
        body, _ = wire(reg.token, window, form=True, params={'client_id': reg.client, 'resource': RESOURCE, **params})
        duration = body.get('expires_in')
        if required(body, 'token_type').lower() != 'bearer' or type(duration) is not int or duration <= 0:
            raise HandlusError('unavailable')
        refresh = required(body, 'refresh_token') if 'refresh_token' in body else params.get('refresh_token')
        return Grant(reg.redirect, required(body, 'access_token'), refresh, time.time()+duration)

    def exchange(self, reg: Registration, code: str, verifier: str) -> Grant:
        return self.tokens(reg, {'grant_type': 'authorization_code', 'code': code, 'code_verifier': verifier,
                                'redirect_uri': reg.redirect}, Window(time.monotonic()+10))

    def access(self, owner: str, window: Window) -> str:
        grant = self.store.grant(owner)
        if grant.expires <= time.time()+15:
            reg = self.store.registration(grant.redirect)
            if not grant.refresh or not reg:
                raise HandlusError('expired')
            grant = self.tokens(reg, {'grant_type':'refresh_token','refresh_token':grant.refresh}, window)
            self.store.save(owner, grant, refresh=True)
        return grant.access

    def disconnect(self, owner: str) -> None:
        try:
            grant = self.store.grant(owner)
            reg = self.store.registration(grant.redirect)
            if not reg:
                raise HandlusError('unavailable')
            window = Window(time.monotonic()+10)
            failure = None
            for hint, value in (('refresh_token', grant.refresh), ('access_token', grant.access)):
                if value:
                    try:
                        wire(reg.revoke, window, form=True, params={'client_id': reg.client, 'token': value, 'token_type_hint': hint})
                    except HandlusError as exc:
                        failure = exc
            if failure:
                raise failure
        finally:
            self.store.forget(owner)


@dataclass(slots=True, repr=False)  # noqa: MUTABLE_OK — JSON-RPC sequence and session are scoped to one exchange.
class MCP:
    access: str
    window: Window
    limit: int = 4
    batch_size: int = 24
    session: str = field(default='', init=False)
    version: str = field(default='', init=False)
    count: int = field(default=0, init=False)

    def rpc(self, method: str, params: Packet | None = None) -> Packet:
        if self.count >= self.limit:
            raise HandlusError('unavailable')
        self.count += 1
        rpc_id = None if method.startswith('notifications/') else self.count
        body: Packet = {'jsonrpc':'2.0','method':method}
        if rpc_id is not None:
            body['id'] = rpc_id
        if params is not None:
            body['params'] = params
        headers = {'Accept':'application/json, text/event-stream','Authorization':'Bearer '+self.access}
        if self.version:
            headers['MCP-Protocol-Version'] = self.version
        if self.session:
            headers['Mcp-Session-Id'] = self.session
        reply, session = wire(RESOURCE, self.window, params=body, headers=headers, rpc_id=rpc_id)
        if method == 'initialize':
            self.session = session
        if rpc_id is None:
            return {}
        result = reply.get('result')
        if reply.get('jsonrpc') != '2.0' or 'error' in reply or not isinstance(result, dict):
            raise HandlusError('quota' if QUOTA.search(str(reply.get('error',''))[:3000]) else 'unavailable')
        return result

    def initialize(self) -> None:
        result = self.rpc('initialize', {'protocolVersion': VERSIONS[0], 'capabilities':{},
                                         'clientInfo':{'name':'SnapPrice','version':'1.0'}})
        self.version = required(result, 'protocolVersion')
        if self.version not in VERSIONS:
            raise HandlusError('unavailable')
        self.rpc('notifications/initialized')

    def call(self, name: str, arguments: Packet) -> list[Json]:
        result = self.rpc('tools/call', {'name':name,'arguments':arguments})
        if result.get('isError'):
            raise HandlusError('quota' if QUOTA.search(str(result.get('content',''))[:3000]) else 'unavailable')
        structured = result.get('structuredContent')
        if isinstance(structured, dict):
            return [structured]
        content = result.get('content')
        if not isinstance(content,list):
            raise HandlusError('unavailable')
        output = []
        for block in content:
            if isinstance(block, dict) and block.get('type') == 'text':
                text = block.get('text')
                if isinstance(text, str):
                    try:
                        output.append(json.loads(text))
                    except (ValueError, RecursionError):
                        output.append(text)
        return output
