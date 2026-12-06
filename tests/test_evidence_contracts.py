"""Reports resolve every affirmative claim to a retained literal observation."""
import json
from copy import deepcopy
from itertools import permutations
from unittest.mock import patch

import pytest

from providers.evidence import evaluate_conditions, snapshot_reduce
from providers.gemini import GeminiProvider
from providers.preferences import effective_policy, rank_candidates


def listing(key,price,position=1,basis="listing_display",title="헤드폰 G10",specs=()):
    source={"id":key,"title":title,"price_krw":price,"result_position":position,"price_basis":basis,
            "evidence_kind":"shopping_listing","specs":list(specs),"observed_at":"2026-01-01T00:00:00Z"}
    return {**source,"name":title,"source_ids":[key],"listing_identity":key},source


def report(*rows):
    return {"candidates":[r[0] for r in rows],"sources":[r[1] for r in rows],"uncertainties":[]}


def test_condition_cells_preserve_quotes_unknowns_and_negation():
    candidate,source=listing("s",3000,title="접이식 무선청소기 G10",specs=("저소음","본체 무게: 0.25kg","42 dB"))
    query={"query":"무선청소기","priorities":"접이식 필수, 소음 적은, 300g 이하, 40dB 이하, 오래 써도 편한, 해상도가 뛰어난"}
    result=report((candidate,source))
    rank_candidates(result,effective_policy(query))
    cells=candidate["condition_cells"]
    assert [(v["state"],v["quote"],v["source_ids"]) for v in cells]==[
        ("stated","접이식",["s"]),("stated","저소음",["s"]),("stated","본체 무게: 0.25kg",["s"]),
        ("unknown",None,[]),("unknown",None,[]),("unknown",None,[])]
    assert [v["level"] for v in cells]==["must",*(["prefer"]*5)]
    assert "저소음" in candidate["reason"] and "무선" not in candidate["reason"]


@pytest.mark.parametrize(("spec","expected"),[
    ("접이식 미지원","contradicted"),("비접이식","unknown"),("접이식인지 미확인","unknown"),
    ("접이식 거치대","unknown"),("접이식 지원하지 않아요","contradicted"),("접이식","stated"),
    ("접이식 지원 안 함","contradicted"),("접이식 아닌 헤드폰","contradicted"),("접이식 미지원인 경우","unknown"),
])
def test_feature_polarity_is_scoped_to_the_requested_subject(spec,expected):
    _,source=listing("s",100,specs=[spec])
    cell,=evaluate_conditions(["접이식 필수"],[source])
    assert cell["state"]==expected
    if expected!="unknown": assert cell["quote"] in spec and cell["source_ids"]==["s"]


def test_source_projection_preserves_actual_adapter_price_and_spec_without_cross_attribution():
    candidate,source=listing("s",7000,specs=["저소음"])
    for key in ("price_krw","specs"): del source[key]
    candidate["source_ids"].append("s2")
    result=report((candidate,source))
    result["sources"].append({**source,"id":"s2","title":"다른 상품"})
    rank_candidates(result,effective_policy({"query":"무선 청소기","priorities":"소음 적은, 소음 300g 이하"}))
    assert [(c["state"],c["source_ids"]) for c in candidate["condition_cells"]]==[("stated",["s"]),("unknown",[])]
    assert source["price_krw"]==7000 and "price_krw" not in result["sources"][1]


def test_only_model_bound_web_quotes_can_contradict_or_create_conflict():
    row=listing("s",50,title="헤드폰 G10",specs=["접이식"])
    result=report(row)
    result["sources"].extend([
        {"id":"w","evidence_kind":"web_page","quotes":["G10 접이식 미지원"]},
        {"id":"other","evidence_kind":"web_page","title":"G10 리뷰","quotes":["G10S 접이식","G10 옆의 A9는 접이식"]},
        {"id":"x","evidence_kind":"web_page","quotes":["G10 접이식"],"excluded":True}])
    rank_candidates(result,effective_policy({"query":"헤드폰","priorities":"접이식 필수"}))
    kept,=result["candidates"]
    cell,=kept["condition_cells"]
    assert (cell["state"],cell["source_ids"])==("unknown",["s","w"])
    assert kept["source_ids"]==["s","w"]


def test_rank_is_deterministic_and_commission_blind():
    rows=[listing("a",40,1),listing("b",10,4),listing("c",2,2,"catalog_min"),listing("d",None,3)]
    expected=(("헤드폰",["a","c","d","b"]),("헤드폰 최대한 싸게",["b","a","d","c"]),
              ("헤드폰 예산에 가깝게",["a","b","d","c"]))
    for query,order in expected:
        for permutation in permutations(rows):
            result=report(*deepcopy(permutation))
            for i,c in enumerate(result["candidates"]):
                c.update(affiliate=i%2==0,rating=5-i,review_count=i*50)
            rank_candidates(result,effective_policy({"query":query,"budget_krw":100}))
            assert [c["id"] for c in result["candidates"]]==order


def test_rejected_and_unknown_price_rows_are_distinct():
    result=report(listing("over",101),listing("unknown",None),listing("fail",90,specs=["접이식 미지원"]),
                  listing("fits",100,specs=["접이식"]))
    rank_candidates(result,effective_policy({"query":"헤드폰","priorities":"접이식 필수","budget_krw":100}))
    assert [(v["id"],v["budget_fit"]) for v in result["candidates"]]==[("fits","within"),("unknown","unverified")]
    assert [(v["code"],v["source_ids"]) for v in result["rejected_candidates"]]==[
        ("over_budget",["over"]),("must_contradiction",["fail"])]
    assert {s["id"] for s in result["sources"] if s.get("excluded")}=={"over","fail"}


def test_browser_supplied_rows_use_the_same_model_and_accessory_exclusions():
    result=report(listing("a",30,title="Xiaomi G10 vacuum"),listing("b",10,title="Xiaomi G10S vacuum"),
                  listing("filter",20,title="샤오미 G10 청소기 교체용 필터"))
    rank_candidates(result,effective_policy({"query":"샤오미 G10 청소기"}))
    assert [c["id"] for c in result["candidates"]]==["a"]
    assert [(c["code"],c["source_ids"]) for c in result["rejected_candidates"]]==[
        ("irrelevant",["b"]),("accessory",["filter"])]


def test_findings_resolve_only_used_facts_of_the_right_kind(monkeypatch):
    result=report(listing("first",120),listing("other",300),listing("excluded",999))
    result["sources"][-1]["excluded"]=True
    result["candidates"].append({"id":"wrong-kind","evidence_kind":"video_metadata","source_ids":["first"]})
    selection={"fact_ids":["invented",{"fact_id":"f1","kind":"video_metadata"},{"fact_id":"f1","source_ids":["excluded"]},
                           {"fact_id":"f2","text":"fabricated 99999 dB performance"}],
               "summary":"fabricated 99999 dB performance","follow_up_questions":["판매 링크를 주세요?"]}
    monkeypatch.setenv("GEMINI_API_KEY","fixture")
    with patch("providers.gemini.requests.post") as post:
        post.return_value.status_code=200
        post.return_value.content=b"fixture"
        post.return_value.json.return_value={"candidates":[{"content":{"parts":[{"text":json.dumps(selection)}]}}]}
        out=GeminiProvider().summarize({"query":"헤드폰"},result,{"report":{"summary":"PRIVATE PRIOR SUMMARY"}})
        sent=post.call_args.kwargs["json"]
    assert out["findings"]==[{"text":out["summary"],"source_ids":["other"],"fact_ids":["f2"]}]
    assert "300원" in out["summary"] and "99999" not in out["summary"] and out["follow_up_questions"]==[]
    assert "PRIVATE PRIOR SUMMARY" not in str(sent) and "tools" not in sent


@pytest.mark.parametrize(("exclude","response","calls"),[(True,"invalid",0),(False,"invalid",1),(False,'{"fact_ids":[]}',1)])
def test_empty_or_invalid_fact_selection_uses_no_extra_model_call(exclude,response,calls,monkeypatch):
    result=report(listing("a",70))
    result["sources"][0]["excluded"]=exclude
    monkeypatch.setenv("GEMINI_API_KEY","fixture")
    with patch("providers.gemini.requests.post") as post:
        post.return_value.status_code=200
        post.return_value.content=b"fixture"
        post.return_value.json.return_value={"candidates":[{"content":{"parts":[{"text":response}]}}]}
        out=GeminiProvider().summarize({"query":"헤드폰"},result,None)
    assert post.call_count==calls
    assert [s["source_ids"] for s in out["findings"]]==([] if exclude else [["a"]])
    assert ("70원" in out["summary"]) is not exclude


def test_parent_snapshot_lower_cap_reuses_exact_offers_without_network():
    parent={"query":"헤드폰","report":report(listing("a",49_000),listing("b",77_000),listing("u",None))}
    parent["report"].update(effective_budget_krw=100000,decision_policy=effective_policy({"query":"헤드폰"}))
    original=deepcopy(parent)
    with patch("socket.socket.connect",side_effect=AssertionError("network on snapshot")):
        child=snapshot_reduce(parent,{"query":"이 후보에서 5만원 이하","scope":"parent_snapshot"})
    assert original==parent
    assert child["parent_delta"]=={"retained":["a"],"excluded":["b"],"unresolved":["u"]}
    assert child["parent_query"]=="헤드폰" and child["effective_budget_krw"]==50000
    assert child["source_counts"]=={"collected":3,"used":2,"excluded":1}
    assert {s["observed_at"] for s in child["sources"]}=={"2026-01-01T00:00:00Z"}
    parent.clear()
    ids={s["id"] for s in child["sources"]}
    for row in child["candidates"]+child["findings"]+child["rejected_candidates"]:
        assert set(row["source_ids"])<=ids and not set(row["source_ids"]) & {"a","b","u"}
