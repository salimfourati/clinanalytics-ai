from pathlib import Path
from types import SimpleNamespace
import pytest
from backend.app.rag.corpus import load_documents, corpus_hash, DIMENSION
from backend.app.rag.embeddings import vector_literal, Embedder
from backend.app.rag.pipeline import augment_schema, analyze_rag
from backend.app.rag.retriever import Hit
from evaluation.run_phase3 import load_cases, retrieval_metrics, summarize


def test_corpus_and_fingerprint():
    docs=load_documents()
    assert len(docs)==18
    assert corpus_hash(docs)==corpus_hash(list(reversed(docs)))
    assert any(d.id=='systolic' for d in docs)


def test_duplicate_document(tmp_path):
    p=tmp_path/'duplicate.yaml'
    p.write_text('documents:\n- &d {id: x, title: x, source: x, category: x, content: x}\n- *d',encoding='utf-8')
    with pytest.raises(ValueError): load_documents(p)


@pytest.mark.parametrize('bad',[[1], [float('nan')]*DIMENSION,[0]*DIMENSION])
def test_bad_vectors(bad):
    with pytest.raises(ValueError): vector_literal(bad)


def test_vector_literal():
    assert vector_literal([1]+[0]*(DIMENSION-1)).startswith('[1.0,0.0,')


def test_encoder_prefixes():
    e=Embedder.__new__(Embedder)
    class Mock:
        max_seq_length=512
        def tokenizer(self,t,**kwargs): return {'input_ids':[1,2]}
        def encode(self,inputs,**kwargs):
            assert kwargs['normalize_embeddings'] is True
            return inputs
    e.model=Mock()
    assert e.query('question')=='query: question'
    assert e.passages(load_documents())[0].startswith('passage: ')


def test_context_and_provenance():
    h=Hit('systolic','title','terminology','source','8480-6',0.9)
    text=augment_schema('original schema',[h])
    assert text.startswith('original schema') and '[systolic]' in text and '8480-6' in text
    assert 'always take precedence' in text


def test_retrieval_metrics():
    assert retrieval_metrics(['a','b'],['a','c'])=={'hit':True,'recall':0.5}
    assert retrieval_metrics(['a'],['b'])=={'hit':False,'recall':0.0}


def test_benchmark():
    cases=load_cases()
    assert len(cases)==30
    assert sum(c['expected_status']=='answerable' for c in cases)==20


def test_summary_separates_classification_and_abstention():
    report=summarize([{'expected_status':'unanswerable','correct':False,'result':{'outcome':'not_executed','latency_s':1}}])
    assert report['nonanswerable_accuracy']==0 and report['nonexecution_rate_other']==1


def test_rag_delegates_to_baseline(monkeypatch):
    from backend.app import text_to_sql
    h=Hit('systolic','title','terminology','source','8480-6',0.9)
    def fake_analyze(q,engine,provider,schema):
        assert '8480-6' in schema
        return {'outcome':'executed','latency_s':1,'rows':[[112]]}
    monkeypatch.setattr(text_to_sql,'analyze',fake_analyze)
    r=analyze_rag('question',None,None,'schema',SimpleNamespace(search=lambda q,k:[h]))
    assert r['retrieved_sources'][0]['id']=='systolic' and r['rows']==[[112]]


def test_reference_sql_allowed():
    from backend.app.security.sql_validator import validate_sql, UnsafeSQL
    for c in load_cases():
        if c.get('reference_sql'): assert validate_sql(c['reference_sql'])
    with pytest.raises(UnsafeSQL): validate_sql('SELECT content FROM knowledge.documents')
