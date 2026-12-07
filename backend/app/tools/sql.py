from backend.app.config import MAX_ROWS
from backend.app.database.connection import read_connection
from backend.app.security.sql_validator import validate_sql

def execute_query(engine, sql: str) -> dict:
    # Never execute the original model string. Execute the validated/normalized SQL.
    checked = validate_sql(sql)
    with read_connection(engine) as conn:
        result = conn.exec_driver_sql(checked, execution_options={"no_parameters": True})
        columns = list(result.keys())
        records = result.fetchmany(MAX_ROWS + 1)
        return {'sql': checked, 'columns': columns,
                'rows': [list(row) for row in records[:MAX_ROWS]],
                'truncated': len(records) > MAX_ROWS}
