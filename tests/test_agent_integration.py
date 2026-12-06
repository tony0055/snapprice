"""Real local Gunicorn + official SDK stdio server, with raw wire transcript capture."""
import json
import os
import selectors
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
import requests
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from test_agent_api import sample,TOKEN_A,TOKEN_B
from agent_engine import decide
from mcp_server import RESEARCH_SCHEMAS

class AgentIntegration(unittest.TestCase):
    def test_http_restart_and_actual_stdio_wire(self):
        directory=tempfile.TemporaryDirectory(prefix='snapprice-agent-integration-')
        project=Path(__file__).resolve().parents[1]
        artifact=Path(os.environ.get('SNAPPRICE_TEST_EVIDENCE',directory.name))
        artifact.mkdir(parents=True,exist_ok=True)
        sock=socket.socket();sock.bind(('127.0.0.1',0));port=sock.getsockname()[1];sock.close()
        url=f'http://127.0.0.1:{port}'
        env={name:os.environ[name] for name in ('PATH','LANG','SYSTEMROOT') if name in os.environ}
        env.update(SNAPPRICE_LOAD_DOTENV='0',SNAPPRICE_EMBEDDING='off',SNAPPRICE_DATABASE=directory.name+'/db.sqlite',SNAPPRICE_AGENT_TOKENS=json.dumps({'alpha':TOKEN_A,'beta':TOKEN_B}),SNAPPRICE_AGENT_RATE_PER_MIN='8',SNAPPRICE_RATE_PER_MIN='200')
        processes=[];transcript=[];checks={};log=(artifact/'backend-integration-server.log').open('w')
        def start():
            process=subprocess.Popen([sys.executable,'-m','gunicorn','app:app','--bind',f'127.0.0.1:{port}','--workers','1','--threads','4','--graceful-timeout','1','--no-control-socket'],cwd=project,env=env,stdout=log,stderr=subprocess.STDOUT)
            processes.append(process)
            for _ in range(100):
                try:
                    if requests.get(url+'/api/ready',timeout=1).status_code==200:return process
                except requests.RequestException:pass
                time.sleep(.05)
            self.fail('Gunicorn startup timeout')
        def stop(process):
            if process.poll() is None:
                process.terminate()
                try:process.wait(timeout=5)
                except subprocess.TimeoutExpired:process.kill();process.wait(timeout=5)
        try:
            http=start()
            headers={'Authorization':'Bearer '+TOKEN_A,'Idempotency-Key':'complete-chain'}
            first=requests.post(url+'/api/v1/decisions',json=sample(),headers=headers,timeout=5)
            self.assertEqual(first.status_code,200,first.text)
            self.assertNotIn('Set-Cookie',first.headers)
            packet=first.json()['data']
            pure=decide(sample())
            for field in ('status','recommendation','shortlist','checks','exclusions','provenance'):
                self.assertEqual(packet[field],pure[field])
            checks['pure_and_http_semantic_equal']=True
            self.assertEqual(requests.post(url+'/api/v1/decisions',json=sample(),timeout=5).status_code,401)
            other=requests.post(url+'/api/v1/decisions',json=sample(),headers={**headers,'Authorization':'Bearer '+TOKEN_B},timeout=5)
            self.assertNotEqual(other.json()['data']['decision_id'],packet['decision_id'])
            checks['bearer_no_cookie_two_clients_isolated']=True
            stop(http);http=start()
            repeated=requests.post(url+'/api/v1/decisions',json=sample(),headers=headers,timeout=5)
            self.assertEqual(repeated.json(),first.json());self.assertEqual(repeated.headers['Idempotency-Replayed'],'true')
            checks['restart_replay_exact_packet']=True
            mcp=subprocess.Popen([sys.executable,str(project/'mcp_server.py')],cwd=project,env={**env,'SNAPPRICE_BASE_URL':url,'SNAPPRICE_AGENT_TOKEN':TOKEN_A},stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=log,text=True,bufsize=1)
            processes.append(mcp)
            def send(value):
                transcript.append({'direction':'client_to_server','message':value})
                mcp.stdin.write(json.dumps(value,ensure_ascii=False)+'\n');mcp.stdin.flush()
            def receive(expected_id):
                selector=selectors.DefaultSelector();selector.register(mcp.stdout,selectors.EVENT_READ)
                try:
                    self.assertTrue(selector.select(10),'MCP response timeout')
                    line=mcp.stdout.readline();value=json.loads(line)
                    self.assertEqual(value.get('jsonrpc'),'2.0');self.assertEqual(value.get('id'),expected_id)
                    transcript.append({'direction':'server_to_client','message':value});return value
                finally:selector.close()
            send({'jsonrpc':'2.0','id':1,'method':'initialize','params':{'protocolVersion':'2025-11-25','capabilities':{},'clientInfo':{'name':'snapprice-wire-test','version':'1'}}})
            self.assertIn('result',receive(1))
            send({'jsonrpc':'2.0','method':'notifications/initialized'})
            send({'jsonrpc':'2.0','id':2,'method':'tools/list','params':{}})
            tools=receive(2)['result']['tools'];self.assertEqual({t['name'] for t in tools},{'snapprice_decide','snapprice_capabilities','snapprice_research_providers','snapprice_research_start','snapprice_research_status','snapprice_evaluate_listings'})
            self.assertEqual(next(t['inputSchema'] for t in tools if t['name']=='snapprice_evaluate_listings'),RESEARCH_SCHEMAS['snapprice_evaluate_listings'])
            self.assertTrue(all(t.get('inputSchema') and t.get('outputSchema') for t in tools))
            send({'jsonrpc':'2.0','id':3,'method':'tools/call','params':{'name':'snapprice_decide','arguments':{**sample(),'idempotency_key':'complete-chain'}}})
            result=receive(3)['result'];self.assertFalse(result.get('isError',False));self.assertEqual(result['structuredContent'],first.json())
            self.assertEqual(json.loads(result['content'][0]['text']),result['structuredContent'])
            send({'jsonrpc':'2.0','id':4,'method':'tools/call','params':{'name':'snapprice_decide','arguments':{'mode':'invalid'}}})
            error=receive(4)['result'];self.assertTrue(error['isError']);self.assertEqual(error['structuredContent']['code'],'invalid_input')
            mcp.stdin.close();mcp.wait(timeout=5)
            remaining=mcp.stdout.read();self.assertEqual(remaining,'');mcp.stdout.close()
            checks['mcp_initialize_list_call_structured_equal_error_stdout_json_only']=True
            query=sample();query.update(mode='search',query='신라면',example=False);query.pop('offers')
            absent=requests.post(url+'/api/v1/decisions',json=query,headers={'Authorization':'Bearer '+TOKEN_A},timeout=5)
            self.assertEqual(absent.status_code,503);self.assertEqual(absent.json()['code'],'provider_unavailable')
            checks['live_search_absent_503']=True
            statuses=[requests.get(url+'/api/v1/capabilities',headers={'Authorization':'Bearer '+TOKEN_B},timeout=5).status_code for _ in range(8)]
            self.assertIn(429,statuses);checks['durable_machine_quota_429']=True
        finally:
            for process in processes:stop(process)
            log.close();directory.cleanup()
            checks['all_children_stopped']=all(p.poll() is not None for p in processes)
            checks['temporary_database_removed']=not Path(directory.name).exists()
            check_socket=socket.socket();check_socket.settimeout(.2)
            checks['owned_port_closed']=check_socket.connect_ex(('127.0.0.1',port))!=0;check_socket.close()
            if os.environ.get('SNAPPRICE_TEST_EVIDENCE'):
                (artifact/'backend-stdio-transcript.json').write_text(json.dumps(transcript,ensure_ascii=False,indent=2)+'\n')
                (artifact/'backend-integration-results.json').write_text(json.dumps(checks,indent=2)+'\n')
        self.assertTrue(all(checks.values()))

if __name__=='__main__':unittest.main()
