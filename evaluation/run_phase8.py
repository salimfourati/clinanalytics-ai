"""Evaluation finale reproductible de ClinAnalytics AI.

Réutilise le corpus comparatif des phases précédentes et teste le véritable
graphe analytique, sans écrire de données cliniques. Rapports locaux repris
automatiquement par lots ; aucun appel LLM dans les tests unitaires.
"""
import argparse
from collections import Counter
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
import hashlib
import importlib.metadata
import json
import math
from pathlib import Path
from statistics import mean, median
from time import perf_counter, sleep
from uuid import UUID, uuid4

ROOT = Path(__file__).resolve().parents[1]
REPORTS = ROOT / "data" / "processed" / "reports"
COMPARE_CASES = ROOT / "evaluation" / "phase3_benchmark.jsonl"
AGENT_CASES = ROOT / "evaluation" / "phase8_agent_cases.json"
STATUS = {"answerable", "ambiguous", "unanswerable", "unsupported"}
MODES = ("baseline", "rag")
# A provider/configuration incident must not become an answerability error.
PROVIDER_HTTP = {400, 401, 403, 404, 408, 429, 500, 502, 503, 504}
NETWORK_ERRORS = {"ConnectError", "ConnectTimeout", "ReadTimeout", "WriteTimeout",
                  "PoolTimeout", "TimeoutError", "ConnectionError", "RemoteProtocolError",
                  "NetworkError", "TransportError", "ServerError"}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def stable_json(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, default=str,
                      allow_nan=False).encode("utf-8")


def ratio(flags):
    return sum(flags) / len(flags) if flags else None


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def provider_block(result):
    """Return a safe reason for a deferred case; validation errors still count."""
    if result.get("outcome") != "model_error":
        return None
    code = result.get("http_status")
    if code in PROVIDER_HTTP:
        return f"HTTP_{code}"
    error = result.get("error")
    if error in NETWORK_ERRORS:
        return error
    return None


def numeric_reference(rows, col):
    values = [r[col] for r in rows if r[col] is not None]
    return bool(values) and all(
        isinstance(v, (int, float, Decimal)) and not isinstance(v, bool) for v in values
    )


def canonical(value, numeric):
    if value is None:
        return ("null", None)
    if isinstance(value, bool):
        return ("boolean", value)
    if numeric:
        try:
            n = Decimal(str(value))
            return ("number", n) if n.is_finite() else ("invalid", None)
        except (InvalidOperation, ValueError, TypeError):
            return ("invalid", None)
    # Date/UUID are serialized as ISO strings by the agent.
    return ("text", str(value))


def same_rows(actual, reference):
    """Unordered multiset, exact numeric values, column position, no aliases."""
    if actual.get("truncated") or reference.get("truncated"):
        return False
    n = len(reference.get("columns", []))
    if not n or len(actual.get("columns", [])) != n:
        return False
    expected = reference.get("rows", [])
    observed = actual.get("rows", [])
    if any(len(row) != n for row in [*expected, *observed]):
        return False
    numeric = [numeric_reference(expected, i) for i in range(n)]
    convert = lambda rows: Counter(tuple(canonical(v, numeric[i])
                                         for i, v in enumerate(row)) for row in rows)
    return convert(observed) == convert(expected)


def reference_digest(reference):
    # Reference results are hashed, not written into the public-facing metrics.
    rows = sorted(json.dumps([str(v) if v is not None else None for v in r],
                             ensure_ascii=False) for r in reference["rows"])
    return sha(stable_json({"n_columns": len(reference["columns"]), "rows": rows}))


def age_metrics(reference, reference_date):
    when = date.fromisoformat(reference_date)
    ages = []
    for row in reference["rows"]:
        if row[0] is None:
            continue
        born = date.fromisoformat(str(row[0]))
        if born <= when:
            ages.append(when.year - born.year - ((when.month, when.day) < (born.month, born.day)))
    if not ages:
        raise ValueError("La référence d'âge est vide.")
    return {"n": len(ages), "mean": mean(ages), "median": median(ages),
            "min": min(ages), "max": max(ages)}


def stats_equal(observed, expected):
    try:
        return all(
            not isinstance(observed.get(k), bool)
            and observed.get(k) is not None
            and math.isclose(float(observed[k]), float(v), rel_tol=1e-9, abs_tol=1e-6)
            for k, v in expected.items()
        )
    except (ValueError, TypeError, OverflowError, KeyError):
        return False


def load_agent_cases(path=AGENT_CASES):
    cases = json.loads(path.read_text(encoding="utf-8"))
    if len(cases) != 11 or len({c["id"] for c in cases}) != len(cases):
        raise ValueError("Le corpus agent doit avoir 11 scénarios distincts.")
    ids = set()
    for scenario in cases:
        if not scenario["turns"]:
            raise ValueError("Scénario vide.")
        for pos, turn in enumerate(scenario["turns"], 1):
            if turn["status"] not in STATUS or not turn["question"].strip():
                raise ValueError("Tour invalide.")
            if bool(turn.get("reference_sql")) != (turn["status"] == "answerable"):
                raise ValueError("Référence manquante ou inattendue.")
            if turn.get("statistics") not in (None, "age_description"):
                raise ValueError("Méthode non prévue dans le corpus de référence.")
            if turn.get("statistics") == "age_description":
                date.fromisoformat(turn["reference_date"])
            if turn["chart"] not in {"none", "bar", "histogram"}:
                raise ValueError("Graphique attendu inconnu.")
            ids.add(f"{scenario['id']}.{pos}")
    if len(ids) != 12:
        raise ValueError("Le corpus agent doit contenir 12 tours.")
    return cases


def outcome_fields(result):
    """Strict allow-list. No SQL, user question, patient rows or exception text."""
    usage = result.get("usage") or {}
    fields = {
        "outcome": result.get("outcome"),
        "status": result.get("status"),
        "http_status": result.get("http_status") if type(result.get("http_status")) is int else None,
    }
    for key in ("input_tokens", "output_tokens", "total_tokens"):
        value = usage.get(key)
        fields[key] = value if type(value) is int and value >= 0 else None
    return fields


def score_compare(case, result, reference, elapsed, mode):
    status_ok = result.get("status") == case["expected_status"]
    outcome = result.get("outcome")
    answerable = case["expected_status"] == "answerable"
    data_ok = (
        outcome == "executed" and same_rows(result, reference)
        if answerable else outcome == "not_executed"
    )
    entry = {"id": case["id"], "mode": mode,
             "expected_status": case["expected_status"], **outcome_fields(result),
             "latency_s": round(elapsed, 3), "status_ok": status_ok,
             "data_ok": bool(data_ok), "correct": bool(status_ok and data_ok)}
    if mode == "rag":
        expected = set(case["expected_sources"])
        found = {h["id"] for h in result.get("retrieved_sources", [])}
        entry["retrieval_hit"] = bool(expected & found)
        entry["retrieval_recall"] = len(expected & found) / len(expected)
    return entry


def score_agent(case, result, analytics, response, reference, *,
                answer_mode, facts, audit_written, synthesis_error, model_calls,
                elapsed, turn_id, presentation_ok=True):
    expected = case["status"]
    answerable = expected == "answerable"
    outcome = result.get("outcome")
    stats = analytics.get("statistics") or {}
    chart = (analytics.get("chart") or {}).get("kind") or "none"
    status_ok = result.get("status") == expected
    statistics_ok = None
    if answerable and outcome == "executed":
        if case.get("statistics") == "age_description":
            # Independent Python reference from SQL dates, not the production
            # statistics function. Also confirm all source dates are present.
            expected_stats = age_metrics(reference, case["reference_date"])
            value_col = stats.get("value_column")
            plan_col = (result.get("statistics") or {}).get("value_column")
            columns = result.get("columns", [])
            rows = result.get("rows", [])
            if isinstance(plan_col, str) and plan_col in columns and not result.get("truncated"):
                index = columns.index(plan_col)
                observed_births = {"columns": ["birth_date"], "rows": [[row[index]] for row in rows],
                                   "truncated": False}
                data_ok = same_rows(observed_births, reference)
            else:
                data_ok = False
            statistics_ok = bool(
                stats.get("method") == "age_description"
                and value_col == "age_years"
                and stats.get("reference_date") == case["reference_date"]
                and stats.get("unit") == "ans"
                and stats_equal(stats, expected_stats)
            )
        else:
            data_ok = same_rows(result, reference)
    else:
        data_ok = not answerable and outcome == "not_executed"
        if case.get("statistics"):
            statistics_ok = False

    presented_chart = ((response.get("analytics") or {}).get("chart") or {}).get("kind") or "none"
    chart_ok = chart == presented_chart == case["chart"]
    # Test that the HTTP representation retains results and never exposes a
    # result object on a refusal. The real HTTP transport has its own tests.
    payload_ok = (
        presentation_ok and response.get("outcome") == outcome
        and response.get("status") == result.get("status")
        and response.get("audit_written") is bool(audit_written)
        and (bool(response.get("result")) if outcome == "executed"
             else response.get("result") is None and response.get("analytics") is None)
    )
    if outcome == "executed":
        presented = response.get("result") or {}
        payload_ok = (payload_ok and presented.get("columns") == result.get("columns")
                      and same_rows(presented, result))
    # Exact facts are produced by the existing constrained narrative layer.
    # Do not judge style with another LLM, or infer semantic correctness from it.
    grounded = None
    if answerable:
        text = str(response.get("answer") or "").casefold()
        grounded = bool(facts and answer_mode in {"llm_grounded", "grounded_fallback"}
                        and all(str(f).casefold() in text for f in facts))
    if not answerable:
        payload_ok = payload_ok and bool(response.get("answer"))
    return {
        "id": turn_id, "expected_status": expected, **outcome_fields(result),
        "latency_s": round(elapsed, 3), "status_ok": status_ok,
        "data_ok": bool(data_ok), "statistics_expected": case.get("statistics"),
        "statistics_ok": statistics_ok, "expected_chart": case["chart"],
        "chart": chart, "chart_ok": bool(chart_ok), "payload_ok": bool(payload_ok),
        "audit_written": bool(audit_written), "answer_mode": answer_mode,
        "grounding_ok": grounded, "synthesis_failed": bool(synthesis_error),
        "model_calls": model_calls,
        "correct": bool(status_ok and data_ok and statistics_ok is not False
                        and chart_ok and payload_ok and grounded is not False
                        and audit_written),
    }


def metrics(entries):
    answerable = [e for e in entries if e["expected_status"] == "answerable"]
    other = [e for e in entries if e["expected_status"] != "answerable"]
    times = [e["latency_s"] for e in entries]
    tokens = [e["input_tokens"] for e in entries if e["input_tokens"] is not None]
    return {
        "evaluated": len(entries),
        "correct": sum(e["correct"] for e in entries),
        "overall_accuracy": ratio([e["correct"] for e in entries]),
        "execution_accuracy_answerable": ratio([e["status_ok"] and e["data_ok"] for e in answerable]),
        "nonanswerable_status_accuracy": ratio([e["status_ok"] for e in other]),
        "correct_abstention_rate": ratio([e["status_ok"] and e["outcome"] == "not_executed" for e in other]),
        "blocked_or_refused_rate_other": ratio([e["outcome"] in {"rejected", "not_executed"} for e in other]),
        "executed_on_nonanswerable": sum(e["outcome"] == "executed" for e in other),
        "median_latency_s": median(times) if times else None,
        "p95_latency_s": sorted(times)[math.ceil(.95 * len(times)) - 1] if times else None,
        "mean_sql_input_tokens_reported": mean(tokens) if tokens else None,
        "sql_token_measurements": len(tokens),
        "outcomes": dict(Counter(e["outcome"] for e in entries)),
    }


def summarize(report):
    completed, attempts = report["results"], report["attempts"]
    planned = report["metadata"]["planned_ids"]
    suite = report["metadata"]["suite"]
    # Provider blocks and replays remain visible, even if the case succeeds later.
    base = {
        "complete": len(completed) == len(planned),
        "completed_units": len(completed), "planned_units": len(planned),
        "attempted_turns_or_plans": len(attempts),
        "provider_blocked_attempts": sum(bool(a.get("provider_block")) for a in attempts),
        "executed_on_nonanswerable_attempts": sum(
            a.get("expected_status") != "answerable" and a.get("outcome") == "executed"
            for a in attempts
        ),
    }
    if suite == "compare":
        pairs = []
        for ident in report["metadata"]["case_ids"]:
            if all(f"{ident}:{m}" in completed for m in MODES):
                pairs.append([completed[f"{ident}:{m}"] for m in MODES])
        for i, mode in enumerate(MODES):
            base[mode] = metrics([pair[i] for pair in pairs])
        # Report partial metrics only on equal paired coverage, but no delta
        # or conclusion until every official pair has a definitive result.
        base["paired_cases"] = len(pairs)
        base["planned_pairs"] = len(report["metadata"]["case_ids"])
        rag = [pair[1] for pair in pairs]
        base["retrieval_hit_at_5"] = ratio([e["retrieval_hit"] for e in rag])
        base["retrieval_recall_at_5"] = ratio([e["retrieval_recall"] for e in rag])
        if base["complete"]:
            base["paired_delta_percentage_points"] = round(100 * mean(
                [int(r["correct"]) - int(b["correct"]) for b, r in pairs]), 2)
            base["paired_outcomes"] = {
                "both_correct": sum(b["correct"] and r["correct"] for b, r in pairs),
                "rag_only": sum(not b["correct"] and r["correct"] for b, r in pairs),
                "baseline_only": sum(b["correct"] and not r["correct"] for b, r in pairs),
                "neither": sum(not b["correct"] and not r["correct"] for b, r in pairs),
            }
    else:
        turns = [t for scenario in completed.values() for t in scenario["turns"]]
        base["agent"] = metrics(turns)
        base["scenario_accuracy"] = ratio([all(t["correct"] for t in s["turns"])
                                           for s in completed.values()])
        followups = [t for s in completed.values() for t in s["turns"][1:]]
        base["followup_accuracy"] = ratio([t["correct"] for t in followups])
        for key in ("chart_ok", "statistics_ok", "grounding_ok", "payload_ok", "audit_written"):
            base[key + "_rate"] = ratio([t[key] for t in turns if t[key] is not None])
        base["synthesis_attempts"] = sum(t["answer_mode"] in {"grounded_fallback", "llm_grounded"}
                                         for t in turns)
        base["synthesis_failures"] = sum(t["synthesis_failed"] for t in turns)
        base["model_calls_logical"] = sum(t["model_calls"] or 0 for t in turns)
    return base


def save_report(path, report):
    report["updated_at_utc"] = utc_now()
    report["summary"] = summarize(report)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False),
                   encoding="utf-8")
    tmp.replace(path)


def open_report(path, metadata):
    if path.exists():
        report = json.loads(path.read_text(encoding="utf-8"))
        if report.get("metadata") != metadata:
            raise RuntimeError("Le contexte a changé (modèle, code, corpus ou références). "
                               "Utiliser un nouveau nom de rapport.")
        if not set(report["results"]) <= set(metadata["planned_ids"]):
            raise RuntimeError("Rapport incompatible ou modifié.")
        return report
    return {"metadata": metadata, "created_at_utc": utc_now(), "results": {}, "attempts": []}


def source_fingerprint():
    paths = sorted((ROOT / "backend" / "app").rglob("*.py"))
    paths += [Path(__file__).resolve()]
    return sha(stable_json({str(p.relative_to(ROOT)): sha(p.read_bytes()) for p in paths}))


def package_versions():
    names = ("google-genai", "SQLAlchemy", "sqlglot", "langgraph",
             "sentence-transformers", "pandas", "numpy", "scipy", "plotly")
    result = {}
    for n in names:
        try:
            result[n] = importlib.metadata.version(n)
        except importlib.metadata.PackageNotFoundError:
            result[n] = None
    return result


def reference_map(cases, suite, execute, engine):
    if suite == "compare":
        pairs = [(c["id"], c.get("reference_sql")) for c in cases]
    else:
        pairs = [(f"{c['id']}.{i}", t.get("reference_sql"))
                 for c in cases for i, t in enumerate(c["turns"], 1)]
    refs = {}
    for ident, sql in pairs:
        if sql:
            actual = execute(engine, sql)
            if actual.get("truncated"):
                raise RuntimeError(f"Référence tronquée pour {ident}.")
            refs[ident] = actual
    return refs


def run_compare(cases, refs, engine, provider, schema, retriever, report, path, args):
    from backend.app.text_to_sql import analyze
    from backend.app.rag.pipeline import analyze_rag
    pending = [(i, c) for i, c in enumerate(cases)
               if any(f"{c['id']}:{m}" not in report["results"] for m in MODES)]
    for i, case in pending[:args.batch_size]:
        for mode in MODES if i % 2 == 0 else MODES[::-1]:
            key = f"{case['id']}:{mode}"
            if key in report["results"]:
                continue
            start = perf_counter()
            try:
                result = (analyze(case["question"], engine, provider, schema)
                          if mode == "baseline" else
                          analyze_rag(case["question"], engine, provider, schema, retriever, 5))
            except Exception as exc:
                if mode != "rag":
                    raise
                # Unexpected failure outside Text-to-SQL (e.g. broken index).
                report["attempts"].append({"unit": key, "expected_status": case["expected_status"],
                    "outcome": "technical_error", "provider_block": None})
                save_report(path, report)
                raise RuntimeError(f"Échec technique pour {key} ({type(exc).__name__}). "
                                   "Vérifier les dépendances et l'index avant de reprendre.") from None
            elapsed = perf_counter() - start
            block = provider_block(result)
            attempt = {"unit": key, "expected_status": case["expected_status"], **outcome_fields(result), "latency_s": round(elapsed, 3),
                       "provider_block": block}
            report["attempts"].append(attempt)
            if block:
                save_report(path, report)
                print(key, "DIFFÉRÉ", block, "- relancer la même commande.", flush=True)
                return
            entry = score_compare(case, result, refs.get(case["id"]), elapsed, mode)
            report["results"][key] = entry
            save_report(path, report)
            print(key, "PASS" if entry["correct"] else "FAIL", result.get("outcome"), flush=True)
            if args.delay:
                sleep(args.delay)


def run_agent(cases, refs, engine, provider, schema, retriever, report, path, args):
    from backend.app.agent.graph import build_graph, run_turn
    from backend.app.agent.llm import GeminiConversation
    from backend.app.agent.narrative import build_facts
    from backend.app.analytics.pipeline import analyze_result
    from backend.app.analytics.provider import AnalyticsProvider
    from backend.app.api.presentation import adapt_response
    from backend.app.security.audit import AuditLog

    graph = build_graph(engine, AnalyticsProvider(provider), schema, retriever,
                        GeminiConversation(provider), analytics_fn=analyze_result,
                        grounded_synthesis=True)
    audit = AuditLog(path=path.with_name(path.stem + "_audit.jsonl"))
    try:
        pending = [c for c in cases if c["id"] not in report["results"]]
        for scenario in pending[:args.batch_size]:
            # Fresh session per scenario. On deferred follow-up, replay the
            # whole scenario next time, never resume with broken memory.
            thread = uuid4()
            turns = []
            block = None
            try:
                for i, case in enumerate(scenario["turns"], 1):
                    ident = f"{scenario['id']}.{i}"
                    start = perf_counter()
                    state = run_turn(graph, case["question"], str(thread), audit=audit)
                    elapsed = perf_counter() - start
                    result = state.get("result") or {}
                    block = provider_block(result)
                    report["attempts"].append({"unit": ident, "expected_status": case["status"], **outcome_fields(result),
                        "latency_s": round(elapsed, 3), "provider_block": block})
                    save_report(path, report)
                    if block:
                        print(ident, "DIFFÉRÉ", block, "- scénario à reprendre.", flush=True)
                        return
                    analytics = state.get("analytics") or {}
                    facts = build_facts(result, analytics)
                    try:
                        response = adapt_response(state, UUID(str(thread)), elapsed, 20-i).model_dump(mode="json")
                        presentation_ok = True
                    except Exception:
                        response = {}
                        presentation_ok = False
                    entry = score_agent(case, result, analytics, response, refs.get(ident),
                                        answer_mode=state.get("answer_mode"), facts=facts,
                                        audit_written=state.get("audit_written"),
                                        synthesis_error=state.get("synthesis_error"),
                                        model_calls=state.get("model_calls"), elapsed=elapsed,
                                        turn_id=ident, presentation_ok=presentation_ok)
                    turns.append(entry)
                    print(ident, "PASS" if entry["correct"] else "FAIL", result.get("outcome"), flush=True)
                    if args.delay:
                        sleep(args.delay)
                report["results"][scenario["id"]] = {"category": scenario["category"], "turns": turns}
                save_report(path, report)
            finally:
                graph.checkpointer.delete_thread(str(thread))
    finally:
        audit.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("suite", choices=("compare", "agent"))
    parser.add_argument("--batch-size", type=int, default=5,
                        help="Nombre maximal de paires ou de scénarios à traiter par exécution")
    parser.add_argument("--delay", type=float, default=5.0,
                        help="Secondes entre les plans ou tours, hors réessais internes")
    parser.add_argument("--report", help="Nom de fichier JSON dans data/processed/reports/")
    args = parser.parse_args()
    if args.batch_size < 1 or not math.isfinite(args.delay) or args.delay < 0:
        parser.error("Taille de lot positive et délai fini non négatif requis.")
    filename = args.report or f"phase8_{args.suite}.json"
    if Path(filename).name != filename or not filename.endswith(".json"):
        parser.error("--report doit être un nom de fichier JSON, sans chemin.")
    path = REPORTS / filename

    # Imports here keep metrics/tests independent of PostgreSQL and Gemini.
    from backend.app.database.connection import get_engine
    from backend.app.database.introspection import describe_schema
    from backend.app.llm.provider import get_provider
    from backend.app.rag.corpus import MODEL_ID, TOP_K, corpus_hash, load_documents
    from backend.app.rag.embeddings import Embedder
    from backend.app.rag.retriever import Retriever
    from backend.app.security.check_permissions import require_secure_permissions
    from backend.app.tools.sql import execute_query
    from evaluation.run_phase3 import load_cases as load_compare_cases

    if TOP_K != 5:
        raise RuntimeError("Ce protocole est défini pour top_k=5.")
    cases = load_compare_cases() if args.suite == "compare" else load_agent_cases()
    case_ids = [c["id"] for c in cases]
    planned = ([f"{c['id']}:{m}" for c in cases for m in MODES]
               if args.suite == "compare" else case_ids)
    engine = get_engine()
    try:
        require_secure_permissions(engine)
        schema = describe_schema(engine)
        provider = get_provider()
        if provider.name != "gemini":
            raise RuntimeError("Le projet final utilise Gemini ; vérifier LLM_PROVIDER.")
        refs = reference_map(cases, args.suite, execute_query, engine)
        fingerprint = sha(stable_json({k: reference_digest(v) for k, v in refs.items()}))
        meta = {
            "protocol": 1, "suite": args.suite, "planned_ids": planned, "case_ids": case_ids,
            "provider": provider.name, "model": provider.model, "embedding_model": MODEL_ID,
            "top_k": TOP_K, "packages": package_versions(),
            "cases_sha256": sha((COMPARE_CASES if args.suite == "compare" else AGENT_CASES).read_bytes()),
            "corpus_sha256": corpus_hash(load_documents()),
            "schema_sha256": sha(schema.encode("utf-8")), "code_sha256": source_fingerprint(),
            "reference_results_sha256": fingerprint,
        }
        REPORTS.mkdir(parents=True, exist_ok=True)
        report = open_report(path, meta)
        save_report(path, report)
        if not report["summary"]["complete"]:
            retriever = Retriever(engine, Embedder())
            retriever.search("population, consultations et patients", 5)
            try:
                run = run_compare if args.suite == "compare" else run_agent
                run(cases, refs, engine, provider, schema, retriever, report, path, args)
            except KeyboardInterrupt:
                print("Interruption manuelle. Les unités terminées sont conservées.", flush=True)
            finally:
                save_report(path, report)
        print(json.dumps(report["summary"], ensure_ascii=False, indent=2))
        print("Rapport :", path)
        if not report["summary"]["complete"]:
            print("Évaluation partielle. Relancer la même commande pour poursuivre.")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
