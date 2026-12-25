"""Vrais graphes LangGraph, mais Gemini, recherche et PostgreSQL simulés."""
import pytest
from backend.app import text_to_sql
from backend.app.agent.graph import build_graph, run_turn, new_thread
from backend.app.agent.models import Resolution, Narrative, HISTORY_LIMIT
from backend.app.rag.retriever import Hit
from backend.app.schemas.query import QueryPlan

SQL = "SELECT COUNT(*) FROM clinical.patients"


class Provider:
    name = "gemini"
    model = "fake"
    last_usage = {}

    def __init__(self):
        self.questions = []
        self.plan = QueryPlan(status="answerable", sql=SQL, explanation="Nombre de patients")

    def generate(self, system, question):
        self.questions.append(question)
        assert "[encounter-classes]" in system
        if isinstance(self.plan, Exception):
            raise self.plan
        return self.plan


class Retriever:
    def __init__(self):
        self.questions = []
        self.error = None

    def search(self, question, top_k):
        self.questions.append(question)
        assert top_k == 5
        if self.error:
            raise self.error
        return [Hit("encounter-classes", "Classes", "terminology", "Audit", "EMER = urgences", 0.9)]


class Conversation:
    def __init__(self):
        self.resolutions = []
        self.syntheses = []
        self.error = None
        self.resolution = None
        self.template = Narrative(template="Le dataset contient [[VALUE]] patients.")

    def resolve(self, question, history):
        self.resolutions.append((question, history))
        if self.error:
            raise self.error
        if self.resolution:
            return self.resolution
        return Resolution(status="ready", question="Combien de patientes ?" if question == "Et les femmes ?" else question,
                          clarification="")

    def synthesize(self, question, explanation, value):
        self.syntheses.append((question, value))
        if isinstance(self.template, Exception):
            raise self.template
        return self.template


@pytest.fixture
def setup(monkeypatch):
    provider, retriever, conversation = Provider(), Retriever(), Conversation()
    executions = []

    def execute(engine, sql):
        from backend.app.security.sql_validator import validate_sql
        normalized = validate_sql(sql)
        executions.append(sql)
        return {"sql": normalized, "columns": ["count"], "rows": [[112]], "truncated": False}

    monkeypatch.setattr(text_to_sql, "execute_query", execute)
    def factory(synthesize=False):
        return build_graph(None, provider, "clinical schema", retriever, conversation, synthesize=synthesize)
    return factory, provider, retriever, conversation, executions


def test_first_turn(setup):
    factory, provider, retrieval, conv, executions = setup
    state = run_turn(factory(), "Combien de patients ?", new_thread())
    assert state["steps"] == ["contextualize", "retrieve", "text_to_sql", "respond", "remember"]
    assert state["result"]["outcome"] == "executed"
    assert state["answer"] == "Résultat calculé : 112"
    assert state["model_calls"] == 1
    assert not conv.resolutions and len(executions) == 1


def test_followup_rewrites_before_rag(setup):
    factory, provider, retrieval, conv, _ = setup
    graph, thread = factory(), new_thread()
    run_turn(graph, "Combien de patients ?", thread)
    state = run_turn(graph, "Et les femmes ?", thread)
    assert conv.resolutions[0][1][0]["question"] == "Combien de patients ?"
    assert retrieval.questions[-1] == provider.questions[-1] == "Combien de patientes ?"
    assert state["model_calls"] == 2 and len(state["history"]) == 2


def test_thread_isolation(setup):
    factory, _, _, conv, _ = setup
    graph = factory()
    run_turn(graph, "Question A", "A")
    state = run_turn(graph, "Question B", "B")
    assert not conv.resolutions and len(state["history"]) == 1
    assert state["history"][0]["question"] == "Question B"


def test_history_bounded(setup):
    factory, _, _, _, _ = setup
    graph = factory()
    for i in range(7):
        state = run_turn(graph, f"Question {i}", "same")
    assert len(state["history"]) == HISTORY_LIMIT
    assert state["history"][0]["question"] == "Question 3"


def test_clarification_and_followup(setup):
    factory, provider, _, conv, executions = setup
    graph = factory()
    provider.plan = QueryPlan(status="ambiguous", sql="", explanation="PAS ou PAD ?")
    state = run_turn(graph, "Moyenne de pression ?", "same")
    assert state["answer"] == "PAS ou PAD ?" and not executions
    provider.plan = QueryPlan(status="answerable", sql=SQL, explanation="Exemple")
    conv.resolution = Resolution(status="ready", question="Moyenne de pression systolique", clarification="")
    run_turn(graph, "PAS", "same")
    assert conv.resolutions[-1][1][-1]["clarification"] == "PAS ou PAD ?"
    assert len(executions) == 1


def test_context_error_no_stale_answer(setup):
    factory, _, retrieval, conv, executions = setup
    graph = factory()
    run_turn(graph, "Question précédente", "same")
    conv.error = RuntimeError("secret")
    state = run_turn(graph, "Et après ?", "same")
    assert state["result"]["outcome"] == "model_error"
    assert "rows" not in state["result"] and state["retrieval"] == []
    assert len(executions) == 1 and len(retrieval.questions) == 1
    assert "secret" not in str(state["result"]) and len(state["history"]) == 1


def test_unresolved_followup_skips_analysis(setup):
    factory, _, retrieval, conv, executions = setup
    graph = factory()
    run_turn(graph, "Combien de patients ?", "same")
    conv.resolution = Resolution(status="ambiguous", question="", clarification="Quel groupe ?")
    state = run_turn(graph, "Et eux ?", "same")
    assert state["answer"] == "Quel groupe ?"
    assert state["result"]["status"] == "ambiguous" and len(executions) == 1
    assert len(retrieval.questions) == 1


def test_retrieval_failure_no_sql(setup):
    factory, provider, retrieval, _, executions = setup
    retrieval.error = RuntimeError("secret")
    state = run_turn(factory(), "Question", "same")
    assert state["result"]["outcome"] == "retrieval_error"
    assert not provider.questions and not executions and not state["history"]


def test_unsafe_sql_is_blocked(setup):
    factory, provider, _, conv, executions = setup
    provider.plan = QueryPlan(status="answerable", sql="DELETE FROM clinical.patients", explanation="Unsafe")
    state = run_turn(factory(synthesize=True), "Supprimer", "same")
    assert state["result"]["outcome"] == "rejected"
    assert not executions and not conv.syntheses and not state["history"]


def test_model_failure_no_execution(setup):
    factory, provider, _, _, executions = setup
    provider.plan = RuntimeError("Unavailable")
    state = run_turn(factory(), "Question", "same")
    assert state["result"]["outcome"] == "model_error"
    assert not executions and not state["history"]


def test_synthesis_exact_scalar(setup):
    factory, _, _, conv, _ = setup
    state = run_turn(factory(synthesize=True), "Combien ?", "same")
    assert state["answer"] == "Le dataset contient 112 patients."
    assert state["answer_mode"] == "llm_template" and state["result"]["rows"] == [[112]]
    assert conv.syntheses == [("Combien ?", "112")] and state["model_calls"] == 2


@pytest.mark.parametrize("template", [Narrative(template="999 patients"), Narrative(template="[[VALUE]] en 2026"), RuntimeError("Timeout")])
def test_synthesis_fallback(setup, template):
    factory, _, _, conv, _ = setup
    conv.template = template
    state = run_turn(factory(synthesize=True), "Combien ?", "same")
    assert state["answer"] == "Résultat calculé : 112"
    assert state["result"]["outcome"] == "executed"
    assert state["answer_mode"] == "deterministic" and state["synthesis_error"]


def test_no_synthesis_for_nonaggregate(setup):
    factory, provider, _, conv, _ = setup
    provider.plan = QueryPlan(status="answerable", sql="SELECT patient_id FROM clinical.patients LIMIT 1", explanation="Valeur")
    state = run_turn(factory(synthesize=True), "Identifiant", "same")
    assert state["result"]["outcome"] == "executed" and not conv.syntheses


def test_invalid_question(setup):
    factory, provider, retrieval, _, executions = setup
    state = run_turn(factory(), "x"*2001, "same")
    assert state["result"]["outcome"] == "not_executed"
    assert not retrieval.questions and not provider.questions and not executions
