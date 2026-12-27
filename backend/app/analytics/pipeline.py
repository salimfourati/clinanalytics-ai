"""Analysis of the bounded SQL result. Does not access a database or an LLM."""
from backend.app.analytics.models import StatisticsSpec, ChartSpec
from backend.app.analytics.quality import AnalyticsError, frame_and_tree
from backend.app.analytics.statistics import run_statistics
from backend.app.analytics.charts import choose_chart


def analyze_result(result):
    output={"status":"not_requested","statistics":None,"chart":None,"summary":"","warnings":[]}
    if result.get("outcome")!="executed":
        output["status"]="not_run"
        return output
    try:
        spec=StatisticsSpec.model_validate(result.get("statistics") or {})
        chart_spec=ChartSpec.model_validate(result.get("chart") or {})
    except Exception:
        output.update(status="blocked",warnings=["Plan analytique invalide."])
        return output
    if spec.method=="none" and chart_spec.kind=="none":
        return output
    # Plain scalar answers and ordinary non-grouped auto charts need no analysis.
    if spec.method=="none" and chart_spec.kind=="auto" and not chart_spec.x_column:
        if len(result.get("columns",[]))!=2 or len(result.get("rows",[]))<2:
            return output
    try:
        frame,tree=frame_and_tree(result)
        if frame.empty:
            raise AnalyticsError("La requête ne retourne aucune ligne.")
        if spec.method=="age_description" and spec.reference_date not in result.get("question", ""):
            raise AnalyticsError("Préciser explicitement la date de référence de l'âge (YYYY-MM-DD).")
        stats,clean,axes,summary=run_statistics(frame,tree,spec)
        output.update(statistics=stats or None,summary=summary)
    except AnalyticsError as exc:
        output.update(status="blocked",warnings=[str(exc)])
        return output
    except Exception as exc:
        output.update(status="error",warnings=[f"Analyse locale indisponible ({type(exc).__name__})."])
        return output
    try:
        chart=choose_chart(frame,tree,chart_spec,axes,clean)
        output["chart"]=chart
        if chart or stats:
            output["status"]="completed"
    except AnalyticsError as exc:
        output.update(status="partial" if stats else "blocked",warnings=[str(exc)])
    except Exception as exc:
        output.update(status="partial" if stats else "error",warnings=[f"Graphique indisponible ({type(exc).__name__})."])
    return output
