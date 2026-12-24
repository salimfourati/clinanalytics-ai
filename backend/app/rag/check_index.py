"""Local integration smoke test, no LLM API call."""
from backend.app.database.connection import get_engine, read_connection
from backend.app.rag.corpus import load_documents
from backend.app.rag.embeddings import Embedder
from backend.app.rag.retriever import Retriever


def main():
    engine = get_engine()
    try:
        with read_connection(engine) as conn:
            privileges = conn.exec_driver_sql('''SELECT
                has_table_privilege(current_user,'knowledge.documents','SELECT'),
                has_table_privilege(current_user,'knowledge.documents','INSERT'),
                has_table_privilege(current_user,'knowledge.documents','UPDATE'),
                has_table_privilege(current_user,'knowledge.documents','DELETE'),
                has_table_privilege(current_user,'knowledge.documents','TRUNCATE')''').one()
            assert tuple(privileges) == (True,False,False,False,False), privileges
            assert not conn.exec_driver_sql("SELECT has_schema_privilege(current_user,'knowledge','CREATE')").scalar()
            n, low, high = conn.exec_driver_sql('SELECT count(*), min(public.vector_dims(embedding)), max(public.vector_dims(embedding)) FROM knowledge.documents').one()
            assert n == len(load_documents()) and low == high == 384
        retriever = Retriever(engine, Embedder())
        hits = retriever.search('Quelle est la pression artérielle systolique moyenne ?', 5)
        print('Documents:', n, '| Dimensions:', low, '| Privileges:', tuple(privileges))
        for hit in hits:
            print(hit.id, round(hit.similarity,4))
        assert len(hits) == 5
        assert all(hits[i].similarity >= hits[i+1].similarity for i in range(len(hits)-1))
        # Semantic relevance is measured, not assumed from the DB test.
        print('Systolic retrieved:', any(h.id == 'systolic' for h in hits))
        print('Knowledge integration: SUCCESS')
    finally:
        engine.dispose()

if __name__ == '__main__':
    main()
