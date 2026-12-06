"""Selective official providers with real status and no sample fallbacks."""
import time
from research_service import ResearchError, rank_observations
from providers.youtube import YouTubeProvider
from providers.naver import NaverProvider
from providers.coupang import CoupangProvider
from providers.danawa import DanawaProvider
from datetime import datetime, timezone, timedelta
from providers.gemini import GeminiProvider, fact_pool, select_findings
from providers.common import FAILURES
from providers.preferences import compared_items, effective_policy, search_queries
from providers.site_catalog import LABELS, Preferences, preferences
from providers.web_evidence import WebEvidenceProvider, default_terms
from providers.observation_cache import OBSERVATIONS, RetrievalCall


from research_store import canonicalize, model_groups

class ProviderRegistry:
    def __init__(self,repository,shopping,handlus=None,deadline_seconds=120):
        self.handlus = handlus
        self.deadline_seconds = deadline_seconds
        self.repository=repository
        self.providers=[GeminiProvider(),DanawaProvider(),CoupangProvider(),YouTubeProvider(),WebEvidenceProvider(),NaverProvider(shopping)]
    COOLDOWN=timedelta(minutes=15)
    def cooling_down(self,provider_id,health):
        """An upstream refusal applies even when no alternate provider exists."""
        record=health.get(provider_id,{})
        if not isinstance(record, dict): return False
        if record.get('last_result') in (None,'success','provider_empty'): return False
        try: checked=datetime.fromisoformat(record['last_checked_at'].replace('Z','+00:00'))
        except (KeyError,ValueError,AttributeError): return False
        if checked.tzinfo is None: checked=checked.replace(tzinfo=timezone.utc)
        return datetime.now(timezone.utc)-checked<self.COOLDOWN
    def status(self, owner=''):
        health=self.repository.health(); providers=[]
        for p in self.providers:
            configured=p.configured()
            providers.append({'id':p.id,'label':p.label,'configured':configured,'status':'retired' if getattr(p,'retired',False) and not configured else 'configured' if configured else 'unconfigured','capabilities':p.capabilities,'config_keys':p.config_keys,'setup_instructions':'서비스 종료로 신규 조사에 사용하지 않습니다.' if getattr(p,'retired',False) else '별도 키 없이 공개 프록시를 사용합니다.' if p.id=='kskill_coupang' else '서버 환경변수에 API 인증 정보를 설정해주세요.','verified':configured and health.get(p.id,{}).get('last_result')=='success',**health.get(p.id,{})})
        if self.handlus and self.handlus.connected(owner):
            providers.append({'id':'handlus','label':'내 브라우저','configured':True,'status':'configured',
                              'verified':False, 'capabilities':['discover','compare'], 'config_keys':[]})
        for provider in providers:
            if provider['id']=='web_evidence': provider['capabilities'] = ['reviews']  # Adjunct, not a shopping supplier.
        return {'available':any(p['configured'] and any(w in p['capabilities'] for w in ('discover','reviews','compare')) for p in providers),
                'providers':providers,'site_preferences':owner.startswith('web:') and self.handlus is not None}
    def research(self,payload,context,progress,budget):
        owner = payload.get('_owner', '')
        sites = payload.get('sites')
        payload = {k:v for k,v in payload.items() if k not in ('_owner', 'sites')}
        workflow=payload['workflow']; reports=[]; errors=[]
        deadline = time.monotonic() + self.deadline_seconds
        stopped = False
        def admit(stage: str) -> bool:
            """A guard refusal belongs to this run; it is not an upstream health observation."""
            nonlocal stopped
            if stopped:
                return False
            try:
                if time.monotonic() >= deadline:
                    raise ResearchError('timeout', '조사 시간이 끝났어요.', 504)
                budget()
                return True
            except ResearchError as exc:
                stopped = True
                reasons = {'rate_limited':'이번 조사의 호출 한도에 도달했어요.', 'cancelled':'조사가 중단됐어요.',
                           'timeout':'조사 시간이 끝났어요.'}
                code = exc.code if exc.code in reasons else 'unavailable'
                message = reasons.get(code, '이번 조사를 계속할 수 없어요.')
                errors.append({'stage':stage, 'provider':'research', 'code':code, 'message':message})
                progress(stage, 'failed', message)
                return False
        def charge():
            if not admit(stage):
                raise ResearchError('run_stopped', '이번 조사를 중단해요.', 429)
        call = RetrievalCall(owner, charge, OBSERVATIONS if owner else None, deadline, clock=time.monotonic)
        def stage_of(provider):
            return 'reviews' if provider.id in ('youtube', 'web_evidence') else 'discover'
        health = self.repository.health()
        prefs = preferences(sites) if sites is not None else self.handlus.store.site_preferences(owner) if self.handlus and owner.startswith('web:') else Preferences()
        configured = [p for p in self.providers if p.configured() and workflow in p.capabilities
                      and not prefs.blocked({'kskill_coupang':'coupang'}.get(p.id,p.id))]
        selected = [p for p in configured if not self.cooling_down(p.id, health)]
        selected.sort(key=lambda p:(stage_of(p)=='reviews', p.id=='web_evidence'))
        browser = workflow != 'reviews' and self.handlus and self.handlus.connected(owner)
        if browser:
            from providers.handlus import HandlusBrowserProvider
            selected.insert(0, HandlusBrowserProvider())
        for p in configured:
            if p not in selected:
                stage = stage_of(p)
                code = health[p.id]['last_result']
                errors.append({'provider':p.id, 'stage':stage, 'code':code if code in FAILURES else 'unavailable',
                               'message':p.label+' 연결을 잠시 쉬고 있어요.'})
                progress(stage, 'skipped', errors[-1]['message'])
        can_search = any(p.id != 'web_evidence' or workflow == 'reviews' for p in selected)
        planner=next((p for p in self.providers if can_search and p.id=='gemini' and p.configured()
                      and not self.cooling_down(p.id, health)),None)
        plan=None
        if planner and admit('plan'):
            progress('plan','running','Gemini가 요청 조건과 검색어를 정리하고 있습니다.')
            try:
                plan=planner.plan(payload,context,call.bounded((5,35)))
                self.repository.health('gemini','success')
                progress('plan','completed','검색어: '+plan['search_query'])
            except (ResearchError, OSError, KeyError, ValueError, TypeError) as exc:
                code=exc.code if isinstance(exc,ResearchError) else 'provider_error'
                self.repository.health('gemini',code)
                errors.append({'provider':'gemini','stage':'plan','code':code,'message':'검색어를 정리하지 못해 질문에 적힌 말로 찾아요.'})
                progress('plan','failed',errors[-1]['message'])
        policy=effective_policy(payload,context,plan)
        queries=search_queries(payload,plan,context,policy)
        plan=plan if isinstance(plan,dict) else {}
        plan.update(effective_budget_krw=policy['budget_ceiling_krw'],budget_origin=policy['budget_origin'],decision_policy=policy,shopping_search_query=queries[0],shopping_search_queries=queries)
        search_payload={**payload,'search_query':plan.get('search_query') or queries[0],'shopping_search_query':queries[0],'budget_krw':policy['budget_ceiling_krw'],'decision_policy':policy}
        targets = compared_items(payload['query']) if workflow == 'compare' else []
        succeeded = False
        stage_done = set()  # stages where at least one provider answered; a later failure there is partial, not failed
        browser_rows = {}
        browser_found = False
        blocked_sites = set()
        def browser_progress(site, phase):
            state = 'reading' if phase in ('searching','discovered','details') else phase
            browser_rows[site] = {'site':site,'label':LABELS.get(site,site),'state':state,'retrieved_via':'user_browser'}
            progress('discover','running',{'detail':LABELS.get(site,site)+' 확인 중이에요.', 'sites':list(browser_rows.values())})
        for p in selected:
            if stopped: break
            stage = stage_of(p)
            if stage == 'discover' and (browser_found or {'kskill_coupang':'coupang'}.get(p.id,p.id) in blocked_sites):
                continue
            if p.id == 'web_evidence' and workflow != 'reviews' and not any(r.get('candidates') for r in reports if r['provider'] != 'youtube'):
                progress(stage, 'skipped', '상품 후보가 없어 웹 근거를 찾지 않았어요.')
                continue
            progress(stage,'running',p.label+'에서 자료를 찾고 있어요.')
            provider_queries = targets or queries if p.id == 'kskill_coupang' else targets or [queries[0]] if p.id == 'youtube' else [queries[0]]
            for index, query in enumerate(provider_queries):
                data = {**search_payload, 'shopping_search_query':query, 'product_anchor_query':query if targets else queries[0], 'query_index':index}
                if targets and p.id == 'youtube': data['search_query'] = query
                if p.id == 'web_evidence':
                    terms = list(dict.fromkeys(t for c in policy['criteria'] for t in default_terms(c)))
                    anchor = ' '.join(targets) or query
                    data.update(search_query=' '.join([anchor, *terms, '후기'])[:200], evidence_terms=terms)
                try:
                    if p.id == 'handlus':
                        if sites is not None: data['sites'] = sites
                        data['shopping_search_queries'] = targets or [query]
                        report = p.run(data, {'handlus':self.handlus, 'handlus_progress':browser_progress}, call)
                        browser_found = bool(report['candidates'])
                        browser_rows = {r['site']:r for r in report['sites']}
                        progress(stage,'completed',{'detail':'판매처별 확인을 마쳤어요.', 'sites':report['sites']})
                    else:
                        report = p.run(data, context, call)
                    succeeded = True
                    stage_done.add(stage)
                    if p.id != 'handlus': self.repository.health(p.id,'success')
                    reports.append(report)
                    for issue in report.get('failures', []):
                        if p.id == 'handlus':
                            errors.append({'provider':p.id, 'stage':stage, **issue})
                            blocked_sites.add(issue['site'])
                            continue
                        code = issue['code'] if issue['code'] in FAILURES else 'unavailable'
                        errors.append({'provider':p.id,'stage':stage,'site':issue['site'],'code':code,'message':FAILURES[code][0]})
                    progress(stage,'completed',p.label+f" 출처 {len(report['sources'])}개를 찾았어요.")
                except (ResearchError, OSError, ValueError) as exc:
                    error = exc if isinstance(exc, ResearchError) else ResearchError('unavailable', FAILURES['unavailable'][0])
                    if stopped: break
                    if time.monotonic() >= deadline:
                        admit(stage)
                        break
                    if p.id == 'handlus':
                        site = getattr(error,'site','')
                        blocked_sites.add(site)
                        errors.append({'provider':p.id,'stage':stage,'site':site,'code':error.code,'message':error.message})
                        if site: browser_progress(site,'needs_user_action' if error.code=='needs_user_action' else 'failed')
                        for row in browser_rows.values():
                            if row['state'] == 'reading': row['state'] = 'failed'
                        progress(stage,'failed',{'detail':error.message,'sites':list(browser_rows.values())})
                        break
                    self.repository.health(p.id,error.code)
                    if error.code == 'provider_empty':
                        succeeded = True
                        stage_done.add(stage)
                        progress(stage, 'completed', p.label+'에서 찾은 결과가 없어요.')
                        continue
                    code = error.code if error.code in FAILURES else 'unavailable'
                    message = FAILURES[code][0]
                    errors.append({'provider':p.id,'stage':stage,'code':code,'message':message})
                    if stage in stage_done:
                        progress(stage,'completed',p.label+'에서는 이번에 자료를 읽지 못했어요.')
                    else:
                        progress(stage,'failed',message)
                    if code in ('blocked','upstream_restricted','quota','timeout'): break
        merged={'summary':'\n\n'.join(r['summary'] for r in reports),'candidates':[],'sources':[],'uncertainties':[],'follow_up_questions':[],'search_queries':[],'provider':'+'.join(r['provider'] for r in reports),'provider_errors':errors}
        merged['query_plan']=plan
        merged['decision_policy']=policy
        merged['effective_budget_krw']=search_payload.get('budget_krw')
        for r in reports:
            for key in ('candidates','sources','uncertainties','follow_up_questions','search_queries'):
                merged[key].extend(r.get(key,[]))
            if r.get('observations'): merged.setdefault('observations',[]).extend(r['observations'])
            if r.get('rejected_candidates'): merged.setdefault('rejected_candidates',[]).extend(r['rejected_candidates'])
            if r.get('affiliate_disclosure'): merged['affiliate_disclosure']=r['affiliate_disclosure']
            if r.get('retrieved_at'): merged['retrieved_at']=r['retrieved_at']
        aliases = canonicalize(merged)
        rank_observations(merged,policy)
        merged['model_groups'] = model_groups(merged['candidates'])
        facts = fact_pool(merged)
        baseline = select_findings(facts)
        merged.update({k: v for k, v in baseline.items() if k != 'uncertainties'})
        summarizer=planner
        if summarizer and facts and not any(e['provider']=='gemini' for e in errors) and admit('synthesize'):
            progress('synthesize','running','Gemini가 수집된 검색 자료만 정리하고 있습니다.')
            try:
                summary=summarizer.summarize(search_payload,merged,context,call.bounded((5,45)))
                if 'findings' in summary:
                    merged.update(summary=summary['summary'],findings=summary['findings'])
                merged['uncertainties'].extend(summary['uncertainties'])
                merged['follow_up_questions']=summary['follow_up_questions']
                merged['summary_basis']='수집한 상품 검색 결과 및 영상 메타데이터에 기반한 AI 정리 · 영상 내용 미분석'
                merged['summary_model']=summary['model']
                merged['provider']+='+gemini'
                self.repository.health('gemini','success')
                progress('synthesize','completed','수집한 자료에 기반한 AI 정리를 받았습니다.')
            except (ResearchError, OSError, KeyError, ValueError, TypeError) as exc:
                code=exc.code if isinstance(exc,ResearchError) else 'provider_error'
                self.repository.health('gemini',code)
                error={'provider':'gemini','stage':'synthesize','code':code,'message':'요약을 마치지 못해 확인한 자료만 보여드려요.'}
                errors.append(error)
                progress('synthesize','failed',error['message'])
        elif (not facts or summarizer) and not any(e['stage']=='synthesize' for e in errors):
            progress('synthesize','skipped','추가 모델 호출 없이 확인한 자료만 정리해요.')
        if errors:
            merged['uncertainties'].extend(e['message'] for e in errors)
        merged['partial']=bool(errors)
        used_ids = {sid for row in merged['candidates'] for sid in row.get('source_ids', [])}
        for source in merged['sources']:
            if source['id'] not in used_ids:
                source['excluded'] = True
                source.setdefault('exclusion_reason', '보고서의 근거로 쓰지 않았어요.')
        used = sum(not s.get('excluded') for s in merged['sources'])
        collected = len(merged['sources'])
        routes = {s['retrieved_via'] for s in merged['sources']}
        mode = 'mixed' if len(routes)>1 else next(iter(routes), 'user_browser' if browser and not any(r['provider']!='handlus' for r in reports) else 'server')
        merged.update(report_version=2, scope='fresh', retrieval_mode=mode, sites=[r for s,r in browser_rows.items() if s!='web_discovery'],
                      outcome='unavailable' if not succeeded else 'partial' if errors else 'usable' if used else 'empty',
                      empty=succeeded and not used, source_counts={'collected': collected, 'used': used, 'excluded': collected-used})
        # Only the canonical source can support a fact or affect counts. Additional public
        # destinations remain resolvable by legacy clients without becoming another observation.
        for row in merged['candidates']:
            for sid in tuple(row.get('source_ids', [])):
                extra = aliases.pop(sid, {})
                row['source_ids'].extend(extra)
                merged['sources'].extend(extra.values())
        return merged
