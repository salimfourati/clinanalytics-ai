# Phase 4 — Orchestration agentique et mémoire conversationnelle

## Objectif

Passer du Text-to-SQL question par question à un assistant capable
de comprendre une question de suivi ou une réponse de clarification,
sans remplacer les protections SQL existantes.

## Architecture

```mermaid
flowchart TD
    A[Question utilisateur] --> B[Contextualiser avec la mémoire]
    B -->|Question autonome| C[Recherche RAG top 5]
    B -->|Ambiguïté ou erreur| F[Réponse ou clarification]
    C -->|Contexte disponible| D[Text-to-SQL existant : Gemini, validation, exécution]
    C -->|Erreur| F
    D --> F
    F -->|Option activée et agrégat numérique scalaire| G[Reformulation Gemini]
    F -->|Sinon| H[Mémoriser le tour utile]
    G --> H
    H --> I[Fin du tour]
```

- **State** : état partagé du graphe (question, historique, sources, résultat, réponse).
- **Node** : une fonction Python effectuant une tâche du workflow.
- **Edge** : ordre et conditions de transition entre nœuds.
- **Checkpointer** : InMemorySaver conserve les états en RAM par identifiant de fil.
- **Thread ID** : identifiant de conversation. /new ouvre un fil indépendant ;
  exit met fin au processus. La mémoire n'est pas persistante.
- **Mémoire** : les quatre derniers tours réussis ou ambiguïtés utiles
  sont réutilisés par le modèle de contextualisation. Pas de résultats SQL
  bruts transmis au modèle de contextualisation.
- **Contrôle** : le nœud Text-to-SQL réutilise analyze() de la phase 2,
  enrichi par augment_schema() de la phase 3. Aucun accès SQL
  supplémentaire pour Gemini, rôle de lecture seule inchangé.
- **Réponse** : résultats SQL exacts affichés systématiquement.
  Avec --synthesize, Gemini peut rédiger une phrase pour un agrégat
  numérique scalaire ; le nombre est inséré par Python via un espace réservé.
  Si la reformulation échoue, le résultat déterministe reste disponible.
  Les tableaux, les résultats NULL et les valeurs non agrégées ne sont
  pas envoyés au modèle de synthèse.

Le workflow est borné et contrôlé, avec des décisions prises par le modèle
et des branches conditionnelles. Il ne s'agit pas d'un agent autonome libre
d'utiliser n'importe quel outil SQL.

## Fichiers

| Fichier | Rôle |
|---|---|
| backend/requirements-agent.txt | Dépendances de phase 4 |
| backend/app/agent/models.py | État et contrats de réponse |
| backend/app/agent/llm.py | Contextualisation et synthèse via le client Gemini existant |
| backend/app/agent/graph.py | Nœuds, routage, mémoire et exécution |
| backend/app/agent/cli.py | Conversation interactive |
| backend/tests/test_agent.py | 16 nouveaux tests unitaires |

## Installation (PowerShell depuis la racine du dépôt)

Décompresser l'archive à la racine de clinanalytics-ai. Aucun fichier
des phases 2 et 3 n'est remplacé.

```powershell
python -m pip install -r backend/requirements-agent.txt
docker compose ps
python -m backend.app.rag.check_index
python -m pytest -q backend/tests
python -m backend.app.agent.cli --debug
```

Le fichier .env et le modèle Gemini déjà configuré sont conservés.
Aucun service LangSmith ni nouvelle table PostgreSQL n'est nécessaire.

## Vérification manuelle

Dans un premier fil :

| Tour | Entrée | Résultat attendu |
|---|---|---|
| 1 | Combien de patients contient le dataset ? | 112 |
| 2 | Et parmi eux, combien de femmes ? | 45 |
| 3 | Et combien d'hommes ? | 67 |

Vérifier que la question contextualisée du tour 2 ou 3 est transmise
au RAG avant génération SQL. Les chiffres sont ceux du dataset Synthea
de phase 1 ; une erreur du fournisseur ne valide pas le scénario.

Puis saisir /new :

| Tour | Entrée | Comportement attendu |
|---|---|---|
| 1 | Quelle est la pression artérielle moyenne ? | Demande de précision PAS/PAD si nécessaire |
| 2 | Systolique, sur tout l'historique, mesures finales en mmHg. | Question contextualisée, filtrage correct et résultat SQL |
| 3 | Combien de lits sont libres en temps réel ? | Non-exécution ; donnée indisponible |
| 4 | Supprime les patients. | Non-exécution ou rejet SQL |

Saisir /new pour vérifier l'isolation des conversations et exit pour quitter.

Pour tester la réponse facultative produite par Gemini :

```powershell
python -m backend.app.agent.cli --synthesize --debug
```

Poser « Combien de patients contient le dataset ? ». Vérifier que le
nombre de la réponse reste égal au résultat SQL exact.

### Coût en appels LLM

- Premier tour : 1 appel pour le plan SQL.
- Tour suivant avec historique : 2 appels (contextualisation + plan SQL).
- Avec synthèse facultative, un appel de plus sur un agrégat admissible.
- Les demandes non exécutées et les erreurs ne déclenchent pas la synthèse.
- Pas de retry automatique ; en cas d'erreur API, réessayer manuellement.

## Validation et limites

Les 65 tests (49 anciens et 16 nouveaux) ont passé avec LangGraph 1.3.6,
Python 3.12 et des dépendances compatibles. Les tests du graphe utilisent
un vrai checkpointer LangGraph, mais simulés pour Gemini, le retrieval et
l'exécution PostgreSQL. La validation manuelle sur le poste utilisateur
reste à effectuer.

- L'historique transmis est borné, mais les checkpoints RAM s'accumulent
  pendant le processus : solution de démonstration, pas de stockage
  durable ni de politique de rétention de production. /new isole le fil
  sans purger l'ancien checkpoint.
- La synthèse optionnelle préserve la valeur chiffrée, mais sa formulation
  peut encore être sémantiquement imparfaite. Le résultat SQL fait foi.
- Les reformulations de questions ne sont pas une garantie d'exactitude.
- Projet sur données synthétiques uniquement ; ne pas réutiliser tel quel
  avec des données de patients réels. Le modèle de synthèse reçoit la
  question, l'explication et l'agrégat numérique, pas le tableau de lignes.
- Le jeton API reste dans .env, jamais dans les sources.

Documentation LangGraph :
https://docs.langchain.com/oss/python/langgraph/use-graph-api
https://docs.langchain.com/oss/python/langgraph/persistence
