from contextlib import contextmanager
import os
from sqlalchemy import create_engine, URL
from backend.app.config import required

def get_engine():
    username = required('POSTGRES_READONLY_USER')
    if username != 'clinanalytics_reader':
        raise RuntimeError('Backend must use clinanalytics_reader, never the ETL admin')
    url = URL.create('postgresql+psycopg', username=username,
        password=required('POSTGRES_READONLY_PASSWORD'),
        host=os.getenv('POSTGRES_HOST', '127.0.0.1'),
        port=int(required('POSTGRES_PORT')), database=required('POSTGRES_DB'))
    return create_engine(url, pool_pre_ping=True, hide_parameters=True,
                         connect_args={'connect_timeout': 5})

@contextmanager
def read_connection(engine):
    with engine.connect() as conn:
        # Fixed trusted SQL, not model-generated instructions.
        conn.exec_driver_sql('SET TRANSACTION READ ONLY')
        conn.exec_driver_sql("SET LOCAL statement_timeout = '10s'")
        conn.exec_driver_sql("SET LOCAL lock_timeout = '3s'")
        conn.exec_driver_sql('SET LOCAL search_path = pg_catalog, clinical')
        conn.exec_driver_sql("SET LOCAL TIME ZONE 'UTC'")
        try:
            yield conn
        finally:
            conn.rollback()
