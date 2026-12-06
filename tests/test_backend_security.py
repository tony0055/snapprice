import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ['SNAPPRICE_LOAD_DOTENV'] = '0'
import app as module

class SecurityContract(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.app = module.create_app({'TESTING': True, 'DATABASE': self.temp.name + '/state.sqlite', 'SECRET_KEY': 'test-secret-32-bytes-not-production', 'RATE_PER_MIN': 200})
        self.client = self.app.test_client()
        self.bootstrap = self.client.get('/api/bootstrap')
        self.token = self.bootstrap.json['data']['csrf_token']
        self.headers = {'X-CSRF-Token': self.token}

    def tearDown(self):
        self.temp.cleanup()

    def test_cookie_and_csrf(self):
        self.assertIn('HttpOnly', self.bootstrap.headers['Set-Cookie'])
        self.assertIn('SameSite=Lax', self.bootstrap.headers['Set-Cookie'])
        self.assertEqual(self.client.put('/api/preferences', json={'budget': 1}).status_code, 403)
        self.assertEqual(self.client.put('/api/preferences', json={'budget': 1}, headers={**self.headers, 'Origin': 'https://evil.example'}).status_code, 403)

    def test_bootstrap_reuse_is_free_and_only_new_sessions_spend_the_budget(self):
        self.app.extensions['usage_guard'].per_ip_per_day = 2  # setUp's bootstrap already spent one
        for _ in range(5):
            self.assertEqual(self.client.get('/api/bootstrap').status_code, 200)
        self.assertEqual(self.app.test_client().get('/api/bootstrap').status_code, 200)
        blocked = self.app.test_client().get('/api/bootstrap')
        self.assertEqual(blocked.status_code, 429)
        self.assertEqual(blocked.json['code'], 'rate_limited')
        self.assertEqual(self.client.get('/api/bootstrap').status_code, 200)

    def test_preferences_persist_and_isolate(self):
        response = self.client.put('/api/preferences', json={'budget': 1234}, headers=self.headers)
        self.assertEqual(response.status_code, 200)
        cookie = self.client.get_cookie('snapprice_session').value
        other = self.app.test_client()
        self.assertEqual(other.get('/api/bootstrap').json['data']['preferences']['budget'], 30000)
        reopened = module.create_app({'TESTING': True, 'DATABASE': self.temp.name + '/state.sqlite', 'SECRET_KEY': 'test-secret-32-bytes-not-production'}).test_client()
        reopened.set_cookie('snapprice_session', cookie)
        self.assertEqual(reopened.get('/api/bootstrap').json['data']['preferences']['budget'], 1234)

    def test_strict_inputs(self):
        for value in [[], None, 'text', 42]:
            r = self.client.post('/api/prices', json=value, headers=self.headers)
            self.assertEqual(r.status_code, 400)
        for value in [True, '12', -1, 10000001]:
            self.assertEqual(self.client.put('/api/preferences', json={'budget': value}, headers=self.headers).status_code, 400)

    def test_no_credential_proxy(self):
        self.assertEqual(self.client.post('/api/validate-key', json={'gemini_api_key': 'secret'}, headers=self.headers).status_code, 403)

    def test_save_requires_owned_snapshot(self):
        self.assertEqual(self.client.post('/api/saved', json={'comparison_id': 'foreign', 'item_id': 'fake', 'item': {'lprice': 1}}, headers=self.headers).status_code, 400)

    def test_server_errors_redacted(self):
        with patch.object(module.reference_service, 'search', side_effect=RuntimeError('SUPER_SECRET_KEY')):
            result = self.client.post('/api/reference', json={'query': 'test'}, headers=self.headers)
        self.assertEqual(result.status_code, 502)
        self.assertNotIn('SUPER_SECRET_KEY', result.text)

    def test_health_read_only(self):
        result = self.app.test_client().get('/api/health')
        self.assertEqual(result.status_code, 200)
        self.assertNotIn('Set-Cookie', result.headers)

class PersistenceFlows(SecurityContract):

    def demo(self, client=None, headers=None):
        response = (client or self.client).post('/api/prices', json={'demo': True, 'demo_id': 'ramen'}, headers=headers or self.headers)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json['data']

    def test_snapshot_ownership_idempotency_and_erasure(self):
        data = self.demo()
        save = {'comparison_id': data['comparison_id'], 'item_id': data['decision']['items'][0]['id']}
        first = self.client.post('/api/saved', json=save, headers=self.headers)
        self.assertEqual(first.status_code, 200, first.text)
        repeat = self.client.post('/api/saved', json=save, headers=self.headers)
        self.assertEqual(first.json['data']['id'], repeat.json['data']['id'])
        self.assertEqual(first.json['data']['item'], data['decision']['items'][0])
        other = self.app.test_client()
        token = other.get('/api/bootstrap').json['data']['csrf_token']
        self.assertEqual(other.post('/api/saved', json=save, headers={'X-CSRF-Token': token}).status_code, 404)
        self.assertEqual(other.delete('/api/saved/' + first.json['data']['id'], headers={'X-CSRF-Token': token}).status_code, 404)
        self.assertEqual(other.get('/api/saved').json['data'], [])
        self.assertEqual(len(self.client.get('/api/history').json['data']), 1)
        self.assertEqual(self.client.delete('/api/session', headers=self.headers).status_code, 200)
        self.assertEqual(self.client.get('/api/bootstrap').json['data']['saved'], [])
        with self.app.extensions['store'].connect() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM saved').fetchone()[0], 0)
            self.assertEqual(db.execute('SELECT count(*) FROM comparisons').fetchone()[0], 0)

    def test_expired_session_cannot_mutate(self):
        cookie = self.client.get_cookie('snapprice_session').value
        with self.app.extensions['store'].connect() as db:
            db.execute('UPDATE sessions SET expires=0 WHERE id=?', (cookie,))
        self.assertEqual(self.client.put('/api/preferences', json={'budget': 1}, headers=self.headers).status_code, 403)
        fresh = self.client.get('/api/bootstrap')
        self.assertNotEqual(fresh.json['data']['csrf_token'], self.token)

    def test_history_bounded_and_saved_survives_history_clear(self):
        result = self.demo()
        store = self.app.extensions['store']
        owner = self.client.get_cookie('snapprice_session').value
        self.client.post('/api/saved', json={'comparison_id': result['comparison_id'], 'item_id': result['decision']['items'][0]['id']}, headers=self.headers)
        for _ in range(55):
            store.comparison(owner, dict(result))
        self.assertEqual(len(self.client.get('/api/history').json['data']), 50)
        self.client.delete('/api/history', headers=self.headers)
        self.assertEqual(self.client.get('/api/history').json['data'], [])
        self.assertEqual(len(self.client.get('/api/saved').json['data']), 1)

    def test_bad_images_never_reach_provider(self):
        with patch.object(module.vision_service, 'identify_product') as provider:
            for value in [123, [], {}, '@@@', 'data:text/html;base64,PHNjcmlwdD4=', 'aGVsbG8=']:
                result = self.client.post('/api/scan', json={'image': value}, headers=self.headers)
                self.assertEqual(result.status_code, 400, (value, result.text))
        provider.assert_not_called()

    def test_oversized_json_and_security_headers(self):
        result = self.client.post('/api/prices', data='x' * (10 * 1024 * 1024), content_type='application/json', headers=self.headers)
        self.assertEqual(result.status_code, 413)
        self.assertEqual(result.json['code'], 'request_too_large')
        self.assertIn("script-src 'self'", result.headers['Content-Security-Policy'])
        self.assertEqual(result.headers['X-Content-Type-Options'], 'nosniff')

    def test_missing_providers_fail_not_mock(self):
        with patch.dict(os.environ, {'NAVER_CLIENT_ID': '', 'NAVER_CLIENT_SECRET': '', 'GEMINI_API_KEY': '', 'OPENROUTER_API_KEY': ''}):
            result = self.client.post('/api/prices', json={'search_keyword': '신라면'}, headers=self.headers)
        self.assertEqual(result.status_code, 503)
        self.assertEqual(self.client.get('/api/history').json['data'], [])

    def test_explicit_demo_does_not_call_paid_providers(self):
        with patch.object(module.shopping_service, 'search_products') as search, patch.object(module.jev_service, '_call_remote_jev') as remote:
            self.demo()
        search.assert_not_called()
        remote.assert_not_called()
if __name__ == '__main__':
    unittest.main()
