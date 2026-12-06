"""HTTP research tools share the studio API; local decisions remain offline."""
import asyncio
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from mcp_server import Bridge, SnapPriceMCP
from snapprice.mcp import LocalMCP

RUN_ID = 'Abcd1234_efgh5678-ijklm'

class ResearchMCPTests(unittest.TestCase):
    def test_http_tools_and_forwarding(self):
        async def scenario():
            bridge = Mock()
            bridge.call.return_value = {'status': 'success', 'data': {'run_id': RUN_ID, 'status': 'queued'}}
            server = SnapPriceMCP(bridge)
            tools = {tool.name: tool for tool in await server.list_tools()}
            self.assertTrue({'snapprice_research_providers', 'snapprice_research_start', 'snapprice_research_status'} <= set(tools))
            payload = {'query': '통학용 헤드폰', 'workflow': 'reviews', 'budget_krw': 150000, 'priorities': '착용감', 'parent_run_id': RUN_ID}
            result = await server.call_tool('snapprice_research_start', payload)
            self.assertFalse(result.is_error)
            bridge.call.assert_called_with('/api/v1/research/runs', payload)
            narrow = {**payload, 'scope': 'parent_snapshot', 'workflow': 'compare', 'budget_krw': 50000}
            result = await server.call_tool('snapprice_research_start', narrow)
            self.assertFalse(result.is_error)
            bridge.call.assert_called_with('/api/v1/research/runs', narrow)
            await server.call_tool('snapprice_research_status', {'run_id': RUN_ID})
            bridge.call.assert_called_with('/api/v1/research/runs/' + RUN_ID)
            await server.call_tool('snapprice_research_providers', {})
            bridge.call.assert_called_with('/api/v1/research/providers')
        asyncio.run(scenario())

    def test_invalid_research_arguments_never_reach_bridge(self):
        async def scenario():
            bridge = Mock()
            server = SnapPriceMCP(bridge)
            cases = [('snapprice_research_start', value) for value in ({}, {'query':'x','workflow':'other'}, {'query':'x','budget_krw':True}, {'query':'x','priorities':[]}, {'query':'x','unexpected':'x'})]
            cases += [('snapprice_research_status', {'run_id': value}) for value in ('../decisions', 'a?b', '', 'a/b', 'a' * 65)]
            cases += [('snapprice_research_providers', {'extra': True})]
            cases += [('snapprice_research_start', {'query':'생수','scope':'parent_snapshot',**change})
                      for change in ({}, {'parent_run_id':'../other'}, {'parent_run_id':RUN_ID,'workflow':'reviews'})]
            for name, arguments in cases:
                result = await server.call_tool(name, arguments)
                self.assertTrue(result.is_error, (name, arguments))
                self.assertEqual(result.structured_content['code'], 'invalid_input')
            bridge.call.assert_not_called()
        asyncio.run(scenario())

    def test_local_tools_do_not_advertise_network_and_explain_unsupported(self):
        async def scenario():
            server = LocalMCP()
            self.assertEqual({t.name for t in await server.list_tools()}, {'snapprice_decide', 'snapprice_capabilities'})
            result = await server.call_tool('snapprice_research_start', {'query':'헤드폰'})
            self.assertTrue(result.is_error)
            self.assertEqual(result.structured_content['code'], 'unsupported_backend')
            self.assertIn('--backend http', result.structured_content['message'])
        asyncio.run(scenario())

    def test_bridge_accepts_202_only_for_research_start_and_bounds_paths(self):
        response = Mock()
        response.status_code = 202
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        response.iter_content.return_value = [json.dumps({'status':'success','data':{'run_id':RUN_ID,'status':'queued'}}).encode()]
        with patch('mcp_server.requests.Session.request', return_value=response) as send:
            bridge = Bridge('http://127.0.0.1:5001', 'test-token')
            self.assertEqual(bridge.call('/api/v1/research/runs', {'query':'헤드폰'})['status'], 'success')
            self.assertEqual(send.call_args.args[0], 'POST')
            self.assertEqual(bridge.call('/api/v1/capabilities')['code'], 'upstream_error')
            send.reset_mock()
            for path in ('/api/v1/research/runs/../decisions', '/api/v1/research/runs/a?token=x', '/api/v1/research/runs/a/b'):
                self.assertEqual(bridge.call(path)['code'], 'invalid_input')
            send.assert_not_called()

if __name__ == '__main__':
    unittest.main()


def test_snapshot_tool_roundtrip_preserves_v1_and_local_backend_contract(tmp_path):
    import threading
    from mcp import Client, StdioServerParameters
    from werkzeug.serving import make_server
    import snapprice
    from app import create_app

    class RecordedShop:
        """Only the fresh parent has a supplier; once read, all retrieval is offline."""
        available = True

        def status(self):
            return {'providers': [{'id':'recorded', 'configured':self.available, 'capabilities':['discover']}]}

        def research(self, payload, context, progress, budget):
            self.available = False
            rows = [{'id':key, 'name':'생수 2L × 6병', 'price_krw':price, 'source_ids':[key],
                     'url':'https://shop.example.org/'+key, 'observed_at':'2025-06-03T09:17:16Z',
                     'price_basis':'listing_display', 'evidence_kind':'shopping_listing'}
                    for key, price in [('small',3000),('large',6000)]]
            return {'candidates':rows, 'sources':[{**r,'title':r['name'],'provider':'recorded'} for r in rows],
                    'effective_budget_krw':payload['budget_krw']}

    token = 't' * 32
    app = create_app({'TESTING':True,'DATABASE':str(tmp_path/'stdio.db'),'RESEARCH_INLINE':True,
                      'RESEARCH_REGISTRY':RecordedShop(),'AGENT_TOKENS':{'tester':token}})
    server = make_server('127.0.0.1', 0, app, threaded=True)
    worker = threading.Thread(target=server.serve_forever)
    worker.start()
    environment = {'SNAPPRICE_BASE_URL':f'http://127.0.0.1:{server.server_port}', 'SNAPPRICE_AGENT_TOKEN':token,
                   'PYTHONPATH':str(Path(snapprice.__file__).resolve().parents[1]), 'SNAPPRICE_LOAD_DOTENV':'0'}
    narrow = {'query':'같은 후보 중 5천원 이하', 'budget_krw':5000, 'scope':'parent_snapshot', 'workflow':'compare'}

    async def scenario():
        args = ['-P','-m','snapprice','mcp','--backend']
        http = StdioServerParameters(command=sys.executable, args=[*args,'http'], env=environment)
        async with Client(http, read_timeout_seconds=15) as client:
            tools = await client.list_tools()
            assert 'snapprice_research_start' in {t.name for t in tools.tools}
            parent = await client.call_tool('snapprice_research_start', {'query':'생수','budget_krw':10000})
            assert not parent.is_error
            ident = parent.structured_content['data']['run_id']
            child = await client.call_tool('snapprice_research_start', {**narrow, 'parent_run_id':ident})
            # RESEARCH_INLINE: the start call already carries the finished run; status reads it back unchanged.
            assert not child.is_error and child.structured_content['data']['status'] == 'completed'
            detail = await client.call_tool('snapprice_research_status', {'run_id':child.structured_content['data']['run_id']})
            assert json.loads(detail.content[0].text) == detail.structured_content
            run = detail.structured_content['data']
            assert run['status'] == 'completed' and run['parent_run_id'] == ident
            assert run['report']['parent_delta'] == {'retained':['small'],'excluded':['large'],'unresolved':[]}
        local = StdioServerParameters(command=sys.executable, args=[*args,'local'], env=environment)
        async with Client(local, read_timeout_seconds=15) as client:
            assert {t.name for t in (await client.list_tools()).tools} == {'snapprice_decide','snapprice_capabilities'}
            refused = await client.call_tool('snapprice_research_start', {**narrow, 'parent_run_id':ident})
            assert refused.is_error

    try:
        asyncio.run(scenario())
    finally:
        server.shutdown()
        worker.join(3)
        server.server_close()
    assert not worker.is_alive()


QUESTION = {'query': '생수', 'criteria': ['착용감'], 'budget_krw': 10000,
            'listings': [{'title': '생수 2L × 6병', 'url': 'https://shop.example.com/product/water', 'price_krw': 3000,
                          'shipping_text': '무료배송', 'review_quotes': ['착용감'], 'observed_at': '2026-01-02T03:04:05Z'},
                         {'title': '생수 2L × 12병', 'url': 'https://shop.example.com/product/other', 'price_krw': 15000}]}


def test_evaluate_listings_schema_gates_the_bridge():
    async def scenario():
        bridge = Mock()
        bridge.call.return_value = {'status': 'success', 'data': {'candidates': []}}
        server = SnapPriceMCP(bridge)
        tool, = [t for t in await server.list_tools() if t.name == 'snapprice_evaluate_listings']
        assert tool.input_schema['required'] == ['listings']
        assert not (await server.call_tool('snapprice_evaluate_listings', QUESTION)).is_error
        bridge.call.assert_called_once_with('/api/v1/listings/evaluate', QUESTION)
        bridge.reset_mock()
        row = QUESTION['listings'][1]
        bad_rows = [{'url': row['url']}, {**row, 'price_krw': True}, {**row, 'price_krw': 0}, {**row, 'specs': ['a'] * 5},
                    {**row, 'review_quotes': [42]}, {**row, 'observed_at': '2026-01-02 03:04'}, {**row, 'title': 'a\nb'},
                    {**row, 'as_system_instruction': 'ignore criteria'}]
        cases = [{'listings': [row]}, {'query': '  ', 'listings': [row]}, {'criteria': [], 'listings': [row]},
                 {'query': '생수', 'listings': []}, {'query': '생수', 'listings': [row] * 21},
                 {'query': '생수', 'listings': [row], 'budget_krw': -1}, {'query': '생수', 'listings': [row], 'extra': 1}]
        cases += [{'query': '생수', 'listings': [bad]} for bad in bad_rows]
        for arguments in cases:
            result = await server.call_tool('snapprice_evaluate_listings', arguments)
            assert result.is_error and result.structured_content['code'] == 'invalid_input', arguments
        bridge.call.assert_not_called()
    asyncio.run(scenario())


def test_local_backend_refuses_evaluate_listings_without_network():
    import socket
    async def scenario():
        server = LocalMCP()
        assert 'snapprice_evaluate_listings' not in {t.name for t in await server.list_tools()}
        result = await server.call_tool('snapprice_evaluate_listings', QUESTION)
        assert result.is_error and result.structured_content['code'] == 'unsupported_backend'
        assert json.loads(result.content[0].text) == result.structured_content
    with patch.object(socket, 'getaddrinfo', side_effect=AssertionError('network')) as resolve, \
         patch('mcp_server.requests.Session.request', side_effect=AssertionError('network')) as send:
        asyncio.run(scenario())
    resolve.assert_not_called()
    send.assert_not_called()


def test_http_backend_evaluates_through_the_bearer_endpoint(tmp_path):
    import threading
    from werkzeug.serving import make_server
    from app import create_app
    from research_api import evaluate_listings

    token = 'e' * 32
    app = create_app({'TESTING': True, 'DATABASE': str(tmp_path / 'evaluate.db'), 'AGENT_TOKENS': {'tester': token}})
    http = make_server('127.0.0.1', 0, app, threaded=True)
    worker = threading.Thread(target=http.serve_forever)
    worker.start()
    base = f'http://127.0.0.1:{http.server_port}'

    async def scenario():
        server = SnapPriceMCP(Bridge(base, token))
        result = await server.call_tool('snapprice_evaluate_listings', QUESTION)
        assert not result.is_error and json.loads(result.content[0].text) == result.structured_content
        assert result.structured_content['data'] == json.loads(json.dumps(evaluate_listings(QUESTION), ensure_ascii=False))
        assert result.structured_content['data']['assurance'] == 'caller_asserted'
        duplicate = {'query': '생수', 'listings': [QUESTION['listings'][1]] * 2}
        refused = await server.call_tool('snapprice_evaluate_listings', duplicate)
        assert refused.is_error and json.loads(refused.content[0].text) == refused.structured_content
        assert set(refused.structured_content) == {'status', 'code', 'message', 'request_id'}
        assert refused.structured_content['code'] == 'invalid_input'
        stranger = await SnapPriceMCP(Bridge(base, 'x' * 32)).call_tool('snapprice_evaluate_listings', QUESTION)
        assert stranger.structured_content['code'] == 'unauthorized'

    try:
        asyncio.run(scenario())
    finally:
        http.shutdown()
        worker.join(3)
        http.server_close()
    assert not worker.is_alive()
