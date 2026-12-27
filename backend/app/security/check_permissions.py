"""Audit effective PostgreSQL privileges with fixed catalog queries, no writes."""
from dataclasses import dataclass
from backend.app.config import ALLOWED_TABLES

EXPECTED = {("clinical", table) for table in ALLOWED_TABLES} | {("knowledge", "documents")}


@dataclass(frozen=True)
class Check:
    name: str
    passed: bool


def audit_permissions(engine):
    checks = []
    def check(name, condition):
        checks.append(Check(name, bool(condition)))

    # Inspect the actual session defaults, without read_connection's SET overrides.
    # All statements below are fixed SELECTs/SHOWs, never model-generated.
    with engine.connect() as conn:
        identity = conn.exec_driver_sql("SELECT current_user, session_user, current_database()").one()
        check("reader identity", tuple(identity) == ("clinanalytics_reader", "clinanalytics_reader", "clinanalytics"))
        role = conn.exec_driver_sql("""
            SELECT rolcanlogin, rolsuper, rolcreatedb, rolcreaterole, rolreplication, rolbypassrls
            FROM pg_catalog.pg_roles WHERE rolname = current_user
        """).one()
        check("minimal role attributes", tuple(role) == (True, False, False, False, False, False))
        memberships = conn.exec_driver_sql("""
            SELECT count(*) FROM pg_catalog.pg_roles
            WHERE rolname <> current_user AND pg_catalog.pg_has_role(current_user, oid, 'MEMBER')
        """).scalar_one()
        check("no other role membership", memberships == 0)
        check("default transaction read only", conn.exec_driver_sql("SHOW default_transaction_read_only").scalar_one() == "on")
        check("current transaction read only", conn.exec_driver_sql("SHOW transaction_read_only").scalar_one() == "on")
        settings = dict(conn.exec_driver_sql("""
            SELECT name, setting::integer FROM pg_catalog.pg_settings
            WHERE name IN ('statement_timeout', 'lock_timeout')
        """).all())
        check("statement timeout <= 10 s", 0 < settings.get("statement_timeout", 0) <= 10000)
        check("lock timeout <= 3 s", 0 < settings.get("lock_timeout", 0) <= 3000)
        database = conn.exec_driver_sql("""
            SELECT pg_catalog.has_database_privilege(current_user, current_database(), 'CONNECT'),
                   pg_catalog.has_database_privilege(current_user, current_database(), 'CREATE,TEMP')
        """).one()
        check("database connect only", tuple(database) == (True, False))
        creatable = conn.exec_driver_sql("""
            SELECT count(*) FROM pg_catalog.pg_namespace
            WHERE pg_catalog.has_schema_privilege(current_user, oid, 'CREATE')
        """).scalar_one()
        check("cannot create in any schema", creatable == 0)
        for schema in ("clinical", "knowledge", "public"):
            usage = conn.exec_driver_sql(
                "SELECT pg_catalog.has_schema_privilege(current_user, %s, 'USAGE')",
                (schema,)
            ).scalar_one()
            check(f"{schema} schema usage", usage)

        rows = conn.exec_driver_sql("""
            SELECT n.nspname, c.relname,
                   pg_catalog.has_table_privilege(current_user, c.oid, 'SELECT'),
                   pg_catalog.has_any_column_privilege(current_user, c.oid, 'SELECT'),
                   pg_catalog.has_table_privilege(current_user, c.oid,
                     'INSERT,UPDATE,DELETE,TRUNCATE,TRIGGER,REFERENCES,SELECT WITH GRANT OPTION'),
                   pg_catalog.has_any_column_privilege(current_user, c.oid,
                     'INSERT,UPDATE,REFERENCES,SELECT WITH GRANT OPTION')
            FROM pg_catalog.pg_class c
            JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
            WHERE c.relkind IN ('r','p','v','m','f')
              AND pg_catalog.left(n.nspname, 3) <> 'pg_'
              AND n.nspname <> 'information_schema'
        """).all()
        entries = {(r[0], r[1]): tuple(r[2:]) for r in rows}
        for name in sorted(EXPECTED):
            check(f"{'.'.join(name)} read only", entries.get(name) == (True, True, False, False))
        check("no read or write on other application relations",
              not any(any(perms) for name, perms in entries.items() if name not in EXPECTED))
        sequences = conn.exec_driver_sql("""
            SELECT count(*) FROM pg_catalog.pg_class c
            JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
            WHERE c.relkind = 'S' AND pg_catalog.left(n.nspname, 3) <> 'pg_'
              AND pg_catalog.has_sequence_privilege(current_user, c.oid, 'USAGE,SELECT,UPDATE')
        """).scalar_one()
        check("no access to application sequences", sequences == 0)
    return checks


class PermissionsAuditError(RuntimeError):
    pass


def require_secure_permissions(engine):
    failed = [c.name for c in audit_permissions(engine) if not c.passed]
    if failed:
        raise PermissionsAuditError("Audit PostgreSQL failed: " + "; ".join(failed))
        

def main():
    from backend.app.database.connection import get_engine
    engine = get_engine()
    try:
        checks = audit_permissions(engine)
        for c in checks:
            print(f"{'PASS' if c.passed else 'FAIL'} {c.name}")
        failed = sum(not c.passed for c in checks)
        print(f"{len(checks)-failed}/{len(checks)} security checks passed")
        if failed:
            raise SystemExit(1)
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
