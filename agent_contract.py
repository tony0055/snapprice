"""Strict v1 input contract shared by browser, HTTP and tool adapters."""
import copy
import json
import math
import re
import unicodedata
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

MAX_REQUEST_BYTES = 256 * 1024
SCHEMA_VERSION = '1.0'
POLICY_VERSION = 'kr-purchase-1'
PRODUCT_FIELDS = {'brand':'string','variant':'string','size':'string','color':'string','delivery_days':'nonnegative','returnable':'bool'}
SERVICE_FIELDS = {'available':'bool','cancellation_free':'bool','wheelchair_accessible':'bool','recurring':'bool','duration_minutes':'positive','location':'string','billing_period':'period'}


class AgentError(ValueError):
    def __init__(self, code, message, status=400):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


def invalid(message='요청 형식 또는 조건 값을 확인해주세요.'):
    raise AgentError('invalid_input', message)


def utc_now(now=None):
    if now is None:
        return datetime.now(timezone.utc)
    if isinstance(now, str):
        now = datetime.fromisoformat(now.replace('Z','+00:00'))
    if not isinstance(now, datetime) or now.tzinfo is None:
        raise ValueError('now must be a timezone-aware datetime')
    return now.astimezone(timezone.utc)


def object_fields(value, allowed, required=()):
    if not isinstance(value, dict) or set(value) - set(allowed) or set(required) - set(value):
        invalid('알 수 없는 필드 또는 누락된 필수 필드가 있습니다.')


def text(value, minimum=0, maximum=240):
    if not isinstance(value,str) or any(unicodedata.category(c)=='Cc' for c in value):
        invalid('문자열 형식이나 제어문자를 확인해주세요.')
    value=unicodedata.normalize('NFC',value).strip()
    if not minimum <= len(value) <= maximum:
        invalid('문자열 길이를 확인해주세요.')
    return value


def integer(value, minimum, maximum):
    if type(value) is not int or not minimum <= value <= maximum:
        invalid('정수 값의 범위를 확인해주세요.')
    return value


def enum(value, values):
    if value not in values or not isinstance(value,str):
        invalid('지원하지 않는 선택 값입니다.')
    return value


def timestamp(value, now):
    if value is None:
        return None
    value=text(value,1,40)
    if not re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|\+00:00)',value):
        invalid('시각은 UTC RFC3339 형식이어야 합니다.')
    try:
        parsed=datetime.fromisoformat(value.replace('Z','+00:00'))
    except ValueError:
        invalid('올바른 시각을 입력해주세요.')
    if parsed > now + timedelta(minutes=5):
        invalid('관측 시각은 현재보다 5분 넘게 미래일 수 없습니다.')
    return parsed.isoformat().replace('+00:00','Z')


def url(value):
    value=text(value,0,2048)
    if not value:
        return ''
    try:
        parsed=urlsplit(value)
        if parsed.scheme not in ('http','https') or not parsed.hostname or parsed.username is not None or parsed.password is not None or '\\' in value or any(c.isspace() for c in value):
            invalid('링크는 인증정보 없는 HTTP(S) 주소여야 합니다.')
        parsed.port
    except ValueError:
        invalid('링크 형식을 확인해주세요.')
    return value


def scalar(value, kind):
    if value is None:
        return None
    if kind=='string':
        return text(value,1,240)
    if kind=='period':
        return enum(value,('one_time','monthly'))
    if kind=='bool':
        if type(value) is not bool:
            invalid('참/거짓 값이 필요합니다.')
        return value
    if isinstance(value,bool) or not isinstance(value,(int,float)) or (isinstance(value,float) and not math.isfinite(value)) or (value <= 0 if kind=='positive' else value < 0):
        invalid('유한한 숫자 값과 범위를 확인해주세요.')
    return value


def validate_request(payload, *, now=None):
    """Return an independent normalized request; discard untrusted context_note."""
    current=utc_now(now)
    try:
        encoded=json.dumps(payload,ensure_ascii=False,allow_nan=False).encode('utf-8')
    except (TypeError,ValueError,OverflowError):
        invalid()
    if len(encoded)>MAX_REQUEST_BYTES:
        raise AgentError('request_too_large','요청은 256KiB 이하여야 합니다.',413)
    object_fields(payload,('mode','target','constraints','detail','example','offers','query','context_note'),('mode','target','constraints'))
    p=copy.deepcopy(payload)
    if 'context_note' in p:
        text(p.pop('context_note'),0,1000)
    enum(p['mode'],('supplied','search'))
    p['detail']=enum(p.get('detail','compact'),('compact','full'))
    p['example']=p.get('example',False)
    if type(p['example']) is not bool:
        invalid('example은 참/거짓 값이어야 합니다.')
    t=p['target'];object_fields(t,('kind','name','brand','variant'),('name',))
    t['kind']=enum(t.get('kind','product'),('product','service'));t['name']=text(t['name'],1,240)
    for field in ('brand','variant'):
        if field in t:t[field]=text(t[field],0,100)
    fields=PRODUCT_FIELDS if t['kind']=='product' else SERVICE_FIELDS
    c=p['constraints'];object_fields(c,('quantity','budget_krw','priority','budget_period','rules'),('quantity','budget_krw','priority'))
    c['quantity']=integer(c['quantity'],1,100);c['budget_krw']=integer(c['budget_krw'],0,10000000)
    c['priority']=enum(c['priority'],('balanced','lowest_total','unit_value'))
    c['budget_period']=enum(c.get('budget_period','one_time'),('one_time','monthly'))
    c['rules']=c.get('rules',[])
    if not isinstance(c['rules'],list) or len(c['rules'])>20:invalid('조건은 최대 20개입니다.')
    ids=set()
    for r in c['rules']:
        object_fields(r,('id','field','op','value','level','weight'),('id','field','op','value','level'))
        r['id']=text(r['id'],1,64)
        if r['id'] in ids:invalid('조건 id가 중복되었습니다.')
        ids.add(r['id']);r['field']=enum(r['field'],tuple(fields));kind=fields[r['field']]
        r['level']=enum(r['level'],('must','prefer'))
        if r['level']=='must' and 'weight' in r:invalid('필수 조건에는 가중치를 지정하지 않습니다.')
        if r['level']=='prefer':r['weight']=integer(r.get('weight',1),1,5)
        permitted=('eq','in') if kind in ('string','period') else ('eq',) if kind=='bool' else ('eq','lte','gte')
        enum(r['op'],permitted)
        values=r['value'] if r['op']=='in' else [r['value']]
        if not isinstance(values,list) or not 1<=len(values)<=10:invalid('in 조건은 1~10개 값을 받습니다.')
        if any(v is None for v in values):invalid('조건의 기대값은 모름일 수 없습니다.')
        values=[scalar(v,kind) for v in values];r['value']=values if r['op']=='in' else values[0]
        if t['kind']=='product' and r['field'] in ('brand','variant') and t.get(r['field']):
            if t[r['field']].casefold() not in [v.casefold() for v in values]:invalid('상품 정체성과 조건 값이 충돌합니다.')
    if p['mode']=='search':
        if 'offers' in p or 'query' not in p or p['example']:invalid('검색에는 query만 제공하며 예시 모드를 함께 사용할 수 없습니다.')
        p['query']=text(p['query'],1,240)
        if t['kind']=='service':raise AgentError('unsupported_mode','서비스는 확보한 후보를 직접 입력해 비교해주세요.',400)
    else:
        if 'query' in p or 'offers' not in p:invalid('직접 비교에는 offers만 제공해주세요.')
        if not isinstance(p['offers'],list) or not 1<=len(p['offers'])<=100:invalid('후보는 1~100개입니다.')
        ids=set()
        for o in p['offers']:
            object_fields(o,('offer_id','title','price_krw','quantity','shipping','url','seller','observed_at','attributes','evidence'),('offer_id','title','price_krw','quantity','shipping'))
            o['offer_id']=text(o['offer_id'],1,64)
            if o['offer_id'] in ids:invalid('후보 id가 중복되었습니다.')
            ids.add(o['offer_id']);o['title']=text(o['title'],1,500);o['price_krw']=integer(o['price_krw'],1,100000000)
            if o['quantity'] is not None:o['quantity']=integer(o['quantity'],1,1000)
            sh=o['shipping'];object_fields(sh,('fee_krw','scope'),('fee_krw','scope'))
            enum(sh['scope'],('one_pack','whole_order','unknown'))
            if sh['scope']=='unknown':
                if sh['fee_krw'] is not None:invalid('미확인 배송비는 null이어야 합니다.')
            else:sh['fee_krw']=integer(sh['fee_krw'],0,10000000)
            if t['kind']=='service' and sh!={'fee_krw':0,'scope':'whole_order'}:invalid('서비스의 배송 조건은 전체 예약 기준 0원이어야 합니다.')
            o['url']=url(o.get('url',''));o['seller']=text(o.get('seller',''),0,240);o['observed_at']=timestamp(o.get('observed_at'),current)
            o['attributes']=o.get('attributes',{});object_fields(o['attributes'],fields)
            for k,v in o['attributes'].items():o['attributes'][k]=scalar(v,fields[k])
            o['evidence']=o.get('evidence',{});object_fields(o['evidence'],fields)
            for k,e in o['evidence'].items():
                object_fields(e,('url','observed_at','note'))
                if 'url' in e:e['url']=url(e['url'])
                if 'observed_at' in e:e['observed_at']=timestamp(e['observed_at'],current)
                if 'note' in e:e['note']=text(e['note'],0,240)
    return p
