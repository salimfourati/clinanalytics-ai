from backend.app.database.connection import get_engine, read_connection
from backend.app.database.introspection import describe_schema
from backend.app.config import ALLOWED_TABLES
from sqlalchemy.exc import DBAPIError

def main():
    engine = get_engine()
    try:
        with read_connection(engine) as conn:
            identity = conn.exec_driver_sql('SELECT current_user, current_database()').one()
            print('Identity:', tuple(identity))
            assert identity[0] == 'clinanalytics_reader'
            assert conn.exec_driver_sql('SHOW transaction_read_only').scalar() == 'on'
            assert not conn.exec_driver_sql("SELECT has_database_privilege(current_user, current_database(), 'TEMP')").scalar()
            for schema in ('clinical', 'knowledge', 'app', 'public'):
                assert not conn.exec_driver_sql("SELECT has_schema_privilege(current_user, %s, 'CREATE')", (schema,)).scalar(), schema
            print('Patients:', conn.exec_driver_sql('SELECT COUNT(*) FROM clinical.patients').scalar())
            for table in sorted(ALLOWED_TABLES):
                name = f'clinical.{table}'
                p = conn.exec_driver_sql("""SELECT
                    has_table_privilege(current_user, %s, 'SELECT'),
                    has_table_privilege(current_user, %s, 'INSERT'),
                    has_table_privilege(current_user, %s, 'UPDATE'),
                    has_table_privilege(current_user, %s, 'DELETE'),
                    has_table_privilege(current_user, %s, 'TRUNCATE')""", (name,)*5).one()
                assert tuple(p) == (True, False, False, False, False), name
                print(name, tuple(p))
        try:
            with read_connection(engine) as conn:
                conn.exec_driver_sql("UPDATE clinical.patients SET gender='test' WHERE FALSE")
        except DBAPIError as exc:
            state = getattr(exc.orig, 'sqlstate', None)
            assert state in {'25006', '42501'}, state
            print('Write rejected:', state)
        else:
            raise AssertionError('Write was not rejected')
        print(describe_schema(engine))
        print('Database validation: SUCCESS')
    finally:
        engine.dispose()
if __name__ == '__main__':
    main()
