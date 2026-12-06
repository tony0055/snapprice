"""Research contracts exercise owned jobs and real stage transitions with injected I/O."""
import os
os.environ['SNAPPRICE_LOAD_DOTENV'] = '0'
import tempfile
import unittest
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app as module
import pytest
from test_handlus_connection import connect, connection
from test_handlus_provider import success

class FixtureRegistry:
    def status(self):
        return {'available': True, 'providers': [{'id':'fixture','label':'test-only','configured':True,'status':'configured','capabilities':['discover','reviews','compare']}]}
    def research(self, payload, context, progress, budget):
        progress('discover','running','검색 실행')
        return {'summary':payload['query'], 'candidates':[], 'sources':[{'id':'s1','title':'source','url':'https://example.com','provider':'fixture'}], 'uncertainties':[], 'follow_up_questions':[], 'provider':'fixture','context_seen':bool(context)}

class ResearchAPI(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.config={'TESTING':True,'DATABASE':self.temp.name+'/db.sqlite','RESEARCH_REGISTRY':FixtureRegistry(),'RESEARCH_INLINE':True,'AGENT_TOKENS':{'qa':'q'*32},'RATE_PER_MIN':1000}
        self.app=module.create_app(self.config); self.client=self.app.test_client()
        self.csrf=self.client.get('/api/bootstrap').json['data']['csrf_token']
    def post(self, data, client=None):
        return (client or self.client).post('/api/research/runs',json=data,headers={'X-CSRF-Token':self.csrf})
    def test_owned_persisted_job_and_followup(self):
        response=self.post({'query':'학생용 노트북','workflow':'discover'})
        self.assertEqual(response.status_code,202)
        ident=response.json['data']['run_id']
        run=self.client.get('/api/research/runs/'+ident).json['data']
        self.assertEqual(run['status'],'completed'); self.assertTrue(run['report']['sources'])
        self.assertTrue(all(s['status'] in ('completed','skipped') for s in run['stages']))
        self.assertEqual(self.client.get('/api/research/runs').json['data']['runs'][0]['run_id'],ident)
        follow=self.post({'query':'가벼운 것으로','workflow':'compare','parent_run_id':ident}).json['data']
        self.assertTrue(self.client.get('/api/research/runs/'+follow['run_id']).json['data']['report']['context_seen'])
        other=self.app.test_client(); other.get('/api/bootstrap')
        self.assertEqual(other.get('/api/research/runs/'+ident).status_code,404)
        restarted=module.create_app(self.config)
        self.assertIsNotNone(restarted.extensions['research_store'].get('web:'+self.client.get_cookie(module.COOKIE).value,ident))
        self.assertEqual(self.client.delete('/api/research/runs/'+ident,headers={'X-CSRF-Token':self.csrf}).status_code,200)
        self.assertEqual(self.client.get('/api/research/runs/'+ident).status_code,404)
    def test_boundaries(self):
        self.assertEqual(self.client.post('/api/research/runs',json={'query':'x'}).status_code,403)
        for data in ({'query':''},{'query':'x','workflow':'wrong'},{'query':'x','budget_krw':True},{'query':'x','api_key':'secret'}):
            self.assertEqual(self.post(data).status_code,400)
        self.assertEqual(self.post({'query':'x','parent_run_id':'unowned'}).status_code,404)
        self.assertEqual(self.client.get('/api/v1/research/runs').status_code,401)
        machine=self.client.post('/api/v1/research/runs',json={'query':'machine'},headers={'Authorization':'Bearer '+'q'*32})
        self.assertEqual(machine.status_code,202)
        self.assertEqual(self.client.get('/api/research/runs/'+machine.json['data']['run_id']).status_code,404)

    def test_input_limits_and_session_erasure(self):
        headers={'X-CSRF-Token':self.csrf,'Content-Type':'application/json'}
        self.assertEqual(self.client.post('/api/research/runs',data='{"query":"a","query":"b"}',headers=headers).status_code,400)
        self.assertEqual(self.client.post('/api/research/runs',data='{"query":"'+('a'*17000)+'"}',headers=headers).status_code,413)
        ident=self.post({'query':'owned report'}).json['data']['run_id']
        self.assertEqual(self.client.delete('/api/session',headers=headers).status_code,200)
        with self.app.extensions['store'].connect() as db:
            self.assertIsNone(db.execute('SELECT id FROM research_runs WHERE id=?',(ident,)).fetchone())

    def test_failed_provider_and_unavailable_are_honest(self):
        from research_service import ResearchError
        registry=self.app.extensions['research_service'].registry
        original=registry.research
        def fail(*args): raise ResearchError('provider_busy','PRIVATE UPSTREAM BODY',503)
        registry.research=fail
        ident=self.post({'query':'failure'}).json['data']['run_id']
        run=self.client.get('/api/research/runs/'+ident).json['data']
        self.assertEqual(run['status'],'failed')
        self.assertEqual(run['report']['outcome'],'unavailable')
        self.assertEqual((run['report']['empty'],run['report']['partial']), (False,True))
        self.assertEqual(run['report']['query_plan']['budget_origin'],'none')
        self.assertEqual([run['report'][k] for k in ('sources','candidates','findings')],[[],[],[]])
        self.assertNotIn('PRIVATE UPSTREAM BODY',str(run))
        self.assertEqual(run['error']['code'],'provider_busy')
        registry.research=original
        registry.status=lambda:{'available':False,'providers':[]}
        self.assertEqual(self.post({'query':'unconfigured'}).status_code,503)

    def test_admission_and_stale_job_recovery(self):
        from research_service import validate_request
        repository=self.app.extensions['research_store']
        owner='web:'+self.client.get_cookie(module.COOKIE).value
        p=validate_request({'query':'pending'})
        first=repository.create(owner,p); repository.create(owner,p)
        self.assertEqual(self.post({'query':'over capacity'}).status_code,429)
        self.assertEqual(self.client.delete('/api/research/runs/'+first['run_id'],headers={'X-CSRF-Token':self.csrf}).status_code,409)
        with self.app.extensions['store'].connect() as db:
            db.execute('UPDATE research_runs SET updated=0 WHERE id=?',(first['run_id'],))
        recovered=repository.get(owner,first['run_id'])
        self.assertEqual(recovered['status'],'failed');self.assertEqual(recovered['error']['code'],'interrupted')

if __name__=='__main__': unittest.main()


def test_serverless_post_finishes_the_run_before_it_returns(tmp_path, monkeypatch):
    """On Vercel nothing runs after the response, so the POST itself must carry the completed report."""
    import research_service
    monkeypatch.setenv('VERCEL', '1')
    def no_thread(*args, **kwargs):
        raise AssertionError('serverless runs must not start a background thread')
    monkeypatch.setattr(research_service.threading, 'Thread', no_thread)
    app = module.create_app({'TESTING': True, 'DATABASE': str(tmp_path / 'vercel.sqlite'),
                             'RESEARCH_REGISTRY': FixtureRegistry(), 'RATE_PER_MIN': 1000})
    client = app.test_client()
    csrf = client.get('/api/bootstrap').json['data']['csrf_token']
    assert client.get('/api/research/providers').json['data']['run_mode'] == 'inline'
    response = client.post('/api/research/runs', json={'query': '출퇴근 헤드폰', 'workflow': 'discover'}, headers={'X-CSRF-Token': csrf})
    assert response.status_code == 202
    run = response.json['data']
    assert run['status'] == 'completed'
    assert run['report']['sources'][0]['id'] == 's1'


def test_owner_cancellation_stops_before_search_and_never_cools_a_provider(tmp_path, monkeypatch):
    from unittest.mock import Mock
    from providers import ProviderRegistry
    from providers.gemini import GeminiProvider
    from providers.youtube import YouTubeProvider
    from research_service import ResearchError, validate_request
    from research_store import ResearchStore
    from storage import Store
    repository = ResearchStore(Store(str(tmp_path / 'guard.db')))
    registry = ProviderRegistry(repository, None)
    planner, video = GeminiProvider(), YouTubeProvider()
    registry.providers = [planner, video]
    monkeypatch.setenv('GEMINI_API_KEY', 'unused')
    monkeypatch.setenv('YOUTUBE_API_KEY', 'unused')
    search = Mock(return_value={'provider':'youtube','sources':[],'candidates':[],'summary':''})
    monkeypatch.setattr(video, 'run', search)
    charge = Mock(side_effect=[ResearchError('cancelled', 'PRIVATE LOCAL DETAIL', 409), None])
    report = registry.research(validate_request({'workflow':'reviews','query':'헤드폰'}), None, Mock(), charge)
    assert not search.called and charge.call_count == 1
    assert repository.health() == {}
    assert report['outcome'] == 'unavailable' and not report['empty']
    assert [(e['provider'], e['stage'], e['code']) for e in report['provider_errors']] == [('research','plan','cancelled')]
    assert 'PRIVATE LOCAL DETAIL' not in str(report)


def test_run_deadline_keeps_collected_facts_without_a_late_summary(tmp_path, monkeypatch):
    import time
    from unittest.mock import Mock
    from providers import ProviderRegistry
    from providers.gemini import GeminiProvider
    from providers.youtube import YouTubeProvider
    from research_service import validate_request
    from research_store import ResearchStore
    from storage import Store
    repository = ResearchStore(Store(str(tmp_path / 'deadline.db')))
    registry = ProviderRegistry(repository, None)
    planner, video = GeminiProvider(), YouTubeProvider()
    registry.providers = [planner, video]
    monkeypatch.setenv('GEMINI_API_KEY', 'unused')
    monkeypatch.setenv('YOUTUBE_API_KEY', 'unused')
    monkeypatch.setattr(planner, 'plan', lambda *_: {'search_query':'헤드폰'})
    summarize = Mock(return_value={'summary':'', 'uncertainties':[], 'follow_up_questions':[], 'model':'fixture'})
    monkeypatch.setattr(planner, 'summarize', summarize)
    clock = [150.0]
    monkeypatch.setattr(time, 'monotonic', lambda: clock[0])
    def finish_request(*_):
        clock[0] += 120
        return [{'id':{'videoId':'abcdefghijk'},'snippet':{'title':'헤드폰 사용 후기'}}]
    monkeypatch.setattr(video, 'fetch', finish_request)
    charge = Mock()
    report = registry.research(validate_request({'workflow':'reviews','query':'헤드폰'}), None, Mock(), charge)
    assert charge.call_count == 2 and not summarize.called
    assert report['outcome'] == 'partial' and not report['empty']
    assert report['findings'][0]['source_ids'] == ['yt-abcdefghijk']
    assert [(e['provider'], e['stage'], e['code']) for e in report['provider_errors']] == [('research','synthesize','timeout')]
    assert {p: state['last_result'] for p,state in repository.health().items()} == {'gemini':'success','youtube':'success'}


@pytest.mark.parametrize('browser_error', ['needs_user_action', 'quota', None])
def test_connected_web_owner_discovers_once_and_keeps_site_progress(connection, monkeypatch, browser_error):
    from providers.coupang import CoupangProvider
    from providers.web_evidence import WebEvidenceProvider
    app, client, relay, csrf = connection
    service = app.extensions['research_service']
    service.inline = True
    shop = CoupangProvider()
    web = WebEvidenceProvider()
    service.registry.providers = [shop, web]
    monkeypatch.setenv('SNAPPRICE_DISABLE_COUPANG', '0')
    monkeypatch.setenv('SNAPPRICE_DISABLE_WEB_EVIDENCE', '0')
    connect(client, relay)
    client.get('/api/handlus/status')
    client.post('/api/handlus/browser', headers=csrf, json={'browser_id':'home'})
    relay.events.clear()
    def read_pages(urls):
        if browser_error == 'quota':
            return {'isError':True,'content':[{'type':'text','text':'Weekly usage limit reached: PRIVATE'}]}
        return success(urls, blocked='coupang' if browser_error else '')
    relay.results = read_pages
    def fallback(*_):
        assert browser_error == 'quota', 'No second listing search after browser evidence or a site challenge'
        return [{'title':'헤드폰 HP7', 'price':9000, 'url':'https://shop.example.org/1'}]
    monkeypatch.setattr(shop, 'fetch', fallback)
    monkeypatch.setattr(web, 'run', lambda *_: {'summary':'','provider':'web_evidence','sources':[
        {'id':'web-1','title':'헤드폰 사용기','quotes':['착용감'],'url':'https://review.example.org/1',
         'evidence_kind':'web_page','provider':'web_evidence'}], 'candidates':[]})
    start = client.post('/api/research/runs', headers=csrf, json={'query':'헤드폰'})
    assert start.status_code == 202
    run = client.get('/api/research/runs/'+start.json['data']['run_id']).json['data']
    assert run['status'] == 'completed'
    report = run['report']
    assert [p['method'] for _,p in relay.events].count('initialize') == 1
    assert report['retrieval_mode'] == ('server' if browser_error == 'quota' else 'mixed')
    assert report['outcome'] == ('partial' if browser_error else 'usable')
    if browser_error == 'needs_user_action':
        assert [(e['site'], e['code']) for e in report['provider_errors']] == [('coupang', browser_error)]
        by_site = {s['site']:s for s in report['sites']}
        assert by_site['coupang']['state'] == 'needs_user_action' and by_site['coupang']['listings'] == 0
        assert by_site['danawa']['listings'] == 2
        progress = next(s for s in run['stages'] if s['id'] == 'discover')
        assert by_site['coupang'] in progress['sites']
    assert 'PRIVATE' not in str(run) and 'private-bearer-' not in str(run)
    assert 'handlus' not in app.extensions['research_store'].health()
    if browser_error is None:
        before = list(relay.events)
        child = client.post('/api/research/runs', headers=csrf, json={'scope':'parent_snapshot',
            'parent_run_id':run['run_id'],'query':'같은 후보 중 7만원 이하','budget_krw':70000})
        assert child.status_code == 202
        saved = client.get('/api/research/runs/'+child.json['data']['run_id']).json['data']['report']
        assert saved['request_charges'] == 0 and before == relay.events
        assert saved['retrieval_mode'] == 'user_browser' and saved['effective_budget_krw'] == 70000
        assert {s['retrieved_via'] for s in saved['sources']} == {'user_browser'}


def test_web_preferences_reject_invalid_destinations_and_scope_to_owner(connection):
    app, client, _, headers = connection
    other = app.test_client()
    other.get('/api/bootstrap')
    url = '/api/research/runs'
    body = {'query':'헤드폰', 'sites':{'add':[{'value':'http://127.0.0.1/','host':'safe.kr'}]}}
    assert client.post(url, headers=headers, json=body).status_code == 400
    assert client.get(url).json['data']['runs'] == []
    service = app.extensions['research_service']
    service.inline = True
    service.registry.research = lambda *_: {'candidates':[], 'sources':[]}
    body['sites'] = {'add':[{'value':'enuri','kind':'domain','host':'not-used.kr'}], 'exclude':['coupang']}
    assert client.post(url, headers=headers, json=body).status_code == 202
    assert client.get('/api/research/providers').json['data']['site_preferences'] is True
    own = client.get('/api/handlus/sites').json['data']
    assert (own['include'], own['exclude']) == (['enuri'], ['coupang'])
    assert other.get('/api/handlus/sites').json['data']['include'] == []
