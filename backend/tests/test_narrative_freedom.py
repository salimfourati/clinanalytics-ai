"""Richer computed facts and controlled free-form prose."""
import pytest
from backend.app.agent.narrative import build_facts, render_flexible_facts, fallback_facts
from backend.app.agent.graph import build_graph, run_turn
from backend.app.analytics.models import AnalyticsQueryPlan
from backend.app.rag.retriever import Hit
from backend.app import text_to_sql


def result(sql, rows, cols=("gender", "n"), truncated=False):
    return {"outcome": "executed", "status": "answerable", "generated_sql": sql,
            "sql": sql, "rows": rows, "columns": list(cols), "truncated": truncated}


SQL = "SELECT gender, COUNT(*) AS n FROM clinical.patients GROUP BY gender"
R = result(SQL, [["female", 45], ["male", 67]])
FACTS = build_facts(R, {})


def test_generic_partition_of_encounters():
    sql = "SELECT encounter_class, COUNT(*) AS n FROM clinical.encounters GROUP BY encounter_class"
    facts = build_facts(result(sql, [["AMB", 70], ["IMP", 20], ["EMER", 10]],
                               ("encounter_class", "n")), {})
    assert "100 rencontres" in facts[0]
    assert "ambulatoire" in facts[1] and "70,0 %" in facts[1]
    assert "majoritaire" in facts[1]


def test_no_false_majority_at_equal_counts():
    facts = build_facts(result(SQL, [["female", 10], ["male", 10]]), {})
    assert all("majoritaire" not in f and "50,0 %" in f for f in facts[1:])


def test_judicious_totals_for_filtered_or_partial_scope():
    filtered = result(SQL.replace("GROUP BY", "WHERE birth_date IS NOT NULL GROUP BY"), R["rows"])
    assert "population analysée" in build_facts(filtered, {})[0]
    for suffix in (" LIMIT 2", " HAVING COUNT(*) > 1", " OFFSET 1"):
        facts = build_facts(result(SQL + suffix, R["rows"]), {})
        assert not any("%" in f or "112" in f for f in facts)
    assert not build_facts(result(SQL, R["rows"], truncated=True), {})


def test_distinct_people_across_encounter_groups_not_additive():
    sql = ("SELECT encounter_class, COUNT(DISTINCT patient_id) AS n "
           "FROM clinical.encounters GROUP BY encounter_class")
    facts = build_facts(result(sql, [["AMB", 70], ["IMP", 50]], ("encounter_class", "n")), {})
    assert facts and not any("%" in f or "120" in f for f in facts)


def test_join_not_counted_as_population():
    sql = ("SELECT p.gender, COUNT(*) AS n FROM clinical.patients p "
           "JOIN clinical.encounters e ON p.patient_id=e.patient_id GROUP BY p.gender")
    facts = build_facts(result(sql, R["rows"]), {})
    assert facts and not any("%" in f or "112" in f for f in facts)


def test_flexible_phrasing_keeps_exact_values():
    answer = render_flexible_facts("[[A]]. Dans cette population, [[B]], tandis que [[C]].", FACTS)
    assert answer.startswith("La base compte 112 patients.")
    assert "67 patients, soit 59,8 %" in answer and "45 patients, soit 40,2 %" in answer


@pytest.mark.parametrize("candidate", [
    "[[A]]. [[B]].", "[[A]]. [[B]]. [[B]]. [[C]].",
    "[[A]]. [[B]]. [[C]]. 99.", "[[A]]. [[B]]. [[C]]. [[Z]].",
    "[[A]]. [[B]]. [[C]]. <a>.",
])
def test_flexible_rejects_bad_markers_and_invented_digits(candidate):
    with pytest.raises(ValueError):
        render_flexible_facts(candidate, FACTS)


@pytest.mark.parametrize("review", [True, False, None])
def test_graph_reviews_free_prose_and_preserves_local_fallback(monkeypatch, review):
    class Provider:
        name, model, last_usage = "gemini", "fake", {}
        def generate(self, system, question):
            return AnalyticsQueryPlan(status="answerable", sql=SQL, explanation="Effectifs")
    class Retrieval:
        def search(self, question, k):
            return [Hit("patient-grain", "Patients", "schema", "test", "grain", .9)]
    class Conversation:
        def synthesize_facts(self, question, facts):
            return {"template": "[[A]]. Dans cette population, [[B]], tandis que [[C]]."}
        def verify_narrative(self, question, facts, answer):
            assert "67 patients, soit 59,8 %" in answer
            if review is None:
                raise RuntimeError("Provider unavailable")
            return {"accepted": review}
    monkeypatch.setattr(text_to_sql, "execute_query", lambda *args: R.copy())
    graph = build_graph(None, Provider(), "schema", Retrieval(), Conversation(),
                        analytics_fn=lambda _: {}, grounded_synthesis=True)
    state = run_turn(graph, "Comment se répartissent les patients ?", "thread")
    assert state["model_calls"] == 3
    assert state["result"]["outcome"] == "executed"
    if review:
        assert state["answer_mode"] == "llm_grounded"
        assert "tandis que" in state["answer"]
    else:
        assert state["answer_mode"] == "grounded_fallback"
        assert state["answer"] == fallback_facts(FACTS)
        assert state["synthesis_error"]
