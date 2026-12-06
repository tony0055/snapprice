"""Explicit educational examples. These are not live offers or purchase links."""
from copy import deepcopy


def _listing(key, title, price, shipping, quantity):
    return {'product_id': 'sample-'+key, 'title': title, 'lprice': price,
            'mall_name': '예시 상점 '+key, 'link': '', 'image': '', 'source': 'sample',
            'shipping_fee': shipping, 'shipping_known': shipping is not None,
            'quantity': quantity, 'quantity_known': quantity is not None, 'is_demo': True}


SAMPLES = {
    'ramen': {'target_info': {'product_name':'신라면','brand':'농심','search_keyword':'농심 신라면 120g','category':'식품 > 라면'},
              'query':'농심 신라면 120g','raw_items':[
                  _listing('R1','농심 신라면 120g 1개',950,3000,1),
                  _listing('R2','농심 신라면 120g 5개입',4200,0,5),
                  _listing('R3','농심 신라면 120g 20개입',15200,0,20),
                  _listing('R4','농심 신라면 120g 5개입',3600,None,5),
                  _listing('R5','농심 신라면 120g 옵션 선택',800,None,None),
                  _listing('R6','신라면 미니어처 키링',500,0,1)]},
    'sunscreen': {'target_info':{'product_name':'라운드랩 자작나무 수분 선크림','brand':'라운드랩','search_keyword':'라운드랩 자작나무 수분 선크림 50ml','category':'화장품 > 선크림'},
                  'query':'라운드랩 자작나무 수분 선크림 50ml','raw_items':[
                      _listing('S1','라운드랩 자작나무 수분 선크림 50ml 1개',15900,2500,1),
                      _listing('S2','라운드랩 자작나무 수분 선크림 50ml 1+1',27900,0,2),
                      _listing('S3','라운드랩 자작나무 수분 선크림 50ml 1개',12900,None,1),
                      _listing('S4','라운드랩 자작나무 수분 선크림 10ml 1개',3900,0,1),
                      _listing('S5','라운드랩 선크림 공병 케이스',900,0,1)]},
    'headphones': {'target_info':{'product_name':'소니 WH-1000XM5','brand':'소니','search_keyword':'소니 WH-1000XM5','category':'가전 > 헤드폰'},
                   'query':'소니 WH-1000XM5','raw_items':[
                       _listing('H1','소니 WH-1000XM5 무선 헤드폰 1개',329000,0,1),
                       _listing('H2','소니 WH-1000XM5 무선 헤드폰 1개',315000,None,1),
                       _listing('H3','소니 WH-1000XM5 무선 헤드폰 1개',325000,5000,1),
                       _listing('H4','소니 WH-1000XM5 호환 이어패드',12900,0,1),
                       _listing('H5','소니 WH-1000XM4 무선 헤드폰 1개',239000,0,1)]},
}


def get_sample(demo_id='ramen'):
    if demo_id not in SAMPLES:
        raise ValueError('알 수 없는 예시입니다.')
    return deepcopy(SAMPLES[demo_id])
