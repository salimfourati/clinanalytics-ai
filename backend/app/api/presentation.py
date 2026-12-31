"""Adaptation déterministe des résultats de l'agent pour l'interface utilisateur.

Ne contacte ni Gemini ni PostgreSQL ; ne modifie ni la requête ni les nombres.
"""
from copy import deepcopy
import html
from typing import Any

import sqlglot
from sqlglot import exp

from backend.app.api.schemas import AnalyticsResponse, ChatResponse, ChartResponse, SQLResult, Source

LABELS = {
    "gender": "genre administratif", "age_years": "âge", "birth_date": "date de naissance",
    "encounter_class": "type de prise en charge", "patient_count": "nombre de patients",
    "encounter_count": "nombre de rencontres", "observation_count": "nombre de mesures",
    "condition_count": "nombre d'affections et constats", "organization_count": "nombre d'établissements",
    "visits": "nombre de rencontres", "visit_count": "nombre de rencontres",
    "year": "année", "month": "mois", "date": "date", "period": "période",
    "height": "taille", "weight": "poids", "pas": "pression systolique",
    "pad": "pression diastolique", "n": "effectif", "count": "effectif",
    "measurement_count": "nombre de mesures", "description": "description",
}
TABLE_NOUN = {
    "patients": "patients", "encounters": "rencontres", "conditions": "affections et constats",
    "observations": "observations", "observation_components": "composants d'observation",
    "organizations": "établissements",
}
ID_NOUN = {
    "patient_id": "patients", "encounter_id": "rencontres", "observation_id": "observations",
    "condition_id": "affections et constats", "organization_id": "établissements",
    "component_id": "composants d'observation",
}


CATEGORY_LABELS = {
    "gender": {"female": "Féminin", "male": "Masculin", "other": "Autre", "unknown": "Inconnu"},
    "encounter_class": {"AMB": "Ambulatoire", "EMER": "Urgences", "IMP": "Hospitalisation",
                        "HH": "Soins à domicile", "VR": "À distance"},
}


def label(value: str) -> str:
    # Keep unfamiliar aliases readable, without turning strings into HTML.
    return LABELS.get(value.lower(), value.replace("_", " ").strip())[:100]


def _count_noun(sql: str, y: str) -> str | None:
    """Only infer the population when the executed SQL makes it unambiguous."""
    try:
        tree = sqlglot.parse_one(sql, read="postgres")
        projection = next((p for p in tree.expressions if p.output_name == y), None)
        root = projection.this if isinstance(projection, exp.Alias) else projection
        if not isinstance(root, exp.Count):
            return None
        arg = root.this
        if isinstance(arg, exp.Distinct) and len(arg.expressions) == 1:
            arg = arg.expressions[0]
            if isinstance(arg, exp.Column):
                return ID_NOUN.get(arg.name.lower())
        tables = list(tree.find_all(exp.Table))
        if len(tables) == 1 and isinstance(arg, exp.Star):
            return TABLE_NOUN.get(tables[0].name.lower())
        if len(tables) == 1 and isinstance(arg, exp.Column) and arg.name.lower() in ID_NOUN:
            # COUNT(column) can be repetitions rather than distinct entities.
            if ID_NOUN.get(arg.name.lower()) == TABLE_NOUN.get(tables[0].name.lower()):
                return ID_NOUN[arg.name.lower()]
    except Exception:
        return None
    return None


def chart_title(chart: dict, stats: dict, sql: str) -> str:
    kind = chart["kind"]
    x, y = str(chart.get("x_column", "")), str(chart.get("y_column", ""))
    lx, ly = label(x), label(y)
    if kind == "histogram":
        if stats.get("method") == "age_description":
            return "Distribution des âges des patients"
        return f"Distribution : {lx}"
    if kind == "scatter":
        return f"Relation entre {lx} et {ly}"
    if kind == "box":
        return f"Distribution de {ly} par {lx}"
    count = _count_noun(sql, y)
    if kind == "line":
        return f"Évolution du nombre de {count}" if count else f"Évolution : {ly} par {lx}"
    if count:
        return f"Répartition des {count} par {lx}"
    return f"{ly.capitalize()} par {lx}" if ly else f"Répartition par {lx}"


def _chart_payload(chart: dict, stats: dict, sql: str) -> ChartResponse:
    figure = deepcopy(chart["figure"])
    title = chart_title(chart, stats, sql)
    layout = figure.setdefault("layout", {})
    # Plotly accepts a subset of HTML; user-facing heading is text in React.
    layout["title"] = {"text": html.escape(title), "x": 0.02}
    for key, name in (("xaxis", chart.get("x_column")), ("yaxis", chart.get("y_column"))):
        if not name:
            continue
        axis = layout.setdefault(key, {})
        original_title = axis.get("title", {})
        previous = original_title.get("text", "") if isinstance(original_title, dict) else str(original_title)
        # Keep the vetted unit from phase 6 and make the column alias human-readable.
        suffix = " (" + previous.rsplit(" (", 1)[-1] if " (" in previous and previous.endswith(")") else ""
        axis["title"] = {"text": html.escape(label(str(name)).capitalize()) + suffix}
    if chart.get("kind") == "bar" and chart.get("x_column") in CATEGORY_LABELS:
        translation = CATEGORY_LABELS[chart["x_column"]]
        values = figure.get("data", [{}])[0].get("x", [])
        if isinstance(values, list) and values and all(isinstance(v, str) and v in translation for v in values):
            layout.setdefault("xaxis", {}).update({
                "tickmode": "array", "tickvals": values, "ticktext": [translation[v] for v in values],
            })
    scope = str(chart.get("scope", ""))
    # Never display a normal technical "résultat SQL complet retourné" label.
    notice_parts = []
    if "limité" in scope:
        notice_parts.append("Périmètre : sous-ensemble demandé.")
    if "exclue" in scope:
        notice_parts.append("Lignes incomplètes exclues du graphique.")
    return ChartResponse(kind=chart["kind"], title=title, figure=figure,
                         points=int(chart["points"]), scope_notice=" ".join(notice_parts) or None)


def _safe_value(value: Any) -> str:
    if value is None:
        return "non renseigné"
    if isinstance(value, bool):
        return "oui" if value else "non"
    if isinstance(value, (dict, list)):
        return "(voir le tableau)"
    return str(value)[:90]


def natural_answer(state: dict, result: dict, analytics: dict) -> str:
    if result.get("outcome") != "executed":
        return str(state.get("answer", "Aucun résultat exploitable."))
    if state.get("answer_mode") in {"llm_grounded", "grounded_fallback"}:
        answer = str(state["answer"])
        for prefix in ("Dans les données analysées : ", "Les résultats montrent : ", "Voici les résultats : "):
            if answer.startswith(prefix):
                answer = answer[len(prefix):].strip()
                break
        return answer[:1].upper() + answer[1:]
    if state.get("text_only"):
        return str(state.get("answer") or "Aucun résultat précédent à reformuler.")
    if analytics.get("summary"):
        return str(analytics["summary"])
    cols, rows = result.get("columns", []), result.get("rows", [])
    if not rows:
        return "Aucun résultat ne correspond aux critères."
    if len(cols) == 1 and len(rows) == 1 and len(rows[0]) == 1:
        value = rows[0][0]
        if value is None:
            return "Aucune valeur calculable pour les critères demandés."
        noun = _count_noun(result.get("sql", ""), cols[0])
        if noun:
            return f"Nombre de {noun} : {_safe_value(value)}."
        # Use the exact returned value; no invented unit or numerical interpretation.
        return f"{label(cols[0]).capitalize()} : {_safe_value(value)}."
    chart = analytics.get("chart") or {}
    if chart.get("kind") in {"bar", "line"} and len(cols) == 2 and 1 <= len(rows) <= 5 and not result.get("truncated"):
        x, y = chart.get("x_column"), chart.get("y_column")
        if x in cols and y in cols:
            xi, yi = cols.index(x), cols.index(y)
            translations = CATEGORY_LABELS.get(x, {})
            def category(value):
                if isinstance(value, str):
                    return translations.get(value, _safe_value(value))
                return _safe_value(value)
            values = [f"{category(row[xi])} : {_safe_value(row[yi])}" for row in rows]
            return " ; ".join(values) + "."
    # The graph always provides a concise factual answer, also for raw tables.
    from backend.app.agent.narrative import local_result_answer
    return str(state.get("answer") or local_result_answer(result))


def adapt_response(state: dict, session_id, elapsed: float, turns_remaining: int) -> ChatResponse:
    result = state.get("result") or {}
    executed = result.get("outcome") == "executed"
    analysis = state.get("analytics") or {}
    sql_result = None
    analytics = None
    if executed and not state.get("text_only"):
        sql_result = SQLResult(sql=result["sql"], columns=result["columns"], rows=result["rows"],
                               truncated=result["truncated"], returned_count=len(result["rows"]))
        if analysis:
            stats = analysis.get("statistics")
            chart = analysis.get("chart")
            analytics = AnalyticsResponse(
                status=analysis.get("status", "not_requested"), summary=analysis.get("summary", ""),
                statistics=stats, chart=_chart_payload(chart, stats or {}, result["sql"]) if chart else None,
                warnings=analysis.get("warnings", []),
            )
    sources = [
        Source(id=h["id"], title=h["title"], category=h["category"], similarity=h.get("similarity"))
        for h in state.get("retrieval", [])
    ]
    # No generated/unsafe SQL, raw RAG text, prompt, error payload, or checkpoint state.
    return ChatResponse(
        request_id=state["request_id"], session_id=session_id,
        outcome=result.get("outcome", "workflow_error"), status=result.get("status"),
        answer=natural_answer(state, result, analysis),
        explanation=result.get("explanation") if executed and not state.get("text_only") else None,
        result=sql_result, analytics=analytics, sources=sources, steps=state.get("steps", []),
        model_calls=state.get("model_calls"), latency_s=round(elapsed, 3),
        audit_written=state.get("audit_written") is True, turns_remaining=turns_remaining,
    )
