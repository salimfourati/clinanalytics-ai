"""Workflow borné : aucune exécution SQL directe depuis les nœuds LLM."""
import json
import re
from dataclasses import asdict
from time import perf_counter
from uuid import uuid4

import sqlglot
from sqlglot import exp
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph

from backend.app.agent.models import AgentState, HISTORY_LIMIT, Resolution, Narrative, FactNarrative, NarrativeReview
from backend.app.config import MAX_QUESTION_LENGTH
from backend.app.rag.pipeline import augment_schema
from backend.app.rag.retriever import Hit
from backend.app.text_to_sql import analyze
from backend.app.agent.narrative import (
    build_facts,
    fallback_facts,
    render_facts,
    render_flexible_facts,
    is_text_request,
    local_result_answer,
)

MARKER = "[[VALUE]]"


def _safe_error(exc):
    info = {"error": type(exc).__name__}
    code = getattr(exc, "code", None) or getattr(getattr(exc, "response", None), "status_code", None)
    if isinstance(code, int):
        info["http_status"] = code
    return info


def _trace(state, name):
    return {"steps": [*state.get("steps", []), name]}


def _json_safe(value):
    # Preserve exact Decimal/UUID/date strings, and support LangGraph checkpoint serialization.
    return json.loads(json.dumps(value, ensure_ascii=False, default=str, allow_nan=False))


def _scalar_aggregate(result):
    """Only a single numeric, non-grouped aggregate is eligible for optional LLM synthesis."""
    if result.get("outcome") != "executed" or result.get("truncated"):
        return None
    rows = result.get("rows", [])
    if len(result.get("columns", [])) != 1 or len(rows) != 1 or len(rows[0]) != 1:
        return None
    value = rows[0][0]
    if isinstance(value, bool) or value is None:
        return None
    value_text = str(value)
    if not re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?", value_text, re.ASCII):
        return None
    try:
        tree = sqlglot.parse_one(result["sql"], read="postgres")
        if not isinstance(tree, exp.Select) or tree.args.get("group") or len(tree.expressions) != 1:
            return None
        expression = tree.expressions[0]
        if isinstance(expression, exp.Alias):
            expression = expression.this
        if isinstance(expression, exp.Round):
            expression = expression.this
        if not isinstance(expression, (exp.Count, exp.Avg, exp.Sum, exp.Min, exp.Max)):
            return None
    except Exception:
        return None
    return value_text


def build_graph(engine, provider, schema, retriever, conversation, *, synthesize=False, checkpointer=None, analytics_fn=None,grounded_synthesis=False):
    """Dependency-injected for offline tests; use a dedicated reader in the real CLI."""
    saver = checkpointer if checkpointer is not None else InMemorySaver()

    def contextualize(state):
        question = state["user_question"].strip()
        history = state.get("history", [])[-HISTORY_LIMIT:]
        update = {
            "resolved_question": question, "history": history,
            "retrieval": [], "retrieval_s": 0.0, "result": {}, "analytics": {},
            "answer": "", "answer_mode": "", "synthesis_error": "",
            "model_calls": 0, "steps": ["contextualize"], "text_only": False,
        }
        if not question or len(question) > MAX_QUESTION_LENGTH:
            update["result"] = {"outcome": "not_executed", "status": "unsupported",
                                "explanation": "La question est vide ou trop longue."}
            return update
        if is_text_request(question):
            update["text_only"] = True
            previous = state.get("result") or {}
            if (previous.get("outcome") == "executed" and history
                    and history[-1].get("status") == "answerable"
                    and history[-1].get("question") == state.get("resolved_question")):
                update.update(
                    resolved_question=state.get("resolved_question") or question,
                    result=previous,
                    analytics=state.get("analytics") or {},
                    steps=["contextualize", "reuse_result"],
                )
            else:
                update["result"] = {"outcome": "not_executed", "status": "ambiguous",
                                    "explanation": "Aucun résultat précédent à reformuler. Posez une question sur les données."}
            return update
        # No rewrite LLM call for the first turn.
        if not history:
            return update
        update["model_calls"] = 1
        try:
            resolved = Resolution.model_validate(conversation.resolve(question, history))
            if resolved.status == "ready":
                update["resolved_question"] = resolved.question.strip()
            else:
                update["result"] = {"outcome": "not_executed", "status": "ambiguous",
                                    "stage": "contextualization", "explanation": resolved.clarification.strip()}
        except Exception as exc:
            update["result"] = {"outcome": "model_error", "stage": "contextualization", **_safe_error(exc)}
        return update

    def retrieve(state):
        start = perf_counter()
        try:
            hits = retriever.search(state["resolved_question"], 5)
            if not hits:
                raise RuntimeError("No knowledge documents")
            return {"retrieval": [asdict(hit) for hit in hits],
                    "retrieval_s": round(perf_counter()-start, 3), **_trace(state, "retrieve")}
        except Exception as exc:
            return {"result": {"outcome": "retrieval_error", **_safe_error(exc)},
                    "retrieval_s": round(perf_counter()-start, 3), **_trace(state, "retrieve")}

    def text_to_sql(state):
        # Same augmentation, generate(), validation and execution as phases 2 and 3.
        hits = [Hit(**hit) for hit in state["retrieval"]]
        try:
            result = analyze(state["resolved_question"], engine, provider, augment_schema(schema, hits))
            result = _json_safe(result)
        except Exception as exc:
            result = {"outcome": "pipeline_error", **_safe_error(exc)}
        return {"result": result, "model_calls": state["model_calls"] + 1,
                **_trace(state, "text_to_sql")}

    def analyze_data(state):
        try:
            analysis = _json_safe(analytics_fn(state["result"]))
        except Exception as exc:
            analysis = {"status": "error", "statistics": None, "chart": None,
                        "summary": "", "warnings": [f"Analyse locale indisponible ({type(exc).__name__})."]}
        return {"analytics": analysis, **_trace(state, "analyze_data")}

    def respond(state):
        result = state["result"]
        outcome = result.get("outcome")
        if outcome == "executed":
            if grounded_synthesis:
                facts = build_facts(
                    result,
                    state.get("analytics") or {},
                )

                if facts:
                    return {
                        "answer": fallback_facts(facts),
                        "answer_mode": "grounded_fallback",
                        **_trace(state, "respond"),
                    }

            answer = local_result_answer(result) if grounded_synthesis else result["answer"]
        elif outcome == "not_executed":
            answer = result.get("explanation", "La demande n'a pas été exécutée.")
        else:
            answer = {
                "model_error": "Le modèle n'a pas répondu correctement. Réessayez votre question.",
                "retrieval_error": "La recherche de connaissances a échoué. Vérifiez l'index.",
                "rejected": "La requête SQL a été bloquée par le validateur.",
                "database_error": "La base de données n'a pas pu exécuter la requête.",
                "pipeline_error": "Le pipeline a rencontré une erreur.",
            }.get(outcome, "Une erreur est survenue. Aucun résultat fiable.")
        return {"answer": answer, "answer_mode": "deterministic", **_trace(state, "respond")}

    def synthesize_answer(state):
        update = {"model_calls": state["model_calls"] + 1, **_trace(state, "synthesize")}
        # Nouvelle synthèse des résultats agrégés
        if grounded_synthesis:
            try:
                facts = build_facts(
                    state["result"],
                    state.get("analytics") or {},
                )

                raw = conversation.synthesize_facts(
                    state["resolved_question"],
                    facts,
                )

                template = FactNarrative.model_validate(raw).template.strip()

                try:
                    # Literal joining of complete verified clauses needs no extra call.
                    answer = render_facts(template, facts)
                except ValueError:
                    # Allow natural prose, but review it before displaying it.
                    answer = render_flexible_facts(template, facts)
                    update["model_calls"] += 1
                    review = NarrativeReview.model_validate(
                        conversation.verify_narrative(state["resolved_question"], facts, answer)
                    )
                    if not review.accepted:
                        raise ValueError("Narrative review rejected")
                update.update(answer=answer, answer_mode="llm_grounded")

            except Exception as exc:
                update["synthesis_error"] = type(exc).__name__

            return update
        value = _scalar_aggregate(state["result"])
        try:
            raw = conversation.synthesize(state["resolved_question"],
                                          state["result"].get("explanation", ""), value)
            template = Narrative.model_validate(raw).template.strip()
            remaining = template.replace(MARKER, "")
            if (template.count(MARKER) != 1 or not remaining.strip()
                    or any(char.isnumeric() for char in remaining)
                    or "[" in remaining or "]" in remaining):
                raise ValueError("Invalid grounded response template")
            update.update(answer=template.replace(MARKER, value), answer_mode="llm_template")
        except Exception as exc:
            # Keep exact deterministic SQL result if the optional LLM call fails.
            update["synthesis_error"] = type(exc).__name__
        return update

    def remember(state):
        history = state.get("history", [])[:]
        result = state["result"]
        status = result.get("status")
        # Failed/unsupported requests never become the reference for the next turn.
        if not state.get("text_only") and (
            result.get("outcome") == "executed" or (
                result.get("outcome") == "not_executed" and status == "ambiguous"
            )
        ):
            turn = {"question": state["resolved_question"], "status": status or "answerable",
                    "clarification": result.get("explanation", "")[:500] if status == "ambiguous" else ""}
            if status == "ambiguous" and result.get("stage") == "contextualization" and history:
                # Keep the last analytical anchor across several partial clarification turns.
                turn["context_question"] = (history[-1].get("context_question")
                                            or history[-1]["question"])[:MAX_QUESTION_LENGTH]
            history.append(turn)
        return {"history": history[-HISTORY_LIMIT:], **_trace(state, "remember")}

    workflow = StateGraph(AgentState)
    for name, node in [("contextualize", contextualize), ("retrieve", retrieve),
                       ("text_to_sql", text_to_sql), ("respond", respond),
                       ("synthesize", synthesize_answer), ("remember", remember)]:
        workflow.add_node(name, node)
    workflow.add_edge(START, "contextualize")
    workflow.add_conditional_edges("contextualize", lambda s: "respond" if s["result"] else "retrieve",
                                   {"respond": "respond", "retrieve": "retrieve"})
    workflow.add_conditional_edges("retrieve", lambda s: "respond" if s["result"] else "text_to_sql",
                                   {"respond": "respond", "text_to_sql": "text_to_sql"})
    if analytics_fn is not None:
        workflow.add_node("analyze_data", analyze_data)
        workflow.add_conditional_edges("text_to_sql", lambda s: "analyze_data" if
                                       s["result"].get("outcome") == "executed" else "respond",
                                       {"analyze_data": "analyze_data", "respond": "respond"})
        workflow.add_edge("analyze_data", "respond")
    else:
        workflow.add_edge("text_to_sql", "respond")
    def route_response(state):
        if grounded_synthesis:
            return (
                "synthesize"
                if state.get("answer_mode") == "grounded_fallback"
                else "remember"
            )

        return (
            "synthesize"
            if synthesize and _scalar_aggregate(state["result"]) is not None
            else "remember"
        )

    workflow.add_conditional_edges(
        "respond",
        route_response,
        {
            "synthesize": "synthesize",
            "remember": "remember",
        },
    )

    workflow.add_edge("synthesize", "remember")
    workflow.add_edge("remember", END)

    return workflow.compile(checkpointer=saver)


def new_thread():
    return str(uuid4())


def run_turn(graph, question, thread_id, *, audit=None):
        """Thread ID controls checkpoint isolation. A new ID starts a new conversation."""
        if not isinstance(question, str):
            raise TypeError("Question must be a string")
        if not isinstance(thread_id, str) or not thread_id.strip() or len(thread_id) > 128:
            raise ValueError("Invalid thread ID")
        request_id = new_thread()
        start = perf_counter()
        try:
            state = graph.invoke({"user_question": question},
                                config={"configurable": {"thread_id": thread_id}, "recursion_limit": 15})
        except Exception as exc:
            import os
            import traceback
            if os.getenv("CLINANALYTICS_DEBUG") == "1":
                traceback.print_exc()
            state = {"resolved_question": question, "result": {"outcome": "workflow_error", **_safe_error(exc)},
                    "answer": "Le workflow a échoué. Aucun résultat fiable.",
                    "answer_mode": "deterministic", "steps": [], "retrieval": [],
                    "retrieval_s": 0.0, "model_calls": None, "synthesis_error": "", "analytics": {}}
        state["request_id"] = request_id
        if audit is not None:
            try:
                audit.record(state, request_id, thread_id, perf_counter()-start)
                state["audit_written"] = True
            except Exception:
                # Logging failure is visible but never causes SQL or LLM to run again.
                state["audit_written"] = False
        return state
