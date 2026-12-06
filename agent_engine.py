"""One deterministic decision engine; supplied data never triggers external calls."""
import hashlib
import math
import re
import time
import uuid
from datetime import datetime, timedelta, timezone
from fractions import Fraction

from agent_contract import AgentError, POLICY_VERSION, SCHEMA_VERSION, utc_now, validate_request
from jev_service import JevService

STALE_AFTER_SECONDS = 24 * 60 * 60
_PARSER = JevService.__new__(JevService)  # Only stateless title parsers; no environment/key lookup.
REASONS = ('accessory','variant_mismatch','over_budget','invalid_listing','hard_constraint_mismatch')
QUESTIONS = {
    'verify_listing':'판매·예약 페이지에서 상품, 옵션, 최신 가격과 이용 가능 여부를 마지막으로 확인해주세요.',
    'quantity_unknown':'이 가격에 포함된 상품 또는 예약 단위는 몇 개인가요?',
    'quantity_conflict':'제목과 수량 또는 옵션 조건이 다릅니다. 실제 포함 수량을 확인해주세요.',
    'shipping_unknown':'필요 수량 전체를 주문할 때 배송비는 얼마인가요?',
    'multi_pack_shipping':'여러 묶음을 함께 주문할 때 적용되는 배송비를 확인해주세요.',
    'variant_unconfirmed':'찾는 상품과 브랜드·규격·옵션이 같은지 확인해주세요.',
    'stale_offer':'확인한 지 24시간이 지난 가격과 조건을 다시 확인해주세요.',
    'condition_unconfirmed':'중고·리퍼·구독 또는 조건부 판매 여부를 확인해주세요.',
    'price_basis_unknown':'이 금액의 청구 주기가 선택한 예산 주기와 같은가요?',
}
FIELD_LABELS={'brand':'브랜드','variant':'규격·옵션','size':'크기','color':'색상','delivery_days':'배송 소요일','returnable':'반품 가능 여부','available':'이용 가능 여부','cancellation_free':'무료 취소 여부','wheelchair_accessible':'휠체어 접근 가능 여부','recurring':'정기 결제 여부','duration_minutes':'포함된 이용 시간(분)','location':'장소','billing_period':'청구 주기'}


def _compact(text):
    return re.sub(r'[^0-9a-z가-힣]','',text.casefold())


def _quantity_in_title(title):
    explicit=bool(re.search(r'\d+\s*(?:개입|개|병|캔|봉|팩|포|입|ea|대)|단품|단일|\d+\s*\+\s*\d+',title,re.I))
    return _PARSER._parse_quantity(title,'single') if explicit else None


def _ambiguous(title):
    return bool(re.search(r'선택|옵션|랜덤|구매\s*시|[0-9]\s*[~～/]\s*[0-9]|\d+\s*개\s*/',title))


def _compare(actual, op, expected):
    if actual is None:return 'unknown'
    norm=lambda v:v.casefold() if isinstance(v,str) else v
    actual=norm(actual)
    if op=='in':passed=actual in [norm(v) for v in expected]
    elif op=='eq':passed=actual==norm(expected)
    elif op=='lte':passed=actual<=expected
    else:passed=actual>=expected
    return 'match' if passed else 'mismatch'


def _search_offers(request, search, now):
    if search is None:raise AgentError('provider_unavailable','상품 검색 제공자가 설정되지 않았습니다.',503)
    try:result=search(request['query'])
    except AgentError:raise
    except Exception:raise AgentError('upstream_error','상품 검색 제공자에 연결할 수 없습니다.',502) from None
    if not isinstance(result,dict):raise AgentError('upstream_error','상품 검색 응답을 처리할 수 없습니다.',502)
    status=result.get('source_status','ok')
    if status=='unconfigured':raise AgentError('provider_unavailable','상품 검색 제공자가 설정되지 않았습니다.',503)
    if status=='error' or result.get('is_mock'):raise AgentError('upstream_error','상품 검색 제공자에 연결할 수 없습니다.',502)
    raw=result.get('items',[])
    if not isinstance(raw,list) or len(raw)>100:raise AgentError('upstream_error','상품 검색 응답 범위를 확인할 수 없습니다.',502)
    observed=None
    collected=result.get('collected_at')
    if isinstance(collected,(int,float)) and not isinstance(collected,bool):
        try:observed=datetime.fromtimestamp(collected,timezone.utc).isoformat().replace('+00:00','Z')
        except (ValueError,OverflowError,OSError):pass
    offers=[];invalid=[];conditions=set()
    from decision_service import safe_url
    for index,item in enumerate(raw):
        oid='naver-'+str(index+1)
        if not isinstance(item,dict):invalid.append(oid);continue
        title=item.get('title','')
        if not isinstance(title,str):invalid.append(oid);continue
        oid='naver-'+hashlib.sha256(f"{item.get('product_id','')}|{item.get('link','')}|{title}|{index}".encode()).hexdigest()[:20]
        shipping=item.get('shipping_known') is True and type(item.get('shipping_fee')) is int and item['shipping_fee']>=0
        offer={'offer_id':oid,'title':title,'price_krw':item.get('lprice'),'quantity':_quantity_in_title(title),
               'shipping':{'fee_krw':item['shipping_fee'] if shipping else None,'scope':'one_pack' if shipping else 'unknown'},
               'url':safe_url(item.get('link')),'seller':item.get('mall_name',''),'observed_at':observed,'attributes':{},'evidence':{}}
        # Provider fields retain provenance; title-derived quantity is explicitly marked later.
        for field in ('brand',):
            if isinstance(item.get(field),str) and item[field].strip():offer['attributes'][field]=item[field]
        try:
            v=validate_request({k:v for k,v in {**request,'mode':'supplied','offers':[offer]}.items() if k!='query'},now=now)
            offers.append(v['offers'][0])
        except AgentError:invalid.append(oid);continue
        if item.get('condition_unknown') or str(item.get('product_type','1')) not in ('1','2','3',''):conditions.add(oid)
    return offers,invalid,conditions,{'input_mode':'search','source':'naver','trust':'provider_reported','observed_at':observed,'cache_hit':bool(result.get('cache_hit',False))},len(raw)


def decide(payload, *, search=None, now=None):
    started=time.monotonic();current=utc_now(now);request=validate_request(payload,now=current)
    target=request['target'];constraints=request['constraints'];is_product=target['kind']=='product'
    invalid_ids=[];provider_conditions=set()
    provenance={'input_mode':'supplied','source':'caller','trust':'caller_asserted','observed_at':None,'cache_hit':False}
    if request['mode']=='search':
        offers,invalid_ids,provider_conditions,provenance,received=_search_offers(request,search,current)
    else:offers=request['offers'];received=len(offers)
    checks=[];seen_checks=set();all_offers=[];excluded=[]
    counts={key:0 for key in REASONS};counts['invalid_listing']=len(invalid_ids)
    excluded.extend({'offer_id':oid,'reasons':['invalid_listing']} for oid in invalid_ids)
    for offer in offers:
        oid=offer['offer_id'];reasons=[];exclusion=[];blocking=False
        def check(code, field, *, block=True, rule_id=None):
            nonlocal blocking
            key=(code,oid,rule_id if rule_id is not None else field)
            if key in seen_checks:return
            seen_checks.add(key)
            question=(f"{FIELD_LABELS[field]} 조건의 값을 확인해주세요." if code=='attribute_unknown' else QUESTIONS[code])
            row={'offer_id':oid,'code':code,'field':field,'question':question,'blocking':block}
            if rule_id is not None:row['rule_id']=rule_id
            checks.append(row)
            if code not in reasons:reasons.append(code)
            blocking=blocking or block
        check('verify_listing','url',block=False)
        title=offer['title'];attrs=offer['attributes'];quantity=offer['quantity'];identity='title_candidate'
        if request['mode']=='search':reasons.append('inferred_from_title')
        if is_product:
            target_text=' '.join(str(target.get(k,'')) for k in ('name','brand','variant'))
            if any(word in title and word not in target_text for word in JevService.ACCESSORY_KEYWORDS):exclusion.append('accessory')
            if _compact(target['name']) not in _compact(title):
                identity='unconfirmed';check('variant_unconfirmed','name')
            for field in ('brand','variant'):
                expected=target.get(field)
                if not expected:continue
                actual=attrs.get(field)
                if actual is not None and actual.casefold()!=expected.casefold():exclusion.append('variant_mismatch');continue
                if actual is not None:continue
                if field=='variant':
                    tk,tv=_PARSER._parse_measure(expected);ak,av=_PARSER._parse_measure(title)
                    if tk and ak and (tk!=ak or abs(tv-av)>0.01):exclusion.append('variant_mismatch');continue
                    if tk and ak and tk==ak and abs(tv-av)<=0.01:continue
                if _compact(expected) not in _compact(title):
                    identity='unconfirmed';check('variant_unconfirmed',field)
            titled_quantity=_quantity_in_title(title)
            if _ambiguous(title) or (quantity is not None and titled_quantity is not None and titled_quantity!=quantity):
                check('quantity_conflict','quantity');quantity=None
            if any(term in title and term not in target_text for term in ('중고','리퍼','렌탈','구독','조건부','가입 시','카드 결제')) or oid in provider_conditions:
                check('condition_unconfirmed','title')
        if quantity is None:check('quantity_unknown','quantity')
        observed=offer.get('observed_at')
        if observed and (current-utc_now(observed)).total_seconds()>STALE_AFTER_SECONDS:check('stale_offer','observed_at')
        rule_results=[];score={'matched_weight':0,'total_weight':0,'unknown_weight':0}
        for rule in constraints['rules']:
            field=rule['field'];outcome=_compare(attrs.get(field),rule['op'],rule['value'])
            evidence=offer['evidence'].get(field)
            rule_results.append({'rule_id':rule['id'],'result':outcome,'evidence_ref':f"{oid}:{field}" if evidence else None})
            if evidence and evidence.get('observed_at') and (current-utc_now(evidence['observed_at'])).total_seconds()>STALE_AFTER_SECONDS:
                check('stale_offer',field)
            if rule['level']=='must':
                if outcome=='mismatch':exclusion.append('hard_constraint_mismatch')
                elif outcome=='unknown':check('attribute_unknown',field,rule_id=rule['id'])
            else:
                weight=rule['weight'];score['total_weight']+=weight
                if outcome=='match':score['matched_weight']+=weight
                elif outcome=='unknown':
                    score['unknown_weight']+=weight;check('attribute_unknown',field,block=False,rule_id=rule['id'])
        packs=math.ceil(constraints['quantity']/quantity) if quantity else None
        received_quantity=packs*quantity if packs else None
        overbuy=received_quantity-constraints['quantity'] if received_quantity else None
        lower=offer['price_krw']*packs if packs else offer['price_krw']
        total=None;shipping=offer['shipping'];basis_known=True
        if not is_product:
            basis_known=attrs.get('billing_period')==constraints['budget_period']
            if not basis_known:check('price_basis_unknown','billing_period')
            if packs and basis_known:total=offer['price_krw']*packs
            if not basis_known:lower=None
        elif packs:
            if shipping['scope']=='whole_order' or shipping['scope']=='one_pack' and packs==1:total=lower+shipping['fee_krw']
            elif shipping['scope']=='one_pack':check('multi_pack_shipping','shipping')
            else:check('shipping_unknown','shipping')
        elif shipping['scope']=='unknown':check('shipping_unknown','shipping')
        budget=constraints['budget_krw']
        if not basis_known:budget_fit='unknown'
        elif budget==0:budget_fit='no_cap'
        elif (total if total is not None else lower)>budget:budget_fit='over';exclusion.append('over_budget')
        elif total is None:budget_fit='unknown'
        else:budget_fit='within'
        if total is None:blocking=True
        row={'offer_id':oid,'title':title,'seller':offer['seller'],'url':offer['url'],'identity':identity,
             'quantity':quantity,'packs_needed':packs,'received_quantity':received_quantity,'overbuy':overbuy,
             'order_total_krw':total,'lower_bound_krw':lower,'unit_cost':{'numerator_krw':total,'denominator_units':received_quantity} if total is not None and received_quantity else None,
             'budget_fit':budget_fit,'preference_score':score,'rule_results':rule_results,
             'eligibility':'review' if blocking or exclusion else 'conditional','reason_codes':reasons,
             'provenance':{'source':provenance['source'],'trust':provenance['trust'],'observed_at':observed},
             'evidence':{field:offer['evidence'][field] for field in {r['field'] for r in constraints['rules']} if field in offer['evidence']}}
        full={**row,'attributes':attrs,'evidence':offer['evidence'],'excluded':bool(exclusion),'exclusion_reasons':list(dict.fromkeys(exclusion))}
        all_offers.append(full)
        if exclusion:
            for code in set(exclusion):counts[code]+=1
            excluded.append({'offer_id':oid,'reasons':list(dict.fromkeys(exclusion))})
    def ordering(row):
        amount=row['order_total_krw'] if row['order_total_krw'] is not None else row['lower_bound_krw']
        if amount is None:amount=float('inf')
        over=row['overbuy'] if row['overbuy'] is not None else float('inf')
        if constraints['priority']=='lowest_total':policy=(amount,over,row['offer_id'])
        elif constraints['priority']=='unit_value':policy=(Fraction(amount,row['received_quantity']) if row['received_quantity'] and amount != float('inf') else float('inf'),amount,row['offer_id'])
        else:policy=(over,amount,row['offer_id'])
        return (-row['preference_score']['matched_weight'],*policy)
    eligible=sorted([o for o in all_offers if not o['excluded'] and o['eligibility']=='conditional'],key=ordering)
    review=sorted([o for o in all_offers if not o['excluded'] and o['eligibility']=='review'],key=ordering)
    # Reserve a visible review slot when uncertainty might change the choice.
    selected=(eligible[:2]+review[:1]) if eligible and review else (eligible or review)[:3]
    if len(selected)<3:
        seen={o['offer_id'] for o in selected}
        selected.extend(o for o in eligible+review if o['offer_id'] not in seen)
        selected=selected[:3]
    shortlist=[{k:v for k,v in o.items() if k not in ('attributes','excluded','exclusion_reasons')} for o in selected]
    recommendation={'offer_id':eligible[0]['offer_id'],'basis':'known_inputs','verification_required':True} if eligible else None
    packet={'schema_version':SCHEMA_VERSION,'policy_version':POLICY_VERSION,'decision_id':str(uuid.uuid4()),'created_at':current.isoformat().replace('+00:00','Z'),
            'status':'ready' if eligible else 'needs_verification' if review else 'no_match','assurance':'input_conditional','is_example':request['example'],
            'input_summary':{'mode':request['mode'],'target':target,'constraints':constraints,'candidate_counts':{'conditional':len(eligible),'review':len(review),'excluded':len(excluded),'not_shown_review':len(review)-sum(o['eligibility']=='review' for o in selected)}},'recommendation':recommendation,'shortlist':shortlist,'checks':checks if request['detail']=='full' else [c for c in checks if c['offer_id'] in {o['offer_id'] for o in selected}],
            'exclusions':{'count':len(excluded),'by_reason':counts},'provenance':provenance,
            'metrics':{'offers_received':received,'offers_evaluated':received,'offers_returned':len(shortlist),'engine_ms':round((time.monotonic()-started)*1000,3)}}
    if request['detail']=='full':packet['all_offers']=all_offers;packet['exclusions']['items']=excluded
    return packet
