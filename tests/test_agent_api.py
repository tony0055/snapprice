import copy
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
os.environ['SNAPPRICE_LOAD_DOTENV']='0'
os.environ['SNAPPRICE_EMBEDDING']='off'
import app as module

TOKEN_A='a'*40
TOKEN_B='b'*40

def sample():
    return {'mode':'supplied','target':{'kind':'product','name':'신라면','brand':'농심','variant':'120g'},'constraints':{'quantity':5,'budget_krw':6000,'priority':'lowest_total'},'example':True,'offers':[{'offer_id':'A','title':'농심 신라면 120g 5개입','price_krw':4200,'quantity':5,'shipping':{'fee_krw':0,'scope':'whole_order'}},{'offer_id':'B','title':'농심 신라면 120g 5개입','price_krw':3600,'quantity':5,'shipping':{'fee_krw':None,'scope':'unknown'}}]}

class AgentAPITests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.config={'TESTING':True,'DATABASE':self.temp.name+'/state.sqlite','AGENT_TOKENS':{'alpha':TOKEN_A,'beta':TOKEN_B},'RATE_PER_MIN':1000,'AGENT_RATE_PER_MIN':1000}
        self.app=module.create_app(self.config);self.client=self.app.test_client()
        env=patch.dict(os.environ,{'NAVER_CLIENT_ID':'','NAVER_CLIENT_SECRET':'','OPENROUTER_API_KEY':'','GEMINI_API_KEY':''});env.start();self.addCleanup(env.stop)
    def post(self,payload=None,key=None,token=TOKEN_A,client=None):
        headers={'Authorization':'Bearer '+token}
        if key is not None:headers['Idempotency-Key']=key
        return (client or self.client).post('/api/v1/decisions',json=sample() if payload is None else payload,headers=headers)
    def test_stateless_and_unauthorized(self):
        self.assertEqual(self.client.post('/api/v1/decisions',json=sample()).status_code,401)
        result=self.post();self.assertEqual(result.status_code,200,result.text)
        self.assertNotIn('Set-Cookie',result.headers)
        self.assertEqual(result.json['data']['recommendation']['offer_id'],'A')
    def test_replay_restart_and_conflict(self):
        first=self.post(key='retry');self.assertEqual(first.status_code,200,first.text)
        restart=module.create_app(self.config).test_client()
        again=self.post(key='retry',client=restart)
        self.assertEqual(first.json,again.json)
        self.assertEqual(again.headers['Idempotency-Replayed'],'true')
        changed=sample();changed['constraints']['quantity']=4
        self.assertEqual(self.post(changed,key='retry').status_code,409)
        other=self.post(key='retry',token=TOKEN_B)
        self.assertNotEqual(first.json['data']['decision_id'],other.json['data']['decision_id'])
    def test_context_note_never_persists(self):
        payload=sample();payload['context_note']='PRIVATE_CONTEXT_SENTINEL'
        first=self.post(payload,key='private');self.assertEqual(first.status_code,200,first.text)
        payload['context_note']='different private note'
        self.assertEqual(first.json,self.post(payload,key='private').json)
        for path in Path(self.temp.name).glob('*'):
            self.assertNotIn(b'PRIVATE_CONTEXT_SENTINEL',path.read_bytes())
            self.assertNotIn(TOKEN_A.encode(),path.read_bytes())
    def test_supplied_no_provider_and_missing_search(self):
        with patch.object(module.shopping_service,'search_products') as search:
            self.assertEqual(self.post().status_code,200);search.assert_not_called()
        query=sample();query.update(mode='search',query='신라면',example=False);query.pop('offers')
        result=self.post(query);self.assertEqual(result.status_code,503,result.text)
        self.assertEqual(result.json['code'],'provider_unavailable')
    def test_human_csrf_snapshot_replay_request(self):
        self.assertEqual(self.client.post('/api/decisions',json=sample()).status_code,403)
        token=self.client.get('/api/bootstrap').json['data']['csrf_token'];headers={'X-CSRF-Token':token}
        payload=sample();payload['context_note']='do not persist'
        response=self.client.post('/api/decisions',json=payload,headers=headers)
        self.assertEqual(response.status_code,200,response.text)
        packet=response.json['data'];self.assertIn('comparison_id',packet)
        saved=self.client.post('/api/saved',json={'comparison_id':packet['comparison_id'],'item_id':'A'},headers=headers)
        self.assertEqual(saved.status_code,200,saved.text)
        history=self.client.get('/api/history').json['data'][0]
        self.assertTrue(history['decision_request']['example'])
        self.assertEqual(len(history['decision_request']['offers']),2)
        self.assertNotIn('context_note',history['decision_request'])
    def test_limits_and_malformed(self):
        result=self.client.post('/api/v1/decisions',data='x'*262145,headers={'Authorization':'Bearer '+TOKEN_A,'Content-Type':'application/json'})
        self.assertEqual(result.status_code,413)
        self.assertEqual(self.post(key='bad\u0001key').status_code,400)
        for value in ([],42,'oops'):
            self.assertEqual(self.post(value).status_code,400)

    def test_lease_recovery_conflict_and_capacity(self):
        repo=self.app.extensions['agent_store'];client=repo.digest('alpha')
        state,claim=repo.reserve(client,'lease','hash');self.assertEqual(state,'claimed')
        self.assertEqual(repo.reserve(client,'lease','hash')[0],'request_in_progress')
        self.assertEqual(repo.reserve(client,'lease','different')[0],'idempotency_conflict')
        with repo.store.connect() as db:db.execute('UPDATE agent_replays SET lease=0')
        state,new_claim=repo.reserve(client,'lease','hash');self.assertEqual(state,'claimed')
        self.assertNotEqual(claim,new_claim)
        repo.complete(claim,{'old':True})
        self.assertEqual(repo.reserve(client,'lease','hash')[0],'request_in_progress')
        repo.complete(new_claim,{'new':True})
        self.assertEqual(repo.reserve(client,'lease','hash'),('replay',{'new':True}))
        with repo.store.connect() as db:db.execute('UPDATE agent_replays SET expires=0')
        self.assertEqual(repo.reserve(client,'lease','different')[0],'claimed')
        repo.release(repo.reserve(client,'another','hash')[1])
        for index in range(999):repo.reserve(client,str(index),'hash')
        self.assertEqual(repo.reserve(client,'over-cap','hash')[0],'rate_limited')
    def test_rate_replay_and_search_budget(self):
        low=module.create_app({**self.config,'AGENT_RATE_PER_MIN':1}).test_client()
        self.assertEqual(self.post(key='limited',client=low).status_code,200)
        limited=self.post(key='limited',client=low)
        self.assertEqual(limited.status_code,429);self.assertIn('Retry-After',limited.headers)
    def test_retired_provider_does_not_call_or_charge(self):
        payload=sample();payload.update(mode='search',query='신라면',example=False);payload.pop('offers')
        with patch.dict(os.environ,{'NAVER_CLIENT_ID':'fixture','NAVER_CLIENT_SECRET':'fixture'}),patch.object(module.shopping_service,'search_products',return_value={'items':[],'source_status':'empty','source':'naver'}) as search:
            first=self.post(payload,key='search-once');self.assertEqual(first.status_code,503,first.text)
            self.assertEqual(self.post(payload,key='search-once').status_code,503)
            search.assert_not_called()
        with self.app.extensions['store'].connect() as db:
            self.assertEqual(db.execute('SELECT COALESCE(SUM(paid),0) FROM rate_hits').fetchone()[0],0)
    def test_failures_release_idempotency_lease(self):
        payload=sample();payload.update(mode='search',query='신라면',example=False);payload.pop('offers')
        self.assertEqual(self.post(payload,key='recover').status_code,503)
        self.assertEqual(self.post(payload,key='recover').status_code,503)
        with self.app.extensions['store'].connect() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM agent_replays').fetchone()[0],0)
    def test_deep_duplicate_nonfinite_and_preferences(self):
        auth={'Authorization':'Bearer '+TOKEN_A,'Content-Type':'application/json'}
        for raw in ('['*2000+']'*2000,'{"mode":"supplied","mode":"search"}','{"number":NaN}'):
            result=self.client.post('/api/v1/decisions',data=raw,headers=auth)
            self.assertEqual(result.status_code,400,result.text)
        csrf=self.client.get('/api/bootstrap').json['data']['csrf_token']
        prefs={'kind':'service','budget_period':'monthly','rules':[{'id':'access','field':'wheelchair_accessible','op':'eq','value':True,'level':'must'}]}
        response=self.client.put('/api/preferences',json=prefs,headers={'X-CSRF-Token':csrf})
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(self.client.get('/api/bootstrap').json['data']['preferences']['rules'],prefs['rules'])
    def test_concurrent_duplicate_runs_engine_once(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event
        from agent_engine import decide
        entered=Event();release=Event();calls=[]
        def delayed(payload,**kwargs):
            calls.append(1);entered.set();release.wait(5);return decide(payload,**kwargs)
        app=module.create_app({**self.config,'AGENT_ENGINE':delayed})
        with ThreadPoolExecutor(max_workers=2) as pool:
            first=pool.submit(self.post,key='concurrent',client=app.test_client())
            self.assertTrue(entered.wait(2))
            other=self.post(key='concurrent',client=app.test_client())
            self.assertEqual(other.status_code,409);self.assertEqual(other.json['code'],'request_in_progress')
            self.assertEqual(other.headers['Retry-After'],'1')
            release.set();self.assertEqual(first.result().status_code,200)
        self.assertEqual(len(calls),1)

    def test_retired_search_capabilities_and_usage_mode(self):
        payload=sample();payload.update(mode='search',query='신라면',example=False);payload.pop('offers')
        with patch.dict(os.environ,{'NAVER_CLIENT_ID':'fixture','NAVER_CLIENT_SECRET':'fixture'}),patch.object(module.shopping_service,'search_products') as search:
            self.assertEqual(self.post(payload).status_code,503)
            self.assertEqual(self.post(payload,token=TOKEN_B).status_code,503)
            search.assert_not_called()
            capability=self.client.get('/api/v1/capabilities',headers={'Authorization':'Bearer '+TOKEN_A}).json['data']
            self.assertFalse(capability['search_configured']);self.assertEqual(capability['search_status'],'retired')
            self.assertNotIn('search',capability['modes'])
        with self.app.extensions['store'].connect() as db:
            events=db.execute("SELECT mode,outcome FROM agent_events WHERE kind='request' AND mode='search'").fetchall()
            self.assertEqual(len(events),2)
            self.assertTrue(all(row['outcome']=='provider_unavailable' for row in events))

if __name__=='__main__':unittest.main()
