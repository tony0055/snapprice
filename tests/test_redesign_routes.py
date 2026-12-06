"""Package D: shell, docs routes, legacy redirects and the public example projection."""
import hashlib
import json
import os
import re
import sys
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path

from flask import template_rendered

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault('SNAPPRICE_LOAD_DOTENV', '0')
from app import create_app  # noqa: E402

EXAMPLE = ROOT / 'examples' / 'public' / 'commute-headphones.json'
ARCHIVE = ROOT.parents[1] / '.omo/evidence/ulw/snapprice-live-studio-20261008/G001-replace-the-rejected-condition-check/a1/live-run-headphones.json'
PRESET = Path(__file__).resolve().parents[7] / 'AI-native Director System/.agents/skills/director-view/preset/pds'
DOCS = {'/docs': '쇼핑 조사 사용법', '/docs/compare': '묶음과 배송비 계산', '/docs/agents': '내 비서 연결하기', '/docs/api': 'API 사용법'}


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids, self.assets, self.sections, self.current, self.toc = set(), [], [], [], []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if 'id' in a:
            self.ids.add(a['id'])
        if tag in ('link', 'script') and (a.get('href') or a.get('src')):
            self.assets.append(a.get('href') or a.get('src'))
        if tag == 'section' and 'data-layout' in a:
            self.sections.append(a['data-layout'])
        if tag == 'a' and a.get('aria-current') == 'page':
            self.current.append(a.get('href'))
        if tag == 'a' and 'sp-docs__toc-link' in (a.get('class') or ''):
            self.toc.append(a['href'])


def parse(html):
    page = Page()
    page.feed(html)
    return page


class RedesignRoutesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.app = create_app({'TESTING': True, 'DATABASE': os.path.join(self.tmp.name, 'db.sqlite')})
        self.client = self.app.test_client()

    def tearDown(self):
        self.tmp.cleanup()

    def test_docs_pages_render_the_docs_frame(self):
        for path, title in DOCS.items():
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 200)
                html = response.get_data(as_text=True)
                page = parse(html)
                self.assertIn(f'<h1 id="top">{title}</h1>', html)
                self.assertIn('href="#main"', html)
                self.assertEqual(sorted(page.current), sorted(['/docs', path]))
                self.assertGreaterEqual(len(page.toc), 3)
                for href in page.toc:
                    self.assertIn(href[1:], page.ids, f'TOC link {href} has no target')
                self.assertTrue(page.sections)
                for before, after in zip(page.sections, page.sections[1:]):
                    self.assertNotEqual(before, after)
                self.assertNotIn('css/preset.css', html)

    def test_unknown_docs_page_is_404(self):
        self.assertEqual(self.client.get('/docs/missing').status_code, 404)

    def test_legacy_entries_redirect_with_only_safe_query(self):
        cases = {
            '/compare': '/docs/compare',
            '/compare?run=Ab_9-z&view=saved': '/docs/compare?run=Ab_9-z&view=saved',
            '/compare?run=%3Cscript%3E&utm_source=mail&next=https://evil.example': '/docs/compare',
            '/agents': '/docs/agents',
            '/agents?view=local&token=secret': '/docs/agents?view=local',
        }
        for source, target in cases.items():
            with self.subTest(source=source):
                response = self.client.get(source)
                self.assertEqual(response.status_code, 308)
                location = response.headers['Location']
                self.assertIn(location, (target, 'http://localhost' + target))

    def test_legacy_agent_anchors_land_on_the_docs_page(self):
        # Browsers carry #fragments across a redirect, so the old anchors must exist on the new page.
        page = parse(self.client.get('/docs/agents').get_data(as_text=True))
        for anchor in ('local', 'research-install-heading', 'install-heading', 'agent-workbench-heading', 'contract-heading'):
            self.assertIn(anchor, page.ids)

    def test_shell_assets_are_local_and_load(self):
        html = self.client.get('/docs').get_data(as_text=True)
        assets = parse(html).assets
        self.assertTrue(any(a.endswith('vendor/director-pds/tokens.css') for a in assets))
        self.assertTrue(any(a.endswith('css/site.css') for a in assets))
        self.assertFalse(any('fonts.css' in a for a in assets))
        for asset in assets:
            with self.subTest(asset=asset):
                self.assertTrue(asset.startswith('/static/'), asset)
                response = self.client.get(asset)
                self.assertEqual(response.status_code, 200)
                response.close()
        for font in ('/static/fonts/wanted/WantedSans-Bold.woff2', '/static/fonts/PretendardVariable.woff2'):
            response = self.client.get(font)
            self.assertEqual(response.status_code, 200)
            response.close()
        self.assertIn("font-src 'self'", self.client.get('/docs').headers['Content-Security-Policy'])

    @unittest.skipUnless(PRESET.is_dir(), 'Director preset source is not on this machine')
    def test_vendor_bundle_is_byte_identical(self):
        for name in ('tokens.css', 'layout.css', 'components.css', 'skin.css', 'liquid-glass.js', 'icons.svg', 'icons-LICENSE.txt', 'preset.json'):
            with self.subTest(name=name):
                ours = (ROOT / 'static/vendor/director-pds' / name).read_bytes()
                self.assertEqual(hashlib.sha256(ours).digest(), hashlib.sha256((PRESET / name).read_bytes()).digest())

    def test_example_projection_is_public_safe(self):
        text = EXAMPLE.read_text(encoding='utf-8')
        data = json.loads(text)
        for forbidden in ('run_id', 'owner', 'token', 'lptag', 'traceid', 'requestid', 'clickBeacon', 'thumbnail', 'link.coupang', 'ads-partners', 'i.ytimg'):
            self.assertNotIn(forbidden, text)
        urls = re.findall(r'https?://[^"\s]+', text)
        self.assertTrue(urls)
        for url in urls:
            self.assertRegex(url, r'^https://www\.youtube\.com/watch\?v=[A-Za-z0-9_-]{11}$')
        self.assertIs(data['is_example'], True)
        self.assertEqual(data['slug'], 'commute-headphones')
        shown = [s for s in data['sources'] if s['evidence_kind'] == 'shopping_listing']
        self.assertEqual(data['source_counts'], {
            'listings_shown': sum(not s.get('excluded') for s in shown),
            'listings_excluded': sum(bool(s.get('excluded')) for s in shown),
            'videos_shown': sum(s['evidence_kind'] == 'video_metadata' for s in data['sources']),
        })
        ids = {s['id'] for s in data['sources']}
        for item in data['candidates'] + data['excluded'] + data['findings']:
            self.assertLessEqual(set(item['source_ids']), ids)
        for video in (s for s in data['sources'] if s['evidence_kind'] == 'video_metadata'):
            self.assertEqual(video['watch_url'], 'https://www.youtube.com/watch?v=' + video['video_id'])
            for signal in video['metadata_signals']:
                self.assertIn(signal['quote'], video[signal['field']])

    @unittest.skipUnless(ARCHIVE.is_file(), 'archived headphones run is not on this machine')
    def test_example_values_equal_the_archive(self):
        data = json.loads(EXAMPLE.read_text(encoding='utf-8'))
        archive = json.loads(ARCHIVE.read_text(encoding='utf-8'))
        report = archive['report']
        self.assertEqual(data['question'], archive['query'])
        self.assertEqual(data['observed_at'], report['retrieved_at'])
        self.assertEqual(data['effective_budget_krw'], report['effective_budget_krw'])
        self.assertEqual(data['criteria'], report['query_plan']['criteria'])
        self.assertEqual(data['affiliate_disclosure'], report['affiliate_disclosure'])
        archived = {c['id']: c for c in report['candidates']}
        for candidate in data['candidates']:
            original = archived[candidate['id']]
            for field in ('name', 'price_krw', 'price_note', 'shipping_note', 'affiliate', 'free_shipping_claim', 'source_ids'):
                self.assertEqual(candidate[field], original[field])
            for token in candidate['short_name'].split():
                self.assertIn(token, original['name'])
        self.assertEqual(
            {(c['id'], c['price_krw']) for c in data['candidates']},
            {('coupang-1', 61900), ('coupang-8', 139000)},
        )
        rejected = {r['id']: r for r in report['rejected_candidates']}
        for item in data['excluded']:
            self.assertEqual((item['name'], item['reason']), (rejected[item['id']]['name'], rejected[item['id']]['reason']))
        sources = {s['id']: s for s in report['sources']}
        for source in data['sources']:
            original = sources[source['id']]
            for field in ('title', 'evidence_kind', 'provider', 'channel', 'published_at', 'description', 'affiliate', 'exclusion_reason'):
                if field in source:
                    self.assertEqual(source[field], original[field])
            if 'watch_url' in source:
                self.assertEqual(source['watch_url'], original['url'])
        quoted = next(f for f in data['findings'] if f['kind'] == 'title_span')
        self.assertIn(quoted['quote'], archived[quoted['source_ids'][0]]['name'])

    def test_studio_receives_the_same_example_object(self):
        seen = []
        def record(sender, template, context, **extra):
            seen.append((template.name, context.get('example_report')))
        with template_rendered.connected_to(record, self.app):
            self.assertEqual(self.client.get('/').status_code, 200)
        self.assertEqual(seen[0][0], 'studio.html')
        self.assertEqual(seen[0][1], json.loads(EXAMPLE.read_text(encoding='utf-8')))


if __name__ == '__main__':
    unittest.main()
