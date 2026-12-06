"""Connect an existing SnapPrice web session; never put OAuth credentials in cookies."""
from __future__ import annotations

import re
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from threading import Lock
from typing import TypedDict
from urllib.parse import urlsplit

from flask import Blueprint, current_app, g, jsonify, redirect, request, url_for
from flask.blueprints import BlueprintSetupState
from werkzeug.wrappers import Response

from handlus_store import Browser, HandlusError, HandlusStore, Inventory
from providers.handlus_client import Json, MCP, OAuth, Window
from providers.site_catalog import CATALOG, InvalidSite, preferences

handlus_blueprint = Blueprint('handlus', __name__)
SELECTORS = ('browserId', 'browser_id', 'browserName', 'browser_name', 'browser')
BROWSER_TOOLS = ('chrome_list_browsers', 'handlus_list_browsers', 'list_browsers', 'handlus_browsers')


class Status(TypedDict):
    connected: bool
    browsers: list[Browser]
    selected_browser: str | None
    checked_at: str | None
    error: str | None


def browsers(blocks: list[Json]) -> list[Browser]:
    """Accept explicitly identified browsers only, never interpret page text as a device."""
    rows: list[Browser] = []
    for block in blocks:
        if isinstance(block, dict):
            block = block.get('browsers')
        if not isinstance(block, list):
            continue
        for item in block[:100]:
            if not isinstance(item, dict) or item.get('online') is False or item.get('connected') is False:
                continue
            ident = item.get('id') or item.get('browserId') or item.get('browser_id')
            name = item.get('name') or item.get('browserName') or item.get('label')
            if isinstance(ident,str) and isinstance(name,str) and all(0 < len(v) <= 160 and v.isprintable() for v in (ident,name)):
                rows.append(Browser(id=ident, name=name))
        if block and not rows and not all(isinstance(i, dict) and (i.get('online') is False or i.get('connected') is False) for i in block):
            raise HandlusError('unavailable')
        return rows
    raise HandlusError('unavailable')


class Connections:
    """The instance is app scoped. Locks serialize rotation and selection for an owner."""
    def __init__(self, store: HandlusStore) -> None:
        self.store = store
        self.oauth = OAuth(store)
        self.locks = tuple(Lock() for _ in range(127))

    @contextmanager
    def locked(self, owner: str, window: Window):
        lock = self.locks[hash(owner) % len(self.locks)]
        if not lock.acquire(timeout=window.remaining()):
            raise HandlusError('timeout')
        try:
            yield
        finally:
            lock.release()

    def connected(self, partition: str) -> bool:
        return self.store.connected(partition)

    def reader(self, partition: str, window: Window) -> tuple[MCP, dict[str,str]]:
        if not self.connected(partition):
            raise HandlusError('not_connected')
        owner = partition[4:]
        with self.locked(owner, window):
            info, selected = self.store.inventory(owner)
            if info.error in ('quota','expired') and info.checked and time.time() - info.checked < 30:
                raise HandlusError(info.error)
            picked = next((row for row in info.browsers if row['id'] == selected), None)
            if not picked or not info.selector:
                raise HandlusError('unavailable')
            by_name = info.selector in ('browserName','browser_name','browser')
            if by_name and sum(row['name'] == picked['name'] for row in info.browsers) != 1:
                raise HandlusError('unavailable')
            target = {info.selector: picked['name' if by_name else 'id']}
            return MCP(self.oauth.access(owner, window), window, limit=6, batch_size=info.batch_size), target

    def inspect(self, owner: str, window: Window) -> Inventory:
        client = MCP(self.oauth.access(owner, window), window)
        client.initialize()
        tools = client.rpc('tools/list').get('tools')
        if not isinstance(tools, list):
            raise HandlusError('unavailable')
        known = {name:t for t in tools if isinstance(t,dict) and isinstance(name:=t.get('name'),str)}
        listing = next((name for name in BROWSER_TOOLS if name in known), None)
        schema = known.get('chrome_read_urls', {}).get('inputSchema', {})
        props = schema.get('properties') if isinstance(schema,dict) else None
        if not isinstance(props,dict):
            raise HandlusError('unavailable')
        selector = next((s for s in SELECTORS if s in props), '')
        urls = props.get('urls')
        if not listing or not selector or not isinstance(urls,dict) or urls.get('type') != 'array':
            raise HandlusError('unavailable')
        cap = urls.get('maxItems',24)
        if type(cap) is not int or cap <= 0:
            raise HandlusError('unavailable')
        return Inventory(browsers(client.call(listing, {})), selector, time.time(), batch_size=min(cap,24))

    def status(self, owner: str) -> Status:
        if not self.connected('web:'+owner):
            return Status(connected=False, browsers=[], selected_browser=None, checked_at=None, error='not_connected')
        window = Window(time.monotonic()+9)
        with self.locked(owner, window):
            info, selected = self.store.inventory(owner)
            if info.checked is None or time.time()-info.checked >= 30:
                try:
                    info = self.inspect(owner, window)
                    ids = [b['id'] for b in info.browsers]
                    if selected not in ids:
                        selected = ids[0] if len(ids) == 1 else None
                except HandlusError as exc:
                    info = Inventory(checked=time.time(), error=exc.code if exc.code in ('expired','quota') else 'unavailable')
                    selected = None
                self.store.record(owner, info, selected)
            return Status(connected=info.error != 'expired', browsers=info.browsers, selected_browser=selected,
                        checked_at=datetime.fromtimestamp(info.checked, timezone.utc).isoformat() if info.checked else None, error=info.error)


@handlus_blueprint.record_once
def install(setup: BlueprintSetupState) -> None:
    app = setup.app
    app.extensions['handlus'] = Connections(HandlusStore(app.extensions['store'], app.config['SECRET_KEY']))


def service() -> Connections:
    return current_app.extensions['handlus']


def web_owner() -> str | None:
    # /api/* already passed app.protect, including mutation rate, origin and CSRF checks.
    if request.path.startswith('/api/'):
        return g.session['id'] if g.get('session') else None
    value, _ = current_app.extensions['store'].session(request.cookies.get('snapprice_session'), current_app.config['SESSION_TTL'])
    return value['id'] if value else None


def callback_url() -> str:
    url = url_for('handlus.callback', _external=True)
    parsed = urlsplit(url)
    if parsed.scheme != 'https' and parsed.hostname not in ('localhost','127.0.0.1','::1'):
        raise HandlusError('unavailable')
    return url


def back(code: str) -> Response:
    return redirect('/?'+code+'#research')


@handlus_blueprint.after_request
def private(response: Response) -> Response:
    response.headers['Cache-Control'] = 'no-store'
    response.headers['Referrer-Policy'] = 'no-referrer'
    return response


@handlus_blueprint.errorhandler(HandlusError)
def failed(exc: HandlusError):
    return jsonify(status='error', code=exc.code, message=exc.message), exc.status


@handlus_blueprint.get('/connect/handlus/start')
def start() -> Response:
    owner = web_owner()
    if not owner:
        return back('connect_error=not_connected')
    try:
        return redirect(service().oauth.start(owner, callback_url()))
    except HandlusError as exc:
        return back('connect_error='+exc.code)


@handlus_blueprint.get('/connect/handlus/callback')
def callback() -> Response:
    owner = web_owner()
    if not owner:
        return back('connect_error=not_connected')
    handlus = service()
    try:
        url = callback_url()
        with handlus.locked(owner, Window(time.monotonic()+10)):
            state = request.args.get('state','')
            verifier = handlus.store.consume(owner, state, url) if re.fullmatch(r'[A-Za-z0-9_-]{43}', state) else None
            if not verifier:
                return back('connect_error=invalid_state')
            if request.args.get('error'):
                return back('connect_error=denied')
            reg = handlus.store.registration(url)
            code = request.args.get('code','')
            if not reg or not 0 < len(code) <= 8192:
                return back('connect_error=unavailable')
            handlus.store.save(owner, handlus.oauth.exchange(reg, code, verifier))
    except HandlusError as exc:
        return back('connect_error='+exc.code)
    return back('connected=handlus')


@handlus_blueprint.get('/api/handlus/status')
def status():
    owner = web_owner()
    if not owner:
        return jsonify(status='error', code='session_required'), 401
    try:
        return jsonify(status='success', data=service().status(owner))
    except HandlusError as exc:
        return jsonify(status='success', data=dict(connected=service().connected('web:'+owner), browsers=[],
                       selected_browser=None, checked_at=None, error='not_connected' if exc.code=='not_connected' else 'unavailable'))


@handlus_blueprint.post('/api/handlus/browser')
def choose():
    owner = web_owner()
    if not owner:
        return jsonify(status='error', code='session_required'), 401
    request.max_content_length = 1024
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict) or set(payload) != {'browser_id'} or not isinstance(payload['browser_id'], str):
        return jsonify(status='error', code='invalid_input'), 400
    handlus = service()
    with handlus.locked(owner, Window(time.monotonic()+9)):
        if not handlus.connected('web:'+owner):
            return jsonify(status='error', code='not_connected'), 409
        info, _ = handlus.store.inventory(owner)
        if payload['browser_id'] not in [b['id'] for b in info.browsers]:
            return jsonify(status='error', code='unknown_browser'), 400
        handlus.store.record(owner, info, payload['browser_id'])
    return jsonify(status='success', data=handlus.status(owner))


@handlus_blueprint.delete('/api/handlus/connection')
def disconnect():
    owner = web_owner()
    if not owner:
        return jsonify(status='error', code='session_required'), 401
    handlus = service()
    try:
        with handlus.locked(owner, Window(time.monotonic()+10)):
            handlus.oauth.disconnect(owner)
    except HandlusError as exc:
        if exc.code not in ('not_connected', 'expired'):
            return jsonify(status='error', code=exc.code, message=exc.message), exc.status
    return jsonify(status='success', data=handlus.status(owner))


@handlus_blueprint.route('/api/handlus/sites',methods=['GET','PUT'])
def sites():
    owner = web_owner()
    if not owner:
        return jsonify(status='error',code='session_required'),401
    store = service().store
    if request.method == 'PUT':
        request.max_content_length = 8192
        try:
            prefs = preferences(request.get_json(silent=True))
        except InvalidSite:
            return jsonify(status='error',code='invalid_input',message='쇼핑몰 이름이나 공개 상품 주소를 확인해 주세요.'),400
        store.save_sites(owner,prefs)
    else:
        prefs = store.site_preferences('web:'+owner)
    return jsonify(status='success',data={'include':prefs.include,'exclude':prefs.exclude,'catalog':[
        {'id':s.id,'label':s.label,'domain':s.domain,'categories':s.categories} for s in CATALOG.values()]})
