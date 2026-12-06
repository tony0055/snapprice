"""Deterministic purchase calculations; listing text is evidence, not verification."""
import hashlib
import math
from urllib.parse import urlsplit


def safe_url(value):
    if not isinstance(value, str) or any(ord(c) < 32 for c in value):
        return ''
    try:
        p = urlsplit(value)
        return value if p.scheme in ('http', 'https') and p.hostname and not p.username and not p.password else ''
    except ValueError:
        return ''


def build_decision(ranking_result, preferences):
    prefs = {'quantity': 1, 'budget': 30000, 'priority': 'balanced', **preferences}
    desired, budget = prefs['quantity'], prefs['budget']
    items = []
    for raw in ranking_result.get('top_items', []):
        item = dict(raw)
        price = item.get('lprice', 0)
        if not isinstance(price, (int, float)) or price <= 0:
            continue
        q = item.get('quantity') if item.get('quantity_known', False) else None
        known = item.get('shipping_known') is True and isinstance(item.get('shipping_fee'), int) and item['shipping_fee'] >= 0
        fee = item.get('shipping_fee') if known else None
        total = price + fee if known else None
        packs = math.ceil(desired / q) if q else None
        received = packs * q if q else None
        # A listing's delivery charge says nothing about multiple packs in one order.
        order_total = total if packs == 1 else None
        lower = price * packs if packs else price
        fit = 'no_cap' if budget == 0 else ('within' if order_total is not None and order_total <= budget else 'over' if lower > budget or order_total is not None and order_total > budget else 'unknown')
        reason = '제목 기준 상품·규격 후보입니다. 판매 페이지에서 옵션을 확인하세요.'
        if not q: reason = '포장 수량이 없어 필요한 개수와 결제액을 계산할 수 없습니다.'
        elif packs > 1: reason = f'{packs}묶음 구매 시 {received}개입니다. 복수 묶음 배송 조건을 확인하세요.'
        elif not known: reason = '배송비 미확인: 표시 상품가는 결제액의 하한입니다.'
        elif fit == 'over': reason = '배송비 포함 결제액이 예산을 넘습니다.'
        elif received > desired: reason = f'필요량보다 {received-desired}개 많습니다. 보관·소비 계획을 확인하세요.'
        identity = '|'.join(str(item.get(k,'')) for k in ('source','product_id','link','title','mall_name'))
        item.update(id=hashlib.sha256(identity.encode()).hexdigest()[:20],link=safe_url(item.get('link')),image=safe_url(item.get('image')),
                    quantity=q,quantity_known=bool(q),shipping_known=known,shipping_fee=fee,total_price=total,
                    unit_price=round(price/q,2) if q else None,unit_total_price=round(total/q,2) if q and total is not None else None,
                    estimated_total=price,estimated_order_total=lower,packs_needed=packs,received_quantity=received,
                    order_total=order_total,overbuy=received-desired if received else None,
                    shipping_assumption='복수 묶음 배송비 미확인' if packs and packs>1 else '배송비 미확인' if not known else '',
                    budget_fit=fit,quantity_fit='unknown' if not q else 'excess' if received>desired else 'exact',
                    exact_match=bool(item.get('exact_match')),match_label='상품명·규격 후보' if item.get('exact_match') else '동일 상품 확인 필요',
                    match_reason=item.get('filter_reason','제목만으로 동일 상품을 확정할 수 없습니다.'),decision_reason=reason)
        items.append(item)
    eligible=[i for i in items if i['exact_match'] and i['order_total'] is not None and i['budget_fit'] in ('within','no_cap')]
    priority=prefs['priority']
    if priority=='unit_value': key=lambda i:(i['unit_total_price'],i['order_total'])
    elif priority=='lowest_total': key=lambda i:(i['order_total'],i['overbuy'])
    else: key=lambda i:(i['overbuy'],i['order_total'])
    chosen=min(eligible,key=key) if eligible else None
    def review_key(i):
        lower = i['estimated_order_total']
        unit = lower / i['received_quantity'] if i['received_quantity'] else float('inf')
        cost = (unit, lower) if priority == 'unit_value' else (lower, i['overbuy'] or 0) if priority == 'lowest_total' else (i['overbuy'] or 0, lower)
        return (not i['exact_match'], i['quantity'] is None, i['budget_fit'] == 'over', *cost)
    items.sort(key=review_key)
    provisional = next((i for i in items if i['exact_match'] and i['quantity'] and i['order_total'] is None and i['budget_fit'] != 'over'), None)
    kind = 'confirmed' if chosen else 'check_shipping' if provisional else 'none'
    headline = '조건에 맞는 구매 후보가 있어요' if chosen else '배송비를 확인할 우선 후보가 있어요' if provisional else '예산 안의 후보가 없어요' if items and all(i['budget_fit']=='over' for i in items) else '확인 후 결정할 항목이 있어요' if items else '비교할 상품이 없어요'
    explanation = ('확인된 배송 조건과 제목 기준 후보 중 '+{'balanced':'필요 수량에 가까운 구성','lowest_total':'결제액이 낮은 구성','unit_value':'개당 금액이 낮은 구성'}[priority]+'입니다. 구매 전 옵션과 최신 가격을 확인하세요.') if chosen else '상품가 하한과 필요한 수량으로 확인 순서를 정했습니다. 배송비와 복수 묶음 조건에 따라 결제액·순위·예산 적합성이 달라집니다.' if provisional else '동일 상품 여부, 수량, 배송비와 예산을 모두 충족하는 후보를 확정할 수 없습니다.'
    return {'items':items,'recommended_id':chosen['id'] if chosen else None,
            'review_first_id': provisional['id'] if provisional and not chosen else None,
            'recommendation_kind':kind,'headline':headline,'explanation':explanation,'preferences':prefs}
