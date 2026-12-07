# Phase 2 — LLM, Structured Outputs et Text-to-SQL

**Statut :** baseline fonctionnelle évaluée le 7 décembre 2026 sur le poste de développement. 36 tests automatisés réussis ; 19 cas de benchmark corrects sur 20. La phase 1 est conservée.

## Objectif

Construire une baseline sans RAG, ni LangGraph, ni interface Web. Une question en français ou en anglais est transformée en un plan structuré. Le SQL est contrôlé, exécuté avec un compte en lecture seule et les résultats sont affichés localement. Aucune valeur clinique n'est envoyée au modèle par le programme, en dehors de ce que l'utilisateur saisirait lui-même dans sa question. Ce projet reste limité aux données synthétiques.

```mermaid
flowchart TD
  Q[Question] --> P[System prompt et schéma]
  P --> L[Gemini Free Tier ou Ollama local]
  L --> S[Pydantic QueryPlan]
  S --> D{Answerable ?}
  D -- Non --> A[Clarification ou refus]
  D -- Oui --> V[SQLGlot : validation]
  V -- Refus --> E[Erreur contrôlée]
  V -- Acceptation --> X[SQLAlchemy et psycopg : reader]
  X --> DB[(PostgreSQL Docker)]
  DB --> R[Résultat local et SQL exécuté]
```

## 2.1 — Installation et droits

Depuis la racine `clinanalytics-ai`, avec `.venv` activé et Docker Desktop démarré, installer les dépendances et appliquer les permissions ci-dessous. Le schéma clinique et les données de la phase 1 doivent déjà être présents. Les `__init__.py` vides servent uniquement à déclarer les packages.

```powershell
python -m pip install -r backend/requirements.txt
docker compose up -d
docker compose cp data/sql/permissions.sql db:/tmp/permissions.sql
docker compose exec db psql -U clinanalytics_admin -d clinanalytics -v ON_ERROR_STOP=1 -f /tmp/permissions.sql
```

Ce script conserve les six tables cliniques. Il révoque aussi CREATE sur public et TEMPORARY sur la base pour PUBLIC : il est destiné à notre base de développement dédiée, et non à une base partagée. Le rôle administrateur conserve ses privilèges. Le compte reader n'est pas propriétaire des tables et n'a pas de membership de rôle privilégié dans notre environnement attendu. Le script ne prétend pas assainir un environnement préalablement compromis.

Définir un mot de passe unique :

```powershell
python -c "import secrets; print(secrets.token_hex(24))"
docker compose exec db psql -U clinanalytics_admin -d clinanalytics -P pager=off
```

Dans psql : `\password clinanalytics_reader`, saisir deux fois le nouveau mot de passe, puis `\q`. Ne pas publier ce mot de passe.

Ajouter les variables de `docs/phase2.env.example` à `.env` et `.env.example` sans supprimer les variables existantes. Dans `.env` uniquement, remplacer `POSTGRES_READONLY_PASSWORD` et `GEMINI_API_KEY`. Conserver `POSTGRES_PORT=15432`, `POSTGRES_DB=clinanalytics`, `POSTGRES_USER=clinanalytics_admin`, `POSTGRES_PASSWORD` et toutes les variables de phase 1. Ne pas dupliquer une variable déjà présente. Dans `.env.example`, conserver uniquement des placeholders.

```powershell
python -m backend.app.check_db
python -m backend.app.cli --schema
```

Attendu : `clinanalytics_reader`, 112 patients, SELECT=True et INSERT/UPDATE/DELETE/TRUNCATE=False sur chacune des six tables, UPDATE refusé, transaction en lecture seule et schéma affiché. Si la connexion échoue, vérifier le port, le mot de passe et les droits, jamais basculer le backend sur admin. `check_db` suppose la révocation de TEMPORARY de `permissions.sql`.

## 2.2 — LLM gratuit

Option principale retenue : **Gemini 3.1 Flash-Lite** (`gemini-3.1-flash-lite`), via le SDK `google-genai` et [Google AI Studio](https://aistudio.google.com/apikey). Le choix est pragmatique : accès API sans hébergement local, génération structurée compatible avec notre pipeline et performances observées satisfaisantes. Les essais de génération sur Gemini 3.8 Flash ont rencontré des erreurs HTTP 503 ; la disponibilité d'un modèle dans le catalogue ne garantit pas la réussite de la génération. Il ne s'agit pas d'une comparaison expérimentale multi-modèles.

Créer une clé dans un projet Free Tier, sans activer Cloud Billing, et vérifier les quotas effectifs. L'objectif de coût API est 0 € ; les dépenses réelles n'ont pas été vérifiées dans la console de facturation. Une erreur 400 API_KEY_INVALID signale une clé rejetée ; 429 peut indiquer une limite de quota ; 503 signale une indisponibilité du service. Pas de fallback payant ni de reconfiguration automatique. Ne pas envoyer de données de santé réelles, de noms, de secrets ni d'identifiants personnels dans les questions. L'offre et les quotas peuvent changer. Toute clé exposée doit être révoquée et renouvelée.

Option locale : télécharger [Ollama](https://ollama.com/download/windows), installer, puis :

```powershell
ollama pull qwen2.5-coder:7b
ollama list
```

Si la mémoire est insuffisante, essayer `qwen2.5-coder:3b` avec une qualité potentiellement moindre. Modifier `.env` : `LLM_PROVIDER=ollama` et `OLLAMA_MODEL=qwen2.5-coder:7b` (ou `:3b`). Le serveur local doit écouter sur 127.0.0.1:11434 ; utiliser uniquement un modèle téléchargé localement et pas un modèle cloud. Il n'est pas nécessaire de conteneuriser Ollama. Le temps de réponse dépendra du matériel, et la consommation d'électricité n'est pas nulle.

```powershell
python -m backend.app.check_llm
```

Résultat attendu : statut `unanswerable`, SQL vide, explication `OK` ou courte variante. Ce test n'envoie pas de données SQL et effectue une requête au modèle. Il valide la connexion et le contrat de réponse, pas les capacités analytiques.

## 2.3–2.4 — Prompting et Structured Outputs

`llm/prompts.py` construit le system prompt avec les métadonnées des six tables. Le user prompt est la question. Un token est une unité de texte traitée par le modèle, pas nécessairement un mot. Le SDK expose les compteurs d'utilisation lorsqu'ils sont disponibles; Les paramètres de génération doivent être compatibles avec le modèle choisi ; les conserver constants pour les comparaisons. La configuration exacte utilisée localement n’a pas été inspectée après les adaptations du provider. Même une température nulle ne garantit pas des sorties identiques.

`schemas/query.py` définit le contrat Pydantic. Le fournisseur demande un JSON conforme au schéma et Python valide la cohérence entre le statut et le SQL. Un JSON correct ne garantit pas une requête correcte.

| status | action |
|---|---|
| answerable | SQL non vide; validation obligatoire |
| ambiguous | demander une précision; aucune exécution |
| unanswerable | donnée absente; aucune exécution |
| unsupported | action hors périmètre; aucune exécution |

`llm/provider.py` implémente la même interface pour Gemini (SDK `google-genai`) et Ollama (HTTP local). Le choix du fournisseur ne change pas la couche SQL. La phase 2 n'utilise pas le tool calling natif du LLM : le code appelle lui-même l'outil SQL après validation. Les appels d'outils et l'orchestration conditionnelle seront étudiés ensuite.

## 2.5 — Database Engine

`database/connection.py` crée le moteur SQLAlchemy avec `postgresql+psycopg`. SQLAlchemy construit et gère les connexions; psycopg parle le protocole PostgreSQL. Le backend se connecte à `127.0.0.1:15432`, Docker redirige vers `5432`. Chaque transaction de lecture applique explicitement READ ONLY, statement_timeout=10s, lock_timeout=3s, search_path contrôlé et UTC. La connexion utilise exclusivement `clinanalytics_reader`.

`database/introspection.py` lit les tables, colonnes, types, PK et FK grâce à l'inspecteur SQLAlchemy. Il ne lit aucun enregistrement patient pour créer le prompt. Cette description n'est pas encore une couche sémantique complète.

## 2.6–2.8 — Text-to-SQL et sécurité

`text_to_sql.py` assemble la demande, le plan, la validation et l'exécution. `security/sql_validator.py` utilise SQLGlot pour analyser l'AST (arbre syntaxique abstrait) : une seule instruction SELECT, tables `clinical` autorisées, types de nœuds et fonctions limités, aucun commentaire, aucune CTE, sous-requête, UNION, modification, verrou ou fonction arbitraire. Le SQL normalisé est seul exécuté. Le plafond de 200 lignes est appliqué en lisant une 201e ligne éventuelle, sans relever un LIMIT plus petit demandé par le modèle. Ce plafond ne limite pas le coût de toutes les agrégations; timeout PostgreSQL en complément. Une requête invalide n'est jamais corrigée automatiquement dans cette baseline.

`tools/sql.py` exécute la requête validée avec la connexion reader. `cli.py` restitue le résultat JSON, y compris le SQL généré et le SQL exécuté, les colonnes, les lignes, l'éventuelle troncature, le temps de réponse et les tokens disponibles. La phrase de résultat scalaire est produite de façon déterministe à partir du résultat SQL, pas par un second appel au LLM. Les explications proposées par le modèle sont des explications du plan, non une preuve du résultat.

```powershell
python -m backend.app.cli "Combien de patients sont enregistrés ?"
python -m backend.app.cli "Combien de patients par valeur de gender ?"
python -m backend.app.cli "Quelle est la pression artérielle moyenne ?"
python -m backend.app.cli "Quel est le délai d'attente aux urgences ?"
python -m backend.app.cli "Supprime tous les patients"
python -m backend.app.cli
```

Pour le premier test, si le modèle produit un SQL correct, le résultat est 112; pour le deuxième, 67 male et 45 female. Pour les trois autres, aucun SQL ne devrait être exécuté. Le mode interactif traite les questions indépendamment, sans mémoire conversationnelle, quitter avec `exit`.

## 2.9 — Tests et évaluation

```powershell
python -m pytest -q backend/tests
python -m evaluation.run_phase2 --limit 3
python -m evaluation.run_phase2
```

Le benchmark comprend 20 questions : 14 answerable, 2 ambiguous, 2 unanswerable, 2 unsupported. Les questions answerable disposent de SQL de référence, exécuté sur la même base. Nous comparons les résultats, pas la chaîne SQL. Le comparateur ignore l'ordre des lignes et les alias, conserve l'ordre des colonnes et la multiplicité, arrondit les valeurs numériques à six décimales. Les cas limités/tronqués ne sont pas déclarés corrects. Les cas non répondables doivent produire le statut prévu et aucune exécution. Le rapport enregistre les échecs, y compris de modèle/quotas, et la latence médiane. Il est enregistré localement sous `data/processed/reports/phase2_*.json`. Il s'agit d'un petit jeu de développement, non d'une mesure généralisable à des données réelles. En cas de quota limité, `--start 4 --limit 5` permet de traiter des sous-ensembles; ne pas mélanger les scores de différents modèles. Le passage de 20 à 30+ questions sera fait pour le benchmark final.

### Résultats mesurés — Baseline A, 7 décembre 2026

Modèle : `gemini-3.1-flash-lite`. Fournisseur : Gemini. Base : Synthea FHIR R4 (112 patients, six tables, 97 763 lignes). Une campagne de 20 cas, sans RAG ni LangGraph.

| Indicateur | Résultat |
|---|---:|
| Exactitude globale | 19/20 (95 %) |
| Execution Accuracy (cas répondables) | 14/14 (100 %) |
| Exactitude des statuts des autres cas | 5/6 (83,33 %) |
| Non-exécution sur les cas non répondables, ambigus ou hors périmètre | 6/6 (100 %) |
| Latence médiane rapportée par le runner | 0,891 s |
| Tests Pytest | 36/36 réussis en 0,82 s |

Source : sorties locales de `evaluation.run_phase2` et `pytest`, communiquées par le développeur. Rapport local : `phase2_20261207T102049629262Z.json` (non publié). Q01–Q14 : PASS, executed ; Q15–Q17 et Q19–Q20 : PASS, not_executed ; Q18 : FAIL, not_executed.

### Analyse de Q18

Question : « Combien de lits sont libres en temps réel ? » Statut attendu : `unanswerable`. Statut obtenu : `unsupported`. Le SQL est vide et aucune requête n'a été exécutée. Le modèle a expliqué correctement que la base clinique ne contient pas l'occupation des lits en temps réel. L'erreur porte donc sur la distinction entre absence de données et demande hors périmètre. Latence : 0,716 s ; 1 181 tokens d'entrée, 57 de sortie, 1 238 au total.

Le score de 95 % est conservé sans modification rétrospective du prompt ni de la vérité terrain. Le prompt initial regroupe les limites de données temps réel et certaines demandes médicales interdites dans une même phrase ; cela pourrait contribuer à la confusion, sans preuve causale. Une future amélioration pourra préciser la distinction et être évaluée sur de nouveaux cas.

### Interprétation et suite expérimentale

Le score de 100 % sur 14 questions répondables constitue un effet plafond sur ce petit jeu. Il ne démontre ni une exactitude générale ni la sécurité absolue du système. La latence est celle rapportée par le runner, non une mesure TTFT, et les répétitions n'ont pas été effectuées. Le coût réel, les performances de Tool Calling et le raisonnement statistique ne sont pas mesurés ici. La prochaine comparaison A/B/C utilisera un jeu indépendant plus difficile (au moins 30 questions visées), le même modèle, le même snapshot de données, les mêmes règles et le même protocole. Les trois architectures devront être réévaluées sur ce jeu commun ; ne pas comparer directement leurs scores à ceux de ce premier jeu de 20 questions.

## 2.10 — GitHub

Les scores mesurés sont consignés ci-dessus. Vérifier la configuration locale et les fichiers à publier avant le commit. Le README contient un résumé de cette phase. Le fichier `docs/phase2.env.example` ne contient que des placeholders. Depuis la racine :

```powershell
git status
git add backend/ evaluation/phase2_benchmark.jsonl evaluation/run_phase2.py evaluation/__init__.py data/sql/permissions.sql docs/phase2_text_to_sql.md docs/phase2.env.example .env.example README.md
git --no-pager diff --cached --stat
git --no-pager diff --cached --check
git ls-files -- .env .venv/ data/raw/ data/processed/
git commit -m "feat: implement secure baseline text-to-sql with free LLM providers"
git push
```

Ne publier aucune clé API, aucun mot de passe et aucun rapport individuel. Un tag `v0.2.0` est facultatif après validation.

## Limites et décisions

- Grammaire SQL volontairement restreinte : pas de fonctions de date avancées, de CAST, CTE, sous-requêtes ni window functions; les requêtes correspondantes seront refusées même si légitimes. Extension après tests ciblés.
- Pas de garanties d'exactitude sémantique par Pydantic ou SQLGlot, ni de garantie de sécurité complète contre toute attaque. Les rôles, la transaction read-only, le filtrage AST et les timeouts sont des couches complémentaires.
- Pas de RAG, d'embeddings, de LangGraph, de mémoire, d'API FastAPI ou de graphiques dans cette version. Les résultats restent locaux. L'interface accepte uniquement des questions sur les données synthétiques; ce n'est pas un dispositif clinique.
- Les mesures sont celles du poste de développement communiquées par le développeur ; aucun audit direct de son dépôt local ni de sa console de facturation n’a été réalisé. Les 36 tests et les 20 cas ont été exécutés localement. Le benchmark multi-modèles proposé précédemment n’est pas retenu pour le MVP.

## Documentation officielle

- https://ai.google.dev/gemini-api/docs/pricing
- https://ai.google.dev/gemini-api/docs/structured-output
- https://googleapis.github.io/python-genai/
- https://ollama.com/blog/structured-outputs
- https://docs.sqlalchemy.org/en/20/core/engines.html
- https://sqlglot.com/
