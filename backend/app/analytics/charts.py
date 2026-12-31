"""Deterministic Plotly figures with bounded, validated axes, local offline export."""
import html
import json
import math
import re
from datetime import date, datetime
from pathlib import Path
from uuid import UUID

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from sqlglot import exp
from backend.app.config import ROOT
from backend.app.llm.temporal_context import parse_utc_period, display_utc_period
from backend.app.analytics.quality import (
    AnalyticsError, MAX_CATEGORIES, column, numeric, is_identifier, measurement_unit, projection,
)

DEFAULT_CHARTS = ROOT / "data" / "processed" / "charts"
PALETTE = "#147d80"


def _text(value):
    # Model aliases/SQL string values are data, never arbitrary HTML/JavaScript.
    return html.escape(str(value)[:120].replace("\r"," ").replace("\n"," "),quote=True)


def _axis(name,unit):
    return _text(name.replace("_"," ")) + (f" ({_text(unit)})" if unit else "")


def _time_like(name, series):
    tokens = name.lower().replace("-","_").split("_")
    if set(tokens)&{"year","quarter","month","week","date","datetime","period","annee","année","mois","jour","day","time","hour"}:
        return True
    values = series.dropna()
    if values.empty:
        return False
    try:
        for v in values:
            parse_utc_period(v)
        return True
    except (ValueError, TypeError):
        return False


def _labels(series):
    if any(not isinstance(v,(str,int,float,bool,np.number)) for v in series):
        raise AnalyticsError("Catégories de graphique non scalaires.")
    labels=[_text(v) for v in series]
    if len(set(labels))!=len(labels):
        raise AnalyticsError("Catégories dupliquées : agréger explicitement en SQL.")
    return labels


def _ordered_line(series):
    # Try ISO periods before numeric conversion (pandas datetimes can become ns).
    try:
        parsed=[parse_utc_period(v) for v in series]
        return pd.Series(parsed,index=series.index,dtype=object)
    except (ValueError,TypeError):
        pass
    try:
        n=numeric(series)
        if not n.isna().any():
            return n
    except AnalyticsError:
        pass
    raise AnalyticsError("Courbe temporelle : abscisses numériques ou dates ISO requises.")


def _chart(fig,kind,x,y,unit_x,unit_y,n,scope):
    labels={"bar":"Comparaison par catégorie","line":"Évolution ordonnée","histogram":"Distribution",
            "scatter":"Nuage de points","box":"Distribution par groupe"}
    fig.update_layout(
        title={"text":labels[kind]+" — "+_text(scope),"x":0.02},
        xaxis_title=_axis(x,unit_x),
        yaxis_title=_axis(y,unit_y) if y else "Effectif",
        template="plotly_white",font={"family":"Arial, sans-serif","size":13},
        margin={"l":55,"r":30,"t":75,"b":70},
        showlegend=False,
    )
    return {"kind":kind,"x_column":x,"y_column":y,"points":int(n),"scope":scope,
            "figure":json.loads(fig.to_json())}


def choose_chart(frame,tree,spec,stat_axes,stat_frame):
    if spec.kind=="none":
        return None
    kind,x,y=spec.kind,spec.x_column,spec.y_column
    scope="résultat SQL complet retourné"
    if tree.args.get("limit") is not None:
        scope="sous-ensemble SQL explicitement limité"
    if kind=="auto":
        if stat_axes and not x and not y:
            kind,x,y=stat_axes["kind"],stat_axes["x"],stat_axes["y"]
        else:
            # No unsolicited plot for raw identifiers, single scalar or arbitrary tables.
            if not x and not y:
                if not tree.args.get("group") or len(frame.columns)!=2 or len(frame)<2:
                    return None
                x,y=frame.columns
            if len(frame)<2:
                return None
            x_expr = projection(tree,x)
            if isinstance(x_expr, exp.Extract):
                kind = "line" if x_expr.this.name.upper() == "YEAR" else "bar"
            elif isinstance(x_expr, exp.TimestampTrunc):
                kind = "line"
            else:
                kind="line" if _time_like(x,column(frame,x)) else "bar"
    if kind in ("histogram","scatter","box"):
        # Raw charts must use exactly the values and quality checks of validated statistics.
        if not stat_axes or (kind,x,y)!=(stat_axes["kind"],stat_axes["x"],stat_axes["y"]):
            raise AnalyticsError("Le graphique brut nécessite le plan statistique correspondant et les mêmes axes.")
        values=stat_frame
        n=len(values);ux,uy=stat_axes["x_unit"],stat_axes["y_unit"]
        if kind=="histogram":
            v=values[x].tolist()
            bins=min(12,max(1,math.ceil(math.sqrt(n))))
            counts,edges=np.histogram(v,bins=bins)
            # Deterministic counts, not raw patient values in the histogram HTML.
            labels=[f"{a:.4g} – {b:.4g}" for a,b in zip(edges[:-1],edges[1:])]
            fig=go.Figure(go.Bar(x=labels,y=[int(c) for c in counts],marker_color=PALETTE,
                                  hovertemplate="%{x}<br>Effectif %{y}<extra></extra>"))
            fig.update_layout(bargap=0.03,xaxis_type="category")
        elif kind=="scatter":
            fig=go.Figure(go.Scatter(x=values[x].tolist(),y=values[y].tolist(),
                                     mode="markers",marker={"color":PALETTE,"size":8,"opacity":0.72}))
        else:
            fig=go.Figure()
            for group,part in values.groupby(x,sort=False):
                fig.add_trace(go.Box(y=part[y].tolist(),name=_text(group),boxpoints=False,
                                     marker_color=PALETTE))
        return _chart(fig,kind,x,y,ux,uy,n,scope)
    if kind not in ("bar","line"):
        raise AnalyticsError("Type de graphique non pris en charge.")
    if not tree.args.get("group"):
        raise AnalyticsError("Graphiques barres/courbes : résultat agrégé explicitement par catégorie ou période requis.")
    if is_identifier(x,tree) or is_identifier(y,tree):
        raise AnalyticsError("Les identifiants d'entité ne sont pas des axes de graphique.")
    y_expr=projection(tree,y)
    if y_expr is None or y_expr.find(exp.AggFunc) is None:
        raise AnalyticsError("L'ordonnée doit être un agrégat SQL pour un graphique groupé.")
    xs=column(frame,x)
    ys=numeric(column(frame,y))
    valid=xs.notna() & ys.notna() & (xs.astype(str).str.strip()!="")
    if valid.sum()<1:
        raise AnalyticsError("Aucun point valide pour le graphique.")
    ux=measurement_unit(frame,tree,x,spec.x_unit_column,valid)
    uy=measurement_unit(frame,tree,y,spec.y_unit_column,valid)
    if len(frame)!=int(valid.sum()):
        scope+=f" ; {len(frame)-int(valid.sum())} ligne(s) exclue(s)"
    xs,ys=xs[valid],ys[valid]
    if xs.duplicated().any():
        raise AnalyticsError("Plusieurs valeurs pour une même catégorie/période : agréger en SQL.")
    if kind=="bar":
        if len(xs)>MAX_CATEGORIES:
            raise AnalyticsError("Plus de 30 catégories : préciser un top-N ou regrouper.")
        labels=_labels(xs)
        fig=go.Figure(go.Bar(x=labels,y=ys.tolist(),marker_color=PALETTE))
        fig.update_xaxes(type="category",tickangle=-25 if len(labels)>8 else 0)
    else:
        ordered=_ordered_line(xs)
        if ordered.duplicated().any():
            raise AnalyticsError("Périodes dupliquées après normalisation.")
        idx=ordered.sort_values().index
        plotx=[display_utc_period(v) if isinstance(v,datetime) else v.isoformat()
               if isinstance(v,date) else float(v) for v in ordered.loc[idx]]
        fig=go.Figure(go.Scatter(x=plotx,y=ys.loc[idx].tolist(),mode="lines+markers",
                                 line={"color":PALETTE}))
    return _chart(fig,kind,x,y,ux,uy,len(xs),scope)


def export_chart(chart,request_id,directory=DEFAULT_CHARTS):
    """Write only a generated figure, not arbitrary HTML or LLM code."""
    request_id=str(UUID(str(request_id)))
    directory=Path(directory)
    directory.mkdir(parents=True,exist_ok=True)
    file=directory/(request_id+".html")
    fig=go.Figure(chart["figure"])
    # Plotly.js included; graph is interactive without CDN/network or a separate renderer.
    fig.write_html(str(file),include_plotlyjs=True,full_html=True,auto_open=False,
                   config={"displaylogo":False,"responsive":True})
    return file
