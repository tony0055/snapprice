"""Lexical product identity for retrieval guards: head nouns, model tokens, qualifiers, accessories.

A match only says a listing names the requested kind of product. It is not quality evidence.
The original query words stay with the caller for display; this module only reads them.
"""
import re
from dataclasses import dataclass
from typing import Literal
from providers.preferences import CATEGORIES

HEADS = {
    **CATEGORIES,
    '이어폰': ('이어폰', '이어버드', '버즈', '에어팟', 'earphone', 'earbuds'),
    '청소기': ('청소기', 'vacuum'),
    '모니터': ('모니터', 'monitor'),
    '스피커': ('스피커', 'speaker'),
    '마우스': ('마우스', 'mouse'),
    '생수': ('생수', '샘물', '미네랄워터'),
    '휴지': ('휴지', '화장지'),
    '물티슈': ('물티슈',),
    '세제': ('세제',),
}
SYNONYMS = {'헤드셋': '헤드폰', '타블렛': '태블릿', '랩탑': '노트북', '샘물': '생수', '화장지': '휴지'}
BRANDS = [('샤오미', 'xiaomi'), ('다이슨', 'dyson'), ('소니', 'sony'), ('삼성', 'samsung'), ('엘지', 'lg'),
          ('애플', 'apple'), ('보스', 'bose'), ('로보락', 'roborock'), ('드리미', 'dreame')]
BRAND_GROUPS = {name: pair for pair in BRANDS for name in pair}
# Adjectives a listing often omits: never required, only a stated opposite rejects.
SOFT = {'무선', '유선', '블루투스', '휴대용', '미니', '소형', '대용량', '저소음'}
ANTONYMS = {'무선': ('유선',), '유선': ('무선',)}
NOISE = {'추천', '가성비', '편한', '좋은', '용품', '제품', 'pc', '경량', '가벼운', '후기', '리뷰', '사용', '사용기',
         '실사용', '비교', '언박싱', '최저가', '인기'}
PARTICLE = re.compile(r'(으로|로|을|를|은|는|이|가|도)$')
ACCESSORY = r'케이스|보호필름|필름|파우치|거치대|충전기|충전독|케이블|펜촉|키스킨|이어팁|이어패드|배터리|필터|먼지봉투|브러시|브러쉬|흡입구|노즐|리필'
ACCESSORY_REQUEST = re.compile(ACCESSORY + r'|호환|교체|주변용품|액세서리|소모품')
ACCESSORY_CATEGORY = re.compile(r'주변용품|액세서리|소모품|부품')
ACCESSORY_FOR = re.compile(r'호환|교체용|리필용')
ACCESSORY_TAIL = re.compile(r'(?:' + ACCESSORY + r')$')
TAIL_NOISE = re.compile(r'(?:\s+(?:[x×]\s*)?\d+\s*[a-z가-힣]{0,3}|\s+(?:블랙|화이트|그레이|실버|네이비|핑크|블루|그린|레드|베이지))+$', re.I)
INCLUDED = re.compile(r'본체\s*포함|\+\s*(?:' + ACCESSORY + r'|펜)|(?:' + ACCESSORY + r')\s*(?:포함|증정|구성)')

RejectionCode = Literal['accessory', 'contradicted', 'irrelevant']


@dataclass(frozen=True)
class Anchor:
    """What a query asks for: alias groups that must all appear, soft qualifiers, accessory intent."""
    required: tuple[tuple[str, ...], ...]
    soft: tuple[str, ...]
    accessory_requested: bool


@dataclass(frozen=True)
class ListingText:
    """Literal listing text: the title plus provider category, spec and maker lines when present."""
    title: str
    categories: str = ''
    details: tuple[str, ...] = ()


@dataclass(frozen=True)
class Rejection:
    code: RejectionCode
    requested: str = ''
    stated: str = ''


def is_ascii(term):
    return bool(re.fullmatch(r'[a-z0-9]+', term))


def expand(term, soft):
    """Alias groups for one query term; a compound like 무선청소기 splits into qualifier + head noun."""
    term = SYNONYMS.get(term, term)
    if term in HEADS:
        return [HEADS[term]]
    if term in BRAND_GROUPS:
        return [BRAND_GROUPS[term]]
    if is_ascii(term):
        return [(term,)]
    for head in sorted((h for h in HEADS if not is_ascii(h)), key=len, reverse=True):
        prefix = term[:-len(head)]
        if term.endswith(head) and len(prefix) >= 2:
            if prefix in SOFT:
                soft.append(prefix)
                return [HEADS[head]]
            return expand(prefix, soft) + [HEADS[head]]
    stem = PARTICLE.sub('', term)
    if stem != term and len(stem) >= 2 and (SYNONYMS.get(stem, stem) in HEADS or stem in BRAND_GROUPS):
        return expand(stem, soft)
    return [(term,)]


def parse_anchor(query):
    soft, required = [], []
    for raw in re.findall(r'[가-힣A-Za-z0-9-]+', query):
        term = raw.lower().replace('-', '')
        if len(term) < 2 or term in NOISE:
            continue
        if term in SOFT:
            soft.append(term)
            continue
        required.extend(expand(term, soft))
    return Anchor(tuple(dict.fromkeys(required)), tuple(dict.fromkeys(soft)), bool(ACCESSORY_REQUEST.search(query)))


class Haystack:
    """Two normalized views: compact Hangul/alnum for word stems, hyphen-free lowercase for bounded model tokens."""
    def __init__(self, text):
        lower = text.lower()
        self.compact = re.sub(r'[^가-힣a-z0-9]', '', lower)
        self.bounded = re.sub(r'(?<=[a-z0-9])-(?=[a-z0-9])', '', lower)

    def has(self, alias):
        if is_ascii(alias):
            # G10 is not G10S and 2L is not 12L: model and size tokens match only whole.
            return re.search(r'(?<![a-z0-9])' + alias + r'(?![a-z0-9])', self.bounded) is not None
        return re.sub(r'[^가-힣a-z0-9]', '', alias) in self.compact


def mentions(anchor, text):
    hay = Haystack(text)
    return bool(anchor.required) and all(any(hay.has(alias) for alias in group) for group in anchor.required)


def contradiction(anchor, text):
    compact = Haystack(text).compact.replace('유무선', '')
    for requested in anchor.soft:
        for stated in ANTONYMS.get(requested, ()):
            if stated in compact and requested not in compact:
                return Rejection('contradicted', requested, stated)
    return None


def is_accessory(anchor, listing):
    """An accessory for a device is rejected unless asked for; an accessory included with the body is kept."""
    if anchor.accessory_requested:
        return False
    if ACCESSORY_CATEGORY.search(listing.categories):
        return True
    title = listing.title.strip()
    if INCLUDED.search(title):
        return False
    return bool(ACCESSORY_FOR.search(title) or ACCESSORY_TAIL.search(TAIL_NOISE.sub('', title)))


def judge_listing(anchor, listing):
    """None when the listing names the requested product; otherwise the first rejection that applies."""
    if is_accessory(anchor, listing):
        return Rejection('accessory')
    text = ' '.join((listing.title, listing.categories, *listing.details))
    return contradiction(anchor, text) or (None if mentions(anchor, text) else Rejection('irrelevant'))


def rejection_reason(rejection):
    match rejection.code:
        case 'accessory':
            return '본체가 아닌 액세서리나 소모품으로 보여 제외했어요.'
        case 'contradicted':
            return f'요청한 {rejection.requested} 제품과 달리 {rejection.stated}으로 표기돼 있어 제외했어요.'
        case 'irrelevant':
            return '상품명과 분류에서 요청한 품목을 확인하지 못해 제외했어요.'
        case unreachable:
            raise AssertionError(unreachable)


def matches_product_query(title, query):
    """Conservative lexical guard against upstream popular-product fallback."""
    return judge_listing(parse_anchor(query), ListingText(title)) is None
