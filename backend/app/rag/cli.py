import argparse
import json
from backend.app.rag.embeddings import Embedder
from backend.app.rag.retriever import Retriever
from backend.app.rag.pipeline import analyze_rag
from backend.app.database.connection import get_engine
from backend.app.database.introspection import describe_schema
from backend.app.llm.provider import get_provider


def main():
    p = argparse.ArgumentParser(description='RAG analytics or retrieval-only inspection')
    p.add_argument('question', nargs='?')
    p.add_argument('--retrieve-only', action='store_true')
    p.add_argument('--top-k', type=int, default=5)
    args = p.parse_args()
    engine = get_engine()
    try:
        retriever = Retriever(engine, Embedder())
        schema = None if args.retrieve_only else describe_schema(engine)
        provider = None if args.retrieve_only else get_provider()
        def run(q):
            if args.retrieve_only:
                from dataclasses import asdict
                result = [asdict(h) for h in retriever.search(q, args.top_k)]
            else:
                result = analyze_rag(q, engine, provider, schema, retriever, args.top_k)
            print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
        if args.question:
            run(args.question)
        else:
            while True:
                try:
                    q = input('Question (exit pour quitter): ').strip()
                except (EOFError, KeyboardInterrupt):
                    break
                if q.lower() == 'exit': break
                if q: run(q)
    finally:
        engine.dispose()

if __name__ == '__main__':
    main()
