"""YouTube Data API metadata search. Never claims to watch or summarize video."""
import os
import html
import re
import requests
from providers.common import clean, decode_response, failure, public_url
from providers.matching import mentions, parse_anchor
from providers.observation_cache import Request, observe

SEARCH_URL = 'https://www.googleapis.com/youtube/v3/search'
TIMEOUT = (5, 25)
SIGNALS = (
    ('sponsorship_text', re.compile(r'유료\s*광고|협찬|제작\s*지원|제품을?\s*제공\s*받|지원\s*받아|광고\s*포함|#\s*광고|\bsponsored\b|paid promotion|#ad\b', re.I)),
    ('affiliate_text', re.compile(r'쿠팡\s*파트너스|파트너스\s*활동|수수료를?\s*(?:제공\s*)?받|일정액의\s*수수료|제휴\s*링크|\baffiliate\b', re.I)),
)
# A denial, a business-contact line or a hypothetical is not a disclosure.
NOT_DISCLOSURE = re.compile(r'아님|아닙|아니에요|아닌|않|없이|없는|없습|내돈내산|무협찬|노협찬|문의|연락|라면|다면|not sponsored|no sponsor|inquir|contact', re.I)
CLAUSE = re.compile(r'[^\n.!?|]+')


def metadata_signals(fields):
    """Literal disclosure phrases in title/description. Absence is not proof of independence."""
    signals = []
    for field, value in fields.items():
        for clause in CLAUSE.finditer(value):
            excerpt = clause[0].strip()[:120]
            if not excerpt or NOT_DISCLOSURE.search(clause[0]):
                continue
            signals.extend({'kind': kind, 'field': field, 'excerpt': excerpt} for kind, pattern in SIGNALS if pattern.search(clause[0]))
    return signals[:4]


class YouTubeProvider:
    id='youtube'; label='YouTube 후기 찾기'; capabilities=['reviews','compare']
    config_keys=['YOUTUBE_API_KEY']
    def configured(self): return bool(os.getenv('YOUTUBE_API_KEY','').strip())

    def fetch(self, query, timeout):
        params = {'part':'snippet','type':'video','q':query,'maxResults':8,'order':'relevance','relevanceLanguage':'ko','safeSearch':'moderate','key':os.environ['YOUTUBE_API_KEY']}
        try:
            response = requests.get(SEARCH_URL, params=params, timeout=timeout)
        except requests.Timeout:
            raise failure('timeout') from None
        except requests.RequestException:
            raise failure('unavailable') from None
        items = decode_response(response).get('items', [])
        return items if isinstance(items, list) else []

    def run(self, payload, context, call=None):
        # Review-intent suffix plus relevance ranking; retain only actual video IDs.
        query=payload.get('search_query') or payload['query']
        if context and not payload.get('search_query'): query=context['query']+' '+query
        query=clean(query,400)+' 사용 후기 리뷰'
        observation = observe(call, Request(self.id, query, (), TIMEOUT, cacheable=False), self.fetch)
        stop={'후기','리뷰','추천','사용','알려줘','찾아줘','좋은','제품','정도','가성비'}
        terms=[t.lower() for t in re.findall(r'[가-힣A-Za-z0-9]+',query) if len(t)>1 and not t.isdigit() and t not in stop]
        anchor = parse_anchor(payload['product_anchor_query']) if payload.get('product_anchor_query') else None
        sources=[]; candidates=[]; excluded=0
        for item in observation.items[:8]:
            if not isinstance(item, dict): continue
            video=item.get('id',{}).get('videoId','')
            if not re.fullmatch(r'[A-Za-z0-9_-]{11}',video): continue
            snippet=item.get('snippet',{}); title=html.unescape(clean(snippet.get('title'),250))
            if not title: continue
            description=html.unescape(clean(snippet.get('description'),500))
            searchable=(title+' '+description).lower()
            ident='yt-'+video; url='https://www.youtube.com/watch?v='+video
            if (anchor and not mentions(anchor,searchable)) or (not anchor and terms and not any(term in searchable for term in terms)):
                excluded+=1
                sources.append({'id':ident,'title':title,'url':url,'provider':'youtube','evidence_kind':'video_metadata','observed_at':observation.observed_at,'excluded':True,'exclusion_reason':'제목과 설명에서 요청 제품을 확인하지 못했어요.'})
                continue
            metadata={'channel':clean(snippet.get('channelTitle'),200),'published_at':clean(snippet.get('publishedAt'),40),'thumbnail':public_url(snippet.get('thumbnails',{}).get('medium',{}).get('url','')),'description':description,'evidence_kind':'video_metadata','observed_at':observation.observed_at,'metadata_signals':metadata_signals({'title':title,'description':description})}
            sources.append({'id':ident,'title':title,'url':url,'provider':'youtube',**metadata})
            candidates.append({'id':ident,'name':title,'reason':'검색 관련도순 영상 후보예요. 제목과 설명 기준이고 실제 영상 내용은 확인하지 않았어요.','price_krw':None,'price_note':'영상 검색 결과에는 구매 가격이 없어요.','url':url,'pros':[],'cons':[],'source_ids':[ident],**metadata})
        return {'summary':f'YouTube 검색에서 후기 영상 후보 {len(candidates)}개를 찾았어요. 채널과 게시일을 비교하고 원본 영상에서 실제 사용 경험을 확인해 주세요.','candidates':candidates,'sources':sources,'uncertainties':['검색 관련도는 제품 적합성이나 후기 신뢰도를 보장하지 않아요.','영상과 자막을 재생하거나 분석하지 않았어요.'],'follow_up_questions':[],'provider':'youtube','search_queries':[query],'excluded_irrelevant_count':excluded}
