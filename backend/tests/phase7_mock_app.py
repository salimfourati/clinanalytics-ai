"""Application de test navigateur UNIQUEMENT — aucune connexion ni LLM réel.

Le serveur de production est toujours backend.app.api.main:app.
"""
from backend.app import text_to_sql
from backend.app.agent.graph import build_graph
from backend.app.analytics.pipeline import analyze_result
from backend.app.api.main import create_app
from backend.app.api.service import Runtime
from backend.app.security.sql_validator import validate_sql
from backend.tests.test_api import AGE, GROUP, Provider, Retriever, Conversation, Audit


def fake_execute(_engine, sql):
    checked = validate_sql(sql)
    if sql == GROUP:
        columns, rows = ["gender","n"], [["female",45],["male",67]]
    elif sql == AGE:
        columns, rows = ["patient_id","birth_date"], [["demo_1","2000-12-28"],["demo_2","2000-12-27"]]
    else:
        columns, rows = ["patient_count"], [[112]]
    return {"sql":checked,"columns":columns,"rows":rows,"truncated":False}


def factory():
    text_to_sql.execute_query = fake_execute
    graph = build_graph(None,Provider(),"schema de test",Retriever(),Conversation(),analytics_fn=analyze_result)
    return Runtime(graph,audit=Audit())


app = create_app(factory)
