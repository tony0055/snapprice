"""Session/CSRF and Bearer adapters share the same research orchestrator."""
import json
import re
from flask import g,jsonify,request
from agent_contract import AgentError, integer, invalid, object_fields, text, timestamp, utc_now
from research_store import ActiveResearchRun, ResearchStore
from research_service import ResearchService,ResearchError,comparison_draft,validate_request
from usage_guard import client_identity


def request_object(byte_limit: int):
    request.max_content_length = byte_limit
    if not request.is_json:
        invalid()
    def unique(pairs):
        data = {}
        for key, value in pairs:
            if key in data:
                invalid()
            data[key] = value
        return data
    try:
        data = json.loads(request.get_data(), object_pairs_hook=unique, parse_constant=lambda _: invalid())
        # Reject unpaired Unicode surrogates before any persistence or response encoding.
        json.dumps(data, ensure_ascii=False, allow_nan=False).encode('utf-8')
        return data
    except (ValueError, UnicodeError, RecursionError):
        invalid()


def literals(values, count: int, limit: int) -> list[str]:
    if not isinstance(values, list) or len(values) > count:
        invalid()
    return [text(value, 1, limit) for value in values]


def supplied_shipping(note: str):
    """Only an explicit, unconditional fee and its scope can establish shipping."""
    match = re.fullmatch(r'(주문 전체|한 묶음) 배송비\s*[:：]?\s*(0|[1-9]\d{0,7}|[1-9]\d{0,2}(?:,\d{3}){1,2})원', note)
    if match:
        fee = int(match[2].replace(',', ''))
        if fee <= 10_000_000:
            return {'scope': 'whole_order' if match[1] == '주문 전체' else 'one_pack', 'fee_krw': fee}
    return {'scope': 'unknown', 'fee_krw': None}


def evaluate_listings(payload):
    """Evaluate caller-observed rows without fetching URLs or calling a model."""
    from providers import model_groups
    from providers.common import public_url
    from research_service import rank_observations
    from providers.gemini import fact_pool, select_findings
    from providers.preferences import effective_policy
    object_fields(payload, ('query', 'criteria', 'listings', 'budget_krw'), ('listings',))
    criteria = literals(payload.get('criteria', []), 10, 200)
    query = text(payload.get('query', ''), 0, 1000)
    if not query and not criteria:
        invalid()
    cap = payload.get('budget_krw')
    if cap is not None:
        integer(cap, 0, 100_000_000)
    listings = payload['listings']
    if not isinstance(listings, list) or not 1 <= len(listings) <= 20:
        invalid()
    policy = effective_policy({'query': query, 'priorities': '', 'budget_krw': cap})
    policy['criteria'] = list(dict.fromkeys([*criteria, *policy['criteria']]))
    rows, sources, reviews = [], [], []
    now = utc_now()
    identities = set()
    for index, item in enumerate(listings, 1):
        object_fields(item, ('title', 'url', 'price_krw', 'option', 'shipping_text', 'specs', 'review_quotes',
                             'observed_at'), ('title', 'url'))
        url = public_url(text(item['url'], 1, 2048))
        if not url:
            invalid()
        ident, title = f'listing-{index}', text(item['title'], 1, 500)
        option = text(item.get('option', ''), 0, 240)
        if (url, option) in identities:
            invalid('같은 주소와 옵션의 후보가 두 번 들어 있어요.')
        identities.add((url, option))
        price = item.get('price_krw')
        if price is not None:
            integer(price, 1, 100_000_000)
        shipping_text = text(item.get('shipping_text', ''), 0, 240)
        specs = literals(item.get('specs', []), 4, 240)
        quotes = literals(item.get('review_quotes', []), 4, 200)
        observed_at = timestamp(item.get('observed_at'), now)
        source = {'id': ident, 'title': title, 'url': url, 'option': option, 'specs': specs,
                  'price_krw': price, 'price_basis': 'listing_display', 'observed_at': observed_at,
                  'shipping_note': shipping_text, 'shipping': supplied_shipping(shipping_text),
                  'evidence_kind': 'shopping_listing', 'retrieved_via': 'user_browser', 'provider': 'caller'}
        shipping_scope = source['shipping']['scope']
        checks = {'unknown': ['shipping_unknown'], 'one_pack': ['check_order_shipping'], 'whole_order': []}
        sources.append(source)
        rows.append({**source, 'name': title, 'source_ids': [ident], 'checks': checks[shipping_scope]})
        if quotes:
            reviews.append((rows[-1], {'id': f'review-{index}', 'url': url, 'title': title, 'provider': 'caller',
                           'observed_at': observed_at, 'evidence_kind': 'web_page', 'retrieved_via': 'user_browser',
                           'context_quotes': quotes}))
    for own, page in reviews:
        own['context_source_ids'] = [page['id']]
        page['listing_id'] = own['id']
        sources.append(page)
    report = {'report_version': 2, 'assurance': 'caller_asserted', 'retrieval_mode': 'user_browser',
              'decision_policy': policy, 'effective_budget_krw': policy['budget_ceiling_krw'],
              'candidates': rows, 'sources': sources, 'rejected_candidates': [], 'uncertainties': []}
    rank_observations(report, policy)
    report['model_groups'] = model_groups(report['candidates'])
    used = {sid for row in report['candidates'] for sid in row['source_ids']}
    for source in sources:
        if source['id'] not in used:
            source.update(excluded=True)
            source.setdefault('exclusion_reason', '조건을 판단하는 근거로 쓰지 않았어요.')
    summary = select_findings(fact_pool(report))
    report.update({key: value for key, value in summary.items() if key != 'uncertainties'})
    report.update(source_counts={'collected': len(sources), 'used': len(used), 'excluded': len(sources) - len(used)},
                  empty=not used, partial=False, outcome='usable' if used else 'empty', provider_errors=[])
    return report


def register_research_api(app,store,guard,shopping):
    from providers import ProviderRegistry
    repository=ResearchStore(store)
    registry=app.config.get('RESEARCH_REGISTRY') or ProviderRegistry(repository,shopping,app.extensions.get('handlus'),app.config['RESEARCH_DEADLINE_SECONDS'])
    service=ResearchService(repository,registry,guard,app.config['RESEARCH_INLINE'])
    app.extensions.update(research_store=repository,research_service=service)

    def owner():
        return 'agent:'+g.agent_client if g.get('agent_client') else 'web:'+g.session['id']
    def ok(data,status=200): return jsonify(status='success',data=data),status
    def fail(exc): return jsonify(status='error',code=exc.code,message=exc.message,request_id=g.get('request_id','')),exc.status
    def providers(): return ok(service.status(owner()))
    def collection():
        if request.method=='GET':
            return ok({'runs':repository.list(owner(), summary=request.args.get('view') == 'summary')})
        try:
            payload=validate_request(request_object(16384))
            run=service.start(owner(),payload,'agent:'+g.agent_client if g.get('agent_client') else client_identity(request))
            return ok(run,202)
        except (AgentError, ResearchError) as exc: return fail(exc)
    def detail(ident):
        if request.method=='DELETE':
            try: deleted=repository.delete(owner(),ident)
            except ActiveResearchRun: return fail(ResearchError('run_active','진행 중인 조사는 완료 후 삭제할 수 있습니다.',409))
            if not deleted: return fail(ResearchError('not_found','조사를 찾을 수 없습니다.',404))
            return ok({'deleted':True,'run_id':ident})
        run=repository.get(owner(),ident)
        if not run: return fail(ResearchError('not_found','조사를 찾을 수 없습니다.',404))
        return ok(run)
    def draft(ident):
        run = repository.get(owner(), ident)
        if not run: return fail(ResearchError('not_found','조사를 찾을 수 없습니다.',404))
        try: return ok(comparison_draft(run))
        except ResearchError as exc: return fail(exc)
    def evaluate():
        try: return ok(evaluate_listings(request_object(256 * 1024)))
        except AgentError as exc: return fail(exc)
    for prefix in ('/api', '/api/v1'):
        app.add_url_rule(prefix+'/listings/evaluate',prefix.replace('/','_')+'_evaluate',evaluate,methods=['POST'])
    for prefix in ('/api/research','/api/v1/research'):
        name=prefix.replace('/','_')
        app.add_url_rule(prefix+'/providers',name+'_providers',providers,methods=['GET'])
        app.add_url_rule(prefix+'/runs',name+'_runs',collection,methods=['GET','POST'])
        app.add_url_rule(prefix+'/runs/<ident>',name+'_detail',detail,methods=['GET','DELETE'])
        app.add_url_rule(prefix+'/runs/<ident>/comparison-draft',name+'_draft',draft,methods=['GET'])
