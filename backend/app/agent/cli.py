"""CLI interactive, sans dépendance à une interface web ou LangSmith."""
import argparse
import json
from time import perf_counter

from backend.app.agent.graph import build_graph, new_thread, run_turn
from backend.app.agent.llm import GeminiConversation
from backend.app.database.connection import get_engine
from backend.app.database.introspection import describe_schema
from backend.app.llm.provider import get_provider
from backend.app.rag.embeddings import Embedder
from backend.app.rag.retriever import Retriever
from backend.app.security.check_permissions import PermissionsAuditError, require_secure_permissions
from backend.app.security.audit import AuditLog


def main():
    parser = argparse.ArgumentParser(description="ClinAnalytics AI — agent conversationnel")
    parser.add_argument("question", nargs="?")
    parser.add_argument("--synthesize", action="store_true", help="Gemini reformule les agrégats numériques scalaires (appel supplémentaire)")
    parser.add_argument("--analytics", action="store_true", help="Activer statistiques et graphiques (phase 6)")
    parser.add_argument("--debug", action="store_true", help="Afficher SQL validé, sources, étapes et erreurs")
    args = parser.parse_args()
    engine = get_engine()
    audit = None
    try:
        try:
            require_secure_permissions(engine)
        except PermissionsAuditError as exc:
            raise SystemExit(str(exc)) from None
        except Exception as exc:
            raise SystemExit(f"Audit PostgreSQL indisponible ({type(exc).__name__})") from None
        try:
            audit = AuditLog()
        except OSError:
            print('Avertissement : journal local indisponible.')
        provider = get_provider()
        analytics_fn = None
        sql_provider = provider
        if args.analytics:
            try:
                from backend.app.analytics.provider import AnalyticsProvider
                from backend.app.analytics.pipeline import analyze_result
                sql_provider = AnalyticsProvider(provider)
                analytics_fn = analyze_result
            except ImportError:
                raise SystemExit("Installer backend/requirements-analytics.txt.") from None
        graph = build_graph(engine, sql_provider, describe_schema(engine), Retriever(engine, Embedder()),
                            GeminiConversation(provider), grounded_synthesis=args.synthesize, analytics_fn=analytics_fn)
        thread_id = new_thread()

        def run(question):
            start = perf_counter()
            state = run_turn(graph, question, thread_id, audit=audit)
            result = state["result"]
            print("\nAssistant :", state["answer"])
            if state.get("audit_written") is False:
                print("Avertissement : cet échange n’a pas été journalisé.")
            if result.get("outcome") == "executed":
                # Exact SQL data is authoritative, even if optional wording is model-generated.
                print("Résultat SQL :", json.dumps({"columns": result["columns"], "rows": result["rows"],
                                                   "truncated": result["truncated"]}, ensure_ascii=False))
            analysis = state.get("analytics") or {}
            if analysis.get("summary"):
                print("Analyse :", analysis["summary"])
            if analysis.get("statistics"):
                print("Statistiques :", json.dumps(analysis["statistics"], ensure_ascii=False, indent=2))
            for warning in analysis.get("warnings", []):
                print("Analyse :", warning)
            if analysis.get("chart"):
                from backend.app.analytics.charts import export_chart
                try:
                    chart_path = export_chart(analysis["chart"], state["request_id"])
                    print("Graphique interactif :", chart_path)
                except Exception as exc:
                    print("Export graphique indisponible :", type(exc).__name__)
            if args.debug:
                debug = {"request_id": state["request_id"], "audit_written": state.get("audit_written"),
                         "resolved_question": state["resolved_question"], "steps": state["steps"],
                         "status": result.get("status"), "outcome": result.get("outcome"),
                         "sql": result.get("sql"), "sources": [h["id"] for h in state["retrieval"]],
                         "retrieval_s": state["retrieval_s"], "answer_mode": state["answer_mode"],
                         "error": result.get("error"), "http_status": result.get("http_status"),
                         "synthesis_error": state["synthesis_error"] or None,
                         "model_calls": state["model_calls"], "latency_s": round(perf_counter()-start, 3),
                         "analytics_status": analysis.get("status"),
                         "chart_kind": (analysis.get("chart") or {}).get("kind")}
                print(json.dumps(debug, ensure_ascii=False, indent=2))

        if args.question:
            run(args.question)
        else:
            print("ClinAnalytics AI — conversation en mémoire RAM. /new : nouveau fil ; exit : quitter.")
            while True:
                try:
                    question = input("\nVous : ").strip()
                except (EOFError, KeyboardInterrupt):
                    break
                if question.lower() == "exit":
                    break
                if question.lower() == "/new":
                    thread_id = new_thread()
                    print("Nouvelle conversation.")
                elif question:
                    run(question)
    finally:
        if audit is not None:
            audit.close()
        engine.dispose()


if __name__ == "__main__":
    main()
