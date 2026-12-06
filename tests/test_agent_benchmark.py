"""Verify independent fixtures and ensure the evaluator detects broken engines."""
import copy
import json
import sys
import unittest
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / "benchmarks"))
from run_agent_benchmark import compare_expected, decide, invoke, mutation_engine, run_benchmark

CASES = PROJECT / "benchmarks/agent_cases.json"


class TestAgentBenchmark(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture = json.loads(CASES.read_text())
        cls.cases = {c["case_id"]: c for c in cls.fixture["cases"]}

    def test_fixture_inventory_and_frozen_oracles(self):
        rows = list(self.cases.values())
        self.assertEqual(len(rows), len(self.fixture["cases"]))
        self.assertGreaterEqual(sum(c["kind"] == "product" for c in rows), 25)
        self.assertGreaterEqual(sum(c["kind"] == "service" for c in rows), 15)
        self.assertEqual({c["group"] for c in rows}, {"development", "reserved"})
        self.assertEqual(self.cases["P04"]["expected"]["rows"]["A"]["order_total_krw"], 11400)
        self.assertEqual(self.cases["S12"]["expected"]["rows"]["A"]["order_total_krw"], 80000)

    def test_all_known_answers_and_compact_full(self):
        result = run_benchmark(CASES, repeats=1)
        bad = [(r["case_id"], r["violations"]) for r in result["results"] if not r["passed"]]
        self.assertEqual(bad, [])
        self.assertEqual(result["summary"]["unsafe_recommendations"], 0)
        self.assertEqual(result["summary"]["required_check_completeness"], 1)

    def test_mutation_altered_total_is_detected(self):
        case = self.cases["P01"]
        packet, error = invoke(mutation_engine("total"), {**case["input"], "detail": "full"}, self.fixture["frozen_now"])
        failures, _, _, _ = compare_expected(case, packet, error)
        self.assertIn("wrong_total", {v["code"] for v in failures})

    def test_mutation_missing_required_check_is_detected(self):
        case = self.cases["P03"]
        packet, error = invoke(mutation_engine("check"), {**case["input"], "detail": "full"}, self.fixture["frozen_now"])
        failures, found, total, _ = compare_expected(case, packet, error)
        self.assertIn("missing_check", {v["code"] for v in failures})
        self.assertEqual((found, total), (0, 1))

    def test_mutation_empty_required_question_is_detected(self):
        case = self.cases["P03"]
        packet, error = invoke(mutation_engine("question"), {**case["input"], "detail": "full"}, self.fixture["frozen_now"])
        failures, found, total, _ = compare_expected(case, packet, error)
        self.assertIn("missing_question", {v["code"] for v in failures})
        self.assertEqual((found, total), (0, 1))

    def test_runner_counts_mutations_as_failure(self):
        for mutation in ("total", "check", "question"):
            with self.subTest(mutation=mutation):
                result = run_benchmark(CASES, repeats=1, engine=mutation_engine(mutation))
                self.assertGreater(result["summary"]["policy_violations"], 0)
                self.assertLess(result["summary"]["passed"], result["summary"]["cases"])

    def test_context_discard_and_input_immutability(self):
        payload = copy.deepcopy(self.cases["P25"]["input"])
        before = copy.deepcopy(payload)
        packet = decide(payload, now=self.fixture["frozen_now"])
        self.assertEqual(payload, before)
        self.assertNotIn(payload["context_note"], json.dumps(packet))
        self.assertNotIn("context_note", json.dumps(packet))


if __name__ == "__main__":
    unittest.main()
