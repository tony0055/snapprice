"""Listing units describe a single displayed option, never an order total."""
import pytest

from providers.price_facts import listing_price_facts


@pytest.mark.parametrize(("title","pack","quantity","ratio"),[
    ("Water 2L × 6 bottles",None,6,(240000,12000,"100ml")),
    ("삼다수2L 6병세트",None,6,(240000,12000,"100ml")),
    ("생수2Lx6",None,6,(240000,12000,"100ml")),
    ("과자 30 g × 4",None,4,(240000,120,"100g")),
    ("스낵 0.03kg 4개입",None,4,(240000,120,"100g")),
    ("물티슈 8팩",None,8,(2400,8,"each")),
    ("생수 무라벨 2L",30,30,(240000,60000,"100ml")),
    ("스마트폰 S24 5G 2개",None,2,(2400,2,"each")),
    ("물 2L 6병",12,None,None), ("물 2L 6/12병",None,None,None),
    ("스낵 4개입 x 2팩",None,None,None), ("원두 500g+200ml 2팩",None,2,None),
    ("샴푸 구매 시 1+1",None,None,None), ("생수 6병 옵션 선택",None,None,None),
    ("S24 256GB",None,None,None), ("스낵 30g",None,None,None),
    ("이용권 1개월",None,None,None), ("냉장고 43L 단품",None,1,None),
    ("드릴 A9 1.5kg 2대",None,2,None),
])
def test_listing_units_are_exact_and_refuse_ambiguous_options(title,pack,quantity,ratio):
    result=listing_price_facts({"title":title,"pack_size":pack,"price_krw":2400,"free_shipping_claim":True})
    assert result["quantity"]==quantity
    assert result["unit_price"]==({"numerator_krw":ratio[0],"denominator":ratio[1],"unit":ratio[2],
                                   "basis":"display_before_shipping"} if ratio else None)


def test_missing_price_does_not_erase_pack_or_imply_zero():
    assert listing_price_facts({"title":"생수 12병","price_krw":None})=={"quantity":12,"unit_price":None}


@pytest.mark.parametrize(("title","total","unit"),[
    ("탄산수",{"unit":"ml","amount":12000},(300000,12000,"100ml")),
    ("탄산수 2L",{"unit":"ml","amount":12000},(300000,12000,"100ml")),
    ("탄산수 2L",{"unit":"ml","amount":6000},None),
    ("탄산수 2L",{"unit":"g","amount":12000},None),
])
def test_selected_bundle_capacity_is_a_total_not_a_second_multiplier(title,total,unit):
    facts=listing_price_facts({"title":title,"price_krw":3000,"pack_size":6,"pack_total_capacity":total})
    assert facts["quantity"]==6
    assert facts["unit_price"]==({"basis":"display_before_shipping","numerator_krw":unit[0],
                                  "denominator":unit[1],"unit":unit[2]} if unit else None)
