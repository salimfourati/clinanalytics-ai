"""Regression tests for generic calendar analytics and clarification continuity."""
from datetime import date
from uuid import uuid4
import pytest

from backend.app.llm.temporal_context import utc_calendar, parse_utc_period
from backend.app.llm.prompts import build_system_prompt
from backend.app.security.sql_validator import validate_sql, UnsafeSQL
from backend.app.analytics.pipeline import analyze_result
from backend.app.agent.narrative import build_facts
from backend.app.agent.graph import build_graph, run_turn
from backend.app.agent.llm import GeminiConversation
from backend.app.agent.models import Resolution
from backend.app.schemas.query import QueryPlan
from backend.app.rag.retriever import Hit
from backend.app import text_to_sql


@pytest.mark.parametrize("sql", [
    "SELECT EXTRACT(YEAR FROM start_at) AS year, COUNT(*) FROM clinical.encounters GROUP BY year",
    "SELECT DATE_TRUNC('month', observed_at) AS period, COUNT(*) FROM clinical.observations GROUP BY period",
    "SELECT DATE_TRUNC('quarter', c.recorded_at) AS period, COUNT(*) FROM clinical.conditions c GROUP BY period",
    "SELECT EXTRACT(ISODOW FROM e.start_at) AS weekday, COUNT(*) FROM clinical.encounters e GROUP BY weekday",
    "SELECT p.gender, COUNT(*) FROM clinical.patients p JOIN clinical.encounters e ON e.patient_id=p.patient_id WHERE EXTRACT(YEAR FROM e.start_at)=2024 GROUP BY p.gender",
    "SELECT COUNT(*) FROM clinical.patients WHERE birth_date >= '2000-01-01' AND birth_date < '2010-01-01'",
])
def test_supported_calendar_sql(sql):
    assert validate_sql(sql).endswith("LIMIT 201")


@pytest.mark.parametrize("sql", [
    "SELECT EXTRACT(YEAR FROM patient_id) FROM clinical.patients",
    "SELECT EXTRACT(YEAR FROM start_at) FROM clinical.patients",
    "SELECT EXTRACT(HOUR FROM birth_date) FROM clinical.patients",
    "SELECT EXTRACT(EPOCH FROM start_at) FROM clinical.encounters",
    "SELECT DATE_TRUNC('month', start_at, 'UTC') FROM clinical.encounters",
    "SELECT DATE_TRUNC('millisecond', start_at) FROM clinical.encounters",
    "SELECT DATE_TRUNC('hour', CURRENT_TIMESTAMP) FROM clinical.encounters",
    "SELECT DATE_TRUNC('month', DATE_TRUNC('day', start_at)) FROM clinical.encounters",
    "SELECT EXTRACT(YEAR FROM start_at + 1) FROM clinical.encounters",
    "SELECT DATE_TRUNC('year', patient_id) FROM clinical.patients",
    "SELECT DATE_TRUNC(gender, birth_date) FROM clinical.patients",
    "SELECT DATE_TRUNC('year', c.start_at) FROM clinical.encounters e JOIN clinical.conditions c ON c.patient_id=e.patient_id",
    "SELECT pg_sleep(1), EXTRACT(YEAR FROM start_at) FROM clinical.encounters",
    "SELECT COUNT(*) FROM pg_catalog.pg_roles",
    "DELETE FROM clinical.encounters",
])
def test_calendar_stays_fail_closed(sql):
    with pytest.raises(UnsafeSQL):
        validate_sql(sql)


def test_calendar_leap_and_new_year():
    feb = utc_calendar(date(2024, 2, 29))
    assert feb["this_month"] == ["2024-02-01", "2024-03-01"]
    assert feb["today"] == ["2024-02-29", "2024-03-01"]
    assert feb["this_week"] == ["2024-02-26", "2024-03-04"]
    jan = utc_calendar(date(2027, 1, 1))
    assert jan["last_month"] == ["2026-12-01", "2027-01-01"]
    assert jan["last_quarter"] == ["2026-10-01", "2027-01-01"]
    assert jan["this_year"] == ["2027-01-01", "2028-01-01"]
    assert jan["last_7_calendar_days_including_today"] == ["2026-12-26", "2027-01-02"]


def test_prompt_uses_trusted_clock_and_optional_scope():
    prompt = build_system_prompt("test schema", reference_date=date(2027, 1, 1))
    assert '"reference_date": "2027-01-01"' in prompt
    assert '"last_month": ["2026-12-01", "2027-01-01"]' in prompt
    assert "Do not ask for optional filters" in prompt
    assert "explicit ISO date literals" in prompt


def test_resolver_gets_calendar_and_full_history(monkeypatch):
    class Provider:
        name = "gemini"
    c = GeminiConversation(Provider())
    history = [{"question": "Nombre de rencontres", "status": "ambiguous",
                "clarification": "Quel groupe ?", "context_question": "Activité par établissement"}]
    def structured(system, payload, schema):
        assert "TRUSTED SERVER CALENDAR" in system
        assert "only the field the user explicitly changes" in system
        assert payload == {"question": "Ce trimestre", "history": history}
        return Resolution(status="ready", question="Nombre de rencontres pour le trimestre indiqué", clarification="")
    monkeypatch.setattr(c, "_structured", structured)
    assert c.resolve("Ce trimestre", history).status == "ready"


def _outcome(sql, cols, rows):
    return {"outcome": "executed", "status": "answerable", "generated_sql": sql,
            "sql": validate_sql(sql), "columns": cols, "rows": rows, "truncated": False}


def test_chronological_months_and_grounded_summary():
    sql = "SELECT DATE_TRUNC('month', start_at) AS period, COUNT(*) AS n FROM clinical.encounters GROUP BY period"
    r = _outcome(sql, ["period", "n"],
                 [["2024-03-01 00:00:00+00:00", 12],
                  ["2024-01-01 00:00:00+00:00", 4],
                  ["2024-02-01 00:00:00+00:00", 19]])
    analysis = analyze_result(r)
    assert analysis["status"] == "completed"
    chart = analysis["chart"]
    assert chart["kind"] == "line"
    assert chart["figure"]["data"][0]["x"] == ["2024-01-01", "2024-02-01", "2024-03-01"]
    assert chart["figure"]["data"][0]["y"] == [4.0, 19.0, 12.0]
    facts = build_facts(r, analysis)
    assert len(facts) == 1 and "maximum observé est de 19 en 2024-02-01" in facts[0]
    assert "4 en 2024-01-01 et 12 en 2024-03-01" in facts[0]


def test_years_and_non_chronological_parts():
    sql = "SELECT EXTRACT(YEAR FROM start_at) AS year, COUNT(*) AS n FROM clinical.encounters GROUP BY year"
    r = _outcome(sql, ["year", "n"], [["2023", 10], ["2020", 4]])
    a = analyze_result(r)
    assert a["chart"]["kind"] == "line"
    assert a["chart"]["figure"]["data"][0]["x"] == [2020.0, 2023.0]
    assert "2 périodes renseignées retournées" in build_facts(r, a)[0]
    by_month = sql.replace("YEAR", "MONTH").replace("year", "month")
    a = analyze_result(_outcome(by_month, ["month", "n"], [[1, 10], [2, 4]]))
    assert a["chart"]["kind"] == "bar"


def test_timestamps_use_utc_and_no_fake_periods():
    assert parse_utc_period("2024-03-01 02:00:00+02:00").isoformat() == "2024-03-01T00:00:00+00:00"
    with pytest.raises(ValueError):
        parse_utc_period("last month")


def test_pending_anchor_survives_bounded_history(monkeypatch):
    class Provider:
        name, model, last_usage = "gemini", "fake", {}
        def generate(self, system, question):
            return QueryPlan(status="ambiguous", sql="", explanation="Quel indicateur de comparaison ?")
    class Retrieval:
        def search(self, question, k):
            return [Hit("ambiguity", "Ambiguïté", "rule", "test", "Périmètre", .9)]
    class Conversation:
        def resolve(self, question, history):
            return Resolution(status="ambiguous", question="", clarification="Quelle mesure ?")
    graph = build_graph(None, Provider(), "schema", Retrieval(), Conversation())
    thread = str(uuid4())
    anchor = "Comparer les établissements"
    run_turn(graph, anchor, thread)
    for fragment in ["Un sous-groupe", "Sur cette période", "Ce groupe", "Autre filtre", "Même groupe"]:
        state = run_turn(graph, fragment, thread)
        assert state["result"]["outcome"] == "not_executed"
        assert state["history"][-1]["context_question"] == anchor
        assert len(state["history"]) <= 4
