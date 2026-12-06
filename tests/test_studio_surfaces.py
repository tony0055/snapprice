"""Package E: the studio and the public example render the agreed surfaces without touching a provider."""
import os
import re
import sys
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault('SNAPPRICE_LOAD_DOTENV', '0')
from app import create_app  # noqa: E402


class NoProviders:
    """Any provider use during a page read fails the test."""
    def __getattr__(self, name):
        raise AssertionError(f'page read touched the research registry: {name}')


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids, self.layouts, self.links, self.scripts, self.text = set(), [], [], [], []
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if 'id' in a:
            self.ids.add(a['id'])
        if tag == 'section' and 'data-layout' in a:
            self.layouts.append(a['data-layout'])
        if tag == 'a':
            self.links.append((a.get('href') or '', a.get('id')))
        if tag == 'script' and a.get('src'):
            self.scripts.append(a['src'])
        if tag in ('script', 'style'):
            self.skip += 1

    def handle_endtag(self, tag):
        if tag in ('script', 'style'):
            self.skip -= 1

    def handle_data(self, data):
        if not self.skip and data.strip():
            self.text.append(data.strip())


class StudioSurfaceTest(unittest.TestCase):
    def setUp(self):
        handle, self.db = tempfile.mkstemp(suffix='.sqlite')
        os.close(handle)
        self.app = create_app({'DATABASE': self.db, 'TESTING': True, 'RESEARCH_REGISTRY': NoProviders()})
        self.client = self.app.test_client()

    def tearDown(self):
        os.unlink(self.db)

    def page(self, path):
        response = self.client.get(path)
        self.assertEqual(response.status_code, 200, path)
        parsed = Page()
        parsed.feed(response.get_data(as_text=True))
        return response, parsed

    def test_studio_has_the_composer_connect_dialog_and_home_sections_in_order(self):
        _, page = self.page('/')
        for required in ('research-form', 'research-query', 'run-button', 'sample-link', 'settings', 'budget', 'priorities', 'mode-group',
                         'site-list', 'site-add', 'connect', 'connect-title', 'connect-close', 'connect-hint', 'connect-hint-open', 'allow-link', 'install-actions', 'other-browsers',
                         'browser-choices', 'connect-skip', 'workspace', 'run-flow', 'report', 'history', 'history-toggle', 'history-new',
                         'history-list', 'history-retry', 'toast-undo'):
            self.assertIn(required, page.ids)
        # History lives in the left drawer (dialog#history), not in the home body.
        self.assertEqual(page.layouts, ['layout.hero', 'layout.split-evidence', 'layout.chaptered-journey', 'layout.single-dominant-action'])
        text = ' '.join(page.text)
        for step in ('질문 쓰기', '내 브라우저 연결', '조사', '보고서'):
            self.assertIn(step, text)
        self.assertIn('예시 보고서 보기', text)
        self.assertNotIn('실제 조사 예시 보고서 보기', text)
        self.assertNotIn('당시 표시가', text)
        html = self.client.get('/').get_data(as_text=True)
        self.assertNotIn('id="flow-steps"', html)
        self.assertRegex(html, r'<dialog class="st-onboard" id="connect"')
        hero = html[html.index('id="research"'):html.index('id="workspace"')]
        self.assertNotIn('/examples/commute-headphones', hero)
        closing = html[html.index('id="closing"'):]
        self.assertRegex(closing, r'class="button button--secondary sp-cta st-close__alt" href="/examples/commute-headphones" id="sample-link"')
        self.assertIn(('/connect/handlus/start', 'allow-link'), page.links)
        self.assertIn(('/examples/commute-headphones', 'sample-link'), page.links)
        self.assertTrue(any(src.endswith('js/browser-detect.js') for src in page.scripts))
        self.assertFalse(any('preset.css' in src or 'app.js' in src for src in page.scripts))

    def test_visible_copy_has_no_middle_dot_or_exhaustive_or_volume_wording(self):
        for path in ('/', '/examples/commute-headphones'):
            _, page = self.page(path)
            text = ' '.join(page.text)
            self.assertNotIn('·', text, path)
            self.assertNotRegex(text, r'분량의|모든 쇼핑몰|전체 판매처|모든 판매처', path)

    def test_example_is_read_only_server_rendered_and_has_no_purchase_or_api_links(self):
        response, page = self.page('/examples/commute-headphones')
        html = response.get_data(as_text=True)
        self.assertEqual(page.layouts, ['layout.claim-then-proof-strip', 'layout.columns-compare', 'layout.sources', 'layout.single-dominant-action'])
        self.assertFalse(any('studio.js' in src for src in page.scripts))
        self.assertNotIn('/api/', html)
        hrefs = [href for href, _ in page.links]
        external = [h for h in hrefs if h.startswith('http')]
        self.assertTrue(external)
        self.assertTrue(all(h.startswith('https://www.youtube.com/watch?v=') for h in external), external)
        self.assertIn('/?draft=commute-headphones#research', hrefs)
        text = ' '.join(page.text)
        for fact in ('출퇴근용 헤드폰 조사 예시', '61,900원', '139,000원', '조사 당시 표시가', '내 질문으로 조사하기', '제외한 후보',
                     '제목과 설명에서 협찬 문구를 찾았어요.', '제목과 설명에서 광고 표기를 찾지 못했어요.', '영상 내용은 확인하지 않았어요.', '확인할 자료가 없어요'):
            self.assertIn(fact, text)
        self.assertNotIn('삭제', text)
        self.assertNotIn('이 후보로 좁히기', text)

    def test_example_citations_point_at_rendered_sources(self):
        response, page = self.page('/examples/commute-headphones')
        for href in re.findall(r'href="#(src-[^"]+)"', response.get_data(as_text=True)):
            self.assertIn(href, page.ids)

    def test_nav_keeps_two_destinations_and_every_page_reaches_the_history_drawer(self):
        for path in ('/', '/examples/commute-headphones', '/docs'):
            response, page = self.page(path)
            html = response.get_data(as_text=True)
            self.assertEqual(re.findall(r'class="button glass-bar__item sp-nav__link" href="([^"]+)"', html), ['/', '/docs'], path)
            self.assertNotIn('내 기록</a>', html, path)
            if path == '/':
                self.assertRegex(html, r'<button type="button" class="button glass-bar__item sp-hist-button" id="history-toggle" aria-controls="history"')
                self.assertNotIn('/?history=open', html)
            else:
                self.assertIn(('/?history=open', None), page.links, path)

    def test_why_shows_the_candidate_product_photo(self):
        response, _ = self.page('/')
        html = response.get_data(as_text=True)
        self.assertIn('media/snapprice/candidate-w800bt-se-600.webp', html)
        self.assertIn('alt="에디파이어 W800BT SE 헤드폰"', html)
        self.assertNotIn('commute-shelter', html)

    def test_nav_has_a_hidden_connection_pill_on_every_page(self):
        for path in ('/', '/examples/commute-headphones', '/docs'):
            response, page = self.page(path)
            self.assertIn('sp-conn', page.ids, path)
            self.assertRegex(response.get_data(as_text=True), r'<a class="sp-conn" id="sp-conn" href="/#connect" hidden>')


if __name__ == '__main__':
    unittest.main()
