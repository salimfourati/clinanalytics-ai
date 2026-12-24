from dataclasses import dataclass
from backend.app.rag.corpus import load_documents, corpus_hash, MODEL_ID, TOP_K
from backend.app.rag.embeddings import vector_literal

@dataclass(frozen=True)
class Hit:
    id: str
    title: str
    category: str
    source: str
    content: str
    similarity: float

class Retriever:
    def __init__(self, engine, embedder):
        self.engine = engine
        self.embedder = embedder
        docs = load_documents()
        self.fingerprint = corpus_hash(docs)
        self.expected_count = len(docs)

    def search(self, question, top_k=TOP_K):
        from sqlalchemy import text
        from backend.app.database.connection import read_connection
        if type(top_k) is not int or not 1 <= top_k <= 10:
            raise ValueError('top_k must be in [1,10]')
        vector = vector_literal(self.embedder.query(question))
        with read_connection(self.engine) as conn:
            # Consistent snapshot for index metadata and search.
            # read_connection already starts the transaction; one statement does both checks.
            rows = conn.execute(text('''
                WITH metadata AS (
                    SELECT count(*) AS total,
                      count(*) FILTER (WHERE corpus_hash=:fingerprint AND embedding_model=:model) AS matching
                    FROM knowledge.documents
                )
                SELECT d.document_id,d.title,d.category,d.source,d.content,
                       1 - (d.embedding OPERATOR(public.<=>) CAST(:vector AS public.vector)) AS similarity,
                       metadata.total,metadata.matching
                FROM knowledge.documents d CROSS JOIN metadata
                WHERE d.corpus_hash=:fingerprint AND d.embedding_model=:model
                ORDER BY d.embedding OPERATOR(public.<=>) CAST(:vector AS public.vector), d.document_id
                LIMIT :top_k
            '''), {'fingerprint':self.fingerprint, 'model':MODEL_ID, 'vector':vector, 'top_k':top_k}).mappings().all()
        if (not rows or rows[0]['total'] != self.expected_count
                or rows[0]['matching'] != self.expected_count):
            raise RuntimeError('Empty or stale knowledge index; run backend.app.rag.index')
        return [Hit(r['document_id'],r['title'],r['category'],r['source'],r['content'],float(r['similarity'])) for r in rows]
