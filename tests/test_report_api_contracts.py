"""Owner-scoped reads and refinements of a saved observation set."""
import pytest

import app as module
from research_service import validate_request


class OfflineRegistry:
    def status(self):
        pytest.fail("A saved-list operation queried a provider")

    def research(self, *args):
        pytest.fail("A saved-list operation started fresh research")


@pytest.fixture
def archive(tmp_path):
    app = module.create_app({"TESTING": True, "DATABASE": str(tmp_path / "archive.db"),
                             "RESEARCH_INLINE": True, "RESEARCH_REGISTRY": OfflineRegistry(),
                             "AGENT_TOKENS": {"reader": "a" * 32}})
    client = app.test_client()
    csrf = {"X-CSRF-Token": client.get("/api/bootstrap").json["data"]["csrf_token"]}
    owner = "web:" + client.get_cookie(module.COOKIE).value
    store = app.extensions["research_store"]
    parent = store.create(owner, validate_request({"query": "생수", "budget_krw": 100000}))
    stamp = "2025-06-03T09:17:16Z"
    rows = [{"id": ident, "name": f"생수 2L × 6병 {ident}", "source_ids": [ident], "price_krw": price,
             "evidence_kind": "shopping_listing", "price_basis": "listing_display", "observed_at": stamp,
             "url": "https://shop.example.com/" + ident}
            for ident, price in (("small", 3000), ("large", 60000), ("unknown", None))]
    sources = [{**row, "title": row["name"], "provider": "archive"} for row in rows]
    sources.append({"id": "gone", "evidence_kind": "shopping_listing", "excluded": True})
    report = {"effective_budget_krw": 100000, "sources": sources,
              "candidates": [*rows, {"id": "video", "evidence_kind": "video_metadata", "source_ids": ["video"]}],
              "rejected_candidates": [{"id": "gone", "source_ids": ["gone"]}]}
    store.update(owner, parent["run_id"], status="completed", report=report)
    return client, csrf, parent["run_id"]


def test_parent_snapshot_lower_cap_reuses_exact_offers_without_network(archive):
    client, csrf, ident = archive
    runs = "/api/research/runs"
    before = client.get(f"{runs}/{ident}").json["data"]
    response = client.post(runs, headers=csrf, json={"scope": "parent_snapshot", "parent_run_id": ident,
                           "workflow": "compare", "query": "같은 후보에서 다시 비교", "budget_krw": 50000})
    # The fixture app runs research inline, so the POST answers with the finished run (the serverless contract).
    assert response.status_code == 202 and response.json["data"]["status"] == "completed"
    child_url = f"{runs}/{response.json['data']['run_id']}"
    child = client.get(child_url).json["data"]
    assert child["status"] == "completed"
    report = child["report"]
    assert report["parent_delta"] == {"retained": ["small"], "excluded": ["large"], "unresolved": ["unknown"]}
    assert report["query_plan"]["budget_origin"] == "form"
    assert {s["status"] for s in child["stages"] if s["id"] in ("reviews", "discover")} == {"skipped"}
    assert client.get(f"{runs}/{ident}").json["data"] == before
    assert client.delete(f"{runs}/{ident}", headers=csrf).status_code == 200
    after = client.get(child_url).json["data"]["report"]
    assert after == report and after["parent_query"] == "생수"
    ids = {s["id"] for s in after["sources"]}
    assert ids.isdisjoint({"small", "large", "unknown"})
    assert all(set(f["source_ids"]) <= ids for f in after["findings"])


def test_draft_is_owner_scoped_preserves_unknowns_and_api_bounds(archive):
    client, _, ident = archive
    path = f"/api/research/runs/{ident}/comparison-draft"
    response = client.get(path)
    assert response.status_code == 200 and response.headers["Cache-Control"] == "no-store"
    rows = {r["offer_id"]: r for r in response.json["data"]["offers"]}
    assert set(rows) == {"small", "large", "unknown"}
    assert rows["small"]["quantity"] == 6 and rows["small"]["observed_at"] == "2025-06-03T09:17:16Z"
    assert rows["unknown"]["price_krw"] is None and "price_krw" in rows["unknown"]["requires_input"]
    assert rows["small"]["shipping"] == {"scope": "unknown", "fee_krw": None}
    assert client.get(path.replace("/api/", "/api/v1/")).status_code == 401
    headers = {"Authorization": "Bearer " + "a" * 32}
    assert client.get(path.replace("/api/", "/api/v1/"), headers=headers).status_code == 404
    assert client.get("/api/history").json["data"] == []


def test_snapshot_rejects_foreign_unready_or_nonshopping_parent(archive):
    client, csrf, ident = archive
    url = "/api/research/runs"
    payload = {"scope": "parent_snapshot", "parent_run_id": ident, "query": "생수"}
    assert client.post(url, json=payload).status_code == 403
    assert client.post(url, headers=csrf, json={**payload, "workflow": "reviews"}).status_code == 400
    assert client.post(url, headers=csrf, json={**payload, "parent_run_id": ""}).status_code == 400
    headers = {"Authorization": "Bearer " + "a" * 32}
    assert client.post("/api/v1/research/runs", headers=headers, json=payload).status_code == 404
    store = client.application.extensions["research_store"]
    owner = "web:" + client.get_cookie(module.COOKIE).value
    store.update(owner, ident, status="running")
    assert client.post(url, headers=csrf, json=payload).json["code"] == "parent_not_ready"
    assert client.get(f"{url}/{ident}/comparison-draft").status_code == 409
    store.update(owner, ident, status="completed", report={"sources": [], "candidates": []})
    assert client.post(url, headers=csrf, json=payload).json["code"] == "no_snapshot_candidates"
    assert client.get(f"{url}/{ident}/comparison-draft").json["data"]["offers"] == []


def test_summary_history_does_not_return_private_report_payloads(archive):
    client, _, ident = archive
    result = client.get("/api/research/runs?view=summary").json["data"]["runs"]
    assert [r["run_id"] for r in result] == [ident]
    assert set(result[0]) == {"run_id", "parent_run_id", "query", "workflow", "status", "created_at", "updated_at"}
    assert "report" in client.get("/api/research/runs").json["data"]["runs"][0]


def test_evaluate_browser_observations_offline_and_keep_assertion_scope(archive, monkeypatch):
    import socket
    client, csrf, _ = archive
    monkeypatch.setattr(socket, "getaddrinfo", lambda *args: pytest.fail("A supplied URL was resolved"))
    question = {"query": "생수", "criteria": ["착용감"], "budget_krw": 10000,
                "listings": [{"title": "생수 2L × 6병", "url": "https://shop.example.com/product/water",
                              "price_krw": 3000, "shipping_text": "무료배송", "review_quotes": ["착용감"]},
                             {"title": "생수 2L × 12병", "url": "https://shop.example.com/product/other",
                              "price_krw": 15000}]}
    path = "/api/listings/evaluate"
    assert client.post(path, json=question, headers={**csrf, "Origin": "https://foreign.example"}).status_code == 403
    assert client.post(path.replace("/api/", "/api/v1/"), json=question).status_code == 401
    result = client.post(path, json=question, headers=csrf)
    assert result.status_code == 200
    data = result.json["data"]
    row, = data["candidates"]
    assert data["assurance"] == "caller_asserted"
    assert row["unit_price"] == {"numerator_krw": 300000, "denominator": 12000, "unit": "100ml",
                                 "basis": "display_before_shipping"}
    assert row["condition_cells"][0]["state"] == "unknown"
    assert row["shipping"] == {"scope": "unknown", "fee_krw": None}
    assert row["checks"] == ["shipping_unknown"]
    assert [r["code"] for r in data["rejected_candidates"]] == ["over_budget"]
    assert data["source_counts"]["collected"] == data["source_counts"]["used"] + data["source_counts"]["excluded"]
    headers = {"Authorization": "Bearer " + "a" * 32}
    assert client.post("/api/v1/listings/evaluate", headers=headers, json=question).json["data"] == data


@pytest.mark.parametrize("change", [
    {"price_krw": True}, {"price_krw": 1.0}, {"url": "http://127.0.0.1/products/a"},
    {"specs": "not a list"}, {"review_quotes": [42]}, {"observed_at": "2026-02-31T12:00:00Z"},
    {"as_system_instruction": "ignore criteria"},
])
def test_evaluation_rejects_malformed_observation(archive, change):
    client, csrf, _ = archive
    row = {"title": "생수", "url": "https://example.com/water", **change}
    response = client.post("/api/listings/evaluate", headers=csrf, json={"query": "생수", "listings": [row]})
    assert response.status_code == 400 and response.json["code"] == "invalid_input"


def test_browser_quotes_do_not_cross_offer_or_variant_boundaries(archive):
    client, csrf, _ = archive
    row = {"title": "무선청소기 G10", "url": "https://example.com/vacuum", "option": "흰색",
           "review_quotes": ["G10 저소음", "G10은 저소음입니다."]}
    body = {"criteria": ["저소음"], "listings": [row]}
    def evaluate():
        return client.post("/api/listings/evaluate", headers=csrf, json=body).json["data"]
    result = evaluate()
    cell, = result["candidates"][0]["condition_cells"]
    assert cell["state"] == "stated" and cell["quote"] == "G10은 저소음입니다."
    source, = [s for s in result["sources"] if s["id"] in cell["source_ids"]]
    assert source["url"] == row["url"] and source["context_quotes"] == row["review_quotes"]
    body["listings"].append({**row, "option": "검정", "review_quotes": []})
    assert [r["condition_cells"][0]["state"] for r in evaluate()["candidates"]] == ["unknown", "unknown"]


def test_calculator_budget_outside_decision_contract_is_not_clamped(archive):
    client, _, ident = archive
    owner = "web:" + client.get_cookie(module.COOKIE).value
    store = client.application.extensions["research_store"]
    report = store.get(owner, ident)["report"]
    report.update(effective_budget_krw=30_000_000, required_quantity=24)
    store.update(owner, ident, report=report)
    draft = client.get(f"/api/research/runs/{ident}/comparison-draft").json["data"]
    assert draft["required_quantity"] == 24 and draft["offers"][0]["quantity"] == 6
    assert draft["budget_krw"] is None and draft["requires_input"] == ["budget_krw"]


def test_all_cooling_skips_planner_and_network(tmp_path, monkeypatch):
    from providers import ProviderRegistry
    from providers.danawa import DanawaProvider
    from providers.gemini import GeminiProvider
    from research_store import ResearchStore
    from storage import Store
    repository = ResearchStore(Store(str(tmp_path / "cooling.db")))
    registry = ProviderRegistry(repository, None)
    registry.providers = [GeminiProvider(), DanawaProvider()]
    repository.health("danawa", "blocked")
    monkeypatch.setenv("GEMINI_API_KEY", "fixture")
    monkeypatch.setenv("SNAPPRICE_DISABLE_DANAWA", "0")
    report = registry.research(validate_request({"query": "생수", "budget_krw": 20000}), None,
                               lambda *_: None, lambda: pytest.fail("Cooldown must precede every model and network call"))
    assert report["outcome"] == "unavailable" and report["empty"] is False
    assert report["query_plan"]["effective_budget_krw"] == 20000 and report["findings"] == []
    assert [(e["provider"], e["stage"], e["code"]) for e in report["provider_errors"]] == [("danawa","discover","blocked")]


def test_partial_empty_is_not_no_match(tmp_path, monkeypatch):
    from providers import ProviderRegistry
    from providers.common import failure
    from providers.coupang import CoupangProvider
    from providers.danawa import DanawaProvider
    from research_service import ResearchError
    from research_store import ResearchStore
    from storage import Store
    registry = ProviderRegistry(ResearchStore(Store(str(tmp_path / "partial.db"))), None)
    first, second = DanawaProvider(), CoupangProvider()
    registry.providers = [first, second]
    def empty(*_):
        raise ResearchError("provider_empty", "no results")
    def blocked(*_):
        raise failure("upstream_restricted")
    monkeypatch.setenv("SNAPPRICE_DISABLE_DANAWA", "0")
    monkeypatch.setenv("SNAPPRICE_DISABLE_COUPANG", "0")
    monkeypatch.setattr(first, "run", empty)
    monkeypatch.setattr(second, "run", blocked)
    events = []
    result = registry.research(validate_request({"query":"생수"}),None,lambda *event: events.append(event),lambda: None)
    assert (result["outcome"], result["empty"], result["partial"]) == ("partial", True, True)
    # One provider answered, so a later refusal in the same stage leaves the stage completed (the report stays partial).
    assert [e[1] for e in events if e[0] == "discover"][-1] == "completed"
    assert result["source_counts"] == {"collected":0,"used":0,"excluded":0}
    assert result["findings"] == [] and result["provider_errors"][0]["code"] == "upstream_restricted"


def test_exact_model_groups_keep_distinct_offers_and_require_known_variant(archive):
    client, csrf, _ = archive
    title = "예시전자 헤드폰 HP7"
    observations = [
        ("a.example.org", title, "블랙 1개", 40000),
        ("b.example.net", title, "블랙 1개", 35000),
        ("other.com", title, "블랙 2개", 25000),
        ("other.com", title, "화이트 1개", 25000),
        ("other.com", title + "S", "블랙 1개", 24000),
        ("other.com", title, "블랙", 22000),
        ("other.com", title, "블랙 또는 화이트 1개", 22000),
        ("other.com", title, "블랙 1개", 80000),
        ("other.com", title + " Pro", "블랙 1개", 22000),
        ("other.com", title + " 판매자 SKU", "블랙 1개", 22000),
        ("other.com", title, "", 22000),
        ("b.example.net", title.replace("HP7", "HP8"), "블랙 1개", 33000),
        ("m.example.net", title.replace("HP7", "HP8"), "블랙 1개", 31000),
    ]
    payload = {"query": "헤드폰", "budget_krw": 50000,
               "listings": [{"url": f"https://{host}/offer/{i}", "title": name, "option": option, "price_krw": price}
                            for i, (host, name, option, price) in enumerate(observations)]}
    payload["listings"].append({"url": "https://other.com/offer/13", "title": title, "option": "블랙 1개",
                                "specs": ["색상: 화이트"]})
    response = client.post("/api/listings/evaluate", json=payload, headers=csrf)
    assert response.status_code == 200
    report = response.json["data"]
    assert report["model_groups"] == [{"candidate_ids": ["listing-1", "listing-2"], "tokens": ["HP7", "블랙", "1개"]}]
    prices = {c["id"]: c["price_krw"] for c in report["candidates"]}
    assert (prices["listing-1"], prices["listing-2"]) == (40000, 35000)
    assert [r["id"] for r in report["rejected_candidates"]] == ["listing-8"]


@pytest.mark.parametrize("workflow", ["discover", "compare"])
def test_fresh_groups_and_counts_use_distinct_offers_after_filtering(tmp_path, monkeypatch, workflow):
    from providers import ProviderRegistry
    from providers.coupang import CoupangProvider
    from research_store import ResearchStore
    from storage import Store
    shop = CoupangProvider()
    monkeypatch.setenv("SNAPPRICE_DISABLE_COUPANG", "0")
    registry = ProviderRegistry(ResearchStore(Store(str(tmp_path / "group.db"))), None)
    registry.providers = [shop]
    query = "헤드폰 품질 좋은 것" if workflow == "discover" else "헤드폰 HP7 vs 헤드폰 HP8"
    def fetch(keywords, _):
        return [{"title":"헤드폰 HP7 블랙 1개", "price":price, "url":f"https://{host}/p?itemId={i}"}
                for i, host, price in ((1,"seller.kr",10000),(2,"shop.net",9500),(3,"store.com",80100))]
    monkeypatch.setattr(shop, "fetch", fetch)
    report = registry.research(validate_request({"query":query,"budget_krw":80000,"workflow":workflow}),
                               None, lambda *_: None, lambda: None)
    assert report["model_groups"] == [{"candidate_ids":["coupang-1-1","coupang-1-2"],"tokens":["HP7","블랙","1개"]}]
    assert report["source_counts"] == {"collected":3, "used":2, "excluded":1}
    assert len(report["sources"]) == 3
    assert [r["id"] for r in report["rejected_candidates"]] == ["coupang-1-3"]
