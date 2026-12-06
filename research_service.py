"""Bounded asynchronous research orchestration with persistent real progress."""
import re
import threading
from research_store import now_iso

class ResearchError(Exception):
    def __init__(self,code,message,status=502):
        self.code=code; self.message=message; self.status=status
        super().__init__(code)


def validate_request(payload):
    if not isinstance(payload,dict) or set(payload)-{'query','budget_krw','priorities','parent_run_id','workflow','scope','sites'}:
        raise ResearchError('invalid_input','지원하는 조사 입력을 확인해주세요.',400)
    out={}
    for field,default,limit in [('query','',1000),('priorities','',1000),('parent_run_id','',64),('workflow','discover',20)]:
        value=payload.get(field,default)
        if not isinstance(value,str) or len(value)>limit or any(ord(c)<32 for c in value):
            raise ResearchError('invalid_input','입력 형식과 길이를 확인해주세요.',400)
        out[field]=value.strip()
    if not out['query'] or out['workflow'] not in ('discover','reviews','compare'):
        raise ResearchError('invalid_input','질문과 조사 도구를 확인해주세요.',400)
    scope = payload.get('scope', 'fresh')
    if scope not in ('fresh', 'parent_snapshot'):
        raise ResearchError('invalid_input','조사 범위를 확인해 주세요.',400)
    if scope == 'parent_snapshot' and (not out['parent_run_id'] or out['workflow'] == 'reviews'):
        raise ResearchError('invalid_input','저장한 상품 후보를 고른 뒤 비교해 주세요.',400)
    if 'sites' in payload:
        from providers.site_catalog import InvalidSite, preferences
        try:
            prefs = preferences(payload['sites'])
        except InvalidSite:
            raise ResearchError('invalid_input','추가하거나 제외할 판매처를 확인해 주세요.',400) from None
        out['sites'] = {'add':list(prefs.include), 'exclude':list(prefs.exclude)}
    out['scope'] = scope
    budget=payload.get('budget_krw')
    if budget is not None and (type(budget) is not int or not 0<=budget<=100000000):
        raise ResearchError('invalid_input','예산은 0~1억원 사이의 정수로 입력해주세요.',400)
    out['budget_krw']=budget
    return out


def retained_listings(report):
    """Only saved shopping offers with at least one retained listing observation."""
    sources = {s['id']: s for s in report.get('sources', []) if s.get('id') and
               s.get('evidence_kind') == 'shopping_listing' and not s.get('excluded')}
    for row in report.get('candidates', []):
        if row.get('evidence_kind') != 'shopping_listing' or row.get('excluded') or not row.get('id'):
            continue
        observations = [sources[sid] for sid in row.get('source_ids', []) if sid in sources]
        if observations:
            yield row, observations


def bounded_integer(value, low, high):
    return value if type(value) is int and low <= value <= high else None


def comparison_draft(run):
    """Project evidence into editable inputs; this read never creates a decision."""
    from providers.common import public_url
    from providers.price_facts import listing_price_facts
    if run['status'] != 'completed':
        raise ResearchError('run_not_ready', '조사가 끝난 뒤 후보를 가져올 수 있어요.', 409)
    report = run['report'] or {}
    cap = report.get('effective_budget_krw')
    budget = bounded_integer(cap, 0, 10_000_000)
    needed = bounded_integer(report.get('required_quantity'), 1, 100)
    missing = [] if needed else ['required_quantity']
    if cap is not None and budget is None:
        missing.append('budget_krw')
    name = (report.get('query_plan') or {}).get('shopping_search_query') or run['query']
    if len(name) > 240:
        name = ''
        missing.append('target.name')
    offers = []
    for row, observations in retained_listings(report):
        primary = observations[0]
        price = bounded_integer(row.get('price_krw'), 1, 100_000_000)
        qty = bounded_integer(row.get('quantity', listing_price_facts(row)['quantity']), 1, 1000)
        fields = [field for field, value in [('price_krw', price), ('quantity', qty)] if value is None]
        shipping = row.get('shipping') or {}
        if shipping.get('scope') not in ('whole_order', 'one_pack') or bounded_integer(shipping.get('fee_krw'), 0, 10_000_000) is None:
            shipping = {'scope': 'unknown', 'fee_krw': None}
            fields.append('shipping')
        affiliate = bool(row.get('affiliate') or primary.get('affiliate'))
        disclosure = row.get('affiliate_disclosure') or primary.get('affiliate_disclosure') or report.get('affiliate_disclosure')
        link = public_url(row.get('url') or primary.get('url'))
        offers.append({'offer_id': row['id'], 'title': row.get('title') or row.get('name'),
                       'listing_identity': row.get('listing_identity'), 'option': row.get('option'),
                       'price_krw': price, 'quantity': qty, 'shipping': shipping,
                       'observed_at': row.get('observed_at') or primary.get('observed_at'),
                       'affiliate': affiliate, 'affiliate_disclosure': disclosure if affiliate else None,
                       'url': link if not affiliate or disclosure else '', 'source_ids': [s['id'] for s in observations],
                       'requires_input': fields})
    return {'run_id': run['run_id'], 'target': {'kind': 'product', 'name': name}, 'offers': offers,
            'required_quantity': needed, 'budget_krw': budget, 'requires_input': missing,
            'reason': None if offers else '계산에 쓸 상품 후보가 없어요.'}


_DECLARATION = re.compile(r'(?P<subject>[A-Za-z][\w-]{0,80}?)(?:은|는|이|가)\s+(?:저소음|접이식|무선|블루투스|ANC|폴딩)(?:\s+(?:미지원|지원)|이\s+아닙)?(?:입니다|이에요|이다|니다)[.!]', re.I)


def rank_observations(report, policy):
    """Only bounded declarations go into ranking. Preserve all literal context for the reader."""
    from providers.evidence import associated_pages
    from providers.preferences import rank_candidates
    pages = [s for s in report['sources'] if s.get('evidence_kind') == 'web_page']
    for page in pages:
        page['context_quotes'] = page.get('context_quotes', page.get('quotes', []))
        verified = []
        for quote in page['context_quotes']:
            match = _DECLARATION.fullmatch(quote)
            if not match:
                continue
            matches = [r for r in report['candidates'] if r.get('evidence_kind') == 'shopping_listing'
                       and associated_pages(r, [{**page, 'quotes':[quote]}])]
            if len(matches) == 1 and (not page.get('listing_id') or page['listing_id'] == matches[0]['id']):
                verified.append(quote)
        page['quotes'] = verified
    rank_candidates(report, policy)
    for page in pages:
        page['condition_quotes'] = page['quotes']
        page['quotes'] = page['context_quotes']


def saved_refinement(parent, run):
    """Re-rank only previously admissible quotes; keep display context and original transport separate."""
    from providers.evidence import snapshot_reduce
    from research_store import model_groups
    prior = parent['report']
    originals = [s for s in prior.get('sources', []) if not s.get('canonical_source_id')]
    def key(s):
        return tuple(s.get(k) for k in ('provider','evidence_kind','url','title','option','observed_at','listing_identity'))
    origin = {key(s):s for s in originals}
    inputs = [{**s,'quotes':s.get('condition_quotes', [])} if s.get('evidence_kind') == 'web_page' else s for s in originals]
    report = snapshot_reduce({**parent, 'report':{**prior,'sources':inputs}}, run)
    for source in report['sources']:
        original = origin.get(key(source), {})
        for field in ('retrieved_via','review_quotes','option_prices','quotes','context_quotes','condition_quotes'):
            if field in original: source[field] = original[field]
    old_rows = {r['id']:r for r in prior['candidates']}
    for row in report['candidates']:
        old = old_rows[row['id']]
        for field in ('retrieved_via','review_quotes','option_prices'):
            if field in old: row[field] = old[field]
    routes = {s.get('retrieved_via') for s in report['sources']}
    if routes and None not in routes: report['retrieval_mode'] = 'mixed' if len(routes)>1 else routes.pop()
    report['model_groups'] = model_groups(report['candidates'])
    return report


class ResearchService:
    def __init__(self,store,registry,guard,inline=False):
        self.store=store; self.registry=registry; self.guard=guard; self.inline=inline

    def status(self, owner):
        from providers import ProviderRegistry
        status = self.registry.status(owner) if isinstance(self.registry, ProviderRegistry) else self.registry.status()
        # Clients size their POST deadline by this: an inline run answers only after the research finishes.
        return {**status, 'run_mode': 'inline' if self.inline else 'background'}

    def start(self,owner,payload,quota_identity):
        context=None
        if 'sites' in payload and not owner.startswith('web:'):
            raise ResearchError('invalid_input','판매처 설정은 내 브라우저에서만 바꿀 수 있어요.',400)
        snapshot = payload.get('scope') == 'parent_snapshot'
        if payload['parent_run_id']:
            parent=self.store.get(owner,payload['parent_run_id'])
            if not parent: raise ResearchError('not_found','이전 조사 결과를 찾을 수 없습니다.',404)
            if parent['status']!='completed': raise ResearchError('parent_not_ready','완료된 조사에 이어 질문해주세요.',409)
            context={'query':parent['query'],'report':parent['report']}
            if snapshot:
                rows = [row for row, _ in retained_listings(parent['report'] or {})]
                if not rows:
                    raise ResearchError('no_snapshot_candidates','저장한 조사에 다시 비교할 상품 후보가 없어요.',409)
                context['report'] = {**parent['report'], 'candidates': rows}
        if not snapshot:
            status=self.status(owner)
            selected=[p for p in status['providers'] if p['configured'] and payload['workflow'] in p['capabilities']]
            if not selected:
                raise ResearchError('provider_unavailable','이 조사에 사용할 검색 API가 설정되지 않았습니다.',503)
        run=self.store.create(owner,payload)
        if 'sites' in payload and not snapshot and (handlus:=getattr(self.registry, 'handlus', None)):
            from providers.site_catalog import preferences
            handlus.store.save_sites(owner[4:], preferences(payload['sites']))
        if self.inline:
            self._execute(owner,run,context,quota_identity)
            return self.store.get(owner,run['run_id'])
        else:
            try: threading.Thread(target=self._execute,args=(owner,run,context,quota_identity),daemon=True,name='research-'+run['run_id']).start()
            except RuntimeError:
                self.store.update(owner,run['run_id'],status='failed',error={'code':'worker_unavailable','message':'조사를 시작하지 못했습니다.'})
                raise ResearchError('worker_unavailable','조사를 시작하지 못했습니다.',503) from None
        return run

    def _execute(self,owner,run,context,quota_identity):
        ident=run['run_id']; stages=run['stages']; charges=0
        def progress(stage,status,detail):
            for item in stages:
                if item['id']==stage:
                    item.update(status=status, **(detail if isinstance(detail,dict) else {'detail':detail}))
            self.store.update(owner,ident,status='running',stages=stages)
        def budget():
            nonlocal charges
            if self.store.get(owner,ident) is None:
                raise ResearchError('cancelled','삭제된 세션의 조사를 중단했습니다.',409)
            allowed,_,_=self.guard.check_and_consume('research-provider:'+quota_identity,paid=True)
            if not allowed: raise ResearchError('rate_limited','검색 제공자 호출 한도에 도달했습니다.',429)
            charges += 1
        try:
            progress('plan','running','이전 조사와 요청 조건을 정리하고 있습니다.' if context else '질문과 예산 조건을 정리하고 있습니다.')
            progress('plan','completed','이전 보고서를 이어 조사합니다.' if context else '조사 조건을 정리했습니다.')
            if run.get('scope') == 'parent_snapshot':
                for stage in ('discover', 'reviews'):
                    progress(stage, 'skipped', '새로 찾지 않고 저장한 자료를 사용해요.')
                progress('synthesize', 'running', '저장한 후보에 새 조건을 적용하고 있어요.')
                report = saved_refinement(context, run)
            else:
                report=self.registry.research({**run, '_owner':owner},context,progress,budget)
            if stages[-1]['status']=='pending':
                progress('synthesize','running','수집한 출처와 후보를 보고서에 정리합니다.')
            report['generated_at']=now_iso()
            report['request_charges']=charges
            for stage in stages:
                if stage['status']=='running': stage.update(status='completed',detail='실제 응답을 수집했습니다.')
                elif stage['status']=='pending': stage.update(status='skipped',detail='선택한 도구에서 사용하지 않았습니다.')
            if stages[-1]['status'] not in ('failed','skipped'):
                stages[-1].update(status='completed',detail='출처가 포함된 보고서를 저장했습니다.')
            if report.get('outcome') == 'unavailable':
                causes = report['provider_errors']
                cause = next((e for e in causes if e.get('stage') in ('discover','reviews')), next(iter(causes), {}))
                error = {'code': cause.get('code','unavailable'), 'message': cause.get('message','자료를 가져오지 못했어요.')}
                self.store.update(owner,ident,status='failed',report=report,stages=stages,error=error)
            else:
                self.store.update(owner,ident,status='completed',report=report,stages=stages)
        except Exception as exc:
            from providers.common import FAILURES
            from providers.preferences import effective_policy
            known = {*FAILURES, 'rate_limited', 'cancelled', 'provider_busy', 'provider_error', 'provider_unavailable'}
            code = exc.code if isinstance(exc, ResearchError) and exc.code in known else 'upstream_error'
            error = {'code': code, 'message': FAILURES.get(code, ('조사를 끝내지 못했어요.', 502))[0]}
            stage_id = next((s['id'] for s in stages if s['status'] == 'running'), 'reviews' if run['workflow']=='reviews' else 'discover')
            policy = effective_policy(run, context)
            report = {'report_version': 2, 'scope': run.get('scope', 'fresh'), 'outcome': 'unavailable',
                      'partial': True, 'empty': False, 'query_plan': {'budget_origin': policy['budget_origin'],
                      'effective_budget_krw': policy['budget_ceiling_krw']}, 'decision_policy': policy,
                      'effective_budget_krw': policy['budget_ceiling_krw'], 'findings': [], 'summary': '',
                      'candidates': [], 'sources': [], 'rejected_candidates': [], 'uncertainties': [],
                      'follow_up_questions': [], 'provider_errors': [{'provider':'research','stage':stage_id,**error}],
                      'source_counts': {'collected':0,'used':0,'excluded':0}}
            for stage in stages:
                if stage['status']=='running': stage.update(status='failed',detail=error['message'])
                elif stage['status']=='pending': stage.update(status='skipped',detail='앞선 단계 실패로 실행하지 않았습니다.')
            self.store.update(owner,ident,status='failed',error=error,report=report,stages=stages)
