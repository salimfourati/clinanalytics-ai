"""Local JSONL audit; no raw questions, SQL, patient results or secrets."""
import json
import logging
from logging.handlers import RotatingFileHandler
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path

from backend.app.config import ROOT

DEFAULT_PATH = ROOT / "data" / "processed" / "audit" / "agent.jsonl"
STEPS = {"contextualize", "retrieve", "text_to_sql", "analyze_data", "respond", "synthesize", "remember", "reuse_result"}
OUTCOMES = {"executed", "not_executed", "rejected", "model_error", "retrieval_error",
            "database_error", "pipeline_error", "workflow_error", "reformulated"}


def _fingerprint(sql):
    # Do not hash raw SQL containing literals; fingerprint the structural template.
    import sqlglot
    from sqlglot import exp
    try:
        tree = sqlglot.parse_one(sql, read="postgres")
        shape = tree.transform(lambda n: exp.Literal.string("?") if isinstance(n, exp.Literal) else n)
        return sha256(shape.sql(dialect="postgres").encode()).hexdigest()
    except Exception:
        return None


def make_record(state, request_id, thread_id, elapsed):
    result = state.get("result", {})
    reused = state.get("text_only") and result.get("outcome") == "executed"
    outcome = "reformulated" if reused else result.get("outcome")
    status = result.get("status")
    usage = {} if reused else result.get("usage") or {}
    analysis = {} if reused else state.get("analytics") or {}
    analytics_status = analysis.get("status")
    method = (analysis.get("statistics") or {}).get("method")
    kind = (analysis.get("chart") or {}).get("kind")
    # Only whitelist known metadata; never serialize the state or exception text.
    return {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        "request_id": request_id,
        "thread_ref": sha256(thread_id.encode()).hexdigest()[:24],
        "outcome": outcome if outcome in OUTCOMES else "unknown",
        "status": status if status in {"answerable", "ambiguous", "unanswerable", "unsupported"} else None,
        "steps": [s for s in state.get("steps", []) if s in STEPS],
        "latency_s": round(elapsed, 3),
        "retrieval_s": state.get("retrieval_s"),
        "retrieved_count": len(state.get("retrieval", [])),
        "rows_returned": len(result.get("rows", [])) if outcome == "executed" else None,
        "truncated": result.get("truncated") if outcome == "executed" else None,
        "sql_shape_sha256": _fingerprint(result["sql"]) if outcome == "executed" and result.get("sql") else None,
        "model_calls_logical": state.get("model_calls"),
        "http_status": result.get("http_status") if type(result.get("http_status")) is int else None,
        "input_tokens_sql": usage.get("input_tokens") if type(usage.get("input_tokens")) is int else None,
        "output_tokens_sql": usage.get("output_tokens") if type(usage.get("output_tokens")) is int else None,
        "synthesis_failed": bool(state.get("synthesis_error")),
        "analytics_status": analytics_status if analytics_status in {"completed", "partial", "blocked", "error", "not_requested", "not_run"} else None,
        "statistics_method": method if method in {"describe", "group_summary", "pearson", "spearman", "age_description"} else None,
        "chart_kind": kind if kind in {"bar", "line", "histogram", "scatter", "box"} else None,
    }


class _StrictRotatingHandler(RotatingFileHandler):
    def handleError(self, record):
        # Caller decides how to handle unavailable logging; no raw trace printed.
        raise OSError("Audit write failed") from None


class AuditLog:
    def __init__(self, path=DEFAULT_PATH):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self.handler = _StrictRotatingHandler(path, maxBytes=2*1024*1024, backupCount=3, encoding="utf-8")

    def record(self, state, request_id, thread_id, elapsed):
        message = json.dumps(make_record(state, request_id, thread_id, elapsed),
                             ensure_ascii=False, allow_nan=False)
        self.handler.handle(logging.LogRecord("clinanalytics.audit", logging.INFO, "", 0, message, (), None))

    def close(self):
        self.handler.close()
