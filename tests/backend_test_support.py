"""API fixtures never read local credentials or contact paid providers."""
import os
import tempfile
from unittest.mock import patch
os.environ['SNAPPRICE_LOAD_DOTENV'] = '0'
os.environ['SNAPPRICE_EMBEDDING'] = 'off'

def setup_api(case, module):
    case._directory = tempfile.TemporaryDirectory(prefix='snapprice-test-')
    case.addCleanup(case._directory.cleanup)
    env = patch.dict(os.environ, {'NAVER_CLIENT_ID': 'fixture-id', 'NAVER_CLIENT_SECRET': 'fixture-secret', 'GEMINI_API_KEY': '', 'OPENROUTER_API_KEY': '', 'YOUTUBE_API_KEY': '', 'PEXELS_API_KEY': ''})
    env.start()
    case.addCleanup(env.stop)
    case.app = module.create_app({'TESTING': True, 'DATABASE': case._directory.name + '/test.sqlite', 'RATE_PER_MIN': 1000})
    case.client = case.app.test_client()
    case.client.environ_base['HTTP_X_CSRF_TOKEN'] = case.client.get('/api/bootstrap').json['data']['csrf_token']
    for service in (module.jev_service, module.vision_service):
        for name in ('default_openrouter_key', 'default_gemini_key'):
            if hasattr(service, name):
                mocked = patch.object(service, name, '')
                mocked.start()
                case.addCleanup(mocked.stop)
