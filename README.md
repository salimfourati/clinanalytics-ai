# ClinAnalytics AI

**FHIR-based Agentic Healthcare Data Analyst**

ClinAnalytics AI est un projet personnel d'analyse conversationnelle de données de santé synthétiques. Il permet d'interroger une base clinique en langage naturel et d'obtenir des réponses chiffrées, des analyses statistiques et des visualisations interactives à partir de requêtes SQL contrôlées.

**Version 1.0.0 — 31 décembre 2026**

Les huit phases sont terminées. Le prototype est opérationnel en local et les deux évaluations finales sont complètes.

## Fonctionnalités

- Import de Bundles FHIR R4 vers PostgreSQL.
- Validation et contrôle qualité des données.
- Génération et exécution contrôlée de SQL en langage naturel.
- Évaluation fonctionnelle du Text-to-SQL.
- Couche sémantique RAG.
- Agent LangGraph et mémoire conversationnelle.
- Sécurité SQL, résilience Gemini et journalisation locale.
- Statistiques descriptives, corrélations et visualisations interactives.
- API REST FastAPI, interface React adaptée à l'exploration clinique et sessions conversationnelles.
- Synthèse encadrée des résultats agrégés avec repli déterministe.
- Tableau paginé et export CSV.
- Benchmark comparatif et évaluation fonctionnelle de l’agent complet.

Le projet ne traite que des données synthétiques et n'a pas vocation à fournir des diagnostics, des recommandations thérapeutiques ou un service clinique en production. Il ne constitue pas un serveur FHIR.

## Architecture

```mermaid
flowchart TD
    F[Bundles Synthea FHIR R4] --> ETL[ETL Python : parsing, mapping, validation]
    ETL --> DB[(PostgreSQL 16 : clinical)]
    K[Corpus de connaissances cliniques] --> EMB[Embeddings multilingues]
    EMB --> KD[(PostgreSQL 16 : knowledge + pgvector)]

    INIT[Démarrage de la CLI ou de FastAPI] --> AUTH[Audit des droits PostgreSQL]
    AUTH -- Conforme --> Q[Question en langage naturel]
    AUTH -- Non conforme --> STOP[Arrêt de l'initialisation]
    UI[Interface React / TypeScript] -- HTTP / JSON --> API[FastAPI : sessions et API REST]
    API --> Q
    Q --> CT
    M[(Mémoire conversationnelle en RAM)] -. Historique .-> CT

    subgraph AG[Orchestration LangGraph]
        CT[Contextualisation de la question]
        CT -- Question résolue --> QE[Embedding de la question]
        CT -- Ambiguïté ou erreur --> RESP[Réponse ou clarification]
        QE --> RET[Recherche vectorielle top 5]
        RET -- Contexte disponible --> LLM[Gemini : QueryPlan ou AnalyticsQueryPlan et retry borné]
        RET -- Erreur --> RESP
        LLM --> G{Question répondable ?}
        LLM -- Erreur API --> RESP
        G -- Non --> RESP
        G -- Oui --> V[Validation SQL avec SQLGlot]
        V -- SQL autorisé --> POL[Politique structurelle SQL]
        V -- SQL rejeté --> RESP
        POL -- Conforme --> R[Exécution SQL en lecture seule]
        POL -- Non conforme --> RESP
        R -- Erreur SQL --> RESP
        RES[Résultats et SQL traçable] --> ANA{Mode analytique activé ?}
        ANA -- Oui --> QC{Résultat compatible avec l’analyse ?}
        QC -- Non --> RESP
        QC -- Oui --> STAT[Pandas et SciPy : statistiques si pertinentes]
        STAT --> CHART[Plotly : visualisation si pertinente]
        CHART --> RESP
        ANA -- Non --> RESP
        RESP -- Résultat agrégé éligible --> FACT[Faits calculés et réponse de secours]
        FACT --> SYN[Gemini : synthèse avec marqueurs]
        SYN --> CHECK{Marqueurs valides et revue si nécessaire ?}
        CHECK -- Oui --> OUT[Insertion des faits exacts]
        CHECK -- Non ou erreur --> OUT2[Réponse déterministe]
        OUT --> H[Mémorisation du tour utile]
        OUT2 --> H
        RESP -- Non éligible ou synthèse désactivée --> H
    end

    KD --> RET
    R --> DB
    DB --> RES
    H --> M
    H --> LOG[(Journal d'audit JSONL local)]
    H --> PAY[Réponse structurée : texte, résultats, graphique, trace]
    PAY --> API
    API -- JSON --> UI
    UI --> VIS[Réponse, statistiques, visualisations et tableaux]
```

Le RAG exploite les connaissances du schéma et les définitions métier, sans vectorisation des dossiers patients. La synthèse repose sur les résultats calculés par SQL et Python. L'interface affiche les réponses et les résultats pertinents pour l'utilisateur, tandis que les métadonnées techniques restent disponibles dans le contrat API et les outils de diagnostic locaux.

### Stack technique

- **Données** — FHIR R4, Python 3.12, PostgreSQL 16, psycopg 3, Docker Compose.
- **IA et requêtes** — Gemini (`gemini-3.1-flash-lite`), `google-genai`, Pydantic, SQLAlchemy Core, SQLGlot.
- **RAG** — pgvector, Sentence Transformers, `intfloat/multilingual-e5-small`, PyYAML.
- **Tests** — Pytest, tests frontend Node.js, jeux d'évaluation de 20 cas (Text-to-SQL), 30 questions appariées (Baseline/RAG) et 11 scénarios agentiques (12 tours).
- **Orchestration** — LangGraph, `InMemorySaver` pour la mémoire conversationnelle.
- **Sécurité et traçabilité** — permissions PostgreSQL, validation structurelle SQLGlot, retry borné Gemini et journal JSONL avec rotation.
- **Analyse statistique et visualisation** — Pandas, NumPy, SciPy et Plotly.
- **API et interface** — FastAPI, Uvicorn, React, TypeScript, Vite et Plotly.js.

## Résultats

### Ingestion FHIR — Phase 1

L'export [Synthea — Synthetic Patient Records](https://synthetichealth.github.io/downloads.html) au format FHIR R4 contient **114 Bundles** (112 `transaction`, 2 `batch`).

| Table | Lignes |
|---|---:|
| `patients` | 112 |
| `organizations` | 280 |
| `encounters` | 7 548 |
| `conditions` | 4 017 |
| `observations` | 60 184 |
| `observation_components` | 25 622 |
| **Total** | **97 763** |

**Contrôles** — 143 498 références résolues, aucune référence invalide détectée, aucun avertissement selon les règles actuelles, trois tests négatifs réussis et réconciliation complète des nombres de lignes. Le dry run (20,36 s) et l'import réel (91,44 s) sont des mesures locales ponctuelles, non des benchmarks.

Ces contrôles ne prouvent pas la validité médicale ni l'exactitude de chaque champ.

### Text-to-SQL — Phase 2

Le modèle génère un `QueryPlan` structuré. Les questions non répondables déclenchent une abstention ou une clarification ; les autres passent par une validation SQL avant exécution sous un rôle PostgreSQL restreint en lecture seule.

| Métrique | Résultat |
|---|---:|
| Tests backend | 36/36 |
| Exactitude globale | 19/20 (95 %) |
| Execution Accuracy (cas exécutables) | 14/14 (100 %) |
| Classification des cas non répondables / hors périmètre | 5/6 (83,33 %) |
| Non-exécution sur ces six cas | 6/6 (100 %) |
| Latence médiane | 0,891 s |

*Évaluation locale du 7 décembre 2026, sur 20 cas ; ces résultats ne démontrent pas une généralisation à d'autres jeux de données.*

### RAG et enrichissement sémantique — Phase 3

- Construction d'une base de 18 documents de connaissances cliniques.
- Génération d'embeddings multilingues (384 dimensions).
- Stockage et recherche vectorielle avec pgvector.
- Enrichissement contextuel du pipeline Text-to-SQL.

**Validation fonctionnelle** — 49/49 tests backend cumulés à la fin de cette phase. L'évaluation finale de la récupération sémantique et de l'apport du RAG figure en phase 8.

### Agent LangGraph et mémoire conversationnelle — Phase 4

- Orchestration du pipeline RAG et Text-to-SQL avec LangGraph.
- Mémoire conversationnelle à court terme.
- Contextualisation des questions de suivi.
- Gestion des ambiguïtés et des erreurs d'exécution.
- Reformulation facultative des résultats SQL par le LLM.
- Validation fonctionnelle — 65/65 tests unitaires réussis (49 précédents et 16 nouveaux).

**Limites** — la mémoire conversationnelle exploite les quatre derniers tours utiles et disparaît au redémarrage. En phase 4, la synthèse Gemini était facultative et limitée aux agrégats numériques scalaires ; la phase 7 étend ce mécanisme aux résultats agrégés éligibles et aux résumés statistiques. Le résultat calculé reste la référence.

### Sécurité, fiabilité et traçabilité — Phase 5

- Politique structurelle SQL — limitation de la complexité et contrôle des jointures.
- Audit des privilèges effectifs de `clinanalytics_reader`, bloquant au démarrage de la CLI.
- Une nouvelle tentative HTTP au maximum pour les erreurs serveur 500, 502, 503 et 504.
- Journalisation locale des métadonnées d'exécution, sans prompts, SQL brut, résultats cliniques ni secrets.

| Contrôle | Résultat local |
|---|---:|
| Tests backend (cumulés) | 96/96 |
| Audit des permissions PostgreSQL | 21/21 |
| Tentative de suppression | Refusée |
| Demande de donnée indisponible | Abstention correcte |
| Requête autorisée | Exécutée |
| Journalisation | Opérationnelle |

**Limites** — ces contrôles ne garantissent ni la validité sémantique de toutes les requêtes ni la sécurité d'un système clinique en production. Les résultats historiques de la phase 2 restent distincts de l'évaluation finale réalisée en phase 8 sur une configuration actualisée.

### Statistiques et visualisations — Phase 6

Le mode analytique étend le plan généré par Gemini avec `AnalyticsQueryPlan`, `StatisticsSpec` et `ChartSpec`. Le LLM propose les méthodes et les axes ; les calculs sont exécutés de manière déterministe par Python à partir des résultats SQL validés.

- Statistiques descriptives — effectif, moyenne, médiane, écart-type, quartiles, minimum et maximum.
- Distribution des âges à une date explicite et statistiques par groupe.
- Corrélations descriptives de Pearson et Spearman.
- Sélection automatique du graphique selon les données — barres, courbes, histogrammes, nuages de points et boxplots.
- Contrôles des unités, de la granularité, des valeurs manquantes et des résultats tronqués.
- Export HTML interactif local et représentation JSON des figures Plotly, réutilisée par l'interface React.

| Contrôle | Résultat |
|---|---:|
| Tests backend (cumulés) | 132/132 |
| Tests analytiques ajoutés | 36 |
| Types de graphiques pris en charge | 5 |

**Limites** — les analyses sur des résultats tronqués sont bloquées ; les statistiques individuelles nécessitent une granularité unique et des unités homogènes. Les corrélations ne constituent ni des tests d'hypothèse ni des conclusions cliniques. La sélection des visualisations et l'exactitude des requêtes sont évaluées sur des scénarios ciblés en phase 8.

### API, interface conversationnelle et synthèse — Phase 7

- API REST FastAPI avec modèles Pydantic et documentation OpenAPI.
- Interface conversationnelle React/TypeScript dédiée à l'exploration des données de santé, intégrant des résultats chiffrés, des visualisations interactives, des tableaux paginés et l'export CSV.
- Présentation des résultats adaptée au vocabulaire clinique et formulation directe des réponses.
- Journalisation côté backend et métadonnées techniques accessibles via l'API, sans affichage de la trace dans l'interface.
- Sessions isolées en mémoire, expiration et limites de concurrence et de nombre de tours.
- Synthèse des faits agrégés préparés localement, avec validation des marqueurs et revue par Gemini si la formulation est plus libre. Une réponse déterministe est conservée en cas d'échec.
- Une réponse invalide au niveau du plan analytique bénéficie d'une tentative de correction supplémentaire au maximum ; la validation Pydantic et les protections SQL restent obligatoires.

| Contrôle | Résultat |
|---|---|
| Backend — livraison initiale de la phase 7 | 159/159 tests sur pipeline simulé |
| Frontend — livraison initiale | 4/4 tests et compilation réussie |
| Répartition des patients par genre | Vérifiée manuellement sur l'application locale |
| Backend après refonte ergonomique | Suite de tests locale réussie |
| Frontend après refonte ergonomique | 5/5 tests et compilation réussie |
| Interface refondue | Fonctionnement local confirmé |

**Limites** — synthèse uniquement pour les agrégats scalaires compatibles, certaines comparaisons simples (au plus six catégories) et les résumés statistiques validés. Les valeurs individuelles ne sont pas envoyées pour la synthèse ; les questions restent transmises au fournisseur LLM. Les valeurs chiffrées proviennent des calculs locaux ; les marqueurs sont contrôlés et la formulation plus libre peut être revue par Gemini. Ces contrôles ne garantissent pas l'absence de toute erreur sémantique. La synthèse et sa revue éventuelle ajoutent des appels LLM, avec latence et consommation de quota associées. Le projet reste un prototype local sur données synthétiques.

### Benchmark comparatif et livraison — Phase 8

Évaluation du 31 décembre 2026 avec `gemini-3.1-flash-lite` et une récupération RAG de cinq documents. Les deux rapports sont complets et partagent les mêmes empreintes de code, de schéma et de corpus de connaissances.

**Comparaison Baseline/RAG** — 30 questions identiques par variante (20 répondables et 10 non répondables ou hors périmètre), soit 60 plans évalués.

| Métrique | Sans RAG | Avec RAG |
|---|---:|---:|
| Exactitude globale | 15/30 (50 %) | **29/30 (96,67 %)** |
| Exactitude des résultats SQL | 5/20 (25 %) | **19/20 (95 %)** |
| Abstentions correctes | 10/10 | 10/10 |
| Latence médiane | 0,932 s | 1,136 s |
| Latence P95 | 2,014 s | 2,490 s |
| Tokens d'entrée moyens du plan SQL | 2 111,27 | 2 868,77 |

Gain de **46,67 points de pourcentage** sur ce corpus, avec 14 questions supplémentaires correctement traitées. Hit@5 de 28/30 (93,33 %) et Recall@5 moyen de 88,33 %. Le seul échec RAG concerne le comptage des organisations distinctes ayant au moins une hospitalisation. Aucun blocage fournisseur sur les 60 plans.

**Agent conversationnel complet** — 11 scénarios, 12 tours.

| Métrique | Résultat |
|---|---:|
| Exactitude fonctionnelle globale | 12/12 (100 %) |
| Scénarios complets réussis | 11/11 |
| Exactitude des résultats SQL | 8/8 |
| Abstentions correctes | 4/4 |
| Graphiques conformes, y compris leur absence | 12/12 |
| Statistique attendue | 1/1 |
| Question de suivi | 1/1 |
| Présence des faits calculés dans le texte | 8/8 |
| Cohérence de la réponse API et écriture de l'audit | 12/12 |
| Latence médiane / P95 | 2,457 s / 7,550 s |

Les huit tentatives de synthèse du benchmark ont utilisé la réponse déterministe de secours. Un essai manuel distinct a confirmé la génération directe par Gemini (`llm_grounded`), avec une formulation perfectible. Une interruption HTTP 429 a nécessité une reprise de l'évaluation agentique. Aucune requête n'a été exécutée pour les cas non répondables.

Ces résultats concernent un corpus de développement limité et ne démontrent ni généralisation à d'autres données, ni validation clinique. Le score fonctionnel de l'agent ne mesure pas à lui seul la qualité de la rédaction libre.

Voir le [protocole et les résultats détaillés](docs/phase8_evaluation.md).

## Installation locale

**Prérequis** — Python 3.12, Docker Desktop avec Docker Compose, Git, un export Synthea FHIR R4 et, pour l'interface web, Node.js 22.12+ (ou Node.js 24 LTS) avec npm. Les commandes suivantes s'exécutent depuis la racine du dépôt dans **Windows PowerShell**.

### 1. Configurer Python et PostgreSQL

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r data/ingestion/requirements.txt

if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

Dans `.env`, configurer les paramètres de PostgreSQL.

```dotenv
POSTGRES_DB=clinanalytics
POSTGRES_USER=clinanalytics_admin
POSTGRES_PASSWORD=change_me
POSTGRES_PORT=15432
```

Remplacer `change_me` par un mot de passe local. Le port hôte `15432` doit être disponible. **Ne pas versionner `.env`.**

```powershell
docker compose config --quiet
docker compose up -d
docker compose ps
```

Vérifier que `db` est `healthy`. Sur un **volume neuf**, `00_init.sql` initialise les schémas `clinical`, `knowledge`, `app` et l'extension `vector`. Les scripts d'initialisation ne se rejouent pas automatiquement sur un volume existant.

### 2. Initialiser le schéma clinique

À exécuter **une seule fois sur une base neuve**.

```powershell
docker compose cp data/sql/schema.sql db:/tmp/clinanalytics-schema.sql
docker compose exec db psql -U clinanalytics_admin -d clinanalytics -v ON_ERROR_STOP=1 -f /tmp/clinanalytics-schema.sql
```

`schema.sql` doit être exécuté uniquement lorsque les tables n'existent pas encore.

### 3. Importer les données FHIR

Télécharger un export FHIR R4 depuis [Synthea](https://synthetichealth.github.io/downloads.html) et placer ses fichiers JSON dans `data/raw/fhir/`.

```powershell
python -m data.ingestion.check_parser
python -m data.ingestion.check_mapper
python -m data.ingestion.check_validator
python -m data.ingestion.import_fhir --dry-run
python -m data.ingestion.import_fhir
```

Le dry run annule les données insérées, mais les séquences PostgreSQL peuvent avancer. Les scripts de contrôle utilisent les effectifs du jeu de référence et doivent être adaptés à un autre export. L'empreinte de l'archive Synthea initiale n'a pas été consignée. Les effectifs peuvent donc varier selon l'export.

### 4. Utiliser le Text-to-SQL

Configurer le rôle SQL `clinanalytics_reader`, les dépendances et la clé Gemini selon le [guide de la Phase 2](docs/phase2_text_to_sql.md), puis exécuter.

```powershell
python -m backend.app.check_db
python -m backend.app.check_llm
python -m backend.app.cli "Combien de patients sont enregistrés ?"
```

**Tests et évaluation** —

```powershell
python -m pytest -q backend/tests
python -m evaluation.run_phase2
```

### 5. Utiliser le RAG

Installer les dépendances, initialiser le schéma de connaissances et indexer le corpus selon le [guide de la Phase 3](docs/phase3_rag.md).

```powershell
python -m backend.app.rag.check_index
python -m backend.app.rag.cli "Combien de patients ont eu une rencontre aux urgences ?"
python -m evaluation.run_phase3 --limit 3
```

### 6. Utiliser l'assistant conversationnel

Installer les dépendances de la phase 4, puis lancer l'assistant.

```powershell
python -m pip install -r backend/requirements-agent.txt
python -m backend.app.agent.cli --debug
```

Pour activer la synthèse encadrée par Gemini (étendue en phase 7).

```powershell
python -m backend.app.agent.cli --synthesize --debug
```

Utiliser `/new` pour ouvrir une nouvelle conversation et `exit` pour quitter. Voir le [guide de la Phase 4](docs/phase4_agent.md).

### 7. Vérifier la sécurité et la traçabilité

```powershell
python -m backend.app.security.check_permissions
python -m pytest -q backend/tests
python -m backend.app.agent.cli --debug
```

Après une analyse, consulter le journal local.

```powershell
Get-Content "data/processed/audit/agent.jsonl" -Encoding UTF8 -Tail 5
```

En cas de contrôle des permissions en échec, consulter le [guide de la Phase 5](docs/phase5_security.md) avant d'appliquer une correction.

### 8. Utiliser les statistiques et visualisations

```powershell
python -m pip install -r backend/requirements-analytics.txt
python -m pytest -q backend/tests
python -m backend.app.agent.cli --analytics --debug
```

Le mode analytique est optionnel et ne nécessite aucune migration SQL ni réimportation FHIR. La sélection du graphique peut être automatique ; il n'est pas nécessaire de préciser son type dans la question.

Les fichiers HTML générés sont enregistrés dans `data/processed/charts/`. Pour ouvrir le dernier graphique.

```powershell
$chart = Get-ChildItem data/processed/charts/*.html | Sort-Object LastWriteTime -Descending | Select-Object -First 1
if ($chart) { Invoke-Item $chart.FullName }
```

Voir le [guide de la Phase 6](docs/phase6_analytics.md).

### 9. Lancer l'application web

Une fois PostgreSQL démarré, les ressources FHIR importées, les permissions vérifiées et le RAG indexé.

**Terminal 1 — backend, à la racine, environnement Python activé** —

```powershell
python -m pip install -r backend/requirements-api.txt
python -m backend.app.security.check_permissions
python -m uvicorn backend.app.api.main:app --host 127.0.0.1 --port 8000 --reload --reload-dir backend
```

La documentation de l'API est accessible sur http://127.0.0.1:8000/docs.

**Terminal 2 — frontend** —

```powershell
cd frontend
npm ci
npm run dev
```

Ouvrir http://127.0.0.1:5173. React communique avec FastAPI par HTTP via le proxy Vite. La clé Gemini et les identifiants PostgreSQL restent côté backend.

Pour tester et compiler le frontend.

```powershell
npm test
npm run build
cd ..
```

Le frontend compilé peut aussi être servi par FastAPI sur le seul port 8000 (sans Vite). Voir le [guide de la Phase 7](docs/phase7_api_ui.md) pour les détails, le diagnostic et la validation.

### 10. Reproduire l'évaluation finale

Depuis la racine du dépôt, après configuration du backend et de l'index RAG.

```powershell
python -m evaluation.run_phase8 compare --report phase8_compare_reproduction.json --batch-size 5 --delay 5
python -m evaluation.run_phase8 agent --report phase8_agent_reproduction.json --batch-size 5 --delay 5
```

Relancer chaque commande si nécessaire jusqu'à `complete = true`. Les résultats du 31 décembre sont déjà complets ; cette étape est facultative.

Pour arrêter PostgreSQL sans effacer les données.

```powershell
docker compose down
```

Ne pas ajouter `-v` si les données doivent être conservées.

## Structure du dépôt

```text
clinanalytics-ai/
├── backend/              # Text-to-SQL, RAG, agent, sécurité, analyses, API
├── frontend/             # React, TypeScript, Vite et Plotly.js
├── evaluation/           # Évaluations et test navigateur
├── knowledge/            # Corpus de connaissances cliniques
├── data/
│   ├── ingestion/        # Parsing, mapping, validation et import FHIR
│   ├── sql/              # Initialisation, schémas et permissions
│   ├── raw/fhir/         # Données locales non versionnées
│   └── processed/        # Données, rapports, graphiques et audit non versionnés
├── docs/                 # Documentation technique
├── docker-compose.yml
├── .env.example
└── README.md
```

## Roadmap

| Phase | État |
|---|---|
| 1. FHIR Data Engineering | ETL et documentation validés |
| 2. Text-to-SQL | Baseline évaluée |
| 3. RAG et couche sémantique | Validée ; apport du RAG mesuré en phase 8 |
| 4. Agent LangGraph | Validée ; mémoire conversationnelle opérationnelle |
| 5. Sécurité, fiabilité et traçabilité renforcées | Validée ; 96 tests et 21 contrôles des permissions réussis |
| 6. Statistiques et visualisations | Validée fonctionnellement ; 132 tests cumulés réussis |
| 7. API FastAPI et interface React | Validée ; synthèse encadrée, refonte ergonomique et tests de régression réussis |
| 8. Benchmark comparatif et livraison | Terminée ; 60 plans et 12 tours évalués |

## Documentation

- [Data Engineering et ETL](docs/data_engineering.md)
- [Dictionnaire de données et mapping FHIR](docs/data_dictionary.md)
- [Qualité des données et limites](docs/data_quality.md)
- [Text-to-SQL — architecture, sécurité et évaluation](docs/phase2_text_to_sql.md)
- [RAG et enrichissement sémantique](docs/phase3_rag.md)
- [Agent LangGraph et mémoire conversationnelle](docs/phase4_agent.md)
- [Sécurité, fiabilité et traçabilité](docs/phase5_security.md)
- [Statistiques et visualisations](docs/phase6_analytics.md)
- [API FastAPI, interface et synthèse](docs/phase7_api_ui.md)
- [Évaluation finale et livraison](docs/phase8_evaluation.md)

## Sécurité et limites

L'import local utilise un compte administrateur, **distinct** du rôle `clinanalytics_reader` réservé à l'analyse. Le pipeline, y compris l'agent LangGraph, applique une validation SQL renforcée, des transactions en lecture seule et des limites d'exécution. La CLI et le backend web vérifient les permissions au démarrage et journalisent les métadonnées des analyses sans enregistrer les prompts ni les résultats SQL dans le journal d'audit. Les tracebacks détaillés sont réservés au diagnostic local et ne doivent pas être exposés au navigateur ni publiés. Le journal local n'est ni chiffré ni inviolable. Les fichiers de visualisation peuvent contenir des valeurs individuelles synthétiques et restent locaux. Les secrets, données brutes, graphiques générés et résultats locaux ne doivent pas être publiés.

Le modèle relationnel est un sous-ensemble de FHIR adapté à ce projet. Les résultats sont obtenus sur des données synthétiques et ne sont pas validés pour un usage clinique.

