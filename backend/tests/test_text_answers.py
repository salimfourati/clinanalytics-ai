"""Regression cases for factual text and reuse of the previous result."""
from uuid import uuid4

from backend.app.agent.narrative import build_facts, is_text_request, local_result_answer
from backend.app.agent.graph import build_graph, run_turn
from backend.app.analytics.models import AnalyticsQueryPlan
from backend.app.api.presentation import adapt_response
from backend.app.rag.retriever import Hit
from backend.app.security.audit import make_record
from backend.app import text_to_sql


def result(sql, cols, rows, truncated=False):
    return {"outcome": "executed", "status": "answerable", "sql": sql,
            "generated_sql": sql, "columns": cols, "rows": rows, "truncated": truncated}


def test_ranked_condition_descriptions():
    sql = "SELECT description, COUNT(*) AS n FROM clinical.conditions GROUP BY description LIMIT 20"
    rows = [[f"Constat {i}", i] for i in range(1, 21)]
    facts = build_facts(result(sql, ["description", "n"], rows), {})
    assert len(facts) == 1
    assert "20 catégories retournées" in facts[0]
    assert "Constat 20 (20)" in facts[0]
    assert "Constat 19 (19)" in facts[0]
    assert "Constat 18 (18)" in facts[0]
    assert "Constat 17 (17)" not in facts[0]


def test_interval_and_actual_unit():
    sql = ("SELECT MIN(numeric_value) AS min_height, MAX(numeric_value) AS max_height, "
           "unit_code AS height_unit FROM clinical.observations WHERE code = '8302-2' "
           "GROUP BY unit_code")
    facts = build_facts(result(sql, ["min_height", "max_height", "height_unit"],
                               [["50.6", "190.2", "cm"]]), {})
    assert facts == ["les valeurs vont de 50,6 à 190,2 cm, soit une amplitude de 139,6 cm"]


def test_mean_and_actual_unit():
    sql = ("SELECT ROUND(CAST(AVG(c.numeric_value) AS DECIMAL), 2) AS avg_systolic, "
           "c.unit_code AS unit FROM clinical.observation_components c "
           "GROUP BY c.unit_code")
    facts = build_facts(result(sql, ["avg_systolic", "unit"], [["115.05", "mm[Hg]"]]), {})
    assert facts == ["la moyenne est de 115,05 mmHg"]


def test_unapproved_data_stays_local():
    raw = result("SELECT patient_id, gender FROM clinical.patients",
                 ["patient_id", "gender"], [["id-123", "male"]])
    assert build_facts(raw, {}) == []
    assert "id-123" not in local_result_answer(raw)
    assert local_result_answer({**raw, "rows": []}) == "Aucun résultat ne correspond aux critères."
    assert "partiel" in local_result_answer({**raw, "truncated": True})


def test_standalone_text_request():
    assert is_text_request("Un texte !!!")
    assert is_text_request("Résume les résultats.")
    assert not is_text_request("Quels constats cliniques sont les plus fréquents ? Génère du texte.")
    assert not is_text_request("Combien de patients ont été hospitalisés en 2021 ?")


def test_reformulation_does_not_query_again(monkeypatch):
    sql = "SELECT COUNT(*) AS n FROM clinical.patients"
    calls = {"sql": 0, "generate": 0, "retrieve": 0}
    class Provider:
        name, model, last_usage = "gemini", "fake", {}
        def generate(self, system, question):
            calls["generate"] += 1
            return AnalyticsQueryPlan(status="answerable", sql=sql, explanation="Effectif")
    class Retrieval:
        def search(self, question, k):
            calls["retrieve"] += 1
            return [Hit("patient-grain", "Patients", "schema", "test", "grain", .9)]
    class Conversation:
        def resolve(self, *args):
            raise AssertionError("A text-only turn should not require resolution")
        def synthesize_facts(self, question, facts):
            return {"template": "[[A]]."}
    def execute(engine, query):
        calls["sql"] += 1
        return result(sql, ["n"], [[112]])
    monkeypatch.setattr(text_to_sql, "execute_query", execute)
    graph = build_graph(None, Provider(), "schema", Retrieval(), Conversation(),
                        analytics_fn=lambda r: {}, grounded_synthesis=True)
    thread = str(uuid4())
    first = run_turn(graph, "Combien de patients ?", thread)
    second = run_turn(graph, "Un texte !!!", thread)
    assert calls == {"sql": 1, "generate": 1, "retrieve": 1}
    assert second["text_only"]
    assert "reuse_result" in second["steps"]
    assert second["answer"] == first["answer"] == "Le nombre de patients est de 112."
    assert len(second["history"]) == len(first["history"]) == 1
    response = adapt_response(second, uuid4(), 0.1, 10)
    assert response.answer == second["answer"]
    assert response.result is None and response.analytics is None
    record = make_record(second, "test", thread, 0.1)
    assert record["outcome"] == "reformulated"
    assert record["sql_shape_sha256"] is None and record["input_tokens_sql"] is None
    new_session = run_turn(graph, "Un texte !!!", str(uuid4()))
    assert new_session["result"]["outcome"] == "not_executed"
    assert calls == {"sql": 1, "generate": 1, "retrieve": 1}
