import argparse
import json
from backend.app.database.connection import get_engine
from backend.app.database.introspection import describe_schema
from backend.app.llm.provider import get_provider
from backend.app.text_to_sql import analyze

def main():
    parser = argparse.ArgumentParser(description='ClinAnalytics AI: baseline Text-to-SQL')
    parser.add_argument('question', nargs='?')
    parser.add_argument('--schema', action='store_true')
    args = parser.parse_args()
    engine = get_engine()
    try:
        schema = describe_schema(engine)
        if args.schema:
            print(schema)
            return
        provider = get_provider()
        def run(question):
            result = analyze(question, engine, provider, schema)
            print(json.dumps(result, indent=2, ensure_ascii=False, default=str))
        if args.question:
            run(args.question)
        else:
            while True:
                try:
                    question = input('Question (exit pour quitter): ').strip()
                except (EOFError, KeyboardInterrupt):
                    break
                if question.lower() == 'exit':
                    break
                if question:
                    run(question)
    finally:
        engine.dispose()

if __name__ == '__main__':
    main()
