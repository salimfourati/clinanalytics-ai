# Tester la connexion au LLM : 
#clé API fonctionne.
#Le modèle est accessible.
#SDK communique avec Gemini.
#Le modèle peut produire une réponse structurée.

from backend.app.llm.provider import get_provider
def main():
    provider = get_provider()
    plan = provider.generate(
        "Return status='unanswerable', sql='', explanation='OK'. Do not generate SQL.",
        'Test de connexion et de Structured Output.'
    )
    print(f'{provider.name} / {provider.model}')
    print(plan.model_dump_json(indent=2))
    if plan.status != 'unanswerable' or plan.sql:
        raise RuntimeError('Unexpected smoke-test result')
if __name__ == '__main__':
    main()
