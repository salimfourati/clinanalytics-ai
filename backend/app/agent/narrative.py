import re
from decimal import Decimal, InvalidOperation

import sqlglot
from sqlglot import exp

GROUPS = {
    "gender": "genre",
    "encounter_class": "type de rencontre",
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

AGGREGATES = (exp.Count, exp.Avg, exp.Sum, exp.Min, exp.Max)

NOUNS = {
    "patients": "patients",
    "encounters": "rencontres",
    "conditions": "affections",
    "observations": "observations",
    "organizations": "établissements",
    "observation_components": "composants d'observation",
}

IDS = {
    "patient_id": "patients",
    "encounter_id": "rencontres",
    "condition_id": "affections",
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
        or len(rows) > 6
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

        if (
            not isinstance(cat, exp.Column)
            or cat.name not in GROUPS
            or not isinstance(agg, AGGREGATES)
        ):
            return []

        g = group.expressions[0]

        if (
            not isinstance(g, exp.Column)
            or (g != cat and (g.table or g.name != cols[0]))
        ):
            return []

        metric = _metric(tree, agg, cols[1])
        facts = []

        for row in rows:
            category = str(row[0]) if row[0] is not None else "non renseigné"

            if len(category) > 60 or any(c in category for c in "[]\r\n"):
                return []

            if cat.name == "gender":
                category = GENDERS.get(category, category)

            value = _number(row[1])

            if cat.name == "gender" and metric == "nombre de patients":
                facts.append(f"{value} patients de genre {category}")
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

    rendered = re.sub(
        r"\[\[[A-F]\]\]",
        lambda m: tokens[m.group()],
        template,
    )

    return rendered[0].upper() + rendered[1:]


def fallback_facts(facts):
    sentence = " ; ".join(facts) + "."
    return sentence[0].upper() + sentence[1:]