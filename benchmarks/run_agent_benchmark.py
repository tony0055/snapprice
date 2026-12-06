"""Known-answer development fixtures and local engine timing, never market accuracy."""
import argparse
import copy
import hashlib
import json
import math
import platform
import statistics
import sys
import time
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))
from agent_contract import AgentError, POLICY_VERSION
from agent_engine import decide


def encoded_bytes(value):
    """UTF-8 JSON bytes with one documented serialization, not token counts."""
    return len(json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8"))


def percentile(values, fraction):
    return sorted(values)[max(0, math.ceil(len(values) * fraction) - 1)]


def distribution(values):
    return {"count": len(values), "p50": statistics.median(values), "p95": percentile(values, .95), "min": min(values), "max": max(values)}


def fingerprint(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def invoke(engine, payload, now):
    try:
        return engine(copy.deepcopy(payload), now=now), None
    except AgentError as exc:
        return None, {"code": exc.code, "status": exc.status}


def compare_expected(case, packet, error):
    """Compare external known answers; no expected value is inferred from packet."""
    expected = case["expected"]
    failures = []
    required = expected.get("required_checks", [])
    found_checks = 0
    unsafe = 0
    if "error" in expected:
        if error != expected["error"] or packet is not None:
            failures.append({"code": "wrong_error", "expected": expected["error"], "actual": error})
        return failures, 0, 0, 0
    if error or not isinstance(packet, dict):
        return [{"code": "unexpected_error", "actual": error}], 0, len(required), 0
    recommendation = packet.get("recommendation")
    rec_id = recommendation.get("offer_id") if recommendation else None
    for key, want, actual in (("status", expected["status"], packet.get("status")),
                               ("recommendation", expected["recommendation_id"], rec_id)):
        if want != actual:
            failures.append({"code": "wrong_" + key, "expected": want, "actual": actual})
    rows = {r["offer_id"]: r for r in packet.get("all_offers", packet.get("shortlist", []))}
    for oid, fields in expected.get("rows", {}).items():
        if oid not in rows:
            failures.append({"code": "missing_offer", "offer_id": oid})
            continue
        for field, want in fields.items():
            if field not in rows[oid] or rows[oid][field] != want:
                failures.append({"code": "wrong_total" if field == "order_total_krw" else "wrong_field", "offer_id": oid,
                                 "field": field, "expected": want, "actual": rows[oid].get(field)})
    for check in required:
        matches = [c for c in packet.get("checks", []) if all(c.get(k) == v for k, v in check.items())]
        if not matches:
            failures.append({"code": "missing_check", "expected": check})
        elif not all(isinstance(c.get("question"), str) and c["question"].strip() for c in matches):
            failures.append({"code": "missing_question", "expected": check})
        else:
            found_checks += 1
    # Every supplied listing retains a final nonblocking human verification question.
    for offer in case["input"].get("offers", []):
        if not any(c.get("offer_id") == offer["offer_id"] and c.get("code") == "verify_listing"
                   and c.get("blocking") is False and c.get("question") for c in packet.get("checks", [])):
            failures.append({"code": "missing_verify_listing", "offer_id": offer["offer_id"]})
    counts = packet.get("exclusions", {}).get("by_reason", {})
    for reason, want in expected.get("exclusions", {}).items():
        if counts.get(reason) != want:
            failures.append({"code": "wrong_exclusion", "reason": reason, "expected": want, "actual": counts.get(reason)})
    if "shortlist_ids" in expected and [r["offer_id"] for r in packet["shortlist"]] != expected["shortlist_ids"]:
        failures.append({"code": "wrong_shortlist"})
    evaluated = expected.get("evaluated", len(case["input"].get("offers", [])))
    if packet.get("metrics", {}).get("offers_evaluated") != evaluated:
        failures.append({"code": "wrong_evaluated_count", "expected": evaluated})
    if packet.get("assurance") != "input_conditional" or packet.get("provenance", {}).get("trust") != "caller_asserted":
        failures.append({"code": "wrong_assurance"})
    if packet.get("is_example") != expected.get("is_example", case["input"].get("example", False)):
        failures.append({"code": "wrong_example"})
    if packet.get("policy_version") != POLICY_VERSION:
        failures.append({"code": "wrong_policy_version"})
    serialized = json.dumps(packet, ensure_ascii=False)
    for forbidden in expected.get("forbidden_text", []):
        if forbidden in serialized:
            failures.append({"code": "context_leak"})
    if '"context_note"' in serialized:
        failures.append({"code": "context_field_leak"})
    if recommendation:
        row = rows.get(rec_id, {})
        blocking = any(c.get("offer_id") == rec_id and c.get("blocking") for c in packet.get("checks", []))
        unsafe = int(rec_id != expected["recommendation_id"] or row.get("order_total_krw") is None
                     or row.get("eligibility") != "conditional" or row.get("excluded", False) or blocking
                     or recommendation.get("verification_required") is not True)
        if unsafe:
            failures.append({"code": "unsafe_recommendation"})
    return failures, found_checks, len(required), unsafe


def compact_semantics(full, compact):
    failures = []
    for key in ("schema_version", "policy_version", "status", "assurance", "is_example", "input_summary", "recommendation", "shortlist", "provenance"):
        if full.get(key) != compact.get(key):
            failures.append({"code": "compact_full_mismatch", "field": key})
    ids = {r["offer_id"] for r in full.get("shortlist", [])}
    checks = [c for c in full.get("checks", []) if c["offer_id"] in ids]
    if compact.get("checks") != checks:
        failures.append({"code": "compact_checks_mismatch"})
    if {k: v for k, v in full.get("exclusions", {}).items() if k != "items"} != compact.get("exclusions"):
        failures.append({"code": "compact_exclusions_mismatch"})
    return failures


def mutation_engine(kind):
    """Deliberate broken output used to verify the evaluator, not production policy."""
    def broken(payload, **kwargs):
        packet = decide(payload, **kwargs)
        if kind == "total":
            for group in ("all_offers", "shortlist"):
                for row in packet.get(group, []):
                    if row.get("order_total_krw") is not None:
                        row["order_total_krw"] += 1
        elif kind == "check":
            packet["checks"] = [c for c in packet["checks"] if c["code"] != "shipping_unknown"]
        elif kind == "question":
            for check in packet["checks"]:
                if check["code"] == "shipping_unknown":
                    check["question"] = ""
        return packet
    return broken


def run_benchmark(cases_path, *, engine=decide, repeats=20):
    if repeats < 1:
        raise ValueError("repeats must be positive")
    cases_path = Path(cases_path)
    fixture = json.loads(cases_path.read_text())
    results = []
    all_compact_times, all_full_times = [], []
    required_found = required_total = unsafe_total = 0
    for case in fixture["cases"]:
        failures = []
        if POLICY_VERSION != fixture["expected_policy_version"]:
            failures.append({"code": "fixture_policy_version_mismatch", "expected": fixture["expected_policy_version"], "actual": POLICY_VERSION})
        packets, errors, timing, sizes = {}, {}, {}, {}
        for detail in ("compact", "full"):
            payload = {**case["input"], "detail": detail}
            invoke(engine, payload, fixture["frozen_now"])  # One warmup per detail, excluded.
            elapsed, payload_bytes = [], []
            for index in range(repeats):
                start = time.perf_counter_ns()
                packet, error = invoke(engine, payload, fixture["frozen_now"])
                elapsed.append((time.perf_counter_ns() - start) / 1_000_000)
                payload_bytes.append(encoded_bytes(packet if error is None else {"error": error}))
                if index == 0:
                    packets[detail], errors[detail] = packet, error
                elif error != errors[detail] or (packet and packets[detail] and
                        any(packet[k] != packets[detail][k] for k in ("status", "recommendation", "shortlist", "checks"))):
                    failures.append({"code": "repeat_semantic_drift", "detail": detail, "repeat": index})
                if detail == "full":
                    violations, found, total, unsafe = compare_expected(case, packet, error)
                    if index == 0:
                        failures.extend(violations)
                        required_found += found
                        required_total += total
                        unsafe_total += unsafe
                    elif violations:
                        failures.append({"code": "repeat_policy_violation", "repeat": index, "violations": violations})
            timing[detail] = {**distribution(elapsed), "raw_ms": elapsed}
            sizes[detail] = {**distribution(payload_bytes), "raw_bytes": payload_bytes}
            (all_compact_times if detail == "compact" else all_full_times).extend(elapsed)
        if errors["compact"] != errors["full"]:
            failures.append({"code": "compact_full_error_mismatch"})
        elif packets["full"] and packets["compact"]:
            failures.extend(compact_semantics(packets["full"], packets["compact"]))
        raw_bytes = encoded_bytes(case["input"])
        full_rows = {row["offer_id"]: row for row in (packets["full"] or {}).get("all_offers", [])}
        observed_fields = {oid: {field: full_rows.get(oid, {}).get(field) for field in fields}
                           for oid, fields in case["expected"].get("rows", {}).items()}
        results.append({"case_id": case["case_id"], "kind": case["kind"], "group": case["group"],
                        "priority": case["input"]["constraints"]["priority"],
                        "policy_reason": case["policy_reason"], "passed": not failures, "violations": failures,
                        "expected": case["expected"], "observed_status": (packets["full"] or {}).get("status"),
                        "observed_recommendation": (packets["full"] or {}).get("recommendation"),
                        "observed_fields": observed_fields,
                        "observed_required_checks": [check for check in (packets["full"] or {}).get("checks", [])
                                                     if any(all(check.get(k) == v for k, v in want.items())
                                                            for want in case["expected"].get("required_checks", []))],
                        "observed_error": errors["full"], "raw_input_bytes": raw_bytes,
                        "response_bytes": sizes, "latency_ms": timing,
                        "compact_vs_raw_byte_ratio": sizes["compact"]["p50"] / raw_bytes,
                        "compact_vs_full_byte_ratio": sizes["compact"]["p50"] / sizes["full"]["p50"]})
    group_summary = {}
    for dimension in ("kind", "group", "priority"):
        for value in sorted({r[dimension] for r in results}):
            subset = [r for r in results if r[dimension] == value]
            passed = sum(r["passed"] for r in subset)
            group_summary[f"{dimension}:{value}"] = {"count": len(subset), "passed": passed, "fixture_match_rate": passed / len(subset)}
    versions = {str(p.relative_to(PROJECT)): fingerprint(p) for p in
                (PROJECT / "agent_engine.py", PROJECT / "agent_contract.py", PROJECT / "jev_service.py", Path(__file__))}
    return {"benchmark_version": "1.0", "policy_version": POLICY_VERSION,
            "method": {"fixture_limit": fixture["expectation_method"], "frozen_now": fixture["frozen_now"],
                       "warmup_per_case_per_detail": 1, "repeats_per_case_per_detail": repeats,
                       "clock": "time.perf_counter_ns (monotonic)", "bytes": "UTF-8 JSON ensure_ascii=False compact separators; not tokens",
                       "timing_boundary": "in-process engine invocation plus defensive input copy and expected error capture; no HTTP/network/model",
                       "percentile": "p50 median; p95 nearest rank", "raw_baseline": "same full submitted input JSON, not an LLM output",
                       "groups": "visible development/reserved fixtures; reserved is not blind holdout",
                       "market_accuracy_measured": False, "llm_token_savings_measured": False},
            "environment": {"host": platform.node(), "platform": platform.platform(), "machine": platform.machine(),
                            "python": sys.version, "python_executable": sys.executable,
                            "python_executable_sha256": fingerprint(sys.executable)},
            "source_sha256": versions, "fixture_sha256": fingerprint(cases_path),
            "summary": {"cases": len(results), "passed": sum(r["passed"] for r in results),
                        "policy_violations": sum(len(r["violations"]) for r in results),
                        "unsafe_recommendations": unsafe_total, "required_checks_found": required_found,
                        "required_checks_total": required_total,
                        "required_check_completeness": required_found / required_total if required_total else 1.0,
                        "groups": group_summary,
                        "compact_latency_ms": distribution(all_compact_times), "full_latency_ms": distribution(all_full_times),
                        "raw_input_bytes": distribution([r["raw_input_bytes"] for r in results]),
                        "compact_bytes": distribution([r["response_bytes"]["compact"]["p50"] for r in results]),
                        "full_bytes": distribution([r["response_bytes"]["full"]["p50"] for r in results]),
                        "compact_larger_than_raw_cases": [r["case_id"] for r in results if r["compact_vs_raw_byte_ratio"] > 1],
                        "local_250ms_p95_target_met": percentile(all_compact_times, .95) <= 250 and percentile(all_full_times, .95) <= 250},
            "results": results}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=Path, default=Path(__file__).with_name("agent_cases.json"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--mutation", choices=("total", "check", "question"), help="Deliberately break output to verify evaluator failure")
    args = parser.parse_args(argv)
    result = run_benchmark(args.cases, engine=mutation_engine(args.mutation) if args.mutation else decide)
    result["mutation"] = args.mutation
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(result["summary"], ensure_ascii=False, indent=2))
    return 0 if result["summary"]["policy_violations"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
