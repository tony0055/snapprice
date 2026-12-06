"""Retailer selection and public shopping destinations; a new shop needs only a catalog row."""
from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from html import unescape
from typing import TypeAlias
from urllib.parse import parse_qs, quote_plus, unquote, urlencode, urljoin, urlsplit, urlunsplit

from bs4 import BeautifulSoup
from providers.common import public_url

WEB = 'https://html.duckduckgo.com/html/?q='
PreferenceValue: TypeAlias = str | float | int | bool | None | list['PreferenceValue'] | dict[str,'PreferenceValue']
FIT = {
    'electronics': r'가전|헤드폰|헤드셋|이어폰|스피커|모니터|노트북|태블릿|갤럭시|키보드|마우스|냉장고|세탁기|청소기|에어컨|TV|삼성|LG|소니|WH-|전자|카메라',
    'home': r'가구|인테리어|조명|의자|침대|소파|매트리스|수납|선반|책상|테이블|이불',
    'fashion': r'패션|신발|바지|청바지|셔츠|코트|자켓|재킷|원피스|가방|스니커즈|운동화|의류',
    'beauty': r'화장품|선크림|크림|에센스|로션|향수|립스틱|샴푸|마스카라|클렌징|뷰티',
    'food': r'식품|커피|라면|과일|생수|먹거리|쌀|과자|우유|밀키트|요거트|치즈',
    'books': r'책(?!상)|도서|소설|만화|에세이|교재|서적|문구|문학|문제집',
    'overseas': r'직구|해외|아마존|알리익스프레스|수입|글로벌',
}


@dataclass(frozen=True, slots=True)
class Site:
    id: str
    label: str
    domain: str
    template: str
    categories: tuple[str,...] = ()
    parser: str = ''

    def search(self, query: str) -> str:
        return self.template.format(q=quote_plus(query[:160]))


@dataclass(frozen=True, slots=True)
class Listing:
    site: str
    url: str
    title: str
    price: int | None
    basis: str
    option: str | None = None
    model: str | None = None
    currency: str | None = None
    stated_price: str | None = None


CATALOG = {s.id:s for s in (
    Site('coupang','쿠팡','coupang.com','https://www.coupang.com/np/search?q={q}',parser='coupang'),
    Site('naver_shopping','네이버쇼핑','naver.com','https://search.shopping.naver.com/search/all?query={q}',parser='naver_shopping'),
    Site('danawa','다나와','danawa.com','https://search.danawa.com/dsearch.php?query={q}',parser='danawa'),
    Site('enuri','에누리','enuri.com','https://www.enuri.com/search.jsp?keyword={q}'),
    Site('11st','11번가','11st.co.kr','https://search.11st.co.kr/Search.tmall?kwd={q}'),
    Site('gmarket','G마켓','gmarket.co.kr','https://www.gmarket.co.kr/n/search?keyword={q}'),
    Site('auction','옥션','auction.co.kr','https://browse.auction.co.kr/search?keyword={q}'),
    Site('ssg','SSG.COM','ssg.com','https://www.ssg.com/search.ssg?query={q}'),
    Site('lotteon','롯데ON','lotteon.com','https://www.lotteon.com/search/search/search.ecn?q={q}'),
    Site('himart','하이마트','e-himart.co.kr','https://www.e-himart.co.kr/app/search/searchMain?query={q}',('electronics',)),
    Site('etland','전자랜드','etlandmall.co.kr','https://www.etlandmall.co.kr/pc/search/search.do?query={q}',('electronics',)),
    Site('samsung','삼성닷컴','samsung.com','https://www.samsung.com/sec/search/?searchvalue={q}',('electronics',)),
    Site('lge','LG전자 공식몰','lge.co.kr','https://www.lge.co.kr/search?keyword={q}&tab=product',('electronics',)),
    Site('ohouse','오늘의집','ohou.se','https://ohou.se/productions/feed?query={q}',('home',)),
    Site('ikea','이케아','ikea.com','https://www.ikea.com/kr/ko/search/?q={q}',('home',)),
    Site('musinsa','무신사','musinsa.com','https://www.musinsa.com/search/goods?keyword={q}',('fashion',)),
    Site('29cm','29CM','29cm.co.kr','https://www.29cm.co.kr/search?keyword={q}',('fashion','home')),
    Site('wconcept','W컨셉','wconcept.co.kr','https://www.wconcept.co.kr/Search?keyword={q}',('fashion',)),
    Site('oliveyoung','올리브영','oliveyoung.co.kr','https://www.oliveyoung.co.kr/store/search/getSearchMain.do?query={q}',('beauty',)),
    Site('kurly','컬리','kurly.com','https://www.kurly.com/search?sword={q}',('food','beauty')),
    Site('kyobo','교보문고','kyobobook.co.kr','https://search.kyobobook.co.kr/search?keyword={q}',('books',)),
    Site('yes24','예스24','yes24.com','https://www.yes24.com/Product/Search?domain=ALL&query={q}',('books',)),
    Site('amazon','아마존','amazon.com','https://www.amazon.com/s?k={q}',('overseas',)),
    Site('aliexpress','알리익스프레스','aliexpress.com','https://www.aliexpress.com/w/wholesale-{q}.html',('overseas',)),
)}
LABELS = {key:s.label for key,s in CATALOG.items()}
LABELS['web_discovery'] = '판매처 추가 검색'
HOST = re.compile(r'(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,20}')
DENY_DOMAINS = ('localhost','local','internal','test','invalid','example','home','lan','arpa','nip.io','sslip.io','localtest.me')
PRODUCT_PATH = re.compile(r'/(?:products?|goods|productions?|items?|dp|p|prd|catalog|detail|pd|productDetail|goodsDetail|vp/products|gp/product|Product/Goods|(?:[a-z0-9_-]+/)?products?)/[^/?]+|/(?:[^/]+/)*(?:[^/]*(?:goods|product|item|detail)[^/]*\.(?:php|do|aspx|ssg|tmall)|goodsDetail)/?$', re.I)
SAFE_ID = re.compile(r'[a-zA-Z0-9_-]{1,100}')
ID_KEYS = frozenset('id no goodsno goods_no product_no productid productseq itemid vendoritemid pcode itemno item_no prdno prdid modelno optionid variant sku color colour size capacity pack goods_cd gdno itemcd'.split())
TRACKING = re.compile(r'^(?:utm_.*|src|q|query|ref|referer|source|searchid|rank|traceid|spec|crank|from|channel|entrypoint|gclid|fbclid)$',re.I)
PRIVATE_PATH = re.compile(r'(?:^|/)(?:admin|account|checkout|cart|orders?|member|login|logout|delete|callback|auth|redirect|api|mypage)(?=[/.\-]|$)', re.I)


def host_for(url: str) -> str:
    return (urlsplit(url).hostname or '').lower().removeprefix('www.')


def shop_for(host: str) -> str:
    return next((s.id for s in CATALOG.values() if host == s.domain or host.endswith('.'+s.domain)),host)


def public_shop(raw: str) -> str:
    if not public_url(raw) or not raw.startswith('https://') or len(raw)>2048:
        return ''
    p = urlsplit(raw)
    host = host_for(raw)
    if (not HOST.fullmatch(host) or p.port or '%' in p.netloc
            or any(host==s or host.endswith('.'+s) for s in DENY_DOMAINS)):
        return ''
    return host


def product_url(raw: str, site: str) -> str:
    """Read only HTTPS product paths from the expected retailer, never redirects or account URLs."""
    host = public_shop(raw)
    if not host or shop_for(host)!=site:
        return ''
    p = urlsplit(raw)
    path = unquote(p.path)
    if any(c in path for c in ('\\','%','..','//','?','#')) or PRIVATE_PATH.search(path):
        return ''
    try:
        query = parse_qs(p.query,keep_blank_values=True,max_num_fields=50)
    except ValueError:
        return ''
    ids = {k:v[0] for k,v in query.items() if k.lower() in ID_KEYS and len(v)==1 and
           (SAFE_ID.fullmatch(v[0]) or k.lower() in ('color','size','option','capacity') and re.fullmatch(r'[\w -]{1,40}',v[0]))}
    if any(k not in ids and not TRACKING.fullmatch(k) for k in query):
        return ''
    if site=='coupang' and not (host in ('coupang.com','m.coupang.com') and re.fullmatch(r'/(?:vp|vm)/products/\d+/?',path)):
        return ''
    if site=='danawa':
        if host!='prod.danawa.com' or path.rstrip('/')!='/info' or not ids.get('pcode','').isdigit():
            return ''
    elif site=='naver_shopping':
        if not (host in ('search.shopping.naver.com','msearch.shopping.naver.com') and re.fullmatch(r'/catalog/\d+/?',path)
                or host in ('brand.naver.com','smartstore.naver.com') and re.fullmatch(r'/[\w-]+/products/\d+/?',path)
                or host=='shopping.naver.com' and re.fullmatch(r'/window-products/[\w-]+/\d+/?',path)):
            return ''
    elif not (PRODUCT_PATH.search(path) or (site in CATALOG and ids and not re.search('search',path,re.I))
              or site in ('samsung','lge','ikea') and len(path.strip('/').split('/'))>=2 and re.search(r'(?=.*[a-z])(?=.*\d)[a-z0-9-]{5,}',path,re.I)):
        return ''
    return urlunsplit(('https',p.netloc,p.path,urlencode(sorted(ids.items())), ''))


@dataclass(frozen=True, slots=True)
class Preferences:
    include: tuple[str,...] = ()
    exclude: tuple[str,...] = ()

    def blocked(self, site: str) -> bool:
        return any(site==key or site.endswith('.'+key) for key in self.exclude)


class InvalidSite(ValueError):
    """Site preferences may contain only bounded catalog IDs, public shops or product URLs."""


def preferences(raw: Mapping[str,PreferenceValue] | None) -> Preferences:
    if not isinstance(raw,dict) or set(raw)-{'add','include','exclude'} or {'add','include'}<=set(raw):
        raise InvalidSite
    def values(key: str) -> tuple[str,...]:
        items = raw.get(key,raw.get('add',[]) if key=='include' else [])
        if not isinstance(items,list) or len(items)>(20 if key=='include' else 40):
            raise InvalidSite
        out = []
        for value in items:
            if isinstance(value,dict) and key=='include' and 'add' in raw:
                value=value.get('value')
            if not isinstance(value,str):
                raise InvalidSite
            if value in CATALOG:
                out.append(value)
                continue
            url = value if '://' in value else 'https://'+value
            host = public_shop(url)
            if not host:
                raise InvalidSite
            site = shop_for(host)
            if urlsplit(url).path.strip('/') or urlsplit(url).query:
                if key=='exclude' or not (url:=product_url(url,site)):
                    raise InvalidSite
                out.append(url)
            else:
                out.append(site)
        return tuple(dict.fromkeys(out))
    return Preferences(values('include'),values('exclude'))


def selected(query: str, prefs: Preferences) -> list[Site]:
    fits = {c for c,r in FIT.items() if re.search(r,query,re.I)}
    items = [CATALOG[key] if key in CATALOG else Site(key,key,key,WEB+'site%3A'+key+'+{q}')
             for key in prefs.include if '://' not in key]
    general = [s for s in CATALOG.values() if not s.categories]
    matches = sorted((s for s in CATALOG.values() if fits.intersection(s.categories)),
                     key=lambda s:(bool('overseas' in fits and 'overseas' in s.categories),
                                   s.label.lower() in query.lower()),reverse=True)
    return list(dict.fromkeys(s for s in [*items,*general[:3],*matches,*general[3:]] if not prefs.blocked(s.id)))[:9]


def discovery_url(query: str) -> str:
    return WEB+quote_plus(query[:160]+' 최저가 공식몰')


def discovered(text: str, query: str, exclude: set[str]) -> dict[str,str]:
    from providers.matching import mentions, parse_anchor
    links = [(m[1],m[2]) for m in re.finditer(r'\[([^\]\n]{1,300})\]\(([^)\s]+)\)',text[:100_000])]
    if '<a ' in text:
        links.extend((a.get_text(' ',strip=True),str(a.get('href',''))) for a in BeautifulSoup(text[:100_000],'html.parser').select('a[href]')[:80])
    found = {}
    anchor = parse_anchor(query)
    for title,href in links[:100]:
        if not mentions(anchor,title):
            continue
        href = urljoin(WEB,unescape(href))
        if public_shop(href) in ('duckduckgo.com','html.duckduckgo.com') and urlsplit(href).path=='/l/':
            href = parse_qs(urlsplit(href).query).get('uddg',[''])[0]
        host = public_shop(href)
        site = shop_for(host)
        if site and not any(site==s or site.endswith('.'+s) for s in exclude) and site not in found and (url:=product_url(href,site)):
            found[site]=url
            if len(found)==3:
                break
    return found


def shopping_text(content: str) -> str:
    """Render only visible text and ordinary anchors. Never include form input values or scripts."""
    if not re.search(r'<(?:html|body|div|main|a|h1|script|meta)\b',content,re.I):
        return content
    soup=BeautifulSoup(content[:100_000],'html.parser')
    for node in soup.select('script, style, nav, header, footer, form, [hidden], [aria-hidden=true]'):
        node.decompose()
    for link in soup.select('a[href]'):
        link.replace_with(f"[{link.get_text(' ',strip=True)}]({link.get('href')})")
    return soup.get_text('\n',strip=True)


def visible_product(url: str, text: str) -> tuple[str,str]:
    """Only explicitly labeled product title and a single full price, never a related product card."""
    if not product_url(url,shop_for(host_for(url))):
        return '', ''
    titles = re.findall(r'^(?:상품명|제품명)\s*[:：]\s*(.{2,200})$',text,re.M)
    prices = re.findall(r'^(?:판매가|상품가격)\s*[:：]\s*([\d,]{1,15}원)$',text,re.M)
    return (titles[0],prices[0] if len(prices)==1 else '') if len(titles)==1 else ('','')
