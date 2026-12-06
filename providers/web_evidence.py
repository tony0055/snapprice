"""Search public review pages within a fixed budget; return literal, untrusted evidence only."""
import os
import re
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable, Final, Literal
from urllib.parse import parse_qs, quote, urlsplit

import certifi
from bs4 import BeautifulSoup
from curl_cffi import CurlOpt, requests
from ipaddress import ip_address
from socket import SOCK_STREAM, gaierror, getaddrinfo
from providers.site_catalog import host_for as host_of
from research_service import ResearchError
from providers.common import clean, public_url

FailureCode = Literal['blocked', 'timeout', 'invalid_response', 'unavailable']
MAX_PAGES: Final = 5
MAX_PAGES_PER_HOST: Final = 2
RUN_BUDGET_S: Final = 20.0
REQUEST_TIMEOUT_S: Final = 8.0
MIN_REQUEST_S: Final = 1.0
MAX_BYTES: Final = 2_000_000
MAX_TEXT: Final = 20_000
MAX_QUOTE: Final = 200
QUOTES_PER_PAGE: Final = 3
COOLDOWN_S: Final = 15 * 60
SKIP_HOSTS: Final = ('coupang.com', 'shopping.naver.com', 'smartstore.naver.com', 'brand.naver.com', 'danawa.com',
    'youtube.com', 'youtu.be', 'duckduckgo.com', 'search.naver.com', 'doubleclick.net', 'googleadservices.com', 'googlesyndication.com')
TRACKER_LABEL = re.compile(r'^(?:ad|ads|adcr|ader|adclick|adservice|click|track|tracking|link)$')
NAVER_POST = re.compile(r'^https?://(?:m\.)?blog\.naver\.com/([A-Za-z0-9_-]+)/(\d+)$')
STOP_TERMS: Final = {'후기', '리뷰', '추천', '사용', '비교', '알려줘', '찾아줘', '좋은', '제품', '정도', '가성비', '솔직'}
SENTENCE = re.compile(r'[^.!?\n]*[.!?]?')
DISCLOSURES: Final = (
    ('sponsorship_text', re.compile(r'소정의\s*원고료|원고료를\s*(?:받|지원)|협찬|제품을\s*(?:무상으로\s*)?제공\s*받|업체로부터\s*(?:\S+\s*)?(?:지원|제공)')),
    ('affiliate_text', re.compile(r'파트너스\s*활동|일정\s*(?:액|금액)의\s*수수료|수수료를\s*제공\s*받')),
)
NEGATION = re.compile(r'아님|아닙니다|아니|않았|않은|않고|없이|없는|없습니다|내돈내산|내 돈 내산|직접\s*구매|사비로|라면|경우|여부')
HEADERS: Final = {'Accept-Language': 'ko-KR,ko;q=0.9'}


@dataclass(frozen=True, slots=True)
class Page:
    status: int
    body: bytes
    content_type: str


class FetchFailure(Exception):
    """A typed, sanitized reason a request produced no usable page."""
    def __init__(self, code: FailureCode):
        super().__init__(code)
        self.code: FailureCode = code


Fetch = Callable[[str, float], Page]


def curl_fetch(url: str, timeout: float) -> Page:
    """Connect only to a vetted public address; preserve the hostname for TLS and never follow redirects."""
    parsed = urlsplit(url)
    host, port = parsed.hostname, parsed.port or (443 if parsed.scheme == 'https' else 80)
    end = time.monotonic() + timeout
    try:
        addresses = [ip_address(a[4][0]) for a in getaddrinfo(host,port,type=SOCK_STREAM)]
        if not addresses or any(not a.is_global or a.is_multicast for a in addresses): raise FetchFailure('blocked')
        targets = ','.join(f'[{a}]' if a.version == 6 else str(a) for a in addresses)
        remaining = end - time.monotonic()
        if remaining <= 0: raise FetchFailure('timeout')
        with requests.Session(curl_options={CurlOpt.RESOLVE:[f'{host}:{port}:{targets}'.encode()], CurlOpt.PROXY:b''}) as session:
            with session.stream('GET',url,headers=HEADERS,verify=certifi.where(),timeout=remaining,allow_redirects=False) as response:
                body = bytearray()
                for chunk in response.iter_content():
                    body.extend(chunk)
                    if len(body)>MAX_BYTES: raise FetchFailure('invalid_response')
                return Page(response.status_code, bytes(body), response.headers.get('content-type',''))
    except requests.exceptions.Timeout:
        raise FetchFailure('timeout') from None
    except (gaierror, requests.RequestsError):
        raise FetchFailure('unavailable') from None


def allowed(url: str) -> bool:
    """Public http(s) page that is not a marketplace, another provider's source, or a tracker."""
    if not public_url(url): return False
    host = host_of(url)
    if not host or TRACKER_LABEL.match(host.split('.')[0]):
        return False
    if any(host == s or host.endswith('.' + s) for s in SKIP_HOSTS):
        return False
    return not host.endswith('naver.com') or bool(NAVER_POST.match(url))


def reading_url(url: str) -> str:
    """Naver blog posts render their text only in the mobile post view."""
    match = NAVER_POST.match(url)
    return f'https://m.blog.naver.com/{match[1]}/{match[2]}' if match else url


def title_text(value: str) -> str:
    return re.sub(r'\s*새 창(?: 열림)?$', '', re.sub(r'\s+', ' ', value).strip())[:200]


def parse_duckduckgo(html: str) -> list[tuple[str, str]]:
    """(url, title) of organic results; the uddg parameter holds the real destination."""
    links = []
    for anchor in BeautifulSoup(html, 'html.parser').select('a.result__a'):
        if anchor.find_parent(class_='result--ad'):
            continue
        href = anchor.get('href', '')
        target = parse_qs(urlsplit(href).query).get('uddg', [''])[0] if 'duckduckgo.com/l/' in href else href
        links.append((target, title_text(anchor.get_text(' '))))
    return links


def parse_naver(html: str) -> list[tuple[str, str]]:
    """(url, title) of blog post results; profile, ad and Naver service links are not posts."""
    links = []
    for anchor in BeautifulSoup(html, 'html.parser').find_all('a', href=NAVER_POST):
        title = title_text(anchor.get_text(' '))
        if title:
            links.append((anchor['href'], title))
    return links


def extract(html: str) -> tuple[str, str]:
    """(title, main text) with page chrome removed and text capped."""
    soup = BeautifulSoup(html, 'html.parser')
    meta = soup.find('meta', property='og:title')
    title = title_text(meta.get('content', '') if meta else soup.title.get_text() if soup.title else '')
    for tag in soup(['script', 'style', 'noscript', 'template', 'nav', 'header', 'footer', 'aside', 'form']):
        tag.decompose()
    root = soup.select_one('.se-main-container') or soup.find('article') or soup.find('main') or soup.body or soup
    lines = (re.sub(r'[ \t\u00a0]+', ' ', line).strip() for line in root.get_text('\n').splitlines())
    return title, clean('\n'.join(line for line in lines if line), MAX_TEXT)


def sentences(text: str) -> list[str]:
    return [s.strip() for s in SENTENCE.findall(text) if s.strip()]


def window(sentence: str, start: int) -> str:
    """At most MAX_QUOTE characters of the sentence around position start, still a literal substring."""
    if len(sentence) <= MAX_QUOTE:
        return sentence
    begin = max(0, min(start - MAX_QUOTE // 3, len(sentence) - MAX_QUOTE))
    return sentence[begin:begin + MAX_QUOTE].strip()


def find_quotes(text: str, terms: list[str]) -> list[str]:
    """Up to three literal sentences of text that contain one of the terms."""
    needles = [t.lower() for t in terms if t and t.strip()]
    quotes: list[str] = []
    for sentence in sentences(text):
        lowered = sentence.lower()
        hits = [lowered.find(n) for n in needles if n in lowered]
        if not hits:
            continue
        quote_text = window(sentence, min(hits))
        if quote_text not in quotes:
            quotes.append(quote_text)
        if len(quotes) == QUOTES_PER_PAGE:
            break
    return quotes


def disclosure_signals(text: str) -> list[dict[str, str]]:
    """Affirmative disclosure excerpts; a negated or hypothetical sentence yields nothing, never 'independent'."""
    signals: list[dict[str, str]] = []
    for sentence in sentences(text):
        if NEGATION.search(sentence):
            continue
        for kind, pattern in DISCLOSURES:
            match = pattern.search(sentence)
            if match and not any(s['kind'] == kind for s in signals):
                signals.append({'kind': kind, 'field': 'page_text', 'excerpt': window(sentence, match.start())})
    return signals


def default_terms(query: str) -> list[str]:
    return [t for t in dict.fromkeys(re.findall(r'[가-힣A-Za-z0-9]+', query)) if len(t) > 1 and t not in STOP_TERMS]


class WebEvidenceProvider:
    """Searches DuckDuckGo HTML and Naver blog search, reads up to five pages, returns quoted sources."""
    id = 'web_evidence'; label = '웹 후기·사양 문서'; capabilities = ['discover', 'reviews', 'compare']; config_keys = []

    def __init__(self, fetch: Fetch = curl_fetch, clock: Callable[[], float] = time.monotonic,
            now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)):
        self.fetch, self.clock, self.now = fetch, clock, now
        self.blocked_until: dict[str, float] = {}  # domain -> monotonic time; shared across runs by design

    def configured(self) -> bool:
        return os.getenv('SNAPPRICE_DISABLE_WEB_EVIDENCE', '0') != '1'

    def run(self, payload, context, call=None):
        query = clean(payload.get('search_query') or payload['query'], 200)
        terms = [clean(t, 40) for t in payload.get('evidence_terms') or default_terms(query)][:12]
        remaining = call.bounded((RUN_BUDGET_S,))[0] if call else RUN_BUDGET_S
        run = Run(self, self.clock() + remaining, call)
        searches = (('duckduckgo', 'https://html.duckduckgo.com/html/?q=' + quote(query), parse_duckduckgo),
            ('naver_blog', 'https://search.naver.com/search.naver?ssc=tab.blog.all&query=' + quote(query), parse_naver))
        ranked = [run.search(stage, url, parse) for stage, url, parse in searches]
        links = interleave([r or [] for r in ranked])
        sources = []
        reads_by_host: dict[str, int] = {}
        for url, title in links:
            if run.pages == MAX_PAGES or run.expired():
                break
            host = host_of(reading_url(url))
            if reads_by_host.get(host, 0) >= MAX_PAGES_PER_HOST:
                continue
            reads_by_host[host] = reads_by_host.get(host, 0) + 1
            source = run.read(url, title, terms, len(sources) + 1)
            if source:
                sources.append(source)
        if all(r is None for r in ranked):
            failure = run.failures[0]
            raise ResearchError(failure['code'], '웹 문서 검색에 실패했습니다.', 503)
        quoted = sum(len(s['quotes']) for s in sources)
        return {'summary': f'웹 문서 {len(sources)}개를 읽고 요청 조건이 들어간 문장 {quoted}개를 원문 그대로 인용했습니다.',
            'candidates': [], 'sources': sources,
            'uncertainties': ['블로그·웹 문서의 문장은 작성자의 주장이며 SnapPrice가 사실 여부를 확인하지 않았습니다.',
                '광고·협찬 문구가 보이지 않는다고 해서 독립적인 후기라는 뜻은 아닙니다.'],
            'follow_up_questions': [], 'provider': self.id, 'search_queries': [query], 'evidence_terms': terms,
            'pages_read': run.pages, 'failures': run.failures}


def interleave(groups: list[list[tuple[str, str]]]) -> list[tuple[str, str]]:
    """Alternate between search engines, keep the first occurrence of each reading URL."""
    seen, out = set(), []
    for i in range(max((len(g) for g in groups), default=0)):
        for group in groups:
            if i < len(group) and allowed(group[i][0]) and reading_url(group[i][0]) not in seen:
                seen.add(reading_url(group[i][0])); out.append(group[i])
    return out


class Run:
    """Budget and failure accumulator for one provider run; mutation is its purpose."""
    def __init__(self, provider: WebEvidenceProvider, deadline: float, call=None):
        self.call = call
        self.provider, self.deadline, self.pages, self.failures = provider, deadline, 0, []

    def expired(self) -> bool:
        return self.deadline - self.provider.clock() < MIN_REQUEST_S

    def get(self, stage: str, url: str) -> str | None:
        """One bounded request, or None with a recorded failure; a 403/429 cools the domain down."""
        domain, now = host_of(url), self.provider.clock()
        if self.provider.blocked_until.get(domain, 0) > now:
            self.failures.append({'stage': stage, 'site': domain, 'code': 'blocked'})
            return None
        self.pages += stage == 'read'
        try:
            if self.call:
                self.call.charge()
            page = self.provider.fetch(url, min(REQUEST_TIMEOUT_S, self.deadline - now))
            if page.status in (403, 429):
                self.provider.blocked_until[domain] = self.provider.clock() + COOLDOWN_S
                raise FetchFailure('blocked')
            if page.status != 200:
                raise FetchFailure('unavailable')
            if len(page.body) > MAX_BYTES or 'html' not in page.content_type.lower():
                raise FetchFailure('invalid_response')
            return page.body.decode('utf-8', errors='replace')
        except FetchFailure as failure:
            self.failures.append({'stage': stage, 'site': domain, 'code': failure.code})
            return None

    def search(self, stage: str, url: str, parse: Callable[[str], list[tuple[str, str]]]) -> list[tuple[str, str]] | None:
        """Result links, or None when the search itself failed (an empty page is a real zero)."""
        if self.expired():
            self.failures.append({'stage': stage, 'site': host_of(url), 'code': 'timeout'})
            return None
        html = self.get(stage, url)
        return None if html is None else parse(html)

    def read(self, url: str, search_title: str, terms: list[str], index: int) -> dict | None:
        html = self.get('read', reading_url(url))
        if html is None:
            return None
        title, text = extract(html)
        if not text:
            self.failures.append({'stage': 'read', 'site': host_of(url), 'code': 'invalid_response'})
            return None
        return {'id': f'web-{index}', 'url': url, 'title': title or search_title, 'site': host_of(url),
            'observed_at': self.provider.now().isoformat().replace('+00:00', 'Z'), 'provider': 'web_evidence',
            'evidence_kind': 'web_page', 'quotes': find_quotes(text, terms), 'metadata_signals': disclosure_signals(text)}
