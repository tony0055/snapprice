import json
import os
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend_test_support import setup_api
import app as module
from storage import Store
from usage_guard import UsageGuard, client_identity

class DeploymentTests(unittest.TestCase):

    def setUp(self):
        setup_api(self, module)

    def test_production_secret_required(self):
        with self.assertRaises(RuntimeError):
            module.create_app({'PRODUCTION': True, 'SECRET_KEY': None, 'DATABASE': self._directory.name + '/p.sqlite'})

    def test_secure_cookie_in_production(self):
        app = module.create_app({'PRODUCTION': True, 'COOKIE_SECURE': True, 'SECRET_KEY': 'x' * 32, 'DATABASE': self._directory.name + '/p.sqlite'})
        self.assertIn('Secure', app.test_client().get('/api/bootstrap').headers['Set-Cookie'])

    def test_forged_forwarded_ip_ignored(self):
        with self.app.test_request_context('/', headers={'X-Forwarded-For': '1.2.3.4'}, environ_base={'REMOTE_ADDR': '127.0.0.1'}):
            self.assertEqual(client_identity(module.request), '127.0.0.1')

    def test_budget_survives_restart_and_threads(self):
        store = Store(self._directory.name + '/budget.sqlite')
        guard = UsageGuard(100, 100, 3, store=store)
        with ThreadPoolExecutor(max_workers=8) as pool:
            values = list(pool.map(lambda x: guard.check_and_consume(str(x))[0], range(10)))
        self.assertEqual(sum(values), 3)
        reopened = UsageGuard(100, 100, 3, store=Store(store.path))
        self.assertFalse(reopened.check_and_consume('next')[0])
        self.assertEqual(reopened.snapshot()['server_calls_today'], 3)

    def test_all_mutation_paths_limited(self):
        guard = self.app.extensions['usage_guard']
        guard.per_ip_per_minute = 1
        self.client.post('/api/validate-key', json={})
        response = self.client.post('/api/scan', json={})
        self.assertEqual(response.status_code, 429)
        self.assertIn('Retry-After', response.headers)

    def test_unknown_host_rejected(self):
        self.assertEqual(self.client.get('/api/health', headers={'Host': 'evil.example'}).status_code, 400)

    def test_retired_provider_does_not_use_server_credentials(self):
        with patch.object(module.shopping_service, 'search_products', return_value={'items': [], 'source': 'naver', 'is_mock': False}) as search:
            response = self.client.post('/api/prices', json={'search_keyword': '콜라'})
        self.assertEqual(response.status_code, 503)
        search.assert_not_called()

    def test_readiness(self):
        self.assertTrue(self.client.get('/api/ready').json['data']['ready'])

    def created_store_path(self, environ):
        paths = []
        def record(path, signer=None):
            paths.append(path)
            return Store(self._directory.name + '/mode.sqlite', signer)
        with patch.dict(os.environ, environ), patch.object(module, 'Store', side_effect=record):
            os.environ.pop('SNAPPRICE_DATABASE', None)
            if 'VERCEL' not in environ:
                os.environ.pop('VERCEL', None)
            app = module.create_app({'TESTING': True})
        return paths[0], app

    def test_serverless_mode_uses_tmp_and_inline_runs(self):
        path, app = self.created_store_path({'VERCEL': '1'})
        self.assertEqual(path, '/tmp/snapprice.sqlite')
        self.assertTrue(app.extensions['research_service'].inline)
        self.assertEqual(app.extensions['research_service'].registry.deadline_seconds, 45)

    def test_serverless_instances_admit_each_others_signed_sessions(self):
        # Vercel may route one page's requests to different instances, each with its own /tmp database.
        config = {'TESTING': True, 'SERVERLESS': True, 'SECRET_KEY': 's' * 40, 'RATE_PER_MIN': 1000}
        first = module.create_app({**config, 'DATABASE': self._directory.name + '/a.sqlite'}).test_client()
        second = module.create_app({**config, 'DATABASE': self._directory.name + '/b.sqlite'}).test_client()
        csrf = first.get('/api/bootstrap').json['data']['csrf_token']
        second.set_cookie(module.COOKIE, first.get_cookie(module.COOKIE).value)
        self.assertEqual(second.get('/api/research/providers').status_code, 200)
        self.assertEqual(second.delete('/api/session', headers={'X-CSRF-Token': 'wrong'}).status_code, 403)
        self.assertEqual(second.delete('/api/session', headers={'X-CSRF-Token': csrf}).status_code, 200)
        forged = module.create_app({**config, 'DATABASE': self._directory.name + '/c.sqlite'}).test_client()
        forged.set_cookie(module.COOKIE, 'unsigned-session-id')
        self.assertEqual(forged.get('/api/research/providers').status_code, 401)

    def test_container_mode_keeps_durable_path_and_background_threads(self):
        path, app = self.created_store_path({})
        self.assertEqual(Path(path), Path(module.BASE_DIR) / 'instance' / 'snapprice.sqlite')
        self.assertFalse(app.extensions['research_service'].inline)
        self.assertEqual(app.extensions['research_service'].registry.deadline_seconds, 120)

    def test_vercel_entry_serves_the_real_app(self):
        root = Path(module.BASE_DIR)
        config = json.loads((root / 'vercel.json').read_text())
        self.assertIsNone(config['framework'])
        self.assertEqual(config['routes'], [{'src': '/(.*)', 'dest': '/api/index'}])
        self.assertEqual(config['functions']['api/index.py']['maxDuration'], 60)
        self.assertEqual(config['regions'], ['icn1'])
        probe = ("import runpy, sys; ns = runpy.run_path('api/index.py'); app = ns['app']; "
                 "assert app is sys.modules['app'].app; assert app.extensions['research_service'].inline; "
                 "print(app.test_client().get('/api/health').status_code)")
        environ = {**os.environ, 'VERCEL': '1', 'SNAPPRICE_LOAD_DOTENV': '0', 'SNAPPRICE_DATABASE': self._directory.name + '/entry.sqlite'}
        result = subprocess.run([sys.executable, '-c', probe], cwd=root, env=environ, capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), '200')
if __name__ == '__main__':
    unittest.main()
