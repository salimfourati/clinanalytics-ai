from sqlalchemy import inspect
from backend.app.config import ALLOWED_TABLES
from backend.app.database.connection import read_connection

def describe_schema(engine) -> str:
    lines = []
    with read_connection(engine) as conn:
        inspector = inspect(conn)
        available = set(inspector.get_table_names(schema='clinical'))
        if not ALLOWED_TABLES <= available:
            raise RuntimeError('Missing clinical tables; finish Phase 1')
        for table in sorted(ALLOWED_TABLES):
            cols = inspector.get_columns(table, schema='clinical')
            lines.append(f'Table clinical.{table}:')
            for col in cols:
                nullable = 'NULL' if col['nullable'] else 'NOT NULL'
                lines.append(f"  {col['name']} {col['type']} {nullable}")
            pk = inspector.get_pk_constraint(table, schema='clinical')
            lines.append('  PK: ' + ', '.join(pk['constrained_columns']))
            for fk in inspector.get_foreign_keys(table, schema='clinical'):
                lines.append('  FK: (' + ', '.join(fk['constrained_columns']) + ') -> '
                    + (fk.get('referred_schema') or 'clinical') + '.' + fk['referred_table']
                    + '(' + ', '.join(fk['referred_columns']) + ')')
    return '\n'.join(lines)
