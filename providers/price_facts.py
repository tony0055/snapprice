"""Exact, pre-shipping unit prices for a single unambiguous listing option."""
import re
from fractions import Fraction
from typing import Literal, TypedDict

from agent_engine import _ambiguous, _quantity_in_title


class UnitPrice(TypedDict):
    numerator_krw: int
    denominator: int
    unit: Literal["each", "100g", "100ml"]
    basis: Literal["display_before_shipping"]


class ListingPriceFacts(TypedDict):
    quantity: int | None
    unit_price: UnitPrice | None


MEASURE = re.compile(r"(?<![a-zA-Z\d.])(\d+(?:\.\d+)?)\s*((?i:kg|ml|l)|g)(?=$|[^a-zA-Z]|[xX]\s*\d)")
COUNT = re.compile(r"(?<![a-z\d.])(\d+)\s*(?:개입|개|병|캔|봉|팩|포|입|매|대|묶음|박스|ea|bottles?|packs?|pieces?)(?=\b|세트)", re.I)
AMBIGUOUS = re.compile(r"\d\s*\+\s*\d|증정|사은품|택\s*\d|중\s*택|옵션|선택|조건부|랜덤|또는|세트\s*중|(?:buy\s+one|get\s+one|choose|options?)\b", re.I)
RANGE = re.compile(r"\d\s*(?:[a-z가-힣]+)?\s*(?:[-~～/]|또는|\bor\b)\s*\d", re.I)
MULTIPLIER = re.compile(r"(?:×|[x*])\s*(\d+)(?![\d.a-z])", re.I)
SINGLE = re.compile(r"(?<!\w)(?:단품|단일)(?!\w)")


def listing_price_facts(listing: dict) -> ListingPriceFacts:
    """Count the selected pack only. A catalog capacity is never a count."""
    title = listing.get("title") or listing.get("name") or ""
    blank: ListingPriceFacts = {"quantity": None, "unit_price": None}
    options = " ".join([title,listing.get("pack_label") or "",listing.get("option") or ""])
    if _ambiguous(options) or AMBIGUOUS.search(options) or RANGE.search(options):
        return blank
    measures = list(MEASURE.finditer(title))
    counts = [int(m[1]) for m in COUNT.finditer(title)]
    multipliers = list(MULTIPLIER.finditer(title))
    if len(multipliers) > 1 or len(counts) > 1:
        return blank
    if multipliers:
        multiplier = multipliers[0]
        # "X24" is a model, not a multiplier. Require a measured left operand.
        if len(measures) != 1 or title[measures[0].end():multiplier.start()].strip() or multiplier.start() < measures[0].end():
            return blank
        counts.append(int(multiplier[1]))
    if SINGLE.search(title):
        counts.append(1)
    pack = listing.get("pack_size")
    if pack is not None:
        if type(pack) is not int:
            return blank
        counts.append(pack)
    if not counts or len(set(counts)) != 1 or not 1 <= counts[0] <= 1000:
        return blank
    # Use the supplied engine's explicit-count semantics after disambiguation.
    engine_count = _quantity_in_title(title)
    # The supplied parser defaults to one when no supported marker was read;
    # rely on its result only for its recognized Korean counters, not English bottles.
    if engine_count is not None and re.search(r"\d\s*(?:개입|개|병|캔|봉|팩|포|입)\b",title) and engine_count != counts[0]:
        return blank
    quantity = counts[0]
    result: ListingPriceFacts = {"quantity": quantity, "unit_price": None}
    price = listing.get("price_krw")
    if type(price) is not int or price <= 0 or len(measures) > 1:
        return result
    unit: Literal["each", "100ml", "100g"] = "each"
    numerator, denominator = price, counts[0]
    if measures:
        measure = measures[0]
        if re.search(r"\d\s*대\b|단품|단일|냉장고|청소기|모니터|헤드폰|스피커|드릴|물병|물통|먼지통|최대|무게|하중|탱크|\bcapacity\b", title, re.I):
            return result
        symbol = measure[2].lower()
        unit = "100ml" if symbol in ("ml", "l") else "100g"
        size = Fraction(measure[1]) * (1000 if symbol in ("l", "kg") else 1)
        if size <= 0:
            return result
        denominator = size * quantity
    total = listing.get("pack_total_capacity")
    if total is not None:
        if not isinstance(total,dict) or type(total.get("amount")) is not int or total["amount"]<=0: return result
        unit_from_total = {"ml":"100ml","g":"100g","개":"each"}.get(total.get("unit"))
        if not unit_from_total: return result
        if measures and (unit_from_total!=unit or total["amount"]!=denominator): return result
        if unit_from_total=="each" and total["amount"]!=quantity: return result
        denominator,unit = total["amount"],unit_from_total
    if unit!="each": numerator*=100
    denominator=Fraction(denominator)
    numerator*=denominator.denominator
    denominator=denominator.numerator
    result["unit_price"] = {"numerator_krw": numerator, "denominator": denominator,
                            "unit": unit, "basis": "display_before_shipping"}
    return result
