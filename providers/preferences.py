"""Server-owned shopping intent and evidence-bounded ordering.

A budget is a ceiling, never an implicit instruction to spend or save it.
Search leads are retrieval hints, not product facts or quality evidence.
"""
import re
from decimal import Decimal
from providers.common import clean


_DIGITS = "일이삼사오육칠팔구"
_KOREAN = rf"[{_DIGITS}십백천만]+"
_NUMBER = r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
_MONEY = re.compile(
    rf"(?<![a-zA-Z\d.,-])(?:(?P<n>{_NUMBER})\s*(?P<u>천만|백만|십만|만|천)?"
    rf"|(?<![가-힣])(?P<k>{_KOREAN}))\s*(?P<won>원)?"
    r"(?![A-Za-z0-9%]|[.,]\d)"
)
_SCALE = {"천만":10_000_000, "백만":1_000_000, "십만":100_000, "만":10_000, "천":1000, None:1}


def _korean_number(text: str) -> int | None:
    total = group = digit = 0
    last = 10_000
    for token in text:
        if token in _DIGITS:
            if digit: return None
            digit = _DIGITS.index(token) + 1
        elif token == "만":
            if total: return None
            total, group, digit, last = (group + digit or 1) * 10_000, 0, 0, 10_000
        else:
            scale = {"천":1000, "백":100, "십":10}[token]
            if scale >= last: return None
            group, digit, last = group + (digit or 1) * scale, 0, scale
    return total + group + digit


def _budget_range(text: str) -> tuple[int | None, int | None, str]:
    """Distinguish no money expression from one that cannot establish a ceiling."""
    text = re.sub(r"(?<=예산)(?=[일이삼사오육칠팔구십백천만\d])", " ", text)
    text = re.sub(rf"(?<![\w.,])({_NUMBER})\s*([~～–-])\s*({_NUMBER})(만|천)(?=\s*원)",r"\1\4원\2\3\4",text)
    spans = []
    for m in _MONEY.finditer(text):
        if re.match(r"\s*(?:할인|적립|쿠폰|캐시백|배송비|%|GB\b|kg\b|ml\b)",text[m.end():],re.I): continue
        if not (m["won"] or m["u"] or (m["k"] and re.search(r"[만천]", m["k"]))):
            if not m["n"] or not re.search(r"(?:예산|상한)\s*[:은는]?\s*$",text[:m.start()]):
                continue
        if not m["won"] and re.match(r"[가-힣]",text[m.end():]) and not re.match(r"이하|이상|까지|에서|부터|안",text[m.end():]):
            continue
        v = _korean_number(m["k"]) if m["k"] else Decimal(m["n"].replace(",","")) * _SCALE[m["u"]]
        if v is None or v != int(v) or not 0 <= v <= 100_000_000:
            return None, None, "ambiguous"
        spans.append((m.start(),m.end(),int(v)))
    if not spans: return None, None, "none"
    if len(spans) == 2 and re.fullmatch(r"\s*(?:[~～–-]|에서|부터|이상[, ]*)\s*", text[spans[0][1]:spans[1][0]]):
        low, high = sorted(s[2] for s in spans)
        return low, high, "question"
    if len({s[2] for s in spans}) == 1:
        if re.match(r"\s*(?:이상|부터|넘는)",text[spans[-1][1]:]):
            return spans[0][2], None, "question"
        return None, spans[0][2], "question"
    return None, None, "ambiguous"


def amount(text: str) -> int | None:
    return _budget_range(text)[1]


FILLER={'찾아줘','찾아','추천','추천해줘','알려줘','알려','중에','뭐가','뭐','나아','나을까','좋아','좋을까','어떤','어느','사고','싶어','싶은데','좀','해줘','주세요','이하','이상','정도','까지','쓸','살','비교','비교해줘','후기','리뷰','실제','사용','안쪽','이내','중요해','중요해요','좋겠어'}
FILLER.update(('실사용','제품','상품','거','것','사용기','review','reviews','소음','적은','편한','자취방에서','출퇴근용','출퇴근길에'))


def keyword_query(text):
    """Turn a conversational question into search keywords when the AI planner is unavailable."""
    tokens=[]
    text=re.sub(r'(?<=[A-Za-z0-9])(?:이랑|랑|하고|와|과)(?=\s)', ' ', clean(text,300))
    for raw in re.findall(r'[가-힣A-Za-z0-9-]+',text):
        if re.fullmatch(r'\d+(만|천|백만)?원?',raw): continue
        token=re.sub(r'(을|를|은|는)$','',raw) if category(raw) else raw
        if token and token not in FILLER and token not in tokens: tokens.append(token)
    return ' '.join(tokens)[:100] or clean(text,100)


def compared_items(text):
    """Split 'A랑 B 중에' / 'A vs B' style questions into the products being compared."""
    parts=re.split(r'(?<=[가-힣A-Za-z0-9])(?:이랑|랑|하고|와|과)\s+|\s+(?:vs\.?|또는|or)\s+|(?<!\d)[,/]\s+',clean(text,300),flags=re.I)
    items=[keyword_query(part) for part in parts]
    items=[item for item in dict.fromkeys(items) if item]
    return items[:2] if len(items)>=2 else []


def valid_budget(value):
    return value if type(value) is int and 0<=value<=100000000 else None


def effective_policy(payload,context=None,plan=None):
    plan=plan if isinstance(plan,dict) else {}
    previous=(context or {}).get('report',{})
    inherited=previous.get('decision_policy',{})
    inherited=inherited if isinstance(inherited,dict) else {}
    text=payload.get('query','')+' '+payload.get('priorities','')
    compact=re.sub(r'\s','',text)
    cap=valid_budget(payload.get('budget_krw'))
    origin='form' if cap is not None else 'none'
    floor=None
    if cap is None:
        floor,cap,origin=_budget_range(text)
        if origin=='none':
            cap=valid_budget(previous.get('effective_budget_krw'))
            if cap is not None: origin='previous'
            floor=inherited.get('budget_floor_krw')
    cap=cap or None
    spending=inherited.get('spending_intent','balanced')
    if spending not in ('balanced','cheapest','near_budget'): spending='balanced'
    quality=inherited.get('quality_priority') is True
    # Negated wishes cannot become positive price preferences.
    no_cheap=bool(re.search(r'(싼(?:거|것|건)?|저렴한(?:거|것|건)?|최저가).{0,4}(말고|아니|싫|원치)',compact))
    no_expensive=bool(re.search(r'(비싼(?:거|것)?|고가).{0,4}(말고|아니|싫|원치)',compact))
    no_spend=bool(re.search(r'예산.{0,8}(다|전부|모두).{0,5}(안|않|필요없)|예산.{0,8}(가깝|비슷).{0,4}(말고|않)|(?:다|전부|모두)쓸필요(?:는)?없',compact))
    near=bool(re.search(r'예산.{0,12}(가깝|비슷|근접|꽉|최대한|다써|모두써|활용)|(?:최대한|가능한).{0,6}예산',compact))
    cheap=bool(re.search(r'최저가|가장싸|제일싸|최대한싸|싸게|저렴하게|저렴한(?:걸|것|거)|싼(?:걸|것|거|제품)|저렴한',compact)) and not no_cheap
    semantic=plan.get('decision_policy',{})
    semantic=semantic if isinstance(semantic,dict) else {}
    evidence=semantic.get('evidence')
    grounded=isinstance(evidence,str) and bool(evidence.strip()) and evidence in text
    # Semantic choices are admitted only with an explicit current-user spending anchor.
    if grounded:
        anchor=re.sub(r'\s','',evidence)
        if semantic.get('spending_intent')=='near_budget' and re.search(r'예산|상한',anchor) and re.search(r'활용|투자|쓰|써|가깝|비슷|근접|채우|맞추',anchor): near=True
        if semantic.get('spending_intent')=='cheapest' and re.search(r'싸|싼|저렴|최저|아끼|절약',anchor) and not no_cheap: cheap=True
        if semantic.get('quality_priority') is True and re.search(r'품질|성능|적합|오래|튼튼|내구|용도|잘맞',anchor): quality=True
    if near and not no_spend and not no_expensive: spending='near_budget'
    elif cheap: spending='cheapest'
    elif no_spend or no_expensive or no_cheap or re.search(r'가격상관없이|균형|가격순말고',compact): spending='balanced'
    if re.search(r'품질|성능|적합|용도에맞|잘맞|튼튼|오래쓸|내구',compact): quality=True
    if re.search(r'(품질|성능).{0,5}(상관없|필요없|중요하지)',compact): quality=False
    criteria=[]
    from providers.evidence import requested_criteria
    prior_criteria=[] if payload.get('priorities') else inherited.get('criteria',[])
    for value in (prior_criteria if isinstance(prior_criteria,list) else [])+requested_criteria(payload,plan):
        if not isinstance(value,str): continue
        if spending=='cheapest' and re.search(r'(싼|저렴).*(말고|제외)|예산.*(가깝|비슷|활용)',value): continue
        if spending!='near_budget' and re.search(r'예산.*(가깝|비슷|근접|꽉|전부)',value): continue
        if isinstance(value,str) and value.strip() and value not in criteria: criteria.append(clean(value,200))
    # Keep the user's actual language for follow-ups and honest interpretation.
    use_case=clean(payload.get('priorities') or inherited.get('use_case') or payload.get('query'),300)
    interpretation = ('품질·용도 적합성 우선 · ' if quality else '')+{'balanced':'예산은 상한 · 가격순 선호 없음','cheapest':'확인된 상품가가 낮은 순 선호','near_budget':'같은 가격 기준에서 예산에 가까운 순서'}[spending]
    if floor is not None: interpretation+=f' · 희망 하한 {floor:,}원'
    if origin=='ambiguous': interpretation+=' · 예산이 모호해요. 상한을 직접 입력해 주세요.'
    from providers.matching import ACCESSORY_REQUEST
    question=payload['query']
    targets=compared_items(question) if payload.get('workflow')=='compare' else []
    models=[m for m in MODEL_TOKEN.findall(question)]
    # Adapter results already passed their category check using provider-only category fields.
    # Keep the requested body/accessory and model identity available to all other callers too.
    anchors=targets or models or ([category(question)] if category(question) else [])
    return {'budget_floor_krw':floor,'budget_ceiling_krw':cap,'budget_origin':origin,'spending_intent':spending,'quality_priority':quality,'criteria':criteria[:10],'use_case':use_case,'interpretation':interpretation,
            'identity_anchors':anchors,'accessory_requested':bool(ACCESSORY_REQUEST.search(question))}


CATEGORIES={'태블릿':('태블릿','타블렛','아이패드','갤럭시탭','ipad','tablet'), '헤드폰':('헤드폰','헤드셋','headphone'), '노트북':('노트북','랩탑','맥북','laptop'), '키보드':('키보드','keyboard')}

MODEL_TOKEN = re.compile(r"(?<![A-Za-z0-9])(?=[A-Za-z\d-]*\d)[A-Za-z][A-Za-z\d-]*\d[A-Za-z\d-]*(?![A-Za-z0-9])",re.I)

def category(text):
    from providers.matching import HEADS
    normalized=re.sub(r'\s','',text.lower())
    if '패드' in normalized and not re.search(r'마우스패드|터치패드|트랙패드|게임패드',normalized) and re.search(r'학교|수업|필기|학습|공부',normalized): return '태블릿'
    return next((key for key,words in HEADS.items() if any(word in normalized for word in words)),None)


def search_queries(payload,plan,context,policy):
    from providers.matching import ACCESSORY_REQUEST
    plan=plan if isinstance(plan,dict) else {}
    previous=(context or {}).get('report',{}).get('query_plan') or {}
    base=clean(plan.get('shopping_search_query') or plan.get('search_query'),100).strip()
    question=payload['query']
    protected=MODEL_TOKEN.findall(question)
    if (protected and not all(m.lower() in [v.lower() for v in MODEL_TOKEN.findall(base)] for m in protected)
            or ACCESSORY_REQUEST.search(question) and not ACCESSORY_REQUEST.search(base)):
        base=keyword_query(question)
    if not base:
        base=category(payload['query']) or clean(previous.get('shopping_search_query'),100) or keyword_query(payload['query'])
    queries=[base]
    # Diversify only where the user requests suitability/quality or budget use.
    if not protected and (policy['quality_priority'] or policy['spending_intent']=='near_budget'):
        leads=plan.get('shopping_search_leads',[])
        if isinstance(leads,list):
            for lead in leads[:4]:
                lead=clean(lead,100).strip()
                if len(lead)>=2 and lead not in queries and (not category(base) or category(lead)==category(base)): queries.append(lead)
        fallback={'태블릿':['태블릿 펜','태블릿 256GB'],'헤드폰':['헤드폰 노이즈캔슬링','헤드폰 오버이어'],'노트북':['노트북 16GB','노트북 경량'],'키보드':['키보드 무선','키보드 저소음']}
        for lead in fallback.get(category(base),[]):
            if lead not in queries: queries.append(lead)
    return queries[:3]


def rank_candidates(report,policy):
    """Order evidence tiers first, then comparable basis groups, never pairwise price comparisons."""
    from providers.evidence import evaluate_conditions, associated_pages, attach_observations
    from providers.price_facts import listing_price_facts
    from providers.matching import ListingText, parse_anchor, mentions, is_accessory
    cap,spending=policy['budget_ceiling_krw'],policy['spending_intent']
    sources={s['id']:s for s in report['sources'] if s.get('id')}
    attach_observations(report,sources)
    prices=spending=='cheapest' or (spending=='near_budget' and cap is not None)
    groups,positions,rows,others={},{},[],[]
    pending=set()
    for c in report['candidates']:
        if c.get('evidence_kind')!='shopping_listing': others.append(c); continue
        linked=[sources[s] for s in c.get('source_ids',[]) if s in sources and not sources[s].get('excluded') and sources[s].get('evidence_kind')!='web_page']
        linked.extend(associated_pages(c,[s for s in sources.values() if s.get('evidence_kind')=='web_page']))
        provider=c.get('provider') or next((s.get('provider') for s in linked if s.get('evidence_kind')=='shopping_listing'),'') or ''
        positions[provider]=positions.get(provider,0)+1
        pos=c.get('result_position')
        if type(pos) is not int:
            original=re.fullmatch(r"(?:danawa|coupang)(?:-\d+)+-(\d+)",str(c.get('id','')))
            pos=int(original[1]) if original else positions[provider]
        c['result_position']=pos
        anchors=[parse_anchor(a) for a in policy.get('identity_anchors',[]) if a]
        title=c.get('title') or c.get('name','')
        identity=' '.join([title,c.get('model') or '',c.get('maker') or '',c.get('categories') or ''])
        accessory=anchors and not policy.get('accessory_requested') and is_accessory(anchors[0],ListingText(title))
        needs_match=provider not in ('danawa','kskill_coupang') or any(MODEL_TOKEN.search(a) for a in policy.get('identity_anchors',[]))
        irrelevant=anchors and needs_match and not any(mentions(a,identity) for a in anchors)
        cells=evaluate_conditions(policy['criteria'],linked)
        c['source_ids']=list(dict.fromkeys([*c.get('source_ids',[]),*(sid for v in cells for sid in v['source_ids'])]))
        c.update(condition_cells=cells,quality_evidence='unverified',**listing_price_facts(c))
        stated=[v for v in cells if v['state']=='stated']
        c['criterion_evidence']=[{'criterion':v['criterion'],'basis':v['field'],'source_ids':v['source_ids']} for v in stated]
        contradiction=next((v for v in cells if v['state']=='contradicted' and v['level']=='must'),None)
        price=c.get('price_krw'); known=type(price) is int and price>0
        over=cap is not None and known and price>cap
        if over or contradiction or accessory or irrelevant:
            if accessory: code,reason='accessory','요청한 본체가 아니라 액세서리로 표기돼 있어요.'
            elif irrelevant: code,reason='irrelevant','상품 표기에서 요청한 품목이나 모델을 확인할 수 없어요.'
            elif over: code,reason='over_budget','표시 가격이 예산 상한을 넘어요.'
            else: code,reason='must_contradiction',f'필수 조건과 다른 표기가 있어요: {contradiction["quote"]}'
            report.setdefault('rejected_candidates',[]).append({**c,'code':code,'reason':reason})
            pending.update((s['id'],reason) for s in linked)
            if over: report['excluded_over_budget_count']=report.get('excluded_over_budget_count',0)+1
            continue
        c['budget_fit']='within' if known and cap is not None else 'unverified'
        reason=' · '.join(v['quote'] for v in stated)
        c['reason']=(f'요청 조건에 해당하는 표기가 있어요: {reason}.' if reason else '요청 조건에 맞는지는 아직 확인하지 못했어요.')
        if not known: c['reason']+=' 표시 가격을 확인해야 해요.'
        elif prices and c.get('price_basis'):
            c['reason']+=' 같은 기준에서 낮은 표시 가격을 우선해요.' if spending=='cheapest' else ' 같은 기준에서 예산에 가까운 표시 가격을 우선해요.'
        key=(provider,str(c.get('listing_identity') or c.get('url') or c.get('id')))
        tier=(sum(v['state']=='unknown' and v['level']=='must' for v in cells),-sum(v['level']=='prefer' for v in stated))
        basis=c.get('price_basis')
        group=(tier,basis or str(key))
        groups[group]=min(groups.get(group,pos),pos)
        sort_price=(not known, (-price if spending=='near_budget' else price) if known else 0)
        rows.append((tier,group,sort_price,pos,key,c))
    def order(row):
        tier,group,price,pos,key,_=row
        return (tier,groups[group],group[1],price,pos,key) if prices else (tier,pos,key)
    report['candidates']=[r[-1] for r in sorted(rows,key=order)]+others
    used={sid for c in report['candidates'] for sid in c.get('source_ids',[])}
    for sid,reason in sorted(pending):
        if sid not in used: sources[sid].update(excluded=True,exclusion_reason=reason)
    report['ranking_basis']='필수 조건의 미확인 수와 선호 조건 표기를 먼저 비교해요. 가격 선호가 있으면 같은 표시 기준 안에서 비교하고, 동률은 원래 검색 순서를 따라요.'
    for label in dict.fromkeys(v['criterion'] for r in rows for v in r[-1]['condition_cells'] if v['state']=='unknown'):
        report.setdefault('uncertainties',[]).append(f'‘{label}’ 조건은 어떤 후보에서 확인할 수 있을까요?')
