import re
import unicodedata
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

import sqlglot
from sqlglot import exp
from backend.app.llm.temporal_context import parse_utc_period, display_utc_period

GROUPS = {
    "gender": "genre",
    "encounter_class": "type de prise en charge",
    "status": "statut",
    "clinical_status": "statut clinique",
    "verification_status": "statut de vérification",
    "code": "code",
    "category": "catégorie",
    "unit_code": "unité",
}

GENDERS = {
    "female": "féminin",
    "male": "masculin",
    "other": "autre",
    "unknown": "inconnu",
}

ENCOUNTER_CLASSES = {"AMB": "ambulatoire", "EMER": "urgences", "IMP": "hospitalisation",
                     "HH": "soins à domicile", "VR": "à distance"}

AGGREGATES = (exp.Count, exp.Avg, exp.Sum, exp.Min, exp.Max)

NOUNS = {
    "patients": "patients",
    "encounters": "rencontres",
    "conditions": "affections et constats",
    "observations": "observations",
    "organizations": "établissements",
    "observation_components": "composants d'observation",
}

IDS = {
    "patient_id": "patients",
    "encounter_id": "rencontres",
    "condition_id": "affections et constats",
    "observation_id": "observations",
    "organization_id": "établissements",
    "component_id": "composants d'observation",
}


def _root(item):
    return item.this if isinstance(item, exp.Alias) else item


def _number(value):
    if isinstance(value, bool) or value is None:
        raise ValueError("Non-numeric result")

    n = Decimal(str(value))

    if not n.is_finite():
        raise ValueError("Non-finite result")

    return str(value).replace(".", ",")


def _metric(tree, expr, alias):
    if isinstance(expr, exp.Count):
        arg = expr.this

        if isinstance(arg, exp.Distinct) and len(arg.expressions) == 1:
            col = arg.expressions[0]

            if isinstance(col, exp.Column) and col.name in IDS:
                return "nombre de " + IDS[col.name]

        tables = list(tree.find_all(exp.Table))

        if (
            isinstance(arg, exp.Star)
            and len(tables) == 1
            and not tree.args.get("joins")
        ):
            return "nombre de " + NOUNS.get(tables[0].name, "lignes")

        return "effectif"

    return alias.replace("_", " ")



def is_text_request(question):
    """Only standalone requests for reformulation; never swallow a new query."""
    normalized = unicodedata.normalize("NFKD", question.casefold())
    normalized = "".join(c for c in normalized if not unicodedata.combining(c))
    normalized = re.sub(r"[^a-z0-9]+", " ", normalized).strip()
    return normalized in {
        "texte", "un texte", "du texte", "en texte", "sous forme de texte",
        "genere du texte", "generer du texte", "donne moi un texte",
        "reformule", "reformule ta reponse", "resume", "resume le resultat",
        "resume les resultats", "explique le resultat", "explique les resultats",
        "je veux un texte", "je veux du texte",
    }


def _aggregate(item):
    while isinstance(item, (exp.Round, exp.Cast)):
        item = item.this
    return item


def _same_group(group, column, alias):
    if not group or len(group.expressions) != 1:
        return False
    g = group.expressions[0]
    return isinstance(g, exp.Column) and (
        g == column or (not g.table and g.name in {alias, column.name})
    )


def _measurement_facts(tree, items, cols, row):
    """One aggregate row with an actual selected UCUM unit, never inferred."""
    indices = [i for i, item in enumerate(items)
               if isinstance(item, exp.Column) and item.name == "unit_code"]
    if len(indices) != 1 or len(items) < 2:
        return []
    ui = indices[0]
    unit = row[ui]
    if not isinstance(unit, str) or not re.fullmatch(r"[A-Za-z0-9%./^{}\[\]()-]{1,30}", unit):
        return []
    if not _same_group(tree.args.get("group"), items[ui], cols[ui]):
        return []
    values = []
    for i, item in enumerate(items):
        if i == ui:
            continue
        agg = _aggregate(item)
        if not isinstance(agg, (exp.Min, exp.Max, exp.Avg, exp.Sum)):
            return []
        if not isinstance(agg.this, exp.Column) or agg.this.name != "numeric_value":
            return []
        if agg.this.table != items[ui].table:
            return []
        values.append((agg, row[i]))
    if not values or len(values) > 5 or any(v is None for _, v in values):
        return []
    if len({a.this.sql() for a, _ in values}) != 1:
        return []
    shown = "mmHg" if unit == "mm[Hg]" else unit
    mins = [v for a, v in values if isinstance(a, exp.Min)]
    maxs = [v for a, v in values if isinstance(a, exp.Max)]
    if len(values) == 2 and len(mins) == len(maxs) == 1:
        spread = Decimal(str(maxs[0])) - Decimal(str(mins[0]))
        if spread < 0 or not spread.is_finite():
            return []
        return [f"les valeurs vont de {_number(mins[0])} à {_number(maxs[0])} {shown}, "
                f"soit une amplitude de {_number(spread)} {shown}"]
    names = {exp.Min: "la valeur minimale", exp.Max: "la valeur maximale",
             exp.Avg: "la moyenne", exp.Sum: "la somme"}
    return [f"{names[type(a)]} est de {_number(v)} {shown}" for a, v in values]


def _ranked_facts(rows):
    """Rank returned count groups only; no claim about omitted categories."""
    if not rows:
        return []
    ranked = []
    for category, count in rows:
        category = "non renseigné" if category is None else str(category)
        if len(category) > 180 or any(c in category for c in "[]\r\n"):
            return []
        _number(count)
        n = Decimal(str(count))
        if n < 0 or n != n.to_integral_value():
            return []
        ranked.append((category, n))
    ranked.sort(key=lambda pair: (-pair[1], pair[0]))
    selected = ranked[:3]
    values = ", ".join(f"{category} ({_number(count)})" for category, count in selected)
    return [f"parmi les {len(rows)} catégories retournées, les effectifs les plus élevés sont {values}"]


def _partition_count_facts(tree, cat, agg, rows):
    """A total/share is valid only for exhaustive, disjoint groups of one table."""
    if not isinstance(agg, exp.Count) or any(
        tree.args.get(key)
        for key in ("joins", "limit", "offset", "having", "qualify", "distinct")
    ):
        return []
    tables = list(tree.find_all(exp.Table))
    if len(tables) != 1 or tables[0].db != "clinical":
        return []
    noun = NOUNS.get(tables[0].name)
    if not noun:
        return []
    arg = agg.this
    # A single table's primary key identifies a disjoint set of records.
    # COUNT(DISTINCT patient_id) on encounters, on the other hand, is NOT additive.
    primary = next((key for key, value in IDS.items() if value == noun), None)
    if isinstance(arg, exp.Distinct):
        if len(arg.expressions) != 1:
            return []
        arg = arg.expressions[0]
    if not (isinstance(arg, exp.Star) or (
        isinstance(arg, exp.Column) and arg.name == primary
    )):
        return []
    ranked = []
    for category, value in rows:
        label = "non renseigné" if category is None else str(category)
        if len(label) > 100 or any(c in label for c in "[]\r\n<>"):
            return []
        _number(value)
        count = Decimal(str(value))
        if count < 0 or count != count.to_integral_value():
            return []
        if cat.name == "gender":
            label = GENDERS.get(label, label)
        elif cat.name == "encounter_class":
            label = ENCOUNTER_CLASSES.get(label, label)
        ranked.append((label, count))
    if len({label for label, _ in ranked}) != len(ranked):
        return []
    ranked.sort(key=lambda pair: (-pair[1], pair[0]))
    total = sum((n for _, n in ranked), Decimal(0))
    if not total:
        return []
    scope = ("la base" if noun == "patients" and not tree.args.get("where")
             else "la population analysée" if noun == "patients" else "le périmètre analysé")
    facts = [f"{scope} compte {_number(total)} {noun}"]
    # Keep narratives bounded without claiming omitted groups do not exist.
    shown = ranked if len(ranked) <= 4 else ranked[:3]
    for i, (category, count) in enumerate(shown):
        share = (count * 100 / total).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
        leading = i == 0 and (len(ranked) == 1 or count > ranked[1][1])
        majority = leading and len(ranked) > 1 and count * 2 > total
        prefix = ("la catégorie majoritaire" if majority else
                  "la catégorie la plus représentée" if leading and len(ranked) > 1 else
                  "la catégorie")
        if cat.name == "gender" and noun == "patients":
            subject = f"le genre {category}"
            description = " est majoritaire avec " if majority else " regroupe "
            facts.append(f"{subject}{description}{_number(count)} patients, soit {_number(share)} %")
        else:
            facts.append(f"{prefix} « {category} » représente {_number(count)} {noun}, "
                         f"soit {_number(share)} %")
    if len(shown) < len(ranked):
        other = sum((n for _, n in ranked[len(shown):]), Decimal(0))
        facts.append(f"les {len(ranked)-len(shown)} autres catégories regroupent "
                     f"{_number(other)} {noun}")
    return facts


def _calendar_count_facts(tree, items, cols, rows):
    """Text for a count grouped by actual periods; no invented missing periods."""
    if len(items) != 2 or not isinstance(items[1], exp.Count):
        return []
    period = items[0]
    group = tree.args.get("group")
    if not group or len(group.expressions) != 1:
        return []
    grouped = group.expressions[0]
    if grouped != period and not (
        isinstance(grouped, exp.Column) and not grouped.table and grouped.name == cols[0]
    ):
        return []
    if isinstance(period, exp.TimestampTrunc):
        parsed = lambda v: parse_utc_period(v)
        label = display_utc_period
    elif isinstance(period, exp.Extract) and period.this.name.upper() == "YEAR":
        def parsed(v):
            d = Decimal(str(v))
            if not d.is_finite() or d != d.to_integral_value():
                raise ValueError("Invalid calendar year")
            return int(d)
        label = str
    else:
        return []
    ordered = []
    for period_value, count in rows:
        if period_value is None:
            # Undated rows are not a calendar period.
            continue
        n = Decimal(str(count))
        if not n.is_finite() or n < 0 or n != n.to_integral_value():
            return []
        ordered.append((parsed(period_value), n))
    if not ordered or len({p for p, _ in ordered}) != len(ordered):
        return []
    ordered.sort(key=lambda pair: pair[0])
    metric = _metric(tree, items[1], cols[1])
    first, last = ordered[0], ordered[-1]
    if len(ordered) == 1:
        return [f"pour la période {label(first[0])}, {metric} : {_number(first[1])}"]
    peak = max(ordered, key=lambda pair: pair[1])
    delta = last[1] - first[1]
    change = (f"une hausse de {_number(delta)}" if delta > 0 else
              f"une baisse de {_number(-delta)}" if delta < 0 else "aucun écart")
    return [f"sur les {len(ordered)} périodes renseignées retournées, {metric} : "
            f"{_number(first[1])} en {label(first[0])} et {_number(last[1])} en {label(last[0])} ; "
            f"{change} entre ces deux périodes ; "
            f"le maximum observé est de {_number(peak[1])} en {label(peak[0])}"]


def local_result_answer(result):
    """Safe text when the result has no approved aggregate facts."""
    rows = result.get("rows", [])
    if not rows:
        return "Aucun résultat ne correspond aux critères."
    n = len(rows)
    if result.get("truncated"):
        return f"La recherche a retourné {n} lignes dans la limite autorisée. Le résultat est partiel."
    if n == 1:
        return "Une ligne correspond aux critères de recherche."
    return f"{n} lignes correspondent aux critères de recherche."


def build_facts(result, analytics):
    if result.get("outcome") != "executed" or result.get("truncated"):
        return []

    # Statistiques déjà calculées localement.
    if analytics.get("statistics") and analytics.get("summary"):
        if analytics.get("status") in {"completed", "partial"}:
            return [analytics["summary"].rstrip(".")]
        return []

    if (result.get("statistics") or {}).get("method", "none") != "none":
        return []

    rows = result.get("rows", [])
    cols = result.get("columns", [])

    if (
        not rows
        or any(len(r) != len(cols) for r in rows)
    ):
        return []

    try:
        tree = sqlglot.parse_one(
            result.get("generated_sql") or result["sql"],
            read="postgres",
        )

        if not isinstance(tree, exp.Select):
            return []

        if len(tree.expressions) != len(cols):
            return []

        items = [_root(p) for p in tree.expressions]

        # A scalar measurement or interval can include its actual unit.
        if len(rows) == 1:
            measurement = _measurement_facts(tree, items, cols, rows[0])
            if measurement:
                return measurement

        temporal = _calendar_count_facts(tree, items, cols, rows)
        if temporal:
            return temporal

        # Cas 1 : agrégat scalaire.
        if len(cols) == 1 and len(rows) == 1 and not tree.args.get("group"):
            expr = (
                items[0].this
                if isinstance(items[0], exp.Round)
                else items[0]
            )

            if isinstance(expr, AGGREGATES):
                metric = _metric(tree, expr, cols[0])
                value = _number(rows[0][0])

                if metric.startswith("nombre de "):
                    return [f"le {metric} est de {value}"]

                return [f"{metric} : {value}"]

        # Cas 2 : comparaison entre catégories.
        group = tree.args.get("group")

        if len(cols) != 2 or not group or len(group.expressions) != 1:
            return []

        cat, agg = items

        if isinstance(agg, exp.Round):
            agg = agg.this

        if not isinstance(cat, exp.Column) or not isinstance(agg, AGGREGATES):
            return []
        if not _same_group(group, cat, cols[0]):
            return []

        # Synthea condition descriptions are controlled code labels, not raw notes.
        # Never use individual identifiers or arbitrary free-text columns.
        tables = list(tree.find_all(exp.Table))
        description = (cat.name == "description" and len(tables) == 1
                       and tables[0].db == "clinical" and tables[0].name == "conditions")
        if description or cat.name in GROUPS:
            partition = _partition_count_facts(tree, cat, agg, rows)
            if partition:
                return partition
        if (description or len(rows) > 6):
            if (description or cat.name in GROUPS) and isinstance(agg, exp.Count):
                return _ranked_facts(rows)
            return []
        if cat.name not in GROUPS:
            return []

        metric = _metric(tree, agg, cols[1])
        facts = []

        for row in rows:
            category = str(row[0]) if row[0] is not None else "non renseigné"

            if len(category) > 60 or any(c in category for c in "[]\r\n"):
                return []

            if cat.name == "gender":
                category = GENDERS.get(category, category)
            elif cat.name == "encounter_class":
                category = ENCOUNTER_CLASSES.get(category, category)

            value = _number(row[1])

            if cat.name == "gender" and metric == "nombre de patients":
                facts.append(f"{value} patients de genre {category}")
            elif cat.name == "encounter_class" and metric == "nombre de rencontres":
                facts.append(f"{category} : {value}")
            else:
                facts.append(
                    f"{GROUPS[cat.name]} {category} : {metric} {value}"
                )

        return facts

    except (ValueError, InvalidOperation, KeyError, sqlglot.errors.ParseError):
        return []


_PREFIXES = (
    "",
    "Dans les données analysées : ",
    "Les résultats montrent : ",
    "Voici les résultats : ",
)

_PATTERN = r"(?:" + "|".join(re.escape(p) for p in _PREFIXES) + r")"
_PATTERN += r"\[\[[A-F]\]\](?:(?: ; | et |, |\. )\[\[[A-F]\]\])*\."


def render_facts(template, facts):
    tokens = {
        f"[[{chr(65+i)}]]": fact
        for i, fact in enumerate(facts)
    }

    if not re.fullmatch(_PATTERN, template):
        raise ValueError("Invalid grounded narrative")

    if any(template.count(k) != 1 for k in tokens):
        raise ValueError("Missing or duplicated marker")

    if set(re.findall(r"\[\[[A-F]\]\]", template)) != set(tokens):
        raise ValueError("Unknown narrative marker")

    return _insert_facts(template, tokens)


def render_flexible_facts(template, facts):
    """Validate factual placeholders/numbers before a separate semantic review."""
    if not facts or len(facts) > 6 or not 1 <= len(template) <= 700:
        raise ValueError("Invalid narrative length")
    tokens = {f"[[{chr(65+i)}]]": fact for i, fact in enumerate(facts)}
    if any(template.count(k) != 1 for k in tokens):
        raise ValueError("Missing or duplicated fact")
    if set(re.findall(r"\[\[[A-F]\]\]", template)) != set(tokens):
        raise ValueError("Unknown fact marker")
    remaining = re.sub(r"\[\[[A-F]\]\]", "", template)
    if (any(c.isnumeric() for c in remaining)
            or any(c in remaining for c in "[]<>*#`{}")
            or not template.endswith((".", "!", "?"))
            or any(ord(c) < 32 and c not in "\n\t" for c in remaining)):
        raise ValueError("Unexpected text outside factual markers")
    return _insert_facts(template, tokens)


def _insert_facts(template, tokens):
    def replace(match):
        fact = tokens[match.group()]
        before = template[:match.start()].rstrip()
        return fact[0].upper() + fact[1:] if not before or before.endswith((".", "!", "?")) else fact
    text = re.sub(r"\[\[[A-F]\]\]", replace, template)
    return text[0].upper() + text[1:]


def fallback_facts(facts):
    # Keep the fallback readable even when Gemini or the reviewer is unavailable.
    return ". ".join(f[0].upper() + f[1:].rstrip(".") for f in facts) + "."
