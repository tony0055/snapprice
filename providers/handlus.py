"""Bounded browser research: category-selected retailers, web discovery and verified product reads."""
from __future__ import annotations

import hashlib
from collections.abc import Callable, Mapping
from datetime import timezone
from itertools import zip_longest
from typing import NotRequired, Protocol, TypedDict
from dataclasses import replace

from handlus_store import HandlusError, HandlusStore
from providers.common import Trace, budget_cap
from providers.handlus_client import MCP, Packet, Window
from providers.matching import ListingText, judge_listing, parse_anchor, rejection_reason
from providers.observation_cache import RetrievalCall
from providers.site_catalog import CATALOG, LABELS, Listing, discovered, discovery_url, host_for, preferences, selected, shop_for
from providers.site_recipes import EMPTY, challenge, details, listing_rows, pages, structured, suggested


class BrowserReport(TypedDict):
    provider: str
    summary: str
    sources: list[Packet]
    candidates: list[Packet]
    rejected_candidates: list[Packet]
    search_queries: list[str]
    follow_up_questions: list[str]
    partial: bool
    retrieved_via: str
    excluded_over_budget_count: int
    excluded_irrelevant_count: int
    uncertainties: list[str]
    failures: list[dict[str,str]]
    sites: list[Packet]


class Connection(Protocol):
    store: HandlusStore
    def reader(self, partition: str, window: Window) -> tuple[MCP,dict[str,str]]: ...


class RunContext(TypedDict):
    handlus: Connection
    handlus_progress: NotRequired[Callable[[str,str],None]]


class ShoppingQuery(TypedDict):
    query: str
    workflow: NotRequired[str]
    shopping_search_query: NotRequired[str]
    shopping_search_queries: NotRequired[list[str]]
    search_query: NotRequired[str]
    product_anchor_query: NotRequired[str]
    budget_krw: NotRequired[int | None]
    sites: NotRequired[Packet]


class HandlusBrowserProvider:
    id = 'handlus'
    label = '내 브라우저'
    capabilities = ['discover','compare']
    config_keys = []

    def configured(self) -> bool:
        return True

    def run(self, payload: ShoppingQuery, context: RunContext | None, call: RetrievalCall | None = None) -> BrowserReport:
        service = context.get('handlus') if context else None
        if call is None or service is None:
            raise HandlusError('not_connected')
        end = call.clock()+45
        window = Window(min(end,call.deadline) if call.deadline is not None else end, call.clock, call.charge)
        client, target = service.reader(call.owner, window)
        query = payload.get('shopping_search_query') or payload.get('search_query') or payload['query']
        targets = payload.get('shopping_search_queries') if payload.get('workflow') == 'compare' else None
        queries = list(dict.fromkeys(targets[:2])) if isinstance(targets,list) and targets else [query]
        if 'sites' in payload:
            prefs=preferences(payload['sites'])
            service.store.save_sites(call.owner[4:],prefs)
        else:
            prefs = service.store.site_preferences(call.owner)
        client.initialize()
        sites = selected(' '.join(queries),prefs)
        searches = {s.search(q):s.id for s in sites for q in queries}
        progress = context.get('handlus_progress') if context else None
        states = dict.fromkeys(searches.values(),'searching')
        origins = {s.id:('visitor' if s.id in prefs.include else 'catalog') for s in sites}
        def emit(site: str, phase: str) -> None:
            states[site]=phase
            if progress:
                progress(site,phase)
        # Reserve one search-engine call and one product call, even with a small advertised batch cap.
        limit = client.batch_size
        urls = list(searches)[:2*limit]
        attempted = {searches[u] for u in urls}
        for site in list(states):
            emit(site,'searching' if site in attempted else 'skipped')
        batch = {}
        for i in range(0,len(urls),limit):
            batch.update(read_pages(client,target,urls[i:i+limit]))
        trace = Trace()
        failures: list[HandlusError] = []
        listings: dict[str,Listing] = {}
        pending = {}
        top = {url:shop_for(host_for(url)) for url in prefs.include if '://' in url and not prefs.blocked(shop_for(host_for(url)))}
        origins.update(dict.fromkeys(top.values(),'visitor'))
        cap = budget_cap(payload.get('budget_krw'))
        anchors = [parse_anchor(item) for item in queries] if len(queries)>1 else [parse_anchor(payload.get('product_anchor_query') or queries[0])]
        observed_at = call.wall().astimezone(timezone.utc).isoformat()
        def accept(rows: list[Listing]) -> None:
            for row in rows:
                original=listings.get(row.url)
                if not original:
                    listings[row.url]=row
                elif original.price is None and original.title==row.title and row.price is not None:
                    listings[row.url]=replace(original,price=row.price,option=original.option or row.option)
        succeeded = set()
        for url,site in searches.items():
            try:
                if url not in batch:
                    raise HandlusError('unavailable', site)
                text = batch[url]
                challenge(site,text)
                if site not in CATALOG:
                    links = discovered(text,query,set())
                    if site in links:
                        top[links[site]]=site
                    elif not EMPTY.search(text):
                        raise HandlusError('unavailable',site)
                else:
                    rows = structured(site,url,text)
                    if not rows:
                        try:
                            rows = listing_rows(site,text)
                        except HandlusError:
                            if CATALOG[site].parser:
                                raise
                            pending[url]=(site,text)
                            continue
                        if not CATALOG[site].parser and any(r.price is None for r in rows):
                            pending[url]=(site,text)
                    accept(rows)
                succeeded.add(site)
            except HandlusError as exc:
                failures.append(exc)
        web = discovery_url(' '.join(queries))
        emit('web_discovery','searching')
        try:
            results = read_pages(client,target,[web]).get(web,'')
            if not results:
                raise HandlusError('unavailable','web_discovery')
            challenge('web_discovery',results)
            for q in queries:
                for site,url in discovered(results,q,set(origins)|set(prefs.exclude)).items():
                    top[url]=site
                    origins[site]='discovered'
                    emit(site,'discovered')
        except HandlusError as exc:
            failures.append(HandlusError(exc.code,'web_discovery'))
        def extract(ambiguous: dict[str,tuple[str,str]]) -> None:
            try:
                extra = suggested(ambiguous,window)
            except HandlusError as exc:
                failures.extend(HandlusError(exc.code,s) for s,_ in ambiguous.values())
                return
            for url,(site,_) in ambiguous.items():
                if extra.get(url):
                    accept(extra[url])
                    succeeded.add(site)
                elif site not in succeeded:
                    failures.append(HandlusError('unavailable',site))
        extract(pending)
        queues = {}
        for row in listings.values():
            if (not cap or not row.price or row.price<=cap) and any(judge_listing(a,ListingText(row.title)) is None for a in anchors):
                queues.setdefault(row.site,[]).append(row)
        for group in zip_longest(*queues.values()):
            for row in group:
                if row:
                    top.setdefault(row.url,row.site)
        detail_data = {}
        for site in dict.fromkeys(top.values()):
            states.setdefault(site,'details')
        detail_batches = max(0,min(2,client.limit-client.count))
        details_urls = list(top)[:min(6,detail_batches*limit)]
        for url in list(top)[len(details_urls):]:
            if url not in listings:
                failures.append(HandlusError('unavailable',top[url]))
        for site in dict.fromkeys(top[u] for u in details_urls):
            emit(site,'details')
        pending = {}
        for i in range(0,len(details_urls),limit):
            group = details_urls[i:i+limit]
            try:
                products=read_pages(client,target,group)
            except HandlusError as exc:
                failures.extend(HandlusError(exc.code,top[u]) for u in details_urls[i:])
                break
            for url in group:
                site=top[url]
                try:
                    if not (text:=products.get(url)):
                        raise HandlusError('unavailable',site)
                    detail_data[url]=details(site,text)
                    for row in structured(site,url,text):
                        if row.url==url:
                            listings[url]=row
                    if url not in listings:
                        pending[url]=(site,text)
                    else:
                        succeeded.add(site)
                except HandlusError as exc:
                    failures.append(exc)
        extract(pending)
        for pos,row in enumerate(listings.values(),1):
            fields=project(row,observed_at,pos)
            if row.url in detail_data:
                fields.update(detail_data[row.url])
            specs = detail_data[row.url]['specs'] if row.url in detail_data else ()
            judgments = [judge_listing(a,ListingText(row.title,details=tuple(specs))) for a in anchors]
            reject = judgments[0] if all(judgments) else None
            if reject:
                trace.reject(fields,reject.code,rejection_reason(reject))
            elif cap and row.price and row.price>cap:
                trace.reject(fields,'over_budget','표시 가격이 예산 상한을 넘어요.')
            else:
                trace.keep(fields,{**fields,'name':row.title,'source_ids':[fields['id']],'reason':'브라우저에서 확인한 상품이에요.',
                    'price_note':'조회 당시 표시 가격이에요.','pros':[],'cons':[],'budget_fit':'within' if cap and row.price else 'unverified'})
        if not succeeded and failures:
            raise next((e for e in failures if e.code=='needs_user_action'),failures[0])
        for site in list(states):
            errors = {e.code for e in failures if e.site in ('',site)}
            emit(site,'skipped' if states[site]=='skipped' else 'needs_user_action' if 'needs_user_action' in errors else 'failed' if errors else 'done')
        distinct = {(exc.site,exc.code):exc for exc in failures}
        return {'provider':self.id,'summary':f"내 브라우저에서 상품 후보 {len(trace.candidates)}개를 찾았어요.",
                'sources':trace.sources,'candidates':trace.candidates,'rejected_candidates':trace.rejected,
                'sites':[{'site':s,'label':LABELS.get(s,s),'state':phase,'listings':sum(r.site==s for r in listings.values()),
                          'origin':origins[s],'retrieved_via':'user_browser'} for s,phase in states.items() if s!='web_discovery'],
                'search_queries':queries,'follow_up_questions':[],'partial':bool(failures),'retrieved_via':'user_browser',
                'excluded_over_budget_count':trace.count('over_budget'),
                'excluded_irrelevant_count':len(trace.rejected)-trace.count('over_budget'),
                'uncertainties':[e.message for e in distinct.values()],
                'failures':[{'site':e.site,'code':e.code,'message':e.message} for e in distinct.values()]}


def read_pages(client: MCP, target: Mapping[str,str], urls: list[str]) -> dict[str,str]:
    args: Packet = dict(target)
    args['urls'] = [url for url in urls]
    return pages(client.call('chrome_read_urls', args), set(urls))


def project(row: Listing, observed_at: str, position: int) -> Packet:
    ident = 'hb-'+hashlib.sha256(row.url.encode()).hexdigest()[:24]
    return {'id':ident,'title':row.title,'url':row.url,'listing_identity':row.url,'result_position':position,
            'provider':'handlus','evidence_kind':'shopping_listing','retrieved_via':'user_browser',
            'site':row.site,'site_label':LABELS.get(row.site,row.site),'observed_at':observed_at,'observation_origin':'live',
            'price_krw':row.price,'price_basis':row.basis,'shipping_included_price_krw':None,'shipping_note':None,
            'maker':None,'brand':None,'model':row.model,'option':row.option,'currency':row.currency,'stated_price':row.stated_price,
            'make_date':None,'shop_count':None,'rating':None,'review_count':None,
            'pack_label':None,'pack_size':None,'pack_total_capacity':None,'unit_price_text':None,'thumbnail':'',
            'specs':[],'option_prices':[],'review_quotes':[]}
