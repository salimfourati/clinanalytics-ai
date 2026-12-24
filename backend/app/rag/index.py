"""Offline admin-only knowledge ingestion; never called by the LLM."""
from backend.app.rag.corpus import load_documents, corpus_hash, MODEL_ID
from backend.app.rag.embeddings import Embedder, vector_literal


def main():
    from data.ingestion.loader import connect_db
    docs = load_documents()
    fingerprint = corpus_hash(docs)
    embeddings = Embedder().passages(docs)
    rows = [(d.id, d.title, d.category, d.source, d.content, fingerprint, MODEL_ID, vector_literal(v))
            for d, v in zip(docs, embeddings, strict=True)]
    # Dedicated table, full snapshot replacement in one transaction.
    with connect_db() as conn:
        with conn.cursor() as cur:
            cur.execute('DELETE FROM knowledge.documents')
            cur.executemany('''INSERT INTO knowledge.documents
                (document_id,title,category,source,content,corpus_hash,embedding_model,embedding)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s::public.vector)''', rows)
            cur.execute('SELECT COUNT(*) FROM knowledge.documents')
            if cur.fetchone()[0] != len(docs):
                raise RuntimeError('Knowledge count mismatch')
    print(f'Indexed {len(docs)} documents; dimension=384; model={MODEL_ID}')
    print('Corpus SHA256:', fingerprint)

if __name__ == '__main__':
    main()
