"""Exercise the public Flask + OAuth/MCP boundary; stub only the HTTP transport."""
import base64
import hashlib
import json
import time
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from app import create_app
from handlus_connect import handlus_blueprint
from handlus_store import HandlusError
from providers import handlus_client as net


class Reply:
    def __init__(self, payload, status=200, headers=None):
        self.status_code = status
        self.headers = headers or {}
        self.data = json.dumps(payload).encode() if payload is not None else b''

    def iter_content(self):
        yield self.data

    def iter_lines(self):
        yield from [b': keepalive', b'', b'data: {"jsonrpc":"2.0","method":"notifications/message"}',
                    b'', b'data: '+self.data, b'']


class Relay:
    def __init__(self):
        self.events = []
        self.challenges = {}
        self.revoked = []
        self.results = None
        self.status = 200
        self.issued = 0
        self.tool_url_schema = {'type':'array'}

    @contextmanager
    def stream(self, method, url, *, data, json, headers, **unused):
        path = urlsplit(url).path
        if isinstance(data,str):
            data = {k:v[0] for k,v in parse_qs(data).items()}
        self.events.append((path,json))
        if path.endswith('/mcp') and method == 'GET':
            yield Reply({'resource':net.RESOURCE,'authorization_servers':[net.ISSUER]})
        elif path.endswith('oauth-authorization-server'):
            yield Reply({'issuer':net.ISSUER,'code_challenge_methods_supported':['S256'], **{
                key+'_endpoint':net.ISSUER+'/'+route for key,route in
                [('authorization','authorize'),('registration','register'),('token','token'),('revocation','revoke')]}})
        elif path == '/register':
            assert json['token_endpoint_auth_method']=='none'
            yield Reply({'client_id':'public-app'}, 201)
        elif path == '/token':
            if data['grant_type']=='authorization_code':
                challenge = base64.urlsafe_b64encode(hashlib.sha256(data['code_verifier'].encode()).digest()).rstrip(b'=').decode()
                assert self.challenges.pop(data['code']) == challenge and data['resource']==net.RESOURCE
            else:
                assert data['refresh_token']=='private-refresh-1'
            self.issued += 1
            yield Reply({'access_token':f'private-bearer-{self.issued}','refresh_token':f'private-refresh-{self.issued}',
                         'token_type':'Bearer','expires_in':3600})
        elif path == '/revoke':
            self.revoked.append((data['token_type_hint'],data['token']))
            yield Reply(None)
        elif path == '/mcp':
            assert headers['Authorization'] == f'Bearer private-bearer-{self.issued}'
            method = json['method']
            if method == 'initialize':
                response = {'protocolVersion':'2025-06-18'}
            else:
                assert headers['Mcp-Session-Id']=='ephemeral' and headers['MCP-Protocol-Version']=='2025-06-18'
                if method == 'notifications/initialized':
                    yield Reply(None, 202)
                    return
                if method == 'tools/list':
                    response = {'tools':[{'name':'chrome_list_browsers'},
                                         {'name':'chrome_read_urls', 'inputSchema':{'properties':{
                                             'urls':self.tool_url_schema,'browserId':{'type':'string'}}}}]}
                elif json['params']['name'] == 'chrome_list_browsers':
                    response = {'structuredContent':{'browsers':[{'id':'home','name':'집'}, {'id':'work','name':'일'}]}}
                else:
                    assert json['params']['name']=='chrome_read_urls' and json['params']['arguments']['browserId']=='home'
                    response = self.results(json['params']['arguments']['urls'])
            yield Reply({'jsonrpc':'2.0','result':response,'id':json['id']}, self.status,
                        {'Mcp-Session-Id':'ephemeral','Content-Type':'text/event-stream'})
        else:
            pytest.fail('Unexpected remote destination: '+path)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


@pytest.fixture
def connection(tmp_path, monkeypatch):
    relay = Relay()
    monkeypatch.setattr(net.requests,'Session',lambda **options: relay)
    app = create_app({'TESTING':True,'SECRET_KEY':'offline-test-secret','DATABASE':str(tmp_path/'state.sqlite'),'RATE_PER_MIN':1000})
    if 'handlus' not in app.blueprints:
        app.register_blueprint(handlus_blueprint)
    client = app.test_client()
    csrf = client.get('/api/bootstrap').json['data']['csrf_token']
    return app, client, relay, {'X-CSRF-Token':csrf}


def start(client, relay, code='ticket'):
    response = client.get('/connect/handlus/start')
    assert response.status_code == 302 and urlsplit(response.location).netloc=='api.handlus.com'
    params = parse_qs(urlsplit(response.location).query)
    relay.challenges[code] = params['code_challenge'][0]
    return dict(code=code,state=params['state'][0])


def connect(client, relay):
    q = start(client, relay)
    assert client.get('/connect/handlus/callback',query_string=q).location=='/?connected=handlus#research'
    return q


def test_registration_cached_across_owners_but_states_are_one_time(connection):
    app, client, relay, _ = connection
    victim = start(client, relay)
    other = app.test_client()
    other.get('/api/bootstrap')
    start(other, relay, 'different')
    for wrong, params in [(other,victim),(client,{**victim,'state':'A'*43})]:
        assert wrong.get('/connect/handlus/callback',query_string=params).location=='/?connect_error=invalid_state#research'
    assert relay.issued == 0 and [p for p,_ in relay.events].count('/register') == 1
    assert client.get('/connect/handlus/callback',query_string=victim).location=='/?connected=handlus#research'
    assert client.get('/connect/handlus/callback',query_string=victim).location=='/?connect_error=invalid_state#research'
    assert relay.issued == 1


def test_disconnected_status_and_foreign_owner_are_network_free(connection):
    app, client, relay, _ = connection
    other = app.test_client()
    other.get('/api/bootstrap')
    connect(client, relay)
    before = len(relay.events)
    assert other.get('/api/handlus/status').json['data']=={
        'connected':False,'browsers':[],'selected_browser':None,'error':'not_connected','checked_at':None}
    assert len(relay.events)==before


def test_selection_persists_without_leaking_credentials_and_status_is_cached(connection):
    app, client, relay, headers = connection
    connect(client, relay)
    status = client.get('/api/handlus/status')
    assert status.json['data']['selected_browser'] is None
    assert status.json['data']['browsers']==[{'id':'home','name':'집'},{'id':'work','name':'일'}]
    before = len(relay.events)
    choice = client.post('/api/handlus/browser', json={'browser_id':'work'}, headers=headers)
    assert choice.json['data']['selected_browser']=='work'
    assert client.get('/api/handlus/status').json==choice.json and len(relay.events)==before
    assert client.post('/api/handlus/browser',json={'browser_id':'foreign'},headers=headers).status_code==400
    db = Path(app.config['DATABASE'])
    stored = b''.join(p.read_bytes() for p in db.parent.glob(db.name+'*'))
    for value in (b'private-refresh-1',b'private-bearer-1'):
        assert value not in stored and value not in choice.data and value not in status.data


@pytest.mark.parametrize('method,path', [('post','/api/handlus/browser'),('delete','/api/handlus/connection')])
@pytest.mark.parametrize('wrong', ['origin','csrf','site'])
def test_browser_mutations_enforce_same_session_and_origin(connection, method, path, wrong):
    _, client, relay, headers = connection
    connect(client,relay)
    invalid = {'origin':{**headers,'Origin':'https://elsewhere.example'},'csrf':{'X-CSRF-Token':'bad'},
               'site':{**headers,'Sec-Fetch-Site':'cross-site'}}[wrong]
    assert getattr(client,method)(path,json={'browser_id':'home'},headers=invalid).status_code==403
    assert relay.revoked==[]


def test_expired_access_rotates_and_disconnect_revokes_rotated_pair(connection):
    app, client, relay, headers = connection
    connect(client,relay)
    h = app.extensions['handlus']
    owner = client.get_cookie('snapprice_session').value
    h.store.save(owner, replace(h.store.grant(owner),expires=time.time()-1))
    assert client.get('/api/handlus/status').json['data']['error'] is None
    assert relay.issued==2
    assert client.delete('/api/handlus/connection',headers=headers).json['data']['error']=='not_connected'
    assert relay.revoked==[('refresh_token','private-refresh-2'),('access_token','private-bearer-2')]
    assert not h.connected('web:'+owner)


@pytest.mark.parametrize('status,code', [(401,'expired'),(429,'quota'),(503,'unavailable')])
def test_status_returns_sanitized_cached_failures(connection,status,code):
    _,client,relay,_ = connection
    connect(client,relay)
    relay.status=status
    first=client.get('/api/handlus/status').json['data']
    before=len(relay.events)
    assert first['error']==code and first['connected']==(code!='expired')
    assert client.get('/api/handlus/status').json['data']==first and len(relay.events)==before


def test_30_second_status_expiry_rechecks_once(connection,monkeypatch):
    _,client,relay,_ = connection
    connect(client,relay)
    now=time.time()
    monkeypatch.setattr(time,'time',lambda:now)
    first=client.get('/api/handlus/status').json['data']
    before=len(relay.events)
    now+=29
    assert client.get('/api/handlus/status').json['data']==first and len(relay.events)==before
    now+=1
    assert client.get('/api/handlus/status').json['data']['checked_at']!=first['checked_at']
    assert len(relay.events)==before+4


def test_owner_bound_ciphertext_cannot_be_swapped_and_session_deletion_cascades(connection):
    app,client,relay,headers = connection
    other=app.test_client()
    other.get('/api/bootstrap')
    connect(client,relay)
    connect(other,relay)
    store=app.extensions['handlus'].store
    first=client.get_cookie('snapprice_session').value
    second=other.get_cookie('snapprice_session').value
    with store.db.connect() as db:
        db.execute('UPDATE handlus_connections SET grant_blob=(SELECT grant_blob FROM handlus_connections WHERE owner=?) WHERE owner=?',
                   (first,second))
    with pytest.raises(HandlusError) as caught:
        store.grant(second)
    assert caught.value.code=='expired' and client.delete('/api/session',headers=headers).status_code==200
    with store.db.connect() as db:
        assert not db.execute('SELECT 1 FROM handlus_connections WHERE owner=?',(first,)).fetchone()
