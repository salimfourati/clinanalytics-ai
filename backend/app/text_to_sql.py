from time import perf_counter
from backend.app.config import MAX_QUESTION_LENGTH
from backend.app.llm.prompts import build_system_prompt
from backend.app.tools.sql import execute_query
from backend.app.security.sql_validator import UnsafeSQL

def analyze(question, engine, provider, schema):
    question = question.strip()
    if not question or len(question) > MAX_QUESTION_LENGTH:
        raise ValueError('Empty or oversized question')
    start = perf_counter()
    result = {'question': question, 'provider': provider.name, 'model': provider.model}
    try:
        plan = provider.generate(build_system_prompt(schema), question)
        result.update(plan.model_dump())
        result['usage'] = getattr(provider, 'last_usage', {})
        result["generated_sql"] = plan.sql
        if plan.status == 'answerable':
            try:
                result.update(execute_query(engine, plan.sql))
                result['outcome'] = 'executed'
                records = result['rows']
                if len(records) == 1 and len(result['columns']) == 1:
                    result['answer'] = ('Aucune valeur calculable (NULL).' if records[0][0] is None
                                        else f'Résultat calculé : {records[0][0]}')
                else:
                    result['answer'] = f'{len(records)} ligne(s) retournée(s).'
                    if result['truncated']:
                        result['answer'] += ' Résultat limité à 200 lignes.'
            except UnsafeSQL as exc:
                result.update(outcome='rejected', error=str(exc))
            except Exception as exc:
                # No fallback to admin; no automatic correction or retry.
                result.update(outcome='database_error', error=type(exc).__name__)
        else:
            result['outcome'] = 'not_executed'
    except Exception as exc:
        # Avoid printing exception payloads that may contain API keys or DB details.
        result.update(outcome='model_error', error=type(exc).__name__)
        code = getattr(exc, 'code', None) or getattr(getattr(exc, 'response', None), 'status_code', None)
        if isinstance(code, int):
            result['http_status'] = code
    result['latency_s'] = round(perf_counter() - start, 3)
    return result
