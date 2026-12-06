import asyncio
import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock,patch
from werkzeug.serving import make_server, WSGIRequestHandler
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
os.environ['SNAPPRICE_LOAD_DOTENV']='0'
from mcp import Client,StdioServerParameters
from mcp_server import RESEARCH_SCHEMAS,Bridge,safe_base_url
from test_agent_api import sample,TOKEN_A
import app as module

class QuietHandler(WSGIRequestHandler):
    def log(self,*args,**kwargs):pass

class MCPTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.app=module.create_app({'TESTING':True,'DATABASE':self.temp.name+'/db.sqlite','AGENT_TOKENS':{'test':TOKEN_A},'AGENT_RATE_PER_MIN':1000})
        self.server=make_server('127.0.0.1',0,self.app,threaded=True,request_handler=QuietHandler)
        self.thread=threading.Thread(target=self.server.serve_forever);self.thread.start()
        self.addCleanup(self.stop)
        self.url='http://127.0.0.1:'+str(self.server.server_port)
        self.env={'SNAPPRICE_BASE_URL':self.url,'SNAPPRICE_AGENT_TOKEN':TOKEN_A,'SNAPPRICE_LOAD_DOTENV':'0','PYTHONUNBUFFERED':'1'}
        self.parameters=StdioServerParameters(command=sys.executable,args=[str(Path(__file__).resolve().parents[1]/'mcp_server.py')],env=self.env)
    def stop(self):
        self.server.shutdown();self.thread.join(3);self.server.server_close()
        self.assertFalse(self.thread.is_alive())
    def test_real_stdio_initialize_list_and_structured_call(self):
        async def scenario():
            async with Client(self.parameters,read_timeout_seconds=15) as client:
                tools=await client.list_tools()
                self.assertEqual({tool.name for tool in tools.tools},{'snapprice_decide','snapprice_capabilities','snapprice_research_providers','snapprice_research_start','snapprice_research_status','snapprice_evaluate_listings'})
                self.assertEqual(next(tool.input_schema for tool in tools.tools if tool.name=='snapprice_evaluate_listings'),RESEARCH_SCHEMAS['snapprice_evaluate_listings'])
                self.assertTrue(all(tool.input_schema and tool.output_schema for tool in tools.tools))
                result=await client.call_tool('snapprice_decide',{**sample(),'idempotency_key':'stdio-repeat'})
                self.assertFalse(result.is_error,result)
                self.assertEqual(result.structured_content['data']['recommendation']['offer_id'],'A')
                self.assertEqual(json.loads(result.content[0].text),result.structured_content)
                replay=await client.call_tool('snapprice_decide',{**sample(),'idempotency_key':'stdio-repeat'})
                self.assertEqual(result.structured_content,replay.structured_content)
                caps=await client.call_tool('snapprice_capabilities',{})
                self.assertFalse(caps.structured_content['data']['search_verified'])
        asyncio.run(scenario())
    def test_real_stdio_errors_structured_and_redacted(self):
        async def scenario():
            async with Client(self.parameters,read_timeout_seconds=15) as client:
                bad=await client.call_tool('snapprice_decide',{'mode':'unknown'})
                self.assertTrue(bad.is_error)
                self.assertEqual(bad.structured_content['code'],'invalid_input')
                payload=sample();payload.update(mode='search',query='신라면',example=False);payload.pop('offers')
                with patch.dict(os.environ,{'NAVER_CLIENT_ID':'','NAVER_CLIENT_SECRET':''}):
                    absent=await client.call_tool('snapprice_decide',payload)
                self.assertTrue(absent.is_error)
                self.assertEqual(absent.structured_content['code'],'provider_unavailable')
                self.assertNotIn(TOKEN_A,absent.content[0].text)
            parameters=self.parameters.model_copy(update={'env':{**self.env,'SNAPPRICE_AGENT_TOKEN':''}})
            async with Client(parameters,read_timeout_seconds=15) as client:
                missing=await client.call_tool('snapprice_capabilities',{})
                self.assertTrue(missing.is_error)
                self.assertEqual(missing.structured_content['code'],'unauthorized')
        asyncio.run(scenario())
    def test_fixed_destination_and_timeout_redirect(self):
        for url in ('http://example.com','https://user:secret@example.com','https://example.com?q=x','https://example.com/#x','https://example.com/path','file:///tmp/x','http://[invalid','http://localhost:99999'):
            with self.subTest(url=url),self.assertRaises(ValueError):safe_base_url(url)
        self.assertEqual(safe_base_url('https://example.com/'),'https://example.com')
        self.assertEqual(safe_base_url('http://[::1]:5001'),'http://[::1]:5001')
        import requests
        with patch('mcp_server.requests.Session.request',side_effect=requests.Timeout('PRIVATE_TOKEN')):
            response=Bridge(self.url,TOKEN_A).call('/api/v1/capabilities')
        self.assertEqual(response['code'],'upstream_error');self.assertNotIn('PRIVATE_TOKEN',str(response))
        response=Mock();response.status_code=302;response.__enter__=Mock(return_value=response);response.__exit__=Mock(return_value=False)
        with patch('mcp_server.requests.Session.request',return_value=response) as send:
            result=Bridge(self.url,TOKEN_A).call('/api/v1/capabilities')
        self.assertEqual(result['code'],'upstream_error')
        self.assertFalse(send.call_args.kwargs['allow_redirects']);self.assertEqual(send.call_args.kwargs['timeout'],20)

if __name__=='__main__':unittest.main()
