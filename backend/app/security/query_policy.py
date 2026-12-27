"""Second-level structural limits for model-generated SQL."""
from sqlglot import exp

MAX_AST_NODES = 400
MAX_JOINS = 3
SYSTEM_COLUMNS = frozenset({"ctid", "tableoid", "xmin", "xmax", "cmin", "cmax"})


def _and_terms(node):
    if isinstance(node, exp.Paren):
        yield from _and_terms(node.this)
    elif isinstance(node, exp.And):
        yield from _and_terms(node.this)
        yield from _and_terms(node.expression)
    else:
        yield node


def check_structure(tree):
    """Return an error message or None. No database or LLM access.

    A JOIN must have a mandatory, qualified column equality connecting its
    new table to a previously introduced table. It is not a proof of a valid
    foreign key or of a bounded execution cost.
    """
    if sum(1 for _ in tree.walk()) > MAX_AST_NODES:
        return "SQL expression too complex"
    for col in tree.find_all(exp.Column):
        if col.name.lower() in SYSTEM_COLUMNS:
            return "System columns are forbidden"
        if col.catalog or col.db not in ("", "clinical"):
            return "Invalid column qualification"
    joins = tree.args.get("joins") or []
    if len(joins) > MAX_JOINS:
        return "Too many joins"
    if not joins:
        return None
    from_expr = tree.args.get("from_") or tree.args.get("from")
    if not isinstance(from_expr.this if from_expr else None, exp.Table):
        return "JOIN requires a base clinical table"
    seen = {from_expr.this.alias_or_name.lower()}
    for join in joins:
        if not isinstance(join.this, exp.Table):
            return "JOIN requires a clinical table"
        new = join.this.alias_or_name.lower()
        if new in seen:
            return "Duplicate table alias"
        connected = False
        for term in _and_terms(join.args.get("on")):
            if not isinstance(term, exp.EQ):
                continue
            left, right = term.this, term.expression
            if isinstance(left, exp.Column) and isinstance(right, exp.Column):
                a, b = left.table.lower(), right.table.lower()
                if (a == new and b in seen) or (b == new and a in seen):
                    connected = True
                    break
        if not connected:
            return "JOIN requires a qualified column equality between tables"
        seen.add(new)
    return None
