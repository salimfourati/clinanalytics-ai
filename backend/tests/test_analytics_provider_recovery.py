"""Regression: recover from a malformed model plan without weakening validation."""
import json
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock

from pydantic import ValidationError
from backend.app.analytics.provider import AnalyticsProvider


SQL = ("SELECT gender, COUNT(DISTINCT patient_id) AS patient_count "
       "FROM clinical.patients GROUP BY gender")
QUESTION = "Je veux savoir le nombre de patients par sexe"


def response(statistics, *, sql=SQL, chart=None, tokens=100):
    plan = {"status": "answerable", "sql": sql, "explanation": "Analyse",
            "statistics": statistics,
            "chart": chart or {"kind": "auto"}}
    return SimpleNamespace(
        text=json.dumps(plan),
        usage_metadata=SimpleNamespace(
            prompt_token_count=tokens, candidates_token_count=30,
            total_token_count=tokens + 30,
        ),
    )


class TestAnalyticsProviderRecovery(TestCase):
    def adapter(self, *responses):
        provider = AnalyticsProvider(SimpleNamespace(name="gemini", model="fake"))
        provider._request = Mock(side_effect=responses)
        return provider

    def test_grouped_count_corrected_once(self):
        adapter = self.adapter(
            response({"method": "group_summary"}),
            response({"method": "none"}, chart={
                "kind": "bar", "x_column": "gender", "y_column": "patient_count"
            }),
        )
        result = adapter.generate("trusted schema", QUESTION)
        self.assertEqual(result.sql, SQL)
        self.assertEqual(result.statistics.method, "none")
        self.assertEqual(result.chart.kind, "bar")
        self.assertEqual(adapter._request.call_count, 2)
        retry_instruction, retry_question = adapter._request.call_args.args
        self.assertEqual(retry_question, QUESTION)
        self.assertIn("trusted schema", retry_instruction)
        self.assertIn("Statistics require value_column and grain_column", retry_instruction)
        self.assertEqual(adapter.last_usage["total_tokens"], 260)

    def test_valid_plan_needs_one_call(self):
        adapter = self.adapter(response({"method": "none"}))
        result = adapter.generate("schema", QUESTION)
        self.assertEqual(result.statistics.method, "none")
        self.assertEqual(adapter._request.call_count, 1)
        self.assertEqual(adapter.last_usage["total_tokens"], 130)

    def test_persistent_invalid_plan_fails_closed(self):
        invalid = response({"method": "pearson"})
        adapter = self.adapter(invalid, invalid)
        with self.assertRaises(ValidationError):
            adapter.generate("schema", "Corrélation entre deux mesures ?")
        self.assertEqual(adapter._request.call_count, 2)

    def test_genuine_statistics_not_downgraded(self):
        sql = "SELECT patient_id, birth_date FROM clinical.patients"
        valid = {"method": "age_description", "grain_column": "patient_id",
                 "value_column": "birth_date", "reference_date": "2026-12-30"}
        adapter = self.adapter(
            response({"method": "age_description"}, sql=sql),
            response(valid, sql=sql),
        )
        result = adapter.generate("schema", "Distribution des âges au 2026-12-30")
        self.assertEqual(result.statistics.method, "age_description")
        self.assertEqual(result.statistics.grain_column, "patient_id")

    def test_transport_error_not_retried_by_schema_recovery(self):
        adapter = self.adapter(RuntimeError("Transport failure"))
        with self.assertRaises(RuntimeError):
            adapter.generate("schema", QUESTION)
        self.assertEqual(adapter._request.call_count, 1)
