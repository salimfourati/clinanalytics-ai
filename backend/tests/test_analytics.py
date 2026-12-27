"""Numerical, visualization, safety and orchestration tests without Gemini/DB."""
import json
from types import SimpleNamespace
from uuid import uuid4

import pytest
from pydantic import ValidationError
from backend.app.analytics.models import AnalyticsQueryPlan
from backend.app.analytics.pipeline import analyze_result
from backend.app.analytics.charts import export_chart
from backend.app.analytics.provider import AnalyticsProvider
from backend.app.agent.graph import build_graph, run_turn
from backend.app.security.audit import make_record
from backend.app.security.sql_validator import validate_sql
from backend.app.rag.retriever import Hit

COUNTS = "SELECT gender, COUNT(*) AS n FROM clinical.patients GROUP BY gender"
AGES = "SELECT patient_id, birth_date FROM clinical.patients"
MEASURE = """SELECT observation_id, numeric_value AS height, unit_code AS uc
FROM clinical.observations WHERE code='8302-2' AND code_system='http://loinc.org'
AND unit_system='http://unitsofmeasure.org' AND comparator IS NULL AND status='final'"""
PAIRS = """SELECT s.observation_id, s.numeric_value AS pas, d.numeric_value AS pad,
s.unit_code AS us, d.unit_code AS ud
FROM clinical.observation_components s JOIN clinical.observation_components d
ON s.observation_id=d.observation_id JOIN clinical.observations o ON s.observation_id=o.observation_id
WHERE s.code='8480-6' AND d.code='8462-4' AND s.code_system='http://loinc.org'
AND d.code_system='http://loinc.org' AND s.unit_system='http://unitsofmeasure.org'
AND d.unit_system='http://unitsofmeasure.org' AND s.comparator IS NULL
AND d.comparator IS NULL AND o.status='final'"""
PAIR_STATS = {"method":"pearson","grain_column":"observation_id","value_column":"pas",
              "second_column":"pad","unit_column":"us","second_unit_column":"ud"}
PAIR_ROWS = [["obs1",110,70,"mm[Hg]","mm[Hg]"],["obs2",120,75,"mm[Hg]","mm[Hg]"],
             ["obs3",130,80,"mm[Hg]","mm[Hg]"],["obs4",None,90,"mm[Hg]","mm[Hg]"]]
HEIGHT_STATS = {"method":"describe","grain_column":"observation_id","value_column":"height","unit_column":"uc"}
AGE_STATS = {"method":"age_description","grain_column":"patient_id","value_column":"birth_date","reference_date":"2026-12-27"}


def outcome(sql, cols, rows, *, stats=None,chart=None,truncated=False,question="Question"):
    return {"generated_sql":sql,"sql":validate_sql(sql),"outcome":"executed",
            "columns":cols,"rows":rows,"truncated":truncated,
            "statistics":stats or {}, "chart":chart or {"kind":"auto"},"question":question}


def height(rows, **kwargs):
    return analyze_result(outcome(MEASURE,["observation_id","height","uc"],rows,stats=HEIGHT_STATS,**kwargs))


def paired(rows=PAIR_ROWS,method="pearson",**kwargs):
    return analyze_result(outcome(PAIRS,["observation_id","pas","pad","us","ud"],rows,
                                  stats={**PAIR_STATS,"method":method},**kwargs))


def test_bar_counts():
    a=analyze_result(outcome(COUNTS,["gender","n"],[["female",45],["male",67]]))
    assert a["status"]=="completed" and a["statistics"] is None
    c=a["chart"]; assert c["kind"]=="bar" and c["figure"]["data"][0]["y"]==[45.0,67.0]


def test_explicit_top_n_scope():
    a=analyze_result(outcome(COUNTS+" ORDER BY n DESC LIMIT 2",["gender","n"],[["male",67],["female",45]]))
    assert "limité" in a["chart"]["scope"]


def test_scalar_no_chart():
    a=analyze_result(outcome("SELECT COUNT(*) AS n FROM clinical.patients",["n"],[[112]]))
    assert a["status"]=="not_requested" and a["chart"] is None


def test_nonexecuted():
    assert analyze_result({"outcome":"rejected"})["status"]=="not_run"


def test_disabled_chart():
    a=analyze_result(outcome(COUNTS,["gender","n"],[["female",45],["male",67]],chart={"kind":"none"}))
    assert a["status"]=="not_requested"


def test_describe_and_histogram():
    a=height([["a","160","cm"],["b","170","cm"],["c","180","cm"],["d",None,None]])
    assert a["status"]=="completed"
    s=a["statistics"]; assert s["mean"]==170 and s["median"]==170 and s["std_sample"]==10
    assert s["q1"]==165 and s["q3"]==175 and s["n_excluded"]==1 and s["unit"]=="cm"
    assert a["chart"]["kind"]=="histogram" and sum(a["chart"]["figure"]["data"][0]["y"])==3


def test_single_measure():
    a=height([["a",160,"cm"]]); assert a["statistics"]["std_sample"] is None


@pytest.mark.parametrize("rows", [
    [["a",160,"cm"],["a",170,"cm"]],
    [[None,160,"cm"]],
    [["a",160,"cm"],["b",1.7,"m"]],
    [["a",160,None]], [["a",None,"cm"]],
    [["a",True,"cm"]], [["a","unknown","cm"]]
])
def test_bad_raw_rows(rows):
    a=height(rows); assert a["status"]=="blocked" and not a["chart"]


def test_truncation():
    a=height([["a",160,"cm"]],truncated=True)
    assert a["status"]=="blocked" and "tronqué" in a["warnings"][0]


def test_explicit_limit_blocks_describe():
    a=analyze_result(outcome(MEASURE+" LIMIT 1",["observation_id","height","uc"],[["a",160,"cm"]],stats=HEIGHT_STATS))
    assert a["status"]=="blocked" and "LIMIT" in a["warnings"][0]


def test_measure_code_mandatory_not_or():
    sql=MEASURE.replace("code='8302-2' AND code_system=", "(code='8302-2' OR code='29463-7') AND code_system=")
    a=analyze_result(outcome(sql,["observation_id","height","uc"],[["a",160,"cm"]],stats=HEIGHT_STATS))
    assert a["status"]=="blocked" and "code clinique" in a["warnings"][0]


def test_fake_unit_cannot_bypass():
    sql=MEASURE.replace("unit_code AS uc","'cm' AS uc")
    a=analyze_result(outcome(sql,["observation_id","height","uc"],[["a",160,"cm"]],stats=HEIGHT_STATS))
    assert a["status"]=="blocked" and "unit_code" in a["warnings"][0]


def test_measure_implicit_conversion_refused():
    sql=MEASURE.replace("numeric_value AS height","numeric_value / 100 AS height")
    a=analyze_result(outcome(sql,["observation_id","height","uc"],[["a",1.6,"cm"]],stats=HEIGHT_STATS))
    assert a["status"]=="blocked" and "Transformation" in a["warnings"][0]


def test_age_calendar_and_future_birth():
    a=analyze_result(outcome(AGES,["patient_id","birth_date"],[["a","2000-12-28"],["b","2000-12-27"],["c","2027-01-01"]],
                             stats=AGE_STATS,question="Age au 2026-12-27 ?"))
    s=a["statistics"]; assert a["status"]=="completed" and s["min"]==25 and s["max"]==26
    assert s["mean"]==25.5 and s["n_excluded"]==1 and s["unit"]=="ans"
    assert a["chart"]["kind"]=="histogram"


def test_age_model_cannot_invent_reference_date():
    a=analyze_result(outcome(AGES,["patient_id","birth_date"],[["a","2000-01-01"]],stats=AGE_STATS))
    assert a["status"]=="blocked"


@pytest.mark.parametrize("method",["pearson","spearman"])
def test_descriptive_correlation(method):
    a=paired(method=method); s=a["statistics"]
    assert a["status"]=="completed" and s["coefficient"]==pytest.approx(1)
    assert s["n_valid"]==3 and s["n_excluded"]==1 and "p_value" not in s
    assert a["chart"]["kind"]=="scatter" and len(a["chart"]["figure"]["data"][0]["x"])==3


def test_correlation_constant_and_insufficient():
    assert paired(PAIR_ROWS[:2])["status"]=="blocked"
    rows=[[str(i),100,70+i,"mm[Hg]","mm[Hg]"] for i in range(3)]
    assert paired(rows)["status"]=="blocked"


def test_group_summary_box():
    sql="SELECT p.patient_id, p.gender, COUNT(e.encounter_id) AS visits FROM clinical.patients p LEFT JOIN clinical.encounters e ON p.patient_id=e.patient_id GROUP BY p.patient_id,p.gender"
    spec={"method":"group_summary","grain_column":"patient_id","group_column":"gender","value_column":"visits"}
    a=analyze_result(outcome(sql,["patient_id","gender","visits"],[["p1","female",2],["p2","female",4],["p3","male",8]],stats=spec))
    assert a["status"]=="completed" and a["chart"]["kind"]=="box"
    assert a["statistics"]["groups"][0]["mean"]==3


def test_line_sorted():
    sql="SELECT birth_date AS date, COUNT(*) AS n FROM clinical.patients GROUP BY birth_date"
    a=analyze_result(outcome(sql,["date","n"],[["2020-02-01",3],["2020-01-01",1]]))
    assert a["chart"]["kind"]=="line"
    assert a["chart"]["figure"]["data"][0]["x"]==["2020-01-01","2020-02-01"]
    assert a["chart"]["figure"]["data"][0]["y"]==[1.0,3.0]


def test_grouped_year_line():
    sql="SELECT CASE WHEN start_at >= '2021-01-01' THEN 2021 ELSE 2020 END AS year, COUNT(*) AS n FROM clinical.encounters WHERE start_at >= '2020-01-01' AND start_at < '2022-01-01' GROUP BY year"
    a=analyze_result(outcome(sql,["year","n"],[[2021,8],[2020,10]]))
    assert a["status"]=="completed" and a["chart"]["figure"]["data"][0]["x"]==[2020.0,2021.0]


def test_no_chart_for_raw_id():
    a=analyze_result(outcome("SELECT patient_id, gender FROM clinical.patients",["patient_id","gender"],[["p","female"],["q","male"]]))
    assert a["status"]=="not_requested"


def test_invalid_chart_axes_preserve_valid_statistics():
    a=height([["a",160,"cm"],["b",170,"cm"]],chart={"kind":"scatter","x_column":"height","y_column":"observation_id"})
    assert a["status"]=="partial" and a["statistics"]["mean"]==165 and a["chart"] is None


def test_duplicate_output_columns():
    a=analyze_result(outcome(COUNTS,["gender","gender"],[["male",67],["female",45]]))
    assert a["status"]=="blocked"


def test_chart_categories_max_and_duplicate():
    a=analyze_result(outcome(COUNTS,["gender","n"],[[str(i),i] for i in range(31)]))
    assert a["status"]=="blocked"
    b=analyze_result(outcome(COUNTS,["gender","n"],[["male",1],["male",2]]))
    assert b["status"]=="blocked"


def test_html_export_offline(tmp_path):
    a=analyze_result(outcome(COUNTS,["gender","n"],[["female",45],["male",67]]))
    p=export_chart(a["chart"],uuid4(),tmp_path)
    html=p.read_text(encoding="utf-8")
    assert p.suffix==".html" and "Plotly.newPlot" in html and len(html)>100_000
    with pytest.raises(ValueError):
        export_chart(a["chart"],"../../escape",tmp_path)


def test_html_label_escaped():
    a=analyze_result(outcome(COUNTS,["gender","n"],[["<script>alert(1)</script>",1],["male",67]]))
    label=a["chart"]["figure"]["data"][0]["x"][0]
    assert "<script>" not in label and "&lt;script&gt;" in label


def test_invalid_plan():
    with pytest.raises(ValidationError):
        AnalyticsQueryPlan(status="answerable",sql=COUNTS,explanation="x",statistics={"method":"pearson"})
    with pytest.raises(ValidationError):
        AnalyticsQueryPlan(status="unsupported",sql="",explanation="x",chart={"kind":"bar","x_column":"x","y_column":"y"})


def test_adapter_same_call():
    plan=AnalyticsQueryPlan(status="answerable",sql=COUNTS,explanation="count",chart={"kind":"bar","x_column":"gender","y_column":"n"})
    calls=[]
    def generate_content(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(text=plan.model_dump_json(),usage_metadata=SimpleNamespace(prompt_token_count=100,candidates_token_count=30,total_token_count=130))
    provider=SimpleNamespace(name="gemini",model="fake",client=SimpleNamespace(models=SimpleNamespace(generate_content=generate_content)))
    adapter=AnalyticsProvider(provider)
    assert adapter.generate("trusted schema","question")==plan
    assert len(calls)==1 and adapter.last_usage["total_tokens"]==130
    assert "trusted schema" in calls[0]["config"].system_instruction


def test_graph_and_audit(monkeypatch):
    from backend.app import text_to_sql
    class Provider:
        name,model,last_usage="gemini","fake",{}
        def generate(self,system,question):
            if question=="forbidden":
                return AnalyticsQueryPlan(status="unsupported",sql="",explanation="Refus",chart={"kind":"none"})
            return AnalyticsQueryPlan(status="answerable",sql=COUNTS,explanation="effectifs")
    class Retriever:
        def search(self,question,k):
            return [Hit("patient-grain","Patients","schema","source","COUNT(*)",0.9)]
    class Conversation:
        def resolve(self,question,history):
            return {"status":"ready","question":question,"clarification":""}
    executions=[]
    def execute(engine,sql):
        executions.append(sql)
        return {"sql":validate_sql(sql),"columns":["gender","n"],"rows":[["female",45],["male",67]],"truncated":False}
    monkeypatch.setattr(text_to_sql,"execute_query",execute)
    graph=build_graph(None,Provider(),"schema",Retriever(),Conversation(),analytics_fn=analyze_result)
    s=run_turn(graph,"Par genre","thread")
    assert len(executions)==1 and s["model_calls"]==1 and s["analytics"]["status"]=="completed"
    assert s["steps"]==["contextualize","retrieve","text_to_sql","analyze_data","respond","remember"]
    record=make_record(s,s["request_id"],"thread",.1)
    assert record["chart_kind"]=="bar" and record["analytics_status"]=="completed"
    assert "female" not in json.dumps(record) and "figure" not in record
    s2=run_turn(graph,"forbidden","thread")
    assert s2["analytics"]=={} and "analyze_data" not in s2["steps"] and len(executions)==1
