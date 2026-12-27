"""Deterministic descriptive analysis; no p-values, diagnosis or causal claims."""
import math
import warnings
import pandas as pd
import numpy as np
from scipy import stats
from sqlglot import exp
from backend.app.analytics.quality import (
    AnalyticsError, MAX_CATEGORIES, ages, column, numeric, projection, verify_grain,
    measurement_unit, is_identifier,
)


def _number(value):
    value=float(value)
    return value if math.isfinite(value) else None


def describe(values):
    v=values.dropna()
    if v.empty:
        raise AnalyticsError("Aucune valeur numérique utilisable.")
    return {
        "n": int(v.size), "mean": _number(v.mean()), "median": _number(v.median()),
        "std_sample": _number(v.std(ddof=1)) if v.size>1 else None,
        "min": _number(v.min()), "q1": _number(v.quantile(.25)),
        "q3": _number(v.quantile(.75)), "max": _number(v.max()),
    }


def run_statistics(frame, tree, spec):
    """Return statistics, cleaned local frame, axes and immutable summary."""
    if spec.method=="none":
        return {},frame,None, ""
    grain=verify_grain(frame,tree,spec.grain_column)
    if frame.empty:
        raise AnalyticsError("La cohorte ne contient aucune ligne.")
    if spec.value_column==spec.grain_column or is_identifier(spec.value_column,tree):
        raise AnalyticsError("Un identifiant n'est pas une variable statistique.")
    clean=frame.copy()
    value_name=spec.value_column
    note=[]
    unit=None
    second_unit=None
    if spec.method=="age_description":
        expr=projection(tree,value_name)
        if grain!="patient_id" or not isinstance(expr,exp.Column) or expr.name.lower()!="birth_date":
            raise AnalyticsError("L'âge exige patient_id unique et birth_date réelle.")
        clean["age_years"],future=ages(column(frame,value_name), spec.reference_date)
        value_name="age_years"; unit="ans"
        if future:
            note.append(f"{future} date(s) de naissance postérieure(s) à la référence exclue(s).")
    else:
        clean[value_name]=numeric(column(frame,value_name))
    valid=clean[value_name].notna()
    if spec.method in ("pearson","spearman"):
        if spec.second_column==spec.grain_column or is_identifier(spec.second_column,tree):
            raise AnalyticsError("Un identifiant n'est pas une variable statistique.")
        clean[spec.second_column]=numeric(column(frame,spec.second_column))
        valid &= clean[spec.second_column].notna()
    if spec.method=="group_summary":
        if is_identifier(spec.group_column,tree):
            raise AnalyticsError("Un identifiant individuel n'est pas une catégorie d'analyse.")
        groups=column(frame,spec.group_column)
        if any(not isinstance(g,(str,int,float,bool)) for g in groups.dropna()):
            raise AnalyticsError("Les catégories doivent être scalaires.")
        valid &= groups.notna() & (groups.astype(str).str.strip()!="")
    if not valid.any():
        raise AnalyticsError("Aucune ligne complète utilisable pour ce calcul.")
    if spec.method!="age_description":
        unit=measurement_unit(frame,tree,value_name,spec.unit_column,valid)
    if spec.method in ("pearson","spearman"):
        second_unit=measurement_unit(frame,tree,spec.second_column,spec.second_unit_column,valid)
    clean=clean.loc[valid].copy()
    result={"method":spec.method,"grain":grain,"value_column":value_name,"unit":unit,
            "n_rows":int(len(frame)),"n_valid":int(len(clean)),
            "n_excluded":int(len(frame)-len(clean)),"notes":note}
    axes={}
    if spec.method in ("describe","age_description"):
        result.update(describe(clean[value_name]))
        if spec.method=="age_description": result["reference_date"]=spec.reference_date
        axes={"kind":"histogram","x":value_name,"y":"","x_unit":unit,"y_unit":None}
        suffix=f" {unit}" if unit else ""
        summary=f"{len(clean)} lignes valides sur {len(frame)} ; moyenne {result['mean']:.2f}{suffix}, médiane {result['median']:.2f}{suffix}."
    elif spec.method=="group_summary":
        if clean[spec.group_column].nunique()>MAX_CATEGORIES:
            raise AnalyticsError("Trop de groupes pour cette synthèse ; restreindre le périmètre.")
        result["group_column"]=spec.group_column
        result["groups"]=[{"group":str(key),**describe(group[value_name])}
                          for key,group in clean.groupby(spec.group_column,sort=False)]
        axes={"kind":"box","x":spec.group_column,"y":value_name,"x_unit":None,"y_unit":unit}
        summary=f"Statistiques descriptives de {len(clean)} lignes dans {len(result['groups'])} groupes."
    else:
        x,y=clean[value_name],clean[spec.second_column]
        if len(clean)<3:
            raise AnalyticsError("Au moins trois paires complètes sont nécessaires.")
        if x.nunique()<2 or y.nunique()<2:
            raise AnalyticsError("Corrélation indéfinie : une des variables est constante.")
        with warnings.catch_warnings():
            warnings.simplefilter("error", stats.ConstantInputWarning)
            warnings.simplefilter("error", stats.NearConstantInputWarning)
            try:
                coefficient=(stats.pearsonr(x,y).statistic if spec.method=="pearson"
                             else stats.spearmanr(x,y).statistic)
            except (stats.ConstantInputWarning, stats.NearConstantInputWarning):
                raise AnalyticsError("Corrélation non fiable : variable constante ou presque constante.") from None
        if not math.isfinite(float(coefficient)):
            raise AnalyticsError("Corrélation indéfinie.")
        result.update(second_column=spec.second_column,second_unit=second_unit,
                      coefficient=float(np.clip(coefficient,-1,1)))
        note.append("Coefficient descriptif seulement ; ni p-value, ni preuve de causalité, ni conclusion clinique.")
        axes={"kind":"scatter","x":value_name,"y":spec.second_column,"x_unit":unit,"y_unit":second_unit}
        summary=f"Corrélation de {spec.method.capitalize()} : {result['coefficient']:.3f}, sur {len(clean)} paires complètes (descriptive)."
    if result["n_excluded"]:
        summary+=f" {result['n_excluded']} ligne(s) exclue(s)."
    return result,clean,axes,summary
