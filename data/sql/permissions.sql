BEGIN;

-- 1. Create the read-only role if it does not exist

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_roles
        WHERE rolname = 'clinanalytics_reader'
    ) THEN
        CREATE ROLE clinanalytics_reader
            LOGIN
            NOSUPERUSER
            NOCREATEDB
            NOCREATEROLE
            NOREPLICATION
            NOBYPASSRLS;
    END IF;
END
$$;


-- 2. Allow connection to the database

GRANT CONNECT ON DATABASE clinanalytics
TO clinanalytics_reader;


-- 3. Allow access to the clinical schema

GRANT USAGE ON SCHEMA clinical
TO clinanalytics_reader;


-- 4. Allow reading the six clinical tables

GRANT SELECT ON
    clinical.patients,
    clinical.organizations,
    clinical.encounters,
    clinical.conditions,
    clinical.observations,
    clinical.observation_components
TO clinanalytics_reader;


-- 5. Additional safety settings

ALTER ROLE clinanalytics_reader
IN DATABASE clinanalytics
SET default_transaction_read_only = on;

ALTER ROLE clinanalytics_reader
IN DATABASE clinanalytics
SET statement_timeout = '10s';

ALTER ROLE clinanalytics_reader
IN DATABASE clinanalytics
SET lock_timeout = '3s';

ALTER ROLE clinanalytics_reader
IN DATABASE clinanalytics
SET search_path = pg_catalog, clinical;

COMMIT;