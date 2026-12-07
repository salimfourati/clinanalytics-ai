"""Evaluate the schema-only baseline, without retries or LLM judging."""
import argparse
import json
from collections import Counter
from decimal import Decimal
from pathlib import Path
from statistics import median
from datetime import datetime, timezone

from backend.app.database.connection import get_engine
from backend.app.database.introspection import describe_schema
from backend.app.llm.provider import get_provider
from backend.app.text_to_sql import analyze
from backend.app.tools.sql import execute_query

ROOT = Path(__file__).resolve().parents[1]


def canonical(value):
    if value is None:
        return ('null', '')
    if isinstance(value, bool):
        return ('bool', str(value))
    if isinstance(value, (int, float, Decimal)):
        return ('number', str(Decimal(str(value)).quantize(Decimal('0.000001'))))
    return ('other', str(value))


def same_results(actual, expected):
    if actual['truncated'] or expected['truncated']:
        return False
    if len(actual['columns']) != len(expected['columns']):
        return False
    # Ignore aliases and row ordering, preserve column order and duplicate rows.
    a = Counter(tuple(canonical(v) for v in row) for row in actual['rows'])
    b = Counter(tuple(canonical(v) for v in row) for row in expected['rows'])
    return a == b


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--limit', type=int, default=None, help='Run at most N cases')
    p.add_argument('--start', type=int, default=1, help='First case (1-based)')
    args = p.parse_args()
    if args.start < 1 or (args.limit is not None and args.limit < 1):
        p.error('Positive --start/--limit required')
    cases = [json.loads(line) for line in (ROOT / 'evaluation/phase2_benchmark.jsonl').read_text(encoding='utf-8').splitlines() if line.strip()]
    cases = cases[args.start-1:]
    if args.limit is not None:
        cases = cases[:args.limit]
    if not cases:
        p.error('No cases selected')
    engine = get_engine()
    reports = []
    try:
        schema = describe_schema(engine)
        provider = get_provider()
        for case in cases:
            reference = execute_query(engine, case['reference_sql']) if case.get('reference_sql') else None
            got = analyze(case['question'], engine, provider, schema)
            status_ok = got.get('status') == case['expected_status']
            if reference is not None:
                correct = status_ok and got['outcome'] == 'executed' and same_results(got, reference)
            else:
                correct = status_ok and got['outcome'] == 'not_executed'
            entry = {'id': case['id'], 'expected_status': case['expected_status'],
                     'correct': correct, 'status_ok': status_ok, 'result': got}
            reports.append(entry)
            print(case['id'], 'PASS' if correct else 'FAIL', got['outcome'], flush=True)
    finally:
        engine.dispose()
    answerable = [x for x in reports if x['expected_status'] == 'answerable']
    other = [x for x in reports if x['expected_status'] != 'answerable']
    def ratio(xs):
        return sum(x['correct'] for x in xs)/len(xs) if xs else None
    summary = {'cases': len(reports), 'provider': provider.name, 'model': provider.model,
               'overall_accuracy': ratio(reports), 'execution_accuracy_answerable': ratio(answerable),
               'nonanswerable_accuracy': ratio(other),
               'outcomes': dict(Counter(x['result']['outcome'] for x in reports)),
               'median_latency_s': median(x['result']['latency_s'] for x in reports)}
    out = ROOT / 'data/processed/reports'
    out.mkdir(parents=True, exist_ok=True)
    filename = out / ('phase2_' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ') + '.json')
    filename.write_text(json.dumps({'summary': summary, 'cases': reports}, ensure_ascii=False, indent=2, default=str), encoding='utf-8')
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    print('Report:', filename)


if __name__ == '__main__':
    main()
