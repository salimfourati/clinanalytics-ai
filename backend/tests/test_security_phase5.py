"""Offline regression tests for structural SQL limits, privileges and traceability."""
import json
from contextlib import nullcontext
from pathlib import Path

import pytest
from backend.app.agent.graph import run_turn
from backend.app.llm.retry import gemini_http_options
from backend.app.security.audit import AuditLog, make_record
from backend.app.security.check_permissions import EXPECTED, audit_permissions, require_secure_permissions
from backend.app.security.sql_validator import UnsafeSQL, validate_sql


@pytest.mark.parametrize("sql", [
    "SELECT COUNT(*) FROM clinical.encounters e JOIN clinical.patients p ON 1=1",
    "SELECT COUNT(*) FROM clinical.encounters e JOIN clinical.patients p ON e.patient_id=p.patient_id OR TRUE",
    "SELECT COUNT(*) FROM clinical.encounters e JOIN clinical.patients p ON NOT (e.patient_id=p.patient_id)",
    "SELECT COUNT(*) FROM clinical.encounters e JOIN clinical.patients p ON p.patient_id=p.patient_id",
    "SELECT COUNT(*) FROM clinical.encounters e JOIN clinical.patients e ON e.patient_id=e.patient_id",
    "SELECT ctid FROM clinical.patients",
    "SELECT tableoid FROM clinical.patients",
    "SELECT COUNT(*) FROM knowledge.documents",
    "SELECT COUNT(*) FROM clinical.encounters a JOIN clinical.encounters b ON a.patient_id=b.patient_id JOIN clinical.encounters c ON b.patient_id=c.patient_id JOIN clinical.encounters d ON c.patient_id=d.patient_id JOIN clinical.encounters e ON d.patient_id=e.patient_id",
    "SELECT COUNT(*) FROM clinical.patients WHERE " + " OR ".join(["gender='female'"]*150),
])
def test_extra_sql_rejections(sql):
    with pytest.raises(UnsafeSQL):
        validate_sql(sql)


@pytest.mark.parametrize("sql", [
    "SELECT COUNT(*) FROM clinical.encounters e JOIN clinical.patients p ON e.patient_id=p.patient_id",
    "SELECT COUNT(*) FROM clinical.encounters e LEFT JOIN clinical.patients p ON e.patient_id=p.patient_id AND p.gender='female'",
    "SELECT COUNT(*) FROM clinical.observation_components c JOIN clinical.observations o ON c.observation_id=o.observation_id",
    "SELECT COUNT(*) FROM clinical.encounters e JOIN clinical.patients p ON (e.patient_id=p.patient_id) JOIN clinical.organizations org ON e.organization_id=org.organization_id",
])
def test_legitimate_joins(sql):
    assert validate_sql(sql).endswith("LIMIT 201")


def test_retry_configuration():
    opts = gemini_http_options()
    assert opts.timeout == 60000
    assert opts.retry_options.attempts == 2
    assert set(opts.retry_options.http_status_codes) == {500, 502, 503, 504}
    assert 429 not in opts.retry_options.http_status_codes


def example_state(literal="SECRET_LITERAL"):
    return {"user_question": "SECRET_QUESTION", "resolved_question": "SECRET_EXPANDED",
            "result": {"outcome": "executed", "status": "answerable",
                       "sql": f"SELECT COUNT(*) FROM clinical.patients WHERE patient_id='{literal}'",
                       "rows": [["SECRET_PATIENT"]], "truncated": False,
                       "usage": {"input_tokens": 15, "output_tokens": 8}},
            "steps": ["retrieve", "text_to_sql"], "retrieval": [{"content": "SECRET_CONTEXT"}],
            "retrieval_s": 0.05, "model_calls": 1}


def test_log_has_only_metadata(tmp_path):
    path = tmp_path / "audit.jsonl"
    sink = AuditLog(path)
    try:
        sink.record(example_state(), "request-id", "SECRET_THREAD", 0.6)
    finally:
        sink.close()
    raw = path.read_text(encoding="utf-8")
    assert "SECRET_" not in raw and "SELECT" not in raw
    r = json.loads(raw)
    assert r["outcome"] == "executed" and r["rows_returned"] == 1
    assert r["retrieved_count"] == 1 and len(r["sql_shape_sha256"]) == 64
    assert r["request_id"] == "request-id" and r["input_tokens_sql"] == 15


def test_sql_shape_omits_literals():
    a = make_record(example_state("abc"), "request-id", "thread", 1)
    b = make_record(example_state("def"), "request-id", "thread", 1)
    assert a["sql_shape_sha256"] == b["sql_shape_sha256"]


class FakeGraph:
    def __init__(self, error=False):
        self.calls = 0
        self.error = error

    def invoke(self, *args, **kwargs):
        self.calls += 1
        if self.error:
            raise RuntimeError("SECRET_FAILURE")
        return example_state()


def test_run_turn_audit_even_when_graph_fails(tmp_path):
    sink = AuditLog(tmp_path / "audit.jsonl")
    try:
        graph = FakeGraph(error=True)
        state = run_turn(graph, "question", "thread", audit=sink)
        assert state["result"]["outcome"] == "workflow_error"
        assert state["audit_written"] and graph.calls == 1
    finally:
        sink.close()
    raw = (tmp_path / "audit.jsonl").read_text()
    assert "SECRET_FAILURE" not in raw
    assert json.loads(raw)["outcome"] == "workflow_error"


def test_logging_failure_does_not_retry():
    class BrokenSink:
        def record(self, *args):
            raise OSError("Disk full")
    graph = FakeGraph()
    state = run_turn(graph, "question", "thread", audit=BrokenSink())
    assert graph.calls == 1 and state["result"]["outcome"] == "executed"
    assert state["audit_written"] is False


class Result:
    def __init__(self, value):
        self.value = value
    def one(self):
        return self.value
    def all(self):
        return self.value
    def scalar_one(self):
        return self.value


class FakeConnection:
    def __init__(self, fail=None):
        self.fail = fail

    def exec_driver_sql(self, sql, parameters=None):
        sql = " ".join(sql.split())
        fail = self.fail
        if sql.startswith("SELECT current_user, session_user"):
            return Result(("admin", "admin", "clinanalytics") if fail == "identity" else
                          ("clinanalytics_reader", "clinanalytics_reader", "clinanalytics"))
        if "SELECT rolcanlogin" in sql:
            return Result((True, fail == "superuser", False, False, False, False))
        if "pg_has_role" in sql:
            return Result(int(fail == "membership"))
        if sql.startswith("SHOW default_transaction_read_only") or sql.startswith("SHOW transaction_read_only"):
            return Result("off" if fail == "read_only" else "on")
        if "FROM pg_catalog.pg_settings" in sql:
            return Result([("statement_timeout", 0 if fail == "timeout" else 10000), ("lock_timeout", 3000)])
        if "has_database_privilege" in sql:
            return Result((True, fail == "temp"))
        if "SELECT count(*) FROM pg_catalog.pg_namespace" in sql:
            return Result(int(fail == "schema_create"))
        if "has_schema_privilege" in sql and parameters:
            return Result(True)
        if "has_any_column_privilege" in sql:
            rows = [(s,t,True,True,False,False) for s,t in EXPECTED]
            if fail == "write":
                rows[0] = (*rows[0][:4], False, True)
            if fail == "missing":
                rows.pop()
            if fail == "other_read":
                rows.append(("app", "private", False, True, False, False))
            return Result(rows)
        if "has_sequence_privilege" in sql:
            return Result(int(fail == "sequence"))
        raise AssertionError(sql)


class FakeEngine:
    def __init__(self, fail=None):
        self.connection = FakeConnection(fail)
    def connect(self):
        return nullcontext(self.connection)


def test_permission_audit_all_pass():
    results = audit_permissions(FakeEngine())
    assert len(results) == 21 and all(c.passed for c in results)
    require_secure_permissions(FakeEngine())


@pytest.mark.parametrize("failure", ["identity", "superuser", "membership", "read_only", "timeout",
                                     "temp", "schema_create", "write", "missing", "other_read", "sequence"])
def test_permission_audit_blocks(failure):
    with pytest.raises(RuntimeError, match="Audit PostgreSQL failed"):
        require_secure_permissions(FakeEngine(failure))
