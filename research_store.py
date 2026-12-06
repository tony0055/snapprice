"""Owner-scoped durable research jobs; bounded single-instance worker admission."""
import json
import re
from typing import TypedDict
import secrets
import time
from datetime import datetime, timezone


def now_iso():
    return datetime.now(timezone.utc).isoformat()


STAGES = [('plan','질문 정리'),('discover','상품과 근거 검색'),('reviews','사용 후기 조사'),('synthesize','비교 보고서 작성')]

class ModelGroup(TypedDict):
    candidate_ids: list[str]
    tokens: list[str]


_VARIANT = re.compile(
    r'(?<![\w-])(?:(?P<capacity>\d+(?:\.\d+)?\s*(?:TB|GB|MB|mL|L))'
    r'|(?P<size>\d+(?:\.\d+)?\s*(?:인치|inch|cm|mm))'
    r'|(?P<color>블랙|검정|화이트|흰색|실버|그레이|네이비|핑크|블루|black|white|silver|grey|gray|blue)'
    r'|(?P<count>[1-9]\d{0,2}\s*(?:개입|개|팩|대|병|pack|packs)))(?![\w-])', re.I)
_UNRESOLVED = re.compile(r'/|~|～|택일|선택|또는|랜덤|중고|리퍼|증정|\+|품목코드|판매자\s*코드|\b(?:SKU|or|refurbished)\b', re.I)


def model_groups(candidates: list[dict]) -> list[ModelGroup]:
    """Display groups only: neither collapse offers nor manufacture a default variant."""
    from providers.common import public_url
    from providers.preferences import MODEL_TOKEN
    from providers.site_catalog import host_for, shop_for
    groups: dict[tuple, ModelGroup] = {}
    sites: dict[tuple, set[str]] = {}
    for row in candidates:
        if row.get('evidence_kind') != 'shopping_listing' or row.get('excluded') or not row.get('id'):
            continue
        url = public_url(row.get('url'))
        title = row.get('title') or row.get('name') or ''
        option = row.get('option') or ''
        labels = ' '.join((title, option, row.get('pack_label') or ''))
        if not url or _UNRESOLVED.search(labels) or _VARIANT.sub('', option).strip(' ,·|'):
            continue
        models = set(MODEL_TOKEN.findall(title))
        model = row.get('model')
        if model:
            if not MODEL_TOKEN.fullmatch(model) or models - {model}:
                continue
            models.add(model)
        if len(models) != 1:
            continue
        model, = models
        dimensions = {}
        for match in _VARIANT.finditer(labels):
            dimensions.setdefault(match.lastgroup, set()).add(match[0])
        required = {'color', 'count'}
        if re.search(r'노트북|태블릿|스마트폰|laptop|tablet|phone', title, re.I):
            required.update(('capacity', 'size'))
        elif re.search(r'모니터|신발|monitor|shoes', title, re.I):
            required.add('size')
        elif not re.search(r'헤드폰|이어폰|헤드셋|headphone|headset', title, re.I):
            required.update(('capacity', 'size'))
        if not required.issubset(dimensions) or any(len(tokens) != 1 for tokens in dimensions.values()):
            continue
        count = next(iter(dimensions['count']))
        if row.get('pack_size') not in (None, int(re.match(r'\d+', count)[0])):
            continue
        if any(m[0] not in dimensions.get(m.lastgroup, ()) for spec in row.get('specs') or []
               for m in _VARIANT.finditer(spec)):
            continue
        tokens = [model, *(next(iter(dimensions[k])) for k in ('capacity', 'size', 'color', 'count') if k in dimensions)]
        # Unparsed title words (e.g. Pro, Max, bundle contents) must also agree.
        pack = row.get('pack_total_capacity') or {}
        key = (' '.join(_VARIANT.sub(' ', title).split()), row.get('maker'), row.get('brand'),
               pack.get('amount'), pack.get('unit'), tuple(tokens))
        host = host_for(url)
        site = shop_for(host)
        # Unknown subdomains are not proof of different shops. A shared suffix
        # can suppress a group; it never creates a false second retailer.
        sites.setdefault(key, set()).add(site if site != host else '.'.join(host.split('.')[-2:]))
        groups.setdefault(key, {'candidate_ids': [], 'tokens': tokens})['candidate_ids'].append(row['id'])
    return [g for key, g in groups.items() if len(sites[key]) >= 2]


def canonicalize(report):
    """One vote per provider offer. Preserve independently observed public link spellings for old clients."""
    sources, by_key, remap, aliases = {}, {}, {}, {}
    # An offer eligible for one compare target must survive a mismatch on the other target.
    for source in sorted(report['sources'], key=lambda s: bool(s.get('excluded'))):
        sid = source['id']
        source.setdefault('retrieved_via', 'server')
        key = (source.get('provider'), source.get('evidence_kind'), source.get('listing_identity') or source.get('url') or sid, source.get('option'))
        canonical = by_key.setdefault(key, sid)
        remap[sid] = canonical
        if canonical == sid:
            sources.setdefault(sid, source)
        elif source.get('url') != sources[canonical].get('url') and not source.get('excluded'):
            aliases.setdefault(canonical, {})[sid] = {**source, 'canonical_source_id':canonical}
    report['sources'] = list(sources.values())
    kept = {}
    for row in report['candidates']:
        sid = remap.get(row['id'], row['id'])
        row['source_ids'] = list(dict.fromkeys(remap.get(v,v) for v in row['source_ids']))
        if sid not in kept:
            kept[sid] = {**row,'id':sid}
    report['candidates'] = list(kept.values())
    rejected = {}
    for row in report.get('rejected_candidates',[]):
        sid = remap.get(row['id'],row['id'])
        if sid not in kept:
            rejected.setdefault(sid, {**row,'id':sid,'source_ids':[sid]})
    report['rejected_candidates'] = list(rejected.values())
    report['excluded_over_budget_count'] = sum(r.get('code')=='over_budget' for r in rejected.values())
    report['excluded_irrelevant_count'] = sum(bool(s.get('excluded')) for s in sources.values()) - report['excluded_over_budget_count']
    return aliases


class ActiveResearchRun(RuntimeError):
    """The owner tried to delete a run while a worker still owns it."""


class ResearchStore:
    def __init__(self, store):
        self.store=store
        with store.connect() as db:
            db.executescript('''CREATE TABLE IF NOT EXISTS research_runs(
                id TEXT PRIMARY KEY, owner TEXT NOT NULL, created REAL NOT NULL,
                updated REAL NOT NULL, status TEXT NOT NULL, payload TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS research_owner ON research_runs(owner,created);
                CREATE TABLE IF NOT EXISTS research_provider_health(
                provider TEXT PRIMARY KEY, checked_at TEXT NOT NULL, status TEXT NOT NULL);''')

    def _expire(self, db):
        rows=db.execute("SELECT id,payload FROM research_runs WHERE status IN ('queued','running') AND updated<?",(time.time()-600,)).fetchall()
        for row in rows:
            p=json.loads(row['payload']); p.update(status='failed',updated_at=now_iso(),error={'code':'interrupted','message':'작업 연결이 중단됐습니다. 새로 조사해주세요.'})
            for stage in p['stages']:
                if stage['status']=='running': stage.update(status='failed',detail='작업 연결 중단')
                elif stage['status']=='pending': stage.update(status='skipped',detail='작업 중단으로 실행하지 않음')
            db.execute('UPDATE research_runs SET status=?,payload=? WHERE id=?',('failed',json.dumps(p,ensure_ascii=False),row['id']))
        db.execute('DELETE FROM research_runs WHERE owner LIKE ? AND substr(owner,5) NOT IN (SELECT id FROM sessions)',('web:%',))

    def create(self, owner, payload):
        with self.store.connect() as db:
            db.execute('BEGIN IMMEDIATE'); self._expire(db)
            if db.execute("SELECT count(*) FROM research_runs WHERE status IN ('queued','running')").fetchone()[0]>=4 or db.execute("SELECT count(*) FROM research_runs WHERE owner=? AND status IN ('queued','running')",(owner,)).fetchone()[0]>=2:
                raise OverflowError('active capacity')
            if db.execute('SELECT count(*) FROM research_runs').fetchone()[0]>=10000:
                raise OverflowError('storage capacity')
            stamp=now_iso(); ident=secrets.token_urlsafe(16)
            run={**payload,'run_id':ident,'status':'queued','created_at':stamp,'updated_at':stamp,'report':None,'error':None,'stages':[{'id':i,'label':label,'status':'pending','detail':''} for i,label in STAGES]}
            db.execute('INSERT INTO research_runs VALUES(?,?,?,?,?,?)',(ident,owner,time.time(),time.time(),'queued',json.dumps(run,ensure_ascii=False)))
            db.execute("DELETE FROM research_runs WHERE owner=? AND status NOT IN ('queued','running') AND id NOT IN (SELECT id FROM research_runs WHERE owner=? ORDER BY created DESC LIMIT 50)",(owner,owner))
            return run

    def get(self,owner,ident):
        with self.store.connect() as db:
            self._expire(db)
            row=db.execute('SELECT payload FROM research_runs WHERE owner=? AND id=?',(owner,ident)).fetchone()
            return json.loads(row[0]) if row else None

    def list(self,owner, *, summary=False):
        with self.store.connect() as db:
            self._expire(db)
            if summary:
                rows = db.execute("""SELECT id AS run_id, status, json_extract(payload,'$.query') AS query,
                    json_extract(payload,'$.parent_run_id') AS parent_run_id,
                    json_extract(payload,'$.workflow') AS workflow, json_extract(payload,'$.created_at') AS created_at,
                    json_extract(payload,'$.updated_at') AS updated_at FROM research_runs
                    WHERE owner=? ORDER BY created DESC LIMIT 50""", (owner,))
                return [dict(row) for row in rows]
            return [json.loads(row[0]) for row in db.execute('SELECT payload FROM research_runs WHERE owner=? ORDER BY created DESC LIMIT 50',(owner,))]

    def update(self,owner,ident,**changes):
        with self.store.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row=db.execute('SELECT payload FROM research_runs WHERE owner=? AND id=?',(owner,ident)).fetchone()
            if not row: return None
            p=json.loads(row[0]); p.update(changes,updated_at=now_iso())
            db.execute('UPDATE research_runs SET status=?,updated=?,payload=? WHERE owner=? AND id=?',(p['status'],time.time(),json.dumps(p,ensure_ascii=False,allow_nan=False),owner,ident))
            return p

    def delete(self,owner,ident):
        with self.store.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row=db.execute('SELECT status FROM research_runs WHERE owner=? AND id=?',(owner,ident)).fetchone()
            if not row: return False
            if row[0] in ('queued','running'): raise ActiveResearchRun
            db.execute('DELETE FROM research_runs WHERE owner=? AND id=?',(owner,ident)); return True

    def delete_owner(self,owner):
        with self.store.connect() as db:
            db.execute('DELETE FROM research_runs WHERE owner=?',(owner,))

    def health(self,provider=None,status=None):
        with self.store.connect() as db:
            if provider and status:
                db.execute('INSERT OR REPLACE INTO research_provider_health VALUES(?,?,?)',(provider,now_iso(),status))
            return {r['provider']:{'last_checked_at':r['checked_at'],'last_result':r['status']} for r in db.execute('SELECT * FROM research_provider_health')}
