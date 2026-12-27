-- ONLY for the dedicated local ClinAnalytics database.
-- Run as clinanalytics_admin after initial permissions.sql and knowledge_schema.sql.
-- PUBLIC applies to all roles: TEMP and CREATE changes affect this database.
BEGIN;
ALTER ROLE clinanalytics_reader NOSUPERUSER NOCREATEROLE NOCREATEDB NOREPLICATION NOBYPASSRLS;
REVOKE TEMPORARY, CREATE ON DATABASE clinanalytics FROM PUBLIC, clinanalytics_reader;
REVOKE CREATE ON SCHEMA clinical, knowledge, app, public FROM PUBLIC, clinanalytics_reader;
GRANT CONNECT ON DATABASE clinanalytics TO clinanalytics_reader;
GRANT USAGE ON SCHEMA clinical, knowledge, public TO clinanalytics_reader;
-- Explicitly discard overly broad direct table grants, then restore only the required SELECTs.
REVOKE ALL ON ALL TABLES IN SCHEMA clinical, knowledge, app FROM clinanalytics_reader;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA clinical, knowledge, app FROM clinanalytics_reader;
GRANT SELECT ON clinical.patients, clinical.organizations, clinical.encounters,
    clinical.conditions, clinical.observations, clinical.observation_components,
    knowledge.documents TO clinanalytics_reader;
ALTER ROLE clinanalytics_reader IN DATABASE clinanalytics SET default_transaction_read_only = on;
ALTER ROLE clinanalytics_reader IN DATABASE clinanalytics SET statement_timeout = '10s';
ALTER ROLE clinanalytics_reader IN DATABASE clinanalytics SET lock_timeout = '3s';
ALTER ROLE clinanalytics_reader IN DATABASE clinanalytics SET search_path = pg_catalog, clinical;
COMMIT;
