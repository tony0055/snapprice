"""Literal evidence for an explicitly requested shopping condition."""
import re
from copy import deepcopy
from decimal import Decimal
from typing import Literal, TypedDict
from providers.gemini import Summary


class ConditionCell(TypedDict):
    criterion: str
    level: Literal["must", "prefer"]
    state: Literal["stated", "contradicted", "unknown"]
    field: str | None
    quote: str | None
    source_ids: list[str]


# Each rule has a request vocabulary and a literal, bounded observation vocabulary.
_FEATURES = (
    (r"접이식|접을 수 있는|폴딩|foldable", r"접이식|폴딩|foldable"),
    (r"저소음|소음\s*적은|조용한", r"저소음|저소음형|quiet"),
    (r"노이즈\s*캔슬링|ANC", r"노이즈\s*캔슬링|ANC"),
    (r"펜(?:\s*포함)?", r"(?:스타일러스\s*)?펜\s*(?:포함|동봉)|펜(?=\s*(?:미포함|별매))"),
    (r"무선", r"무선|wireless"),
    (r"블루투스|Bluetooth", r"블루투스|Bluetooth"),
    (r"(?:128|256|512|16)\s*GB", None),
)
_SUBJECT = r"(?:본체\s*)?(?:무게|중량)|소음(?:도)?"
_MEASURE = r"\d+(?:\.\d+)?\s*(?:kg|g|dB)"
_LIMIT = re.compile(rf"(?:(?:{_SUBJECT})\s*[:：]?\s*)?({_MEASURE})\s*(이하|미만|이상|초과)", re.I)
_MUST = r"(?:반드시|필수(?:인|로)?|꼭|must(?:\s+have)?)"
_TAIL = r"(?:\s*(?:기능|지원|여부|필수|선호|필요|우선|이어야|해야|원해요|좋겠어요|있어야))*"
_NEG = r"미지원|미포함|불가능|불가|별매|없|아니|아닌|아님|아닙|지원하지\s*않|되지\s*않|않|(?:지원\s*)?안\s*(?:됨|돼|되|함|해)|제외|without|not\b|non[- ]"
_UNCERTAIN = re.compile(r"일\s*수|수도|모르|미확인|불명|미정|확인\s*필요|인지|경우|다면|으면|[?]|maybe|unknown",re.I)
_OTHER = re.compile(r"케이스|거치대|포장|패키지|먼지통|비교\s*대상|타\s*모델|다른\s*(?:모델|제품)|case\b|packag",re.I)


def _phrase(pattern: str) -> re.Pattern:
    return re.compile(rf"(?<![\w])(?:{pattern})(?=$|\W|(?:은|는|을|를|이(?:에요|다|며)|입니다)(?!\w))",re.I)


def requested_criteria(payload: dict, plan: dict) -> list[str]:
    """Keep user-entered labels; planner suggestions need a verbatim user span."""
    query = payload["query"]
    priorities = payload.get("priorities") or ""
    criteria = [s.strip() for s in re.split(r"[,;\n·]",priorities) if s.strip()]
    hints = plan.get("criteria")
    if isinstance(hints,list):
        criteria.extend(s for s in hints if isinstance(s,str) and s.strip() and s in query)
    for clause in re.split(r"[,;.!?\n]|\s+그리고\s+|(?:이고|하고)\s+",query):
        for pattern in [_LIMIT.pattern, *(p for p,_ in _FEATURES),r"가벼운\s*무게|착용감|오래\s*(?:써도|착용해도)\s*편한"]:
            expr = rf"(?<!\w)(?:{_MUST}\s*)?(?:{pattern}){_TAIL}(?!\w)"
            criteria.extend(m[0].strip() for m in re.finditer(expr,clause,re.I)
                            if not any(m[0].strip() in old for old in criteria))
        clause = clause.strip()
        if clause and not any(c in clause for c in criteria) and re.search(_MUST+r"|(?:좋겠|원해|중요|선호|있으면|되면|쓰고 싶|편한)",clause,re.I):
            criteria.append(clause)
    return [c for c in dict.fromkeys(criteria) if not (c=="무선" and c not in priorities and re.search(r"무선\s*청소기",query))]


def _spec_lines(source: dict):
    """The caller binds sources to a single listing. Video metadata is never a spec."""
    if source.get("excluded"): return
    kind = source.get("evidence_kind")
    if kind == "web_page":
        for quote in source.get("quotes",[]):
            if isinstance(quote,str): yield "quotes", quote
    if kind != "shopping_listing": return
    if isinstance(source.get("title"),str): yield "title", source["title"]
    for spec in (source.get("specs") or [])[:4]:
        if isinstance(spec,str): yield "specs", spec


def _scaled(text: str) -> tuple[Decimal,str]:
    value, unit = re.fullmatch(r"(\d+(?:\.\d+)?)\s*([a-z]+)",text,re.I).groups()
    return (Decimal(value)*1000,"g") if unit.lower()=="kg" else (Decimal(value),unit.lower())


def _selector(label: str):
    stripped = re.sub(_MUST,r"",label,flags=re.I).strip()
    numeric = _LIMIT.fullmatch(stripped)
    if numeric:
        limit,unit = _scaled(numeric[1])
        if (unit=="db" and re.search(r"무게|중량",stripped)) or (unit=="g" and "소음" in stripped): return None
        subject = "소음(?:도)?" if unit=="db" else "(?:본체\\s*)?(?:무게|중량)"
        pattern = re.compile(rf"(?<!\w){subject}\s*[:：]?\s*({_MEASURE})(?![A-Za-z0-9])",re.I)
        def numeric_matches(text: str):
            if _UNCERTAIN.search(text) or _OTHER.search(text) or re.search(_NEG,text,re.I): return
            for m in pattern.finditer(text):
                value,actual_unit = _scaled(m[1])
                if actual_unit != unit or re.search(r"~|～|\d\s*[-/]\s*\d|이상|이하|미만|초과",text): continue
                yield ({"이하":value<=limit,"미만":value<limit,"이상":value>=limit,"초과":value>limit}[numeric[2]], m[0])
        return numeric_matches
    for request, literal in _FEATURES:
        if not re.fullmatch(rf"(?:{request}){_TAIL}",stripped,re.I): continue
        expr = literal or re.escape(re.search(request,stripped,re.I)[0])
        token = _phrase(expr)
        def literal_matches(text: str):
            if _OTHER.search(text) or _UNCERTAIN.search(text): return
            for clause in re.split(r"[,;/·\n]",text):
                for m in token.finditer(clause):
                    # A negation is evidence only when attached to this feature.
                    if re.search(_NEG,clause,re.I):
                        suffix = re.match(rf"\s*(?:기능\s*)?(?:[은는을를]\s*)?(?:{_NEG})\w*",clause[m.end():],re.I)
                        prefix = re.search(r"(?:미지원|without|not|non)[- ]*$",clause[:m.start()],re.I)
                        if suffix or prefix:
                            yield False,clause[prefix.start() if prefix else m.start():m.end()+(suffix.end() if suffix else 0)]
                    else: yield True,m[0]
        return literal_matches
    return None


def evaluate_conditions(criteria: list[str], sources: list[dict]) -> list[ConditionCell]:
    cells = []
    for label in dict.fromkeys(criteria):
        mandatory=re.search(_MUST,label,re.I) and not re.search(r"필수.{0,4}(?:아니|아님|않)|꼭.{0,8}않|not\s+must",label,re.I)
        cell: ConditionCell = {"criterion":label, "level":"must" if mandatory else "prefer",
                               "state":"unknown", "field":None, "quote":None, "source_ids":[]}
        selector = _selector(label)
        if selector:
            hits = [(source["id"],field,text if field=="quotes" else quote,passed) for source in sources if source.get("id")
                    for field,text in _spec_lines(source) for passed,quote in selector(text)]
            if hits:
                cell["source_ids"] = list(dict.fromkeys(hit[0] for hit in hits))
                if len({hit[3] for hit in hits})==1:
                    cell.update(state="stated" if hits[0][3] else "contradicted",field=hits[0][1],quote=hits[0][2])
        cells.append(cell)
    return cells


def associated_pages(listing: dict, pages: list[dict]) -> list[dict]:
    """A shared category or a page title cannot establish the subject of a quotation."""
    from providers.preferences import MODEL_TOKEN
    model = listing.get("model")
    anchors = [model] if model and MODEL_TOKEN.search(model) else MODEL_TOKEN.findall(listing.get("title") or listing.get("name",""))
    if len(anchors)!=1: return []
    anchor = _phrase(re.escape(anchors[0]))
    result = []
    for page in pages:
        quotes = [q for q in page.get("quotes",[]) if isinstance(q,str) and anchor.search(q)
                  and not MODEL_TOKEN.search(anchor.sub(" ",q))]
        if quotes and not page.get("excluded"): result.append({**page,"quotes":quotes})
    return result


_SAVED = frozenset(("id","name","title","url","thumbnail","provider","evidence_kind","listing_identity",
    "result_position","observed_at","price_krw","price_basis","price_note","specs","maker","model","shop_count","rating",
    "review_count","pack_size","shipping_included_price_krw","shipping","free_shipping_claim","shipping_note",
    "affiliate","affiliate_disclosure","source_ids","quotes","metadata_signals","site","option","brand","observation_origin",
    "pack_total_capacity","pack_label","unit_price_text","make_date","is_rocket","categories"))


def attach_observations(report: dict, sources: dict) -> None:
    """Bind the adapter's candidate-side fields to their own source, never to siblings."""
    disclosure = report.get("affiliate_disclosure")
    for source in sources.values():
        if disclosure and source.get("affiliate"): source.setdefault("affiliate_disclosure",disclosure)
    for row in [*report.get("candidates",[]),*report.get("rejected_candidates",[])]:
        own = sources.get(row.get("id"))
        if not own:
            matches = [sources[s] for s in row.get("source_ids",[]) if s in sources and sources[s].get("listing_identity")
                       and sources[s]["listing_identity"]==row.get("listing_identity")]
            if len(matches)==1: own=matches[0]
        if not own: continue
        if own.get("affiliate"):
            row["affiliate"]=True
            if own.get("affiliate_disclosure"): row["affiliate_disclosure"]=own["affiliate_disclosure"]
        if own.get("excluded") or own.get("evidence_kind")!="shopping_listing" or own["id"] not in row.get("source_ids",[]): continue
        if own.get("title") != (row.get("title") or row.get("name")): continue
        for field in _SAVED - {"id","name","source_ids","provider","url","title","evidence_kind"}:
            if field in row: own.setdefault(field,row[field])


class SnapshotReport(Summary):
    report_version: int
    scope: Literal["parent_snapshot"]
    parent_query: str
    query: str
    query_plan: dict
    decision_policy: dict
    effective_budget_krw: int | None
    candidates: list[dict]
    rejected_candidates: list[dict]
    sources: list[dict]
    parent_delta: dict[str,list[str]]
    source_counts: dict[str,int]
    provider_errors: list[dict]
    provider: str
    partial: bool
    empty: bool
    outcome: Literal["usable","empty"]


def snapshot_reduce(parent: dict, payload: dict) -> SnapshotReport:
    """Re-evaluate a detached copy of only the retained parent listings and their evidence."""
    from providers.preferences import effective_policy, rank_candidates
    from providers.gemini import fact_pool, select_findings
    prior = parent["report"]
    policy = effective_policy(payload,parent)
    if not payload.get("priorities"):
        text = payload["query"].strip()
        if (text and policy["budget_origin"] not in ("form","question")
                and not requested_criteria(payload,{}) and text not in policy["criteria"]):
            policy["criteria"] = [*policy["criteria"],text]
    old = [c for c in prior.get("candidates",[]) if c.get("evidence_kind")=="shopping_listing" and not c.get("excluded")][:64]
    refs = {s for c in old for s in c.get("source_ids",[])}
    sources = [{k:deepcopy(v) for k,v in s.items() if k in _SAVED} for s in prior.get("sources",[])
               if s.get("id") in refs and s.get("evidence_kind") in ("shopping_listing","web_page") and not s.get("excluded")][:192]
    ids = {s["id"]:f"snap-s{i}" for i,s in enumerate(sources,1)}
    for s in sources: s["id"]=ids[s["id"]]
    copies = []
    for c in old:
        copied = {k:deepcopy(v) for k,v in c.items() if k in _SAVED}
        copied["source_ids"] = [ids[s] for s in c.get("source_ids",[]) if s in ids]
        if copied["source_ids"]: copies.append(copied)
    report = {"report_version":2,"scope":"parent_snapshot","parent_query":parent.get("query"),"query":payload["query"],
              "query_plan":{"budget_origin":policy["budget_origin"],"effective_budget_krw":policy["budget_ceiling_krw"]},
              "decision_policy":policy,"effective_budget_krw":policy["budget_ceiling_krw"],"candidates":copies,"sources":sources,
              "uncertainties":[],"rejected_candidates":[],"provider_errors":[],"provider":"parent_snapshot","partial":False}
    rank_candidates(report,policy)
    summary = select_findings(fact_pool(report))
    report.update({k:v for k,v in summary.items() if k!="uncertainties"})
    retained,unresolved=[],[]
    for c in report["candidates"]:
        unknown = (c.get("price_krw") is None and policy["budget_ceiling_krw"] is not None) or any(v["state"]=="unknown" for v in c["condition_cells"])
        if c.get("id"): (unresolved if unknown else retained).append(c["id"])
    report["parent_delta"]={"retained":retained,"unresolved":unresolved,"excluded":[c["id"] for c in report["rejected_candidates"] if c.get("id")]}
    excluded = sum(bool(s.get("excluded")) for s in sources)
    report.update(empty=not report["candidates"],outcome="usable" if report["candidates"] else "empty",
                  source_counts={"collected":len(sources),"used":len(sources)-excluded,"excluded":excluded})
    return report
