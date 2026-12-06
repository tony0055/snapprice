"""Package F: docs pages, the /docs/compare calculator and the copyable assistant/API examples."""
import html
import json
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
from backend_test_support import setup_api  # noqa: E402
import app as app_module  # noqa: E402
from agent_contract import validate_request  # noqa: E402
from agent_engine import decide  # noqa: E402
import research_service  # noqa: E402

PAGES = ('/docs', '/docs/compare', '/docs/agents', '/docs/api')
NODE = shutil.which('node')


def article(page):
    match = re.search(r'<article class="sp-docs__article">(.*?)</article>', page, re.S)
    return match.group(1)


def visible(fragment):
    fragment = re.sub(r'<(script|style|pre)\b.*?</\1>', ' ', fragment, flags=re.S)
    return html.unescape(re.sub(r'<[^>]+>', ' ', fragment))


def code_block(page, ident):
    match = re.search(rf'<pre id="{ident}"[^>]*><code>(.*?)</code></pre>', page, re.S)
    return html.unescape(match.group(1))


def node_build(states):
    script = (
        "const D=require(process.argv[1]);const s=JSON.parse(process.argv[2]);"
        "process.stdout.write(JSON.stringify(s.map(x=>D.buildRequest(x))));"
    )
    out = subprocess.run([NODE, '-e', script, str(ROOT / 'static/js/docs.js'), json.dumps(states)],
                         capture_output=True, text=True, check=True, timeout=30)
    return json.loads(out.stdout)


class DocsPagesTest(unittest.TestCase):
    def setUp(self):
        setup_api(self, app_module)

    def get(self, path):
        response = self.client.get(path)
        self.assertEqual(response.status_code, 200, path)
        return response.get_data(as_text=True)

    def test_article_copy_has_no_middle_dot_or_stale_entries(self):
        for path in PAGES:
            with self.subTest(path=path):
                text = visible(article(self.get(path)))
                self.assertNotIn('\u00b7', text)
                self.assertNotIn('분량의', text)
        compare = self.get('/docs/compare')
        for dead in ('/api/prices', 'photo-open', 'search-form', '사진으로', '상품 검색'):
            self.assertNotIn(dead, compare)

    def test_compare_page_ships_the_working_calculator(self):
        page = self.get('/docs/compare')
        for ident in ('calc-form', 'calc-offers', 'calc-add', 'calc-submit', 'calc-result', 'calc-export',
                      'records-saved-list', 'records-history-list', 'records-clear', 'calc-import'):
            self.assertIn(f'id="{ident}"', page)
        self.assertIn('name="calc-kind" value="service"', page)
        self.assertEqual(len(re.findall(r'button--primary', article(page))), 1)
        for asset in ('js/examples.js', 'js/docs.js', 'css/docs.css'):
            self.assertIn(asset, page)
            self.assertEqual(self.client.get('/static/' + asset).status_code, 200)

    def test_legacy_entries_land_on_working_pages(self):
        response = self.client.get('/compare?run=abc_1&utm_source=x', follow_redirects=True)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.request.path, '/docs/compare')
        self.assertEqual(response.request.query_string, b'run=abc_1')
        self.assertIn('id="calc-form"', response.get_data(as_text=True))
        response = self.client.get('/agents', follow_redirects=True)
        self.assertEqual(response.request.path, '/docs/agents')
        self.assertIn('id="agent-run"', response.get_data(as_text=True))

    def test_browser_section_lists_every_install_path(self):
        page = self.get('/docs')
        self.assertIn('js/browser-detect.js', page)
        self.assertLess(page.index('js/browser-detect.js'), page.index('js/docs.js'))
        self.assertIn('data-browser-list', page)
        for browser in ('chrome', 'edge', 'whale', 'brave', 'firefox', 'safari', 'mobile'):
            self.assertIn(f'data-browser="{browser}"', page)
        for store in ('chromewebstore.google.com/detail/handlus-mcp/', 'addons.mozilla.org/firefox/addon/handlus-mcp/',
                      'apps.apple.com/app/id6837567448'):
            self.assertIn(store, page)
        text = visible(article(page))
        self.assertIn('140 이상', text)
        self.assertIn('1,500번', text)
        self.assertNotIn('공식 파트너', text)
        self.assertNotIn('제휴', text)

    def test_agent_configs_are_valid_json_with_the_right_servers(self):
        page = self.get('/docs/agents')
        http = json.loads(code_block(page, 'code-mcp-http'))['mcpServers']['snapprice']
        self.assertEqual(http['args'], ['mcp', '--backend', 'http'])
        self.assertEqual(set(http['env']), {'SNAPPRICE_BASE_URL', 'SNAPPRICE_AGENT_TOKEN'})
        both = json.loads(code_block(page, 'code-mcp-browser'))['mcpServers']
        self.assertEqual(both['handlus'], {'type': 'http', 'url': 'https://api.handlus.com/mcp'})
        self.assertEqual(both['snapprice'], http)
        local = json.loads(code_block(page, 'agent-mcp'))['mcpServers']['snapprice']
        self.assertEqual(local['args'], ['mcp'])
        request = json.loads(code_block(page, 'code-evaluate-request'))
        self.assertTrue(request['listings'] and request['listings'][0]['price_krw'] == 61900)
        json.loads(code_block(page, 'code-evaluate-response'))
        self.assertIn('snapprice_evaluate_listings', page)
        start = json.loads(code_block(page, 'code-start-args'))
        research_service.validate_request(start)

    def test_api_examples_pass_the_real_validators(self):
        page = self.get('/docs/api')
        start = json.loads(re.search(r"--data '(.*?)'", code_block(page, 'code-research-start')).group(1))
        research_service.validate_request(start)
        decision = json.loads(re.search(r"--data '(.*?)'", code_block(page, 'code-decision')).group(1))
        packet = decide(validate_request(decision))
        row = packet['shortlist'][0]
        self.assertEqual((row['packs_needed'], row['received_quantity'], row['order_total_krw']), (2, 12, 8000))
        draft = json.loads(code_block(page, 'code-draft'))['data']
        self.assertEqual(draft['offers'][0]['shipping'], {'scope': 'unknown', 'fee_krw': None})

    @unittest.skipUnless(NODE, 'node is not installed')
    def test_calculator_requests_validate_and_compute_end_to_end(self):
        draft = json.loads(code_block(self.get('/docs/api'), 'code-draft'))['data']
        manual = {
            'kind': 'product', 'name': '생수', 'quantity': '12', 'budget': '10000', 'priority': 'unit_value',
            'budgetPeriod': 'one_time', 'rules': [],
            'rows': [{'id': 'a', 'origin': 'manual', 'title': '생수 6병', 'price': '3000', 'quantity': '6',
                      'shippingScope': 'whole_order', 'shippingFee': '2000', 'seller': '', 'url': '',
                      'observedAt': None, 'requiresInput': [], 'attributes': {}}],
        }
        service = {
            'kind': 'service', 'name': '회의실', 'quantity': '1', 'budget': '', 'priority': 'balanced',
            'budgetPeriod': 'one_time',
            'rules': [{'id': 'r1', 'field': 'wheelchair_accessible', 'op': 'eq', 'value': True, 'level': 'must'}],
            'rows': [{'id': 's1', 'origin': 'manual', 'title': '도심 회의실', 'price': '50000', 'quantity': '1',
                      'shippingScope': 'unknown', 'shippingFee': '', 'seller': '', 'url': 'https://example.com/room',
                      'observedAt': None, 'requiresInput': [],
                      'attributes': {'wheelchair_accessible': 'true', 'billing_period': 'one_time', 'duration_minutes': '120'}}],
        }
        script = ("const D=require(process.argv[1]);const d=JSON.parse(process.argv[2]);"
                  "process.stdout.write(JSON.stringify(D.draftToState(d)));")
        imported = json.loads(subprocess.run([NODE, '-e', script, str(ROOT / 'static/js/docs.js'), json.dumps(draft)],
                                             capture_output=True, text=True, check=True, timeout=30).stdout)
        imported['rows'][0]['shippingScope'] = 'whole_order'
        imported['rows'][0]['shippingFee'] = '2000'
        imported['quantity'] = '12'
        built = node_build([manual, service, imported])
        for result in built:
            self.assertEqual(result['errors'], [])
            validate_request(result['request'])
        response = self.client.post('/api/decisions', json=built[0]['request'])
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        data = response.json['data']
        self.assertEqual(data['shortlist'][0]['order_total_krw'], 8000)
        self.assertTrue(data['comparison_id'])
        history = self.client.get('/api/history').json['data']
        self.assertEqual(history[0]['decision_request']['offers'][0]['title'], '생수 6병')
        saved = self.client.post('/api/saved', json={'comparison_id': data['comparison_id'], 'item_id': 'a'})
        self.assertEqual(saved.status_code, 200)
        service_packet = self.client.post('/api/decisions', json=built[1]['request']).json['data']
        self.assertEqual(service_packet['status'], 'ready')
        draft_offer = built[2]['request']['offers'][0]
        self.assertEqual(draft_offer['observed_at'], '2026-12-01T09:00:00Z')
        self.assertNotIn('affiliate', draft_offer)
        self.assertNotIn('source_ids', draft_offer)


if __name__ == '__main__':
    unittest.main()
