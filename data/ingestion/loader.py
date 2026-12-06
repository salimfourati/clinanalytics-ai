import os
from pathlib import Path

import psycopg
from psycopg import sql
from psycopg.types.json import Jsonb
from dotenv import load_dotenv


ROOT_DIR = Path(__file__).resolve().parents[2]

BATCH_SIZE = 1000

CONFLICT_KEYS = {
    "patients": ("patient_id",),
    "organizations": ("organization_id",),
    "encounters": ("encounter_id",),
    "conditions": ("condition_id",),
    "observations": ("observation_id",),
    "observation_components": (
        "observation_id",
        "component_index"
    )
}

JSON_COLUMNS = {
    "code_codings",
    "reason_codes",
    "value_raw"
}


# =====================================================
# 1. DATABASE CONNECTION
# =====================================================

def connect_db():

    load_dotenv(ROOT_DIR / ".env")

    return psycopg.connect(
        host="127.0.0.1",
        port=int(os.environ["POSTGRES_PORT"]),
        dbname=os.environ["POSTGRES_DB"],
        user=os.environ["POSTGRES_USER"],
        password=os.environ["POSTGRES_PASSWORD"],
        connect_timeout=10
    )


# =====================================================
# 2. ADAPT PYTHON VALUES TO POSTGRESQL
# =====================================================

def adapt_value(column: str, value):

    if column in JSON_COLUMNS and value is not None:

        return Jsonb(value)

    return value


# =====================================================
# 3. BUILD PARAMETERIZED UPSERT QUERY
# =====================================================

def build_upsert_query(
    table: str,
    columns: list[str]
):

    if table not in CONFLICT_KEYS:
        raise ValueError(f"Unknown table: {table}")

    conflict_keys = CONFLICT_KEYS[table]

    update_columns = [
        column
        for column in columns
        if column not in conflict_keys
    ]

    query = sql.SQL("""
        INSERT INTO {} ({})
        VALUES ({})
        ON CONFLICT ({})
        DO UPDATE SET {}
    """).format(

        sql.Identifier("clinical", table),

        sql.SQL(", ").join(
            sql.Identifier(column)
            for column in columns
        ),

        sql.SQL(", ").join(
            sql.Placeholder()
            for _ in columns
        ),

        sql.SQL(", ").join(
            sql.Identifier(column)
            for column in conflict_keys
        ),

        sql.SQL(", ").join(

            sql.SQL("{} = EXCLUDED.{}").format(
                sql.Identifier(column),
                sql.Identifier(column)
            )

            for column in update_columns
        )
    )

    return query


# =====================================================
# 4. LOAD RECORDS INTO ONE TABLE
# =====================================================

def load_table(
    connection,
    table: str,
    rows: list[dict],
    batch_size: int = BATCH_SIZE
) -> int:

    if not rows:
        return 0

    if batch_size <= 0:
        raise ValueError("Invalid batch size")

    columns = list(rows[0].keys())

    query = build_upsert_query(
        table,
        columns
    )

    with connection.cursor() as cursor:

        for start in range(
            0,
            len(rows),
            batch_size
        ):

            batch = rows[
                start:start + batch_size
            ]

            parameters = []

            for row in batch:

                if set(row) != set(columns):
                    raise ValueError(
                        f"Inconsistent columns in {table}"
                    )

                parameters.append(

                    tuple(
                        adapt_value(
                            column,
                            row[column]
                        )
                        for column in columns
                    )
                )

            cursor.executemany(
                query,
                parameters
            )

    return len(rows)


# =====================================================
# 5. LOAD AN ENTIRE MAPPED BUNDLE
# =====================================================

def load_bundle(
    connection,
    rows: dict
) -> dict:

    counts = {}

    for table in CONFLICT_KEYS:

        counts[table] = load_table(
            connection,
            table,
            rows[table]
        )

    return counts


# =====================================================
# 6. COUNT DATABASE RECORDS
# =====================================================

def count_database_rows(connection) -> dict:

    counts = {}

    with connection.cursor() as cursor:

        for table in CONFLICT_KEYS:

            query = sql.SQL(
                "SELECT COUNT(*) FROM {}"
            ).format(
                sql.Identifier("clinical", table)
            )

            cursor.execute(query)

            counts[table] = cursor.fetchone()[0]

    return counts