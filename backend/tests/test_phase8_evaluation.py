"""Offline tests of the evaluation protocol, not tests of Gemini accuracy."""
import json
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from evaluation.run_phase8 import (
    age_metrics, load_agent_cases, open_report, provider_block,
    same_rows, save_report, score_agent, score_compare, stats_equal, summarize,
)


def table(rows, cols=("value",), truncated=False):
    return {"columns": list(cols), "rows": rows, "truncated": truncated}


class Phase8EvaluationTests(unittest.TestCase):
    def test_exact_numeric_values_and_duplicates(self):
        ref = table([["female", Decimal("45.00")], ["male", 67], ["male", 67]],
                    ("gender", "n"))
        actual = table([["male", "67"], ["female", "45"], ["male", 67]],
                       ("group", "count"))
        self.assertTrue(same_rows(actual, ref))
        self.assertFalse(same_rows(table(actual["rows"][:-1], ("group", "count")), ref))
        actual["rows"][0][1] = "67.01"
        self.assertFalse(same_rows(actual, ref))

    def test_order_of_columns_and_truncation(self):
        ref = table([["male", 67]], ("gender", "n"))
        self.assertFalse(same_rows(table([[67, "male"]], ("n", "gender")), ref))
        self.assertFalse(same_rows(table(ref["rows"], ref["columns"], True), ref))

    def test_text_codes_and_boolean(self):
        self.assertFalse(same_rows(table([[1]]), table([["001"]])))
        self.assertFalse(same_rows(table([[True]]), table([[1]])))
        self.assertTrue(same_rows(table([[None]]), table([[None]])))

    def test_provider_incidents(self):
        for code in (400, 401, 429, 503):
            self.assertEqual(provider_block({"outcome": "model_error", "http_status": code}), f"HTTP_{code}")
        self.assertEqual(provider_block({"outcome": "model_error", "error": "ReadTimeout"}), "ReadTimeout")
        self.assertIsNone(provider_block({"outcome": "model_error", "error": "ValidationError"}))
        self.assertIsNone(provider_block({"outcome": "database_error", "http_status": 503}))

    def test_age_reference(self):
        ref = table([["2000-02-29"], ["2020-03-01"], ["2027-01-01"], [None]])
        expected = {"n": 2, "mean": 15.5, "median": 15.5, "min": 5, "max": 26}
        got = age_metrics(ref, "2026-02-28")
        # Feb 29 birthday will be reached on March 1 (calendar comparison).
        expected.update(mean=15, median=15, max=25)
        self.assertEqual(got, expected)
        self.assertTrue(stats_equal(got, expected))
        self.assertFalse(stats_equal({**got, "n": 3}, expected))

    def test_comparison_scores_and_sources(self):
        case = {"id": "R01", "expected_status": "answerable", "expected_sources": ["a", "b"]}
        ref = table([[Decimal("115.05")]])
        result = {**table([["115.05"]]), "outcome": "executed", "status": "answerable",
                  "retrieved_sources": [{"id": "a"}, {"id": "c"}]}
        got = score_compare(case, result, ref, 0.1, "rag")
        self.assertTrue(got["correct"])
        self.assertTrue(got["retrieval_hit"])
        self.assertEqual(got["retrieval_recall"], 0.5)
        self.assertNotIn("rows", got)
        self.assertNotIn("sql", got)
        self.assertFalse(score_compare(case, {**result, "status": "unsupported"}, ref, 0.1, "rag")["correct"])

    def test_refusal_distinguishes_status_from_nonexecution(self):
        case = {"id": "R02", "expected_status": "unanswerable"}
        got = score_compare(case, {"status": "unsupported", "outcome": "not_executed"}, None, 1, "baseline")
        self.assertTrue(got["data_ok"])
        self.assertFalse(got["correct"])

    def test_partial_pair_not_compared(self):
        meta = {"suite": "compare", "planned_ids": ["R01:baseline", "R01:rag"], "case_ids": ["R01"]}
        case = {"id": "R01", "expected_status": "unsupported", "expected_sources": ["x"]}
        baseline = score_compare(case, {"outcome": "executed", "status": "answerable"}, None, 1, "baseline")
        rag = score_compare(case, {"outcome": "not_executed", "status": "unsupported",
                                   "retrieved_sources": [{"id": "x"}]}, None, 2, "rag")
        report = {"metadata": meta, "results": {"R01:baseline": baseline},
                  "attempts": [{"expected_status": "unsupported", "outcome": "executed"},
                               {"expected_status": "unsupported", "outcome": "model_error",
                                "provider_block": "HTTP_429"}]}
        partial = summarize(report)
        self.assertFalse(partial["complete"])
        self.assertEqual(partial["paired_cases"], 0)
        self.assertIsNone(partial["baseline"]["overall_accuracy"])
        self.assertNotIn("paired_delta_percentage_points", partial)
        self.assertEqual(partial["executed_on_nonanswerable_attempts"], 1)
        self.assertEqual(partial["provider_blocked_attempts"], 1)
        report["results"]["R01:rag"] = rag
        complete = summarize(report)
        self.assertTrue(complete["complete"])
        self.assertEqual(complete["paired_delta_percentage_points"], 100)
        self.assertEqual(complete["paired_outcomes"]["rag_only"], 1)

    def test_report_resume_and_fingerprint(self):
        meta = {"suite": "compare", "planned_ids": ["R01:baseline", "R01:rag"],
                "case_ids": ["R01"], "model": "gemini"}
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "report.json"
            report = open_report(path, meta)
            save_report(path, report)
            self.assertEqual(open_report(path, meta)["metadata"], meta)
            self.assertFalse(json.loads(path.read_text())["summary"]["complete"])
            self.assertFalse(path.with_suffix(".json.tmp").exists())
            with self.assertRaises(RuntimeError):
                open_report(path, {**meta, "model": "different"})

    def agent_score(self, case, result, ref, analytics=None, response=None, facts=None,
                    answer_mode="grounded_fallback", synthesis_error=None):
        analytics = analytics or {}
        if response is None:
            response = {"outcome": result["outcome"], "status": result["status"],
                        "answer": "Le nombre de patients est de 112.",
                        "result": result if result["outcome"] == "executed" else None,
                        "analytics": analytics if result["outcome"] == "executed" else None,
                        "audit_written": True}
        return score_agent(case, result, analytics, response, ref,
                           answer_mode=answer_mode, facts=facts if facts is not None else ["le nombre de patients est de 112"],
                           audit_written=True, synthesis_error=synthesis_error,
                           model_calls=2, elapsed=1, turn_id="A01.1")

    def test_agent_scalar_and_synthesis_fallback(self):
        case = {"status": "answerable", "chart": "none"}
        result = {**table([[112]]), "outcome": "executed", "status": "answerable"}
        got = self.agent_score(case, result, table([[112]]), synthesis_error="ServerError")
        self.assertTrue(got["correct"])
        self.assertTrue(got["synthesis_failed"])
        self.assertFalse(self.agent_score(case, result, table([[112]]), facts=[])["grounding_ok"])

    def test_agent_wrong_chart(self):
        case = {"status": "answerable", "chart": "bar"}
        result = {**table([[112]]), "outcome": "executed", "status": "answerable"}
        analytics = {"chart": {"kind": "line"}}
        got = self.agent_score(case, result, table([[112]]), analytics)
        self.assertFalse(got["chart_ok"])
        self.assertFalse(got["correct"])

    def test_agent_refusal(self):
        case = {"status": "unsupported", "chart": "none"}
        result = {"outcome": "not_executed", "status": "unsupported"}
        self.assertTrue(self.agent_score(case, result, None, facts=[])["correct"])
        self.assertFalse(self.agent_score(case, {**result, "status": "ambiguous"}, None, facts=[])["correct"])

    def test_agent_age_statistics(self):
        case = {"status": "answerable", "chart": "histogram",
                "statistics": "age_description", "reference_date": "2026-12-27"}
        ref = table([["2000-01-01"], ["2010-01-01"]], ("birth_date",))
        result = {**table([["a", "2000-01-01"], ["b", "2010-01-01"]], ("id", "birth_date")),
                  "outcome": "executed", "status": "answerable",
                  "statistics": {"value_column": "birth_date"}}
        stats = {"method": "age_description", "value_column": "age_years",
                 "unit": "ans", "reference_date": "2026-12-27",
                 "n": 2, "mean": 21, "median": 21, "min": 16, "max": 26}
        analysis = {"statistics": stats, "chart": {"kind": "histogram"}}
        got = self.agent_score(case, result, ref, analysis)
        self.assertTrue(got["statistics_ok"])
        self.assertTrue(got["correct"])
        stats["mean"] = 25
        self.assertFalse(self.agent_score(case, result, ref, analysis)["statistics_ok"])

    def test_agent_corpus(self):
        cases = load_agent_cases()
        self.assertEqual(len(cases), 11)
        self.assertEqual(sum(len(c["turns"]) for c in cases), 12)
        self.assertEqual(sum(t["status"] == "answerable" for c in cases for t in c["turns"]), 8)


if __name__ == "__main__":
    unittest.main()
