"""Official Naver shopping listings; unverified checkout costs remain unknown."""
import os
from providers.common import clean,public_url
from research_service import ResearchError

class NaverProvider:
    id='naver'; label='네이버 상품 검색'; capabilities=['discover','compare']; config_keys=['NAVER_CLIENT_ID','NAVER_CLIENT_SECRET']
    def __init__(self,shopping): self.shopping=shopping
    retired=True
    def configured(self): return False  # Shopping API retired; never admit new research calls.
    def run(self,payload,context):
        query=payload.get('search_query') or ((context['query']+' '+payload['query']) if context else payload['query'])
        result=self.shopping.search_products(query=query[:500],display=12,sort='sim',naver_client_id=os.environ['NAVER_CLIENT_ID'],naver_client_secret=os.environ['NAVER_CLIENT_SECRET'])
        if result.get('source_status') not in ('ok','empty'): raise ResearchError('provider_error','네이버 상품 검색에 실패했습니다.',502)
        sources=[]; candidates=[]
        for i,item in enumerate(result.get('items',[])[:12]):
            url=public_url(item.get('link'))
            if not url: continue
            ident='naver-'+str(i+1); name=clean(item.get('title'),250)
            sources.append({'id':ident,'title':name,'url':url,'provider':'naver'})
            price=item.get('lprice'); price=price if type(price) is int and price>0 else None
            candidates.append({'id':ident,'name':name,'reason':'네이버 검색 결과의 상품명 기준 후보입니다. 판매 옵션과 적합성을 확인하세요.','price_krw':price,'price_note':'네이버 표시 상품가 · 배송비 및 최종 결제액 미확인','url':url,'pros':[],'cons':[],'source_ids':[ident],'seller':clean(item.get('mall_name'),100),'thumbnail':public_url(item.get('image')),'evidence_kind':'shopping_listing'})
        return {'summary':f'네이버에서 상품 후보 {len(candidates)}개를 찾았습니다. 표시 상품가는 최종 결제액과 다를 수 있습니다.','candidates':candidates,'sources':sources,'uncertainties':['판매 옵션·배송비·최종 결제액을 확인해주세요.'],'follow_up_questions':[],'provider':'naver','search_queries':[query[:500]]}
