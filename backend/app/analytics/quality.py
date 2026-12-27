"""Data quality guards before performing numerical computations or visualizations."""
from datetime import date
import numpy as np
import pandas as pd
import sqlglot
from sqlglot import exp
from backend.app.config import MAX_ROWS

GRAIN_IDS = {"patient_id", "encounter_id", "condition_id", "observation_id", "component_id", "organization_id"}
MAX_CATEGORIES = 30


class AnalyticsError(ValueError):
    """Only controlled, user-facing messages; no raw records in exceptions."""


def frame_and_tree(result):
    if result.get("outcome") != "executed":
        raise AnalyticsError("Aucune requête SQL exécutée.")
    cols, rows = result.get("columns", []), result.get("rows", [])
    if result.get("truncated") or len(rows) > MAX_ROWS:
        raise AnalyticsError("Résultat tronqué : réduire la cohorte ou utiliser un agrégat SQL. Aucune statistique ni visualisation partielle.")
    if not cols or len(set(cols)) != len(cols) or any(len(r) != len(cols) for r in rows):
        raise AnalyticsError("Colonnes manquantes, dupliquées ou lignes incohérentes.")
    try:
        tree = sqlglot.parse_one(result["generated_sql"], read="postgres")
        if not isinstance(tree, exp.Select):
            raise ValueError
    except Exception:
        raise AnalyticsError("Structure de la requête indisponible.") from None
    return pd.DataFrame(rows, columns=cols), tree


def column(frame, name):
    if not name or name not in frame.columns:
        raise AnalyticsError("Une colonne requise est absente du résultat SQL.")
    return frame[name]


def projection(tree, name):
    for item in tree.expressions:
        if item.output_name == name:
            return item.this if isinstance(item, exp.Alias) else item
    return None


def verify_grain(frame, tree, grain):
    expr = projection(tree, grain)
    if not isinstance(expr, exp.Column) or expr.name.lower() not in GRAIN_IDS:
        raise AnalyticsError("La granularité doit être un identifiant d'entité réel sélectionné par SQL.")
    values = column(frame, grain)
    if values.isna().any() or values.duplicated().any() or (values.astype(str).str.strip() == "").any():
        raise AnalyticsError("Identifiant manquant ou répété : la granularité n'est pas unique.")
    if tree.args.get("limit") is not None:
        raise AnalyticsError("LIMIT explicite : aucune statistique descriptive de cohorte sur un sous-ensemble limité.")
    return expr.name.lower()


def numeric(series):
    non_null = series.dropna()
    if any(isinstance(v, (bool, np.bool_, list, dict, tuple)) for v in non_null):
        raise AnalyticsError("La colonne doit être numérique, pas booléenne ni structurée.")
    try:
        converted = pd.to_numeric(series, errors="raise").astype("float64")
    except (TypeError, ValueError, OverflowError):
        raise AnalyticsError("La colonne contient des valeurs non numériques.") from None
    return converted.where(np.isfinite(converted))


def _mandatory_terms(node):
    if isinstance(node, exp.Paren):
        yield from _mandatory_terms(node.this)
    elif isinstance(node, exp.And):
        yield from _mandatory_terms(node.this)
        yield from _mandatory_terms(node.expression)
    elif node is not None:
        yield node


def _fixed_literal(tree, name, table):
    where = tree.args.get("where")
    conditions = [where.this] if where is not None else []
    # INNER join predicates are mandatory for matched rows. Do not count LEFT
    # join predicates as a guaranteed constraint on the full output.
    conditions += [j.args.get("on") for j in (tree.args.get("joins") or [])
                   if j.args.get("side") not in ("LEFT", "RIGHT", "FULL")]
    matched = []
    for condition in conditions:
        for term in _mandatory_terms(condition):
            if not isinstance(term, exp.EQ):
                continue
            for a,b in ((term.this, term.expression),(term.expression,term.this)):
                if isinstance(a, exp.Column) and a.name.lower()==name and (a.table.lower()==table.lower()) and isinstance(b, exp.Literal) and b.is_string:
                    matched.append(b.this)
    return len(set(matched)) == 1


def measurement_unit(frame, tree, value_name, unit_name, valid_mask):
    """Require actual unit and a fixed clinical concept for projected numeric_value."""
    expr = projection(tree, value_name)
    if expr is None:
        raise AnalyticsError('La colonne analytique nécessite un alias SQL explicite.')
    # A count of non-null values is dimensionless even if its input is a measurement.
    if isinstance(expr, exp.Count):
        if unit_name:
            raise AnalyticsError("Un effectif ne porte pas d'unité de mesure.")
        return None
    sources = list(expr.find_all(exp.Column))
    measurements = [c for c in sources if c.name.lower() == "numeric_value"]
    if not measurements:
        if unit_name:
            raise AnalyticsError("Unité déclarée sans projection de mesure clinique identifiable.")
        return None
    # Keep the same physical unit: allow only a direct measurement or a simple
    # SQL aggregate, optionally rounded. No transformations or inferred conversions.
    root = expr.this if isinstance(expr, exp.Round) else expr
    root = root.this if isinstance(root, (exp.Avg, exp.Min, exp.Max, exp.Sum)) else root
    if not isinstance(root, exp.Column) or root.name.lower() != "numeric_value":
        raise AnalyticsError("Transformation de mesure non autorisée : sélectionner la valeur ou un agrégat direct, sans conversion implicite.")
    # Do not mix or combine numeric values from different source aliases.
    tables = {c.table.lower() for c in measurements}
    if len(tables) != 1:
        raise AnalyticsError("Plusieurs sources de mesures combinées dans la même variable.")
    table = next(iter(tables))
    # Unqualified measurement fields are accepted only for a single-table SELECT.
    if not table and len(list(tree.find_all(exp.Table))) != 1:
        raise AnalyticsError("Les colonnes de mesure doivent être qualifiées en présence de jointures.")
    if not (_fixed_literal(tree,"code",table) and _fixed_literal(tree,"code_system",table)):
        raise AnalyticsError("Une mesure doit être filtrée par un code clinique et un système uniques (égalités obligatoires).")
    unit_expr = projection(tree, unit_name)
    if not isinstance(unit_expr, exp.Column) or unit_expr.name.lower() != "unit_code" or unit_expr.table.lower() != table:
        raise AnalyticsError("Sélectionner le vrai unit_code de la mesure pour vérifier l'unité.")
    # UCUM fixed system avoids mixing equally named units in different coding schemes.
    if not _fixed_literal(tree,"unit_system",table):
        raise AnalyticsError("Filtrer également le système d'unité de la mesure.")
    units = column(frame,unit_name)[valid_mask]
    if units.isna().any() or (units.astype(str).str.strip()=="").any() or units.nunique()!=1:
        raise AnalyticsError("Unités absentes ou hétérogènes : calcul non fiable.")
    return str(units.iloc[0])


def ages(series, reference):
    try:
        ref=date.fromisoformat(reference)
        if ref.isoformat()!=reference:
            raise ValueError
    except ValueError:
        raise AnalyticsError("La date de référence doit être une date ISO valide YYYY-MM-DD.") from None
    output=[]
    future=0
    for value in series:
        if pd.isna(value):
            output.append(np.nan); continue
        try:
            born=date.fromisoformat(str(value))
        except (ValueError, TypeError):
            raise AnalyticsError("Date de naissance invalide dans le résultat.") from None
        if born>ref:
            output.append(np.nan); future+=1; continue
        output.append(ref.year-born.year-((ref.month,ref.day)<(born.month,born.day)))
    return pd.Series(output,index=series.index,dtype="float64"),future


def is_identifier(name, tree):
    expr=projection(tree,name)
    return (name.lower() in GRAIN_IDS or name.lower().endswith("_id")
            or isinstance(expr,exp.Column) and expr.name.lower() in GRAIN_IDS)
