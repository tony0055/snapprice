"""SnapPrice HTTP boundary: anonymous ownership, CSRF, bounded input and durable state."""
import base64
import io
import json
import os
import re
import secrets
import sys
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode
from flask import Flask, abort, g, jsonify, redirect, render_template, request
from werkzeug.exceptions import HTTPException
from werkzeug.middleware.proxy_fix import ProxyFix
from dotenv import load_dotenv
from PIL import Image
BASE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE_DIR))
if os.getenv('SNAPPRICE_LOAD_DOTENV', '1') == '1':
    load_dotenv(BASE_DIR / '.env')
os.environ.setdefault('SNAPPRICE_EMBEDDING', 'off')
from vision_service import VisionService
from shopping_service import ShoppingService
from jev_service import JevService
from embedding_service import EmbeddingService
from reference_service import ReferenceService
from reference_ranker import ReferenceRanker
from storage import SessionSigner, Store
from usage_guard import UsageGuard, client_identity
vision_service = VisionService()
shopping_service = ShoppingService(sources='naver')
jev_service = JevService()
embedding_service = EmbeddingService()
reference_service = ReferenceService()
reference_ranker = ReferenceRanker(embedding_service)
COOKIE = 'snapprice_session'
KEYS = {'gemini_api_key': 'GEMINI_API_KEY',
    'openrouter_api_key': 'OPENROUTER_API_KEY',
    'naver_client_id': 'NAVER_CLIENT_ID',
    'naver_client_secret': 'NAVER_CLIENT_SECRET',
    'youtube_api_key': 'YOUTUBE_API_KEY',
    'pexels_api_key': 'PEXELS_API_KEY'}
KEY_HEADERS = {'X-Gemini-Key', 'X-OpenRouter-Key', 'X-Naver-Id', 'X-Naver-Secret', 'X-YouTube-Key', 'X-Pexels-Key'}

EXAMPLE_PATH = BASE_DIR / 'examples' / 'public' / 'commute-headphones.json'
DOCS_PAGES = {'': 'docs/index.html', 'compare': 'docs/compare.html', 'agents': 'docs/agents.html', 'api': 'docs/api.html'}
# Old entry points keep working: same-origin 308 to the canonical docs page with only known, well-formed query values.
LEGACY_REDIRECTS = {'/compare': '/docs/compare', '/agents': '/docs/agents'}
SAFE_QUERY_KEYS = ('run', 'view')
SAFE_QUERY_VALUE = re.compile(r'[A-Za-z0-9_-]{1,64}')


def load_example():
    with EXAMPLE_PATH.open(encoding='utf-8') as handle:
        example = json.load(handle)
    if example.get('slug') != 'commute-headphones' or example.get('is_example') is not True:
        raise RuntimeError('examples/public/commute-headphones.json is not the public example projection')
    return example


def safe_query(args):
    kept = [(key, args.get(key)) for key in SAFE_QUERY_KEYS if SAFE_QUERY_VALUE.fullmatch(args.get(key) or '')]
    return '?' + urlencode(kept) if kept else ''


class InputError(Exception):
    pass

def text(data, key, default='', maximum=240):
    value = data.get(key, default)
    if not isinstance(value, str) or len(value) > maximum or any((ord(c) < 32 for c in value)):
        raise InputError('문자열 입력의 형식 또는 길이를 확인해주세요.')
    return value.strip()

def decode_base64_image(raw):
    if not isinstance(raw, str) or not raw or len(raw) > 8 * 1024 * 1024:
        raise InputError('8MB 이하의 이미지가 필요합니다.')
    mime = None
    if raw.startswith('data:'):
        header, sep, raw = raw.partition(',')
        if header not in ('data:image/jpeg;base64', 'data:image/png;base64', 'data:image/webp;base64') or not sep:
            raise InputError('JPEG, PNG, WebP 이미지만 지원합니다.')
        mime = header.split(';')[0][5:]
    try:
        content = base64.b64decode(raw, validate=True)
        if not content or len(content) > 6 * 1024 * 1024:
            raise ValueError()
        with Image.open(io.BytesIO(content)) as picture:
            if picture.format not in ('JPEG', 'PNG', 'WEBP') or picture.width * picture.height > 16000000 or picture.width < 1 or (picture.height < 1):
                raise ValueError()
            if mime and Image.MIME.get(picture.format) != mime:
                raise ValueError()
            picture.verify()
        return content
    except Exception:
        raise InputError('읽을 수 있는 JPEG, PNG, WebP 이미지를 선택해주세요.') from None

def create_app(config=None):
    app = Flask(__name__, template_folder=str(BASE_DIR / 'templates'), static_folder=str(BASE_DIR / 'static'))
    production = os.getenv('SNAPPRICE_ENV', 'development') == 'production'
    # Vercel sets VERCEL=1. A serverless instance has no durable disk and runs nothing after the response,
    # so state defaults to /tmp and a research run finishes inside its POST, under the function's maxDuration.
    serverless = bool(os.getenv('VERCEL'))
    app.config.update(MAX_CONTENT_LENGTH=9 * 1024 * 1024,
        DATABASE=os.getenv('SNAPPRICE_DATABASE',
            '/tmp/snapprice.sqlite' if serverless else str(BASE_DIR / 'instance' / 'snapprice.sqlite')),
        RESEARCH_INLINE=serverless,
        SERVERLESS=serverless,
        RESEARCH_DEADLINE_SECONDS=45 if serverless else 120,
        SECRET_KEY=os.getenv('SNAPPRICE_SECRET_KEY'),
        COOKIE_SECURE=production,
        SESSION_TTL=30 * 86400,
        RATE_PER_MIN=int(os.getenv('SNAPPRICE_RATE_PER_MIN',
                '20')),
        PRODUCTION=production)
    if config:
        app.config.update(config)
    if app.config['PRODUCTION']:
        app.config['COOKIE_SECURE'] = True
    if app.config['PRODUCTION'] and (not app.config['SECRET_KEY'] or len(app.config['SECRET_KEY']) < 32):
        raise RuntimeError('Production requires SNAPPRICE_SECRET_KEY with at least 32 characters')
    if not app.config['SECRET_KEY']:
        app.config['SECRET_KEY'] = secrets.token_urlsafe(32)
    allowed_hosts = os.getenv('SNAPPRICE_ALLOWED_HOSTS', 'localhost,127.0.0.1').split(',')
    app.config['TRUSTED_HOSTS'] = [h.strip() for h in allowed_hosts if h.strip()]
    hops = int(os.getenv('SNAPPRICE_TRUSTED_PROXY_HOPS', '0'))
    if hops < 0 or hops > 3:
        raise RuntimeError('Invalid trusted proxy hop count')
    if hops:
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=hops, x_proto=hops, x_host=0, x_port=0, x_prefix=0)
    example_report = load_example()
    # Serverless instances share no database, so sessions are signed and any instance can admit them.
    store = Store(app.config['DATABASE'], SessionSigner(app.config['SECRET_KEY']) if app.config['SERVERLESS'] else None)
    guard = UsageGuard(per_ip_per_minute=app.config['RATE_PER_MIN'], store=store)
    app.extensions.update(store=store, usage_guard=guard)

    def ok(value):
        return jsonify(status='success', data=value)

    def error(code, message, status):
        return (jsonify(status='error', code=code, message=message, request_id=g.get('request_id', '')), status)

    def key(name):
        return os.getenv(KEYS[name], '').strip()

    def capabilities():
        sources = reference_service.available_sources(youtube_key=key('youtube_api_key'), pexels_key=key('pexels_api_key'))
        return {'shopping': False, 'shopping_status': 'retired',
            'vision': bool(key('gemini_api_key') or key('openrouter_api_key')),
            'reference': bool(sources['active']),
            'demo': True}

    def body():
        if not request.is_json:
            raise InputError('JSON 객체를 보내주세요.')
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            raise InputError('JSON 객체를 보내주세요.')
        if any((k in data for k in KEYS)) or any((h in request.headers for h in KEY_HEADERS)):
            raise PermissionError('key proxy disabled')
        return data

    def owner():
        return g.session['id']

    def context(data):
        return {k: text(data, k) for k in ('product_name', 'search_keyword', 'brand', 'category')}

    @app.before_request
    def protect():
        g.request_id = secrets.token_hex(8)
        if request.path.startswith('/api/v1/'):
            return app.extensions['agent_authenticate']()
        if not request.path.startswith('/api/') or request.path in ('/api/health', '/api/ready'):
            return
        if request.method in ('POST', 'PUT', 'DELETE', 'PATCH'):
            allowed, message, retry = guard.check_and_consume(client_identity(request), paid=False)
            if not allowed:
                response, status = error('rate_limited', message, 429)
                response.headers['Retry-After'] = str(retry)
                return (response, status)
            if request.headers.get('Sec-Fetch-Site') == 'cross-site':
                return error('csrf', '같은 사이트에서 다시 시도해주세요.', 403)
            origin = request.headers.get('Origin')
            if origin and origin != request.host_url.rstrip('/'):
                return error('csrf', '같은 사이트에서 다시 시도해주세요.', 403)
            g.session, _ = store.session(request.cookies.get(COOKIE), app.config['SESSION_TTL'])
            if not g.session or not secrets.compare_digest(request.headers.get('X-CSRF-Token', '').encode(), g.session['csrf'].encode()):
                return error('csrf', '세션을 새로 불러온 뒤 다시 시도해주세요.', 403)
        else:
            # Reading or reusing a live session is free; only creating a new session spends the bootstrap budget,
            # so reloading the page never locks a visitor (or everyone behind one shared address) out for the day.
            g.session, g.new_session = store.session(request.cookies.get(COOKIE), app.config['SESSION_TTL'])
            if not g.session and request.path == '/api/bootstrap':
                allowed, message, retry = guard.check_and_consume('bootstrap:' + client_identity(request), paid=False)
                if not allowed:
                    response, status = error('rate_limited', message, 429)
                    response.headers['Retry-After'] = str(retry)
                    return (response, status)
                g.session, g.new_session = store.session(request.cookies.get(COOKIE), app.config['SESSION_TTL'], create=True)
            if not g.session:
                return error('session_required', '먼저 앱을 새로 불러와주세요.', 401)

    @app.after_request
    def headers(response):
        response.headers.update({'X-Content-Type-Options': 'nosniff',
                'X-Frame-Options': 'DENY',
                'Referrer-Policy': 'strict-origin-when-cross-origin',
                'Permissions-Policy': 'camera=(self), microphone=(), geolocation=()',
                'Content-Security-Policy': "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' https: data: blob:; font-src 'self'; connect-src 'self'; media-src 'self' blob:; object-src 'none'; base-uri 'self'; frame-ancestors 'none'; form-action 'self'",
                'X-Request-ID': g.get('request_id',
                    '')})
        if app.config['COOKIE_SECURE']:
            response.headers['Strict-Transport-Security'] = 'max-age=31536000'
        if request.path.startswith('/api/'):
            response.headers['Cache-Control'] = 'no-store'
        if g.get('new_session'):
            response.set_cookie(COOKIE,
                g.session['id'],
                httponly=True,
                secure=app.config['COOKIE_SECURE'],
                samesite='Lax',
                max_age=app.config['SESSION_TTL'],
                path='/')
        return response

    @app.errorhandler(Exception)
    def failures(exc):
        if isinstance(exc, InputError):
            return error('invalid_input', str(exc), 400)
        if isinstance(exc, PermissionError):
            return error('byok_disabled', '공개 서비스에서는 개인 API 키를 받지 않습니다.', 403)
        if isinstance(exc, OverflowError):
            return error('capacity', '저장 한도에 도달했습니다. 기존 항목을 정리해주세요.', 429)
        if isinstance(exc, HTTPException):
            return error('request_too_large' if exc.code == 413 else 'http_error', '요청 크기 또는 주소를 확인해주세요.', exc.code)
        app.logger.warning('request_failed id=%s type=%s', g.get('request_id'), type(exc).__name__)
        return error('upstream_error', '요청을 처리하지 못했습니다. 잠시 후 다시 시도해주세요.', 502)

    def provider_budget():
        allowed, message, retry = guard.check_and_consume('provider:' + client_identity(request), paid=True)
        if not allowed:
            response, status = error('rate_limited', message, 429)
            response.headers['Retry-After'] = str(retry)
            return (response, status)

    @app.get('/')
    def index():
        return render_template('studio.html', nav='studio', example_report=example_report)

    @app.get('/examples/commute-headphones')
    def example():
        return render_template('example_report.html', nav='studio', example_report=example_report)

    @app.get('/docs')
    @app.get('/docs/<page>')
    def docs(page=''):
        template = DOCS_PAGES.get(page)
        if template is None:
            abort(404)
        return render_template(template, nav='docs')

    @app.get('/compare')
    @app.get('/agents')
    def legacy_entry():
        return redirect(LEGACY_REDIRECTS[request.path] + safe_query(request.args), code=308)

    @app.get('/api/health')
    def health():
        return jsonify(status='ok', service='SnapPrice', version='5.0.0', capabilities=capabilities())

    @app.get('/api/ready')
    def ready():
        try:
            with store.connect() as db:
                db.execute('SELECT 1 FROM sessions LIMIT 1').fetchone()
        except sqlite3.Error:
            return error('storage_unavailable', '저장소를 확인하고 있습니다.', 503)
        return ok({'ready': True, 'database': True, 'capabilities': capabilities()})

    @app.get('/api/bootstrap')
    def bootstrap():
        return ok({'csrf_token': g.session['csrf'],
                'preferences': store.preferences(owner()),
                'saved': store.saved(owner()),
                'history': store.history(owner()),
                'capabilities': capabilities()})

    @app.put('/api/preferences')
    def preferences():
        data = body()
        if set(data) - {'budget', 'quantity', 'priority', 'kind', 'budget_period', 'rules'}:
            raise InputError('지원하지 않는 구매 기준입니다.')
        for name, low, high in [('budget', 0, 10000000), ('quantity', 1, 100)]:
            if name in data and (type(data[name]) is not int or not low <= data[name] <= high):
                raise InputError('예산 또는 수량 범위를 확인해주세요.')
        if 'priority' in data and data['priority'] not in ('balanced', 'lowest_total', 'unit_value'):
            raise InputError('구매 우선순위를 확인해주세요.')
        if any(field in data for field in ('kind', 'budget_period', 'rules')):
            from agent_contract import validate_request, AgentError
            merged={**store.preferences(owner()), **data}
            probe={'mode':'supplied','target':{'kind':merged.get('kind','product'),'name':'조건 검증'},
                   'constraints':{'quantity':merged['quantity'],'budget_krw':merged['budget'],
                    'priority':merged['priority'],'budget_period':merged.get('budget_period','one_time'),
                    'rules':merged.get('rules',[])},
                   'offers':[{'offer_id':'validation','title':'조건 검증','price_krw':1,'quantity':1,
                              'shipping':{'fee_krw':0,'scope':'whole_order'}}]}
            try:
                checked=validate_request(probe)
            except AgentError as exc:
                return error(exc.code, exc.message, exc.status)
            data.update(kind=checked['target']['kind'],budget_period=checked['constraints']['budget_period'],rules=checked['constraints']['rules'])
        return ok(store.preferences(owner(), data))

    @app.get('/api/saved')
    def saved():
        return ok(store.saved(owner()))

    @app.post('/api/saved')
    def save():
        data = body()
        if set(data) - {'comparison_id', 'item_id', 'note'}:
            raise InputError('비교 결과의 항목 ID만 저장할 수 있습니다.')
        try:
            value = store.save(owner(), text(data, 'comparison_id', maximum=100), text(data, 'item_id', maximum=100), text(data, 'note', maximum=500))
        except KeyError:
            return error('not_found', '이 세션의 비교 결과를 찾지 못했습니다.', 404)
        return ok(value)

    @app.delete('/api/saved/<ident>')
    def delete_saved(ident):
        if not store.delete(owner(), 'saved', ident):
            return error('not_found', '저장 항목을 찾지 못했습니다.', 404)
        return ok({'deleted': True})

    @app.get('/api/history')
    def history():
        return ok(store.history(owner()))

    @app.delete('/api/history')
    def delete_history():
        store.delete(owner(), 'comparisons')
        return ok({'deleted': True})

    @app.delete('/api/session')
    def delete_session():
        app.extensions['research_store'].delete_owner('web:'+owner())
        store.delete(owner(), 'sessions')
        response = ok({'deleted': True})
        response.delete_cookie(COOKIE, path='/', httponly=True, samesite='Lax', secure=app.config['COOKIE_SECURE'])
        return response

    @app.post('/api/validate-key')
    @app.post('/api/validate-naver-key')
    def disabled_key_validation():
        return error('byok_disabled', '공개 서비스에서는 개인 API 키를 받지 않습니다.', 403)

    @app.post('/api/scan')
    def scan():
        data = body()
        raw = data.get('image')
        decode_base64_image(raw)
        if not capabilities()['vision']:
            return error('provider_unavailable', '상품 사진 인식이 설정되지 않았습니다. 상품명을 입력해주세요.', 503)
        limited = provider_budget()
        if limited:
            return limited
        return ok(vision_service.identify_product(raw, openrouter_key=key('openrouter_api_key'), gemini_key=key('gemini_api_key')))

    @app.post('/api/prices')
    def prices():
        from decision_service import build_decision
        from sample_data import get_sample
        data = body()
        if 'demo' in data and type(data['demo']) is not bool:
            raise InputError('예시 모드를 확인해주세요.')
        demo = data.get('demo', False)
        target = context(data)
        query = target['search_keyword'] or f'{target['brand']} {target['product_name']}'.strip()
        if demo:
            demo_id = text(data, 'demo_id', 'ramen', 30)
            if demo_id not in ('ramen', 'sunscreen', 'headphones'):
                raise InputError('예시 상품을 확인해주세요.')
            sample = get_sample(demo_id)
            target = sample['target_info']
            query = sample['query']
            result = {'items': sample['raw_items'], 'source': 'example', 'is_mock': False}
        else:
            if not query:
                raise InputError('상품명 또는 검색어가 필요합니다.')
            if not capabilities()['shopping']:
                return error('provider_unavailable', '이전 상품 검색 API가 종료됐습니다. 새 조사 화면에서 상품을 찾아주세요.', 503)
            limited = provider_budget()
            if limited:
                return limited
            result = shopping_service.search_products(query=query,
                display=30,
                sort='asc',
                naver_client_id=key('naver_client_id'),
                naver_client_secret=key('naver_client_secret'))
            if result.get('source_status') in ('unconfigured', 'error'):
                return error('provider_unavailable', '가격 제공자가 응답하지 않았습니다. 잠시 후 다시 시도해주세요.', 503)
            if result.get('is_mock'):
                return error('provider_unavailable', '실시간 가격을 가져오지 못했습니다.', 503)
        ranking = jev_service.filter_and_rank_products(target_info=target,
            raw_items=result.get('items',
                []),
            openrouter_key='' if demo else key('openrouter_api_key'))
        decision = build_decision(ranking, store.preferences(owner()))
        best = ranking.get('best_deal') or {}
        offers = []
        if not demo and best.get('link_kind') == 'compare':
            pcode = shopping_service.extract_pcode(best.get('link', ''))
            if pcode:
                try:
                    offers = shopping_service.fetch_offers(pcode, limit=10)
                except Exception:
                    offers = []
        payload = {**ranking,
            'best_offers': offers,
            'best_offer': offers[0] if offers else None,
            'shopping_source': result.get('source',
                'naver'),
            'is_mock_shopping': False,
            'query': query,
            'checked_at': datetime.fromtimestamp(result.get('collected_at') or datetime.now(timezone.utc).timestamp(),
                timezone.utc).isoformat(),
            'is_demo': demo,
            'demo_id': demo_id if demo else None,
            'decision': decision,
            'source_status': {'source': result.get('source',
                    'naver'),
                'is_demo': demo,
                'configured': capabilities()['shopping'],
                'status': result.get('source_status',
                    'example' if demo else 'ok'),
                'cache_hit': result.get('cache_hit',
                    False)}}
        return ok(store.comparison(owner(), payload))

    @app.post('/api/recommend')
    def recommend():
        data = body()
        target = context(data)
        query = jev_service.derive_generic_query(target)
        if not query:
            raise InputError('상품명 또는 분류가 필요합니다.')
        price = data.get('reference_unit_price', 0)
        if type(price) is not int or not 0 <= price <= 100000000:
            raise InputError('기준 가격을 확인해주세요.')
        if not capabilities()['shopping']:
            return error('provider_unavailable', '이전 상품 검색 API가 종료됐습니다. 새 조사 화면을 이용해주세요.', 503)
        limited = provider_budget()
        if limited:
            return limited
        result = shopping_service.search_products(query=query,
            display=30,
            sort='asc',
            naver_client_id=key('naver_client_id'),
            naver_client_secret=key('naver_client_secret'))
        if result.get('source_status') in ('unconfigured', 'error'):
            return error('provider_unavailable', '가격 제공자가 응답하지 않았습니다.', 503)
        if result.get('is_mock'):
            return error('provider_unavailable', '실시간 가격을 가져오지 못했습니다.', 503)
        ranking = jev_service.score_substitutes(target_info=target,
            raw_items=result.get('items',
                []),
            reference_unit_price=price,
            openrouter_key=key('openrouter_api_key'))
        return ok({**ranking, 'generic_query': query, 'shopping_source': result.get('source', 'naver'), 'is_mock_shopping': False})

    @app.post('/api/reference')
    def reference():
        data = body()
        query = text(data, 'query')
        raw = data.get('image', '')
        if not isinstance(raw, str):
            raise InputError('이미지 문자열을 확인해주세요.')
        image_bytes = decode_base64_image(raw) if raw else b''
        if not query and (not image_bytes):
            raise InputError('검색어 또는 이미지가 필요합니다.')
        kinds = data.get('kinds', ['image', 'video'])
        limit = data.get('limit', 24)
        if not isinstance(kinds, list) or not kinds or len(kinds) > 2 or any((k not in ('image', 'video') for k in kinds)):
            raise InputError('이미지 또는 영상 종류를 선택해주세요.')
        if type(limit) is not int or not 4 <= limit <= 48:
            raise InputError('결과 수는 4~48개로 지정해주세요.')
        if image_bytes and (not query) and (not capabilities()['vision']):
            return error('provider_unavailable', '사진 인식이 설정되지 않았습니다. 검색어를 입력해주세요.', 503)
        limited = provider_budget()
        if limited:
            return limited
        description = None
        youtube_query = query
        if image_bytes and (not query):
            description = vision_service.describe_for_reference(raw, openrouter_key=key('openrouter_api_key'), gemini_key=key('gemini_api_key'))
            query = description.get('search_query', '')
            youtube_query = description.get('search_query_ko') or query
        if not query:
            return error('no_query', '검색어를 만들지 못했습니다. 직접 입력해주세요.', 422)
        result = reference_service.search(query=query,
            kinds=kinds,
            limit=limit,
            youtube_key=key('youtube_api_key'),
            pexels_key=key('pexels_api_key'),
            youtube_query=youtube_query)
        ranked = reference_ranker.rank(items=result.get('items', []), query_text=query, image_bytes=image_bytes, limit=limit)
        return ok({**ranked,
                'query': query,
                'youtube_query': result.get('youtube_query',
                    query),
                'kinds': kinds,
                'total_candidates': result.get('total',
                    0),
                'sources_used': result.get('sources_used',
                    []),
                'sources_skipped': result.get('sources_skipped',
                    []),
                'source_errors': [{'message': '일부 검색 제공자가 응답하지 않았습니다.'}] if result.get('errors') else [],
                'vision_description': description,
                'used_image_input': bool(image_bytes)})
    from agent_api import register_agent_api
    register_agent_api(app, store, guard, shopping_service, engine=app.config.get('AGENT_ENGINE'))
    from handlus_connect import handlus_blueprint
    app.register_blueprint(handlus_blueprint)
    from research_api import register_research_api
    register_research_api(app, store, guard, shopping_service)
    return app
app = create_app()
usage_guard = app.extensions['usage_guard']
if __name__ == '__main__':
    app.run(host='127.0.0.1', port=int(os.getenv('PORT', '5001')), debug=False)
