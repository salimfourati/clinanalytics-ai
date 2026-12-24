"""Paired A/B evaluation with the same provider, question set and SQL execution policy."""
import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from statistics import median
from time import sleep
from collections import Counter

from backend.app.rag.corpus import load_documents, corpus_hash, MODEL_ID, TOP_K

ROOT = Path(__file__).resolve().parents[1]
DATASET = ROOT / 'evaluation/phase3_benchmark.jsonl'


def load_cases():
    cases = [json.loads(line) for line in DATASET.read_text(encoding='utf-8').splitlines() if line.strip()]
    ids = {d.id for d in load_documents()}
    if len(cases) != 30 or len({c['id'] for c in cases}) != 30:
        raise ValueError('Expected 30 unique evaluation cases')
    for c in cases:
        if bool(c.get('reference_sql')) != (c['expected_status'] == 'answerable'):
            raise ValueError('Invalid reference: ' + c['id'])
        if not c['expected_sources'] or not set(c['expected_sources']) <= ids:
            raise ValueError('Invalid source labels: ' + c['id'])
    return cases


def retrieval_metrics(expected, retrieved):
    relevant = set(expected)
    found = set(retrieved) & relevant
    return {'hit': bool(found), 'recall': len(found)/len(relevant) if relevant else None}


def summarize(entries):
    def mean(xs): return sum(xs)/len(xs) if xs else None
    a = [e for e in entries if e['expected_status']=='answerable']
    b = [e for e in entries if e['expected_status']!='answerable']
    r = [e['retrieval'] for e in entries if 'retrieval' in e]
    return {
        'cases': len(entries),
        'overall_accuracy': mean([e['correct'] for e in entries]),
        'execution_accuracy_answerable': mean([e['correct'] for e in a]),
        'nonanswerable_accuracy': mean([e['correct'] for e in b]),
        'nonexecution_rate_other': mean([e['result'].get('outcome')=='not_executed' for e in b]),
        'executed_on_nonanswerable': sum(e['result'].get('outcome')=='executed' for e in b),
        'median_latency_s': median([e['result']['latency_s'] for e in entries]) if entries else None,
        'retrieval_hit_at_k': mean([x['hit'] for x in r]),
        'retrieval_recall_at_k': mean([x['recall'] for x in r]),
        'outcomes': dict(Counter(e['result'].get('outcome') for e in entries)),
        'mean_input_tokens_reported': mean([e['result']['usage']['input_tokens'] for e in entries if isinstance(e['result'].get('usage',{}).get('input_tokens'),int)]),
    }


def main():
    from backend.app.database.connection import get_engine
    from backend.app.database.introspection import describe_schema
    from backend.app.llm.provider import get_provider
    from backend.app.text_to_sql import analyze
    from backend.app.tools.sql import execute_query
    from backend.app.rag.pipeline import analyze_rag
    from backend.app.rag.retriever import Retriever
    from backend.app.rag.embeddings import Embedder
    from evaluation.run_phase2 import same_results
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--mode', choices=['both','baseline','rag'], default='both')
    p.add_argument('--limit', type=int, default=30)
    p.add_argument('--start', type=int, default=1)
    p.add_argument('--delay', type=float, default=5, help='Seconds between case/model calls')
    args = p.parse_args()
    if args.limit < 1 or args.start < 1 or args.delay < 0: p.error('Invalid argument')
    cases = load_cases()[args.start-1:args.start-1+args.limit]
    if not cases: p.error('No cases selected')
    modes = ['baseline','rag'] if args.mode=='both' else [args.mode]
    engine = get_engine()
    entries = {m:[] for m in modes}
    out = ROOT/'data/processed/reports'
    out.mkdir(parents=True, exist_ok=True)
    filename = out/('phase3_'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')+'.json')
    try:
        schema = describe_schema(engine)
        provider = get_provider()
        if (provider.name,provider.model) != ('gemini','gemini-3.1-flash-lite'):
            raise RuntimeError('Use the validated Phase 2 Gemini model for A/B')
        retriever = Retriever(engine,Embedder()) if 'rag' in modes else None
        if retriever:
            # Warm-up and validate the index before consuming API calls.
            retriever.search('consultations et patients', TOP_K)
        # Execute all reference SQL before starting model calls (fail early).
        references = {c['id']:execute_query(engine,c['reference_sql']) for c in cases if c.get('reference_sql')}
        if any(v['truncated'] for v in references.values()):
            raise RuntimeError('Truncated reference result')
        meta = {'provider':provider.name,'model':provider.model,'embedding_model':MODEL_ID,
                'corpus_sha256':corpus_hash(load_documents()),'dataset_sha256':hashlib.sha256(DATASET.read_bytes()).hexdigest(),
                'schema_sha256':hashlib.sha256(schema.encode()).hexdigest(),'top_k':TOP_K,
                'planned_case_ids':[c['id'] for c in cases], 'modes':modes,
                'prompt_sha256':hashlib.sha256((ROOT/'backend/app/llm/prompts.py').read_bytes()).hexdigest(),
                'provider_sha256':hashlib.sha256((ROOT/'backend/app/llm/provider.py').read_bytes()).hexdigest()}
        def save():
            complete = all(len(entries[m])==len(cases) for m in modes)
            summary = {m:summarize(entries[m]) for m in modes}
            filename.write_text(json.dumps({'metadata':meta,'complete':complete,'summary':summary,'results':entries},ensure_ascii=False,indent=2,default=str),encoding='utf-8')
        stop = False
        for i,c in enumerate(cases):
            # Alternate call ordering to reduce systematic latency bias.
            order = modes if i%2==0 else list(reversed(modes))
            for mode in order:
                got = (analyze(c['question'],engine,provider,schema) if mode=='baseline' else
                       analyze_rag(c['question'],engine,provider,schema,retriever,TOP_K))
                status_ok = got.get('status')==c['expected_status']
                ref = references.get(c['id'])
                correct = status_ok and (got['outcome']=='executed' and same_results(got,ref) if ref is not None else got['outcome']=='not_executed')
                entry = {'id':c['id'],'expected_status':c['expected_status'],'correct':bool(correct),'status_ok':status_ok,'result':got}
                if mode=='rag':
                    entry['expected_sources']=c['expected_sources']
                    entry['retrieval']=retrieval_metrics(c['expected_sources'],[h['id'] for h in got['retrieved_sources']])
                entries[mode].append(entry)
                save()
                print(c['id'],mode,'PASS' if correct else 'FAIL',got['outcome'],flush=True)
                if got.get('http_status') in {429,503}:
                    print('Provider limit/unavailability. Partial report saved; do not compare incomplete runs.')
                    stop=True
                    break
                if args.delay: sleep(args.delay)
            if stop: break
        save()
        print(json.dumps({m:summarize(entries[m]) for m in modes},indent=2))
        print('Report:',filename)
    finally:
        engine.dispose()

if __name__=='__main__':
    main()
