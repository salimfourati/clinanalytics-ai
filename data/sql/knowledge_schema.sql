BEGIN;
-- The Phase 1 extension was installed in public. Fail explicitly if different.
DO $$
BEGIN
 IF NOT EXISTS (SELECT 1 FROM pg_extension e JOIN pg_namespace n ON n.oid=e.extnamespace WHERE e.extname='vector' AND n.nspname='public') THEN
   RAISE EXCEPTION 'Expected pgvector extension in public; inspect Phase 1 setup';
 END IF;
END $$;
CREATE TABLE IF NOT EXISTS knowledge.documents (
    document_id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    category TEXT NOT NULL,
    source TEXT NOT NULL,
    content TEXT NOT NULL,
    corpus_hash TEXT NOT NULL,
    embedding_model TEXT NOT NULL,
    embedding public.vector(384) NOT NULL
);
REVOKE ALL ON knowledge.documents FROM PUBLIC, clinanalytics_reader;
GRANT USAGE ON SCHEMA knowledge TO clinanalytics_reader;
GRANT USAGE ON SCHEMA public TO clinanalytics_reader;
GRANT SELECT ON knowledge.documents TO clinanalytics_reader;
COMMIT;
