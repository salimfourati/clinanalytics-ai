import sqlglot
from sqlglot import exp
from backend.app.config import ALLOWED_TABLES, MAX_ROWS, MAX_SQL_LENGTH
from backend.app.security.query_policy import check_structure

class UnsafeSQL(ValueError):
    pass

# Fail closed: only a deliberately small SELECT grammar is supported in Phase 2.
ALLOWED_NODES = frozenset({
    'Select', 'From', 'Table', 'TableAlias', 'Identifier', 'Column', 'Alias',
    'Star', 'Literal', 'Null', 'Boolean', 'Distinct', 'Where', 'Group', 'Having',
    'Order', 'Ordered', 'Limit', 'Join', 'Paren', 'And', 'Or', 'Not',
    'EQ', 'NEQ', 'GT', 'GTE', 'LT', 'LTE', 'Is', 'In', 'Between', 'Like', 'ILike',
    'Add', 'Sub', 'Mul', 'Div', 'Mod', 'Neg',
    'Count', 'Avg', 'Sum', 'Min', 'Max', 'Round', 'Coalesce', 'Case', 'If',
    'Extract', 'TimestampTrunc', 'Var',
})
SELECT_ARGS = {'expressions', 'from', 'from_', 'joins', 'where', 'group',
               'having', 'order', 'limit', 'distinct'}

# Exact temporal columns in the six clinical tables of schema.sql.
TEMPORAL_COLUMNS = {
    "patients": {"birth_date", "deceased_at"},
    "encounters": {"start_at", "end_at"},
    "conditions": {"onset_at", "abatement_at", "recorded_at"},
    "observations": {"observed_at", "issued_at"},
}
TRUNC_UNITS = {"YEAR", "QUARTER", "MONTH", "WEEK", "DAY", "HOUR"}
EXTRACT_UNITS = TRUNC_UNITS | {"DOW", "ISODOW"}


def _calendar_unit(node):
    if isinstance(node, exp.Var) or (isinstance(node, exp.Literal) and node.is_string):
        return node.name.upper()
    return ""


def _check_temporal(node, tables):
    """Only direct vetted date/time columns and constant calendar units."""
    if isinstance(node, exp.Extract):
        unit, column = node.this, node.expression
        keys, allowed = {"this", "expression"}, EXTRACT_UNITS
    else:
        unit, column = node.args.get("unit"), node.this
        keys, allowed = {"this", "unit"}, TRUNC_UNITS
    if any(v for k, v in node.args.items() if k not in keys):
        raise UnsafeSQL("Unsupported temporal function option")
    part = _calendar_unit(unit)
    if part not in allowed or not isinstance(column, exp.Column):
        raise UnsafeSQL("Only supported calendar units and direct date/time columns are allowed")
    candidates = [
        t for t in tables
        if (not column.table or t.alias_or_name.lower() == column.table.lower())
        and column.name.lower() in TEMPORAL_COLUMNS.get(t.name.lower(), set())
    ]
    if len(candidates) != 1:
        raise UnsafeSQL("Temporal function requires a real, unambiguous clinical date/time column")
    if column.name.lower() == "birth_date" and part == "HOUR":
        raise UnsafeSQL("Hour is not meaningful for a birth date")


def validate_sql(query: str, max_rows: int = MAX_ROWS) -> str:
    if not isinstance(query, str) or not query.strip() or len(query) > MAX_SQL_LENGTH:
        raise UnsafeSQL('Empty or oversized SQL')
    if type(max_rows) is not int or not 1 <= max_rows <= MAX_ROWS:
        raise UnsafeSQL('Invalid row cap')
    try:
        statements = sqlglot.parse(query, read='postgres')
    except Exception as exc:
        raise UnsafeSQL('SQL parse failed') from exc
    if len(statements) != 1 or not isinstance(statements[0], exp.Select):
        raise UnsafeSQL('Exactly one SELECT is required')
    tree = statements[0]
    if any(value for key, value in tree.args.items() if key not in SELECT_ARGS):
        raise UnsafeSQL('Unsupported SELECT clause')
    tables = list(tree.find_all(exp.Table))
    if not tables:
        raise UnsafeSQL('A clinical table is required')
    for node in tree.walk():
        if type(node).__name__ not in ALLOWED_NODES:
            raise UnsafeSQL(f'Unsupported SQL construct: {type(node).__name__}')
        if node.comments:
            raise UnsafeSQL('SQL comments are not allowed')
        if isinstance(node, exp.Select) and node is not tree:
            raise UnsafeSQL('Subqueries are not supported')
        if isinstance(node, exp.Table):
            if (not isinstance(node.this, exp.Identifier)
                or node.db != 'clinical' or node.catalog
                or node.name not in ALLOWED_TABLES):
                raise UnsafeSQL('Only explicitly qualified clinical tables are allowed')
            if any(value for key, value in node.args.items()
                   if key not in {'this', 'db', 'catalog', 'alias'}):
                raise UnsafeSQL('Unsupported table option')
        if isinstance(node, (exp.Extract, exp.TimestampTrunc)):
            _check_temporal(node, tables)
        if isinstance(node, exp.Var):
            parent = node.parent
            if not (
                (isinstance(parent, exp.Extract) and parent.this is node)
                or (isinstance(parent, exp.TimestampTrunc) and parent.args.get("unit") is node)
            ):
                raise UnsafeSQL("Bare SQL variable is forbidden")
        if isinstance(node, exp.Star) and not isinstance(node.parent, exp.Count):
            raise UnsafeSQL('Wildcard projection is forbidden')
        if isinstance(node, exp.Join):
            if (node.args.get('method') or node.args.get('using')
                or node.args.get('side') not in (None, '', 'LEFT')
                or node.args.get('kind') not in (None, '', 'INNER', 'OUTER')
                or not node.args.get('on')):
                raise UnsafeSQL('Only INNER/LEFT JOIN ON is supported')
    structural_error = check_structure(tree)
    if structural_error:
        raise UnsafeSQL(structural_error)
    limit = tree.args.get('limit')
    cap = max_rows + 1  # extra row indicates truncation
    if limit is not None:
        expression = limit.expression
        if not isinstance(expression, exp.Literal) or not expression.is_int:
            raise UnsafeSQL('LIMIT must be a nonnegative integer literal')
        cap = min(cap, int(expression.this))
        if cap < 0:
            raise UnsafeSQL('Negative LIMIT')
    return tree.limit(cap, copy=False).sql(dialect='postgres')
