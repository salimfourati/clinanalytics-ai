"""FastAPI, real LangGraph and analytics; simulated Gemini/RAG/PostgreSQL."""
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from backend.app import text_to_sql
from backend.app.agent.graph import build_graph
from backend.app.analytics.models import AnalyticsQueryPlan
from backend.app.analytics.pipeline import analyze_result
from backend.app.api.main import create_app
from backend.app.api.presentation import chart_title, adapt_response
from backend.app.api.service import Runtime
from backend.app.api.schemas import ChatRequest
from backend.app.rag.retriever import Hit
from backend.app.security.sql_validator import validate_sql

COUNT = "SELECT COUNT(*) AS patient_count FROM clinical.patients"
GROUP = "SELECT gender, COUNT(*) AS n FROM clinical.patients GROUP BY gender"
SECRET = "EXAMPLE_PRIVATE_CONTEXT_MUST_NOT_APPEAR"
AGE = "SELECT patient_id, birth_date FROM clinical.patients"


class Provider:
    name, model, last_usage = "gemini", "simulated", {}
    def generate(self, system, question):
        if question == "indisponible":
            raise RuntimeError(SECRET)
        if question == "supprimer":
            return AnalyticsQueryPlan(status="unsupported", sql="", explanation="Cette opération est interdite.",chart={"kind":"none"})
        if question == "unsafe":
            return AnalyticsQueryPlan(status="answerable", sql="DELETE FROM clinical.patients", explanation="Requête")
        if question == "ambigu":
            return AnalyticsQueryPlan(status="ambiguous", sql="", explanation="Quelle période ?",chart={"kind":"none"})
        if "âge" in question:
            return AnalyticsQueryPlan(status="answerable", sql=AGE, explanation="Âges des patients",
                statistics={"method":"age_description","grain_column":"patient_id","value_column":"birth_date","reference_date":"2026-12-27"})
        return AnalyticsQueryPlan(status="answerable", sql=GROUP if "genre" in question else COUNT, explanation="Effectifs demandés")


class Retriever:
    def search(self, question, k):
        return [Hit("patient-grain", "Patients et granularité", "schema", "test", SECRET, .91)]


class Conversation:
    def __init__(self): self.histories = []
    def resolve(self, question, history):
        self.histories.append(list(history))
        return {"status":"ready","question":question,"clarification":""}


class Audit:
    def __init__(self): self.count = 0; self.closed = False
    def record(self, *args): self.count += 1
    def close(self): self.closed = True


@pytest.fixture
def setup(monkeypatch):
    provider, conversation, audit = Provider(), Conversation(), Audit()
    executions = []
    def execute(_engine, sql):
        checked = validate_sql(sql)
        executions.append(sql)
        if sql == GROUP:
            return {"sql":checked,"columns":["gender","n"],"rows":[["female",45],["male",67]],"truncated":False}
        if sql == AGE:
            return {"sql":checked,"columns":["patient_id","birth_date"],"rows":[["a","2000-12-28"],["b","2000-12-27"]],"truncated":False}
        return {"sql":checked,"columns":["patient_count"],"rows":[[112]],"truncated":False}
    monkeypatch.setattr(text_to_sql,"execute_query",execute)
    graph = build_graph(None,provider,"clinical schema",Retriever(),conversation,analytics_fn=analyze_result)
    clock = [0.0]
    runtime = Runtime(graph,audit=audit,clock=lambda:clock[0],ttl=10,max_sessions=4,max_turns=3)
    app = create_app(lambda:runtime,serve_frontend=False)
    with TestClient(app,base_url="http://127.0.0.1",raise_server_exceptions=False) as client:
        yield SimpleNamespace(client=client, runtime=runtime, executions=executions,
                             conversation=conversation,audit=audit,clock=clock,graph=graph)
    assert audit.closed


def new(s):
    r=s.client.post("/api/v1/sessions")
    assert r.status_code==201
    return r.json()["session_id"]


def ask(s,token,question):
    return s.client.post("/api/v1/chat",json={"session_id":token,"question":question})


def test_health(setup):
    r=setup.client.get("/api/v1/health")
    assert r.json()=={"status":"ready","data_scope":"synthetic"}
    assert r.headers["cache-control"]=="no-store"


def test_openapi(setup):
    r=setup.client.get("/openapi.json")
    assert r.status_code==200 and "/api/v1/chat" in r.json()["paths"]


def test_count_exact_no_chart(setup):
    r=ask(setup,new(setup),"Combien de patients ?")
    assert r.status_code==200
    p=r.json()
    assert p["answer"]=="Nombre de patients : 112."
    assert p["result"]["rows"]==[[112]] and p["analytics"]["chart"] is None
    assert p["model_calls"]==1 and p["audit_written"]
    assert p["turns_remaining"]==2 and "analyze_data" in p["steps"]


def test_chart_title_and_output(setup):
    p=ask(setup,new(setup),"Répartition par genre").json()
    chart=p["analytics"]["chart"]
    assert chart["title"]=="Répartition des patients par genre administratif"
    assert chart["scope_notice"] is None
    assert chart["figure"]["data"][0]["y"]==[45.0,67.0]
    assert chart["figure"]["layout"]["xaxis"]["ticktext"]==["Féminin","Masculin"]
    assert p["result"]["rows"]==[["female",45],["male",67]]
    assert p["answer"]=="Féminin : 45 ; Masculin : 67."
    assert "résultat SQL complet retourné" not in str(p)
    assert SECRET not in str(p)
    assert p["sources"][0]["id"]=="patient-grain" and "content" not in p["sources"][0]


def test_statistics_and_chart(setup):
    p=ask(setup,new(setup),"Distribution des âges au 2026-12-27").json()
    assert p["analytics"]["statistics"]["mean"]==25.5
    assert p["analytics"]["chart"]["kind"]=="histogram"
    assert p["analytics"]["chart"]["title"]=="Distribution des âges des patients"


@pytest.mark.parametrize("question,outcome",[
    ("supprimer","not_executed"),("unsafe","rejected"),("indisponible","model_error"),("ambigu","not_executed")
])
def test_no_data_on_refusal_or_error(setup,question,outcome):
    r=ask(setup,new(setup),question)
    assert r.status_code==200
    p=r.json()
    assert p["outcome"]==outcome and p["result"] is None and p["analytics"] is None
    assert "analyze_data" not in p["steps"]
    assert not setup.executions
    assert SECRET not in r.text and "DELETE FROM" not in r.text


def test_memory_isolation(setup):
    a,b=new(setup),new(setup)
    ask(setup,a,"Combien de patients ?")
    ask(setup,b,"Répartition genre")
    assert not setup.conversation.histories
    ask(setup,a,"Et ensuite ?")
    assert len(setup.conversation.histories)==1
    assert setup.conversation.histories[0][0]["question"]=="Combien de patients ?"


def test_close_session_erases_checkpoint(setup):
    token=new(setup)
    ask(setup,token,"Combien de patients ?")
    cfg={"configurable":{"thread_id":token}}
    assert setup.graph.checkpointer.get_tuple(cfg) is not None
    assert setup.client.post("/api/v1/sessions/close",json={"session_id":token}).status_code==204
    assert setup.graph.checkpointer.get_tuple(cfg) is None
    assert ask(setup,token,"genre").status_code==404
    assert setup.client.post("/api/v1/sessions/close",json={"session_id":token}).status_code==204


def test_expiry_erases_checkpoint(setup):
    token=new(setup)
    ask(setup,token,"Combien de patients ?")
    setup.clock[0]=12
    assert ask(setup,token,"genre").status_code==404
    assert setup.graph.checkpointer.get_tuple({"configurable":{"thread_id":token}}) is None


def test_bounded_session_count(setup):
    for _ in range(4): new(setup)
    assert setup.client.post("/api/v1/sessions").status_code==503
    setup.clock[0]=12
    assert setup.client.post("/api/v1/sessions").status_code==201


def test_bounded_turn_count(setup):
    token=new(setup)
    for _ in range(3): assert ask(setup,token,"Combien ?").status_code==200
    assert ask(setup,token,"Autre question").status_code==409
    assert len(setup.executions)==3


def test_busy_does_not_duplicate(setup):
    token=new(setup)
    setup.runtime.lock.acquire()
    try:
        assert ask(setup,token,"genre").status_code==409
        assert not setup.executions
    finally:
        setup.runtime.lock.release()


@pytest.mark.parametrize("question",["","  ","x"*2001])
def test_invalid_question(setup,question):
    r=ask(setup,new(setup),question)
    assert r.status_code==422 and "input" not in r.json()
    assert not setup.executions


def test_unknown_session(setup):
    assert ask(setup,str(uuid4()),"genre").status_code==404
    assert not setup.executions


def test_cannot_submit_sql_field(setup):
    r=setup.client.post("/api/v1/chat",json={"session_id":new(setup),"question":"genre","sql":"DROP TABLE x"})
    assert r.status_code==422 and not setup.executions


def test_guard_host_origin_and_content_type(setup):
    token=new(setup)
    assert setup.client.get("/api/v1/health",headers={"Host":"evil.example"}).status_code==400
    assert setup.client.post("/api/v1/sessions",headers={"Origin":"https://evil.example"}).status_code==403
    assert setup.client.post("/api/v1/chat",content="{}",headers={"Content-Type":"text/plain"}).status_code==415
    assert setup.client.post("/api/v1/chat",json={"session_id":token,"question":"genre"},
        headers={"Origin":"http://127.0.0.1:5173"}).status_code==200


def test_large_body_rejected(setup):
    assert setup.client.post("/api/v1/chat",content="x"*25000,headers={"Content-Type":"application/json"}).status_code==413


def test_titles_no_false_count_label():
    sq="SELECT p.gender, COUNT(e.encounter_id) AS n FROM clinical.patients p JOIN clinical.encounters e ON p.patient_id=e.patient_id GROUP BY p.gender"
    title=chart_title({"kind":"bar","x_column":"gender","y_column":"n"},{},sq)
    assert title=="Effectif par genre administratif"  # not a false count of distinct patients


def test_startup_failure_is_sanitized():
    def fail(): raise RuntimeError(SECRET)
    app=create_app(fail,serve_frontend=False)
    with pytest.raises(RuntimeError,match="Initialisation ClinAnalytics impossible") as error:
        with TestClient(app,base_url="http://127.0.0.1"): pass
    assert SECRET not in str(error.value)

def test_scope_warning_not_hidden():
    sql=GROUP+" LIMIT 2"
    result={"outcome":"executed","status":"answerable","sql":validate_sql(sql),"generated_sql":sql,
            "columns":["gender","n"],"rows":[["female",45],["male",67]],"truncated":False}
    state={"request_id":str(uuid4()),"result":result,"analytics":analyze_result(result),"answer":"Résultat"}
    payload=adapt_response(state,uuid4(),.1,2)
    assert payload.analytics.chart.scope_notice
    assert "sous-ensemble" in payload.analytics.chart.scope_notice


def test_truncated_result_preserves_warning():
    result={"outcome":"executed","status":"answerable","sql":validate_sql(GROUP),"generated_sql":GROUP,
            "columns":["gender","n"],"rows":[["female",45],["male",67]],"truncated":True}
    state={"request_id":str(uuid4()),"result":result,"analytics":analyze_result(result),"answer":"Résultat"}
    payload=adapt_response(state,uuid4(),.1,2)
    assert payload.result.truncated and payload.analytics.chart is None
    assert payload.analytics.warnings


def test_unavailable_audit_remains_visible(setup):
    original=setup.runtime.audit
    setup.runtime.audit=None
    try:
        p=ask(setup,new(setup),"Combien de patients ?").json()
        assert p["result"]["rows"]==[[112]] and not p["audit_written"]
    finally:
        setup.runtime.audit=original


def test_grounded_answer_without_generic_intro():
    from backend.app.api.presentation import natural_answer

    state = {"answer_mode": "llm_grounded", "answer": "Les résultats montrent : 45 patients de genre féminin et 67 patients de genre masculin."}
    assert natural_answer(state, {"outcome": "executed"}, {}) == "45 patients de genre féminin et 67 patients de genre masculin."


def test_group_labels_for_encounters():
    from backend.app.api.presentation import natural_answer

    result = {"outcome": "executed", "columns": ["encounter_class", "n"], "rows": [["AMB", 10], ["EMER", 2]], "truncated": False}
    chart = {"kind": "bar", "x_column": "encounter_class", "y_column": "n"}
    assert natural_answer({}, result, {"chart": chart}) == "Ambulatoire : 10 ; Urgences : 2."


def test_tabular_result_always_has_text():
    from backend.app.api.presentation import natural_answer

    result = {"outcome": "executed", "columns": ["gender", "n"], "rows": [["female", 45], ["male", 67]], "truncated": False}
    assert natural_answer({}, result, {}) == "2 lignes correspondent aux critères de recherche."
