# ClinAnalytics AI

**FHIR-based Agentic Healthcare Data Analyst**

ClinAnalytics AI est un projet personnel d'analyse conversationnelle de données de santé synthétiques. Il vise à permettre l'interrogation d'une base clinique en langage naturel, avec des réponses calculées, des requêtes SQL vérifiables et, à terme, des analyses statistiques et des visualisations.

**État du projet (25 décembre 2026) :** ingestion FHIR R4, Text-to-SQL, RAG et agent conversationnel LangGraph opérationnels. **65/65 tests réussis** et **95 % d'exactitude** pour la baseline Text-to-SQL sur un jeu d'évaluation de 20 cas. L'évaluation comparative complète du RAG reste à finaliser.

## Fonctionnalités

| Disponible | En développement |
|---|---|
| Import de Bundles FHIR R4 vers PostgreSQL | Sécurité, fiabilité et traçabilité renforcées |
| Validation et contrôle qualité des données | Outils statistiques et visualisations |
| Génération et exécution contrôlée de SQL en langage naturel | API FastAPI et interface React |
| Évaluation fonctionnelle du Text-to-SQL | |
| Couche sémantique RAG | |
| Agent LangGraph et mémoire conversationnelle | |

Le projet ne traite que des données synthétiques et n'a pas vocation à fournir des diagnostics, des recommandations thérapeutiques ou un service clinique en production. Il ne constitue pas un serveur FHIR.

## Architecture

```mermaid
flowchart TD
    F[Bundles Synthea FHIR R4] --> ETL[ETL Python : parsing, mapping, validation]
    ETL --> DB[(PostgreSQL 16 : clinical)]
    K[Corpus de connaissances cliniques] --> EMB[Embeddings multilingues]
    EMB --> KD[(PostgreSQL 16 : knowledge + pgvector)]

    Q[Question en langage naturel] --> CT
    M[(Mémoire conversationnelle en RAM)] -. Historique .-> CT

    subgraph AG[Orchestration LangGraph]
        CT[Contextualisation de la question]
        CT -- Question résolue --> QE[Embedding de la question]
        CT -- Ambiguïté ou erreur --> RESP[Réponse ou clarification]
        QE --> RET[Recherche vectorielle top 5]
        RET -- Contexte disponible --> LLM[Gemini : génération d'un QueryPlan]
        RET -- Erreur --> RESP
        LLM --> G{Question répondable ?}
        LLM -- Erreur API --> RESP
        G -- Non --> RESP
        G -- Oui --> V[Validation SQL avec SQLGlot]
        V -- SQL autorisé --> R[Exécution SQL en lecture seule]
        V -- SQL rejeté --> RESP
        R -- Erreur SQL --> RESP
        RES[Résultats et SQL traçable] --> RESP
        RESP -- Synthèse facultative --> SYN[Reformulation Gemini]
        RESP -- Sinon --> H[Mémorisation du tour utile]
        SYN --> H
    end

    KD --> RET
    R --> DB
    DB --> RES
    H --> M
```

**Implémenté :** ETL FHIR, Text-to-SQL, couche RAG fondée sur `pgvector` et orchestration conversationnelle avec LangGraph. Le RAG exploite les connaissances du schéma et les définitions métier ; les dossiers patients ne sont pas vectorisés. **Architecture cible :** interface React/TypeScript, API FastAPI et outils analytiques.

### Stack technique

- **Données :** FHIR R4, Python 3.12, PostgreSQL 16, psycopg 3, Docker Compose.
- **IA et requêtes :** Gemini (`gemini-3.1-flash-lite`), `google-genai`, Pydantic, SQLAlchemy Core, SQLGlot.
- **RAG :** pgvector, Sentence Transformers, `intfloat/multilingual-e5-small`, PyYAML.
- **Tests :** Pytest, jeux d'évaluation de 20 cas (Text-to-SQL) et 30 cas (comparaison Baseline/RAG).
- **Orchestration :** LangGraph, `InMemorySaver` pour la mémoire conversationnelle.
- **À venir :** LangChain, FastAPI, React, TypeScript, Pandas, SciPy et Plotly.

## Résultats

### Ingestion FHIR — Phase 1

Source : [Synthea — Synthetic Patient Records](https://synthetichealth.github.io/downloads.html), export FHIR R4 contenant **114 Bundles** (112 `transaction`, 2 `batch`).

| Table | Lignes |
|---|---:|
| `patients` | 112 |
| `organizations` | 280 |
| `encounters` | 7 548 |
| `conditions` | 4 017 |
| `observations` | 60 184 |
| `observation_components` | 25 622 |
| **Total** | **97 763** |

**Contrôles :** 143 498 références résolues, aucune référence invalide détectée, aucun avertissement selon les règles actuelles, trois tests négatifs réussis et réconciliation complète des nombres de lignes. Le dry run (20,36 s) et l'import réel (91,44 s) sont des mesures locales ponctuelles, non des benchmarks.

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

| Métrique | Résultat préliminaire |
|---|---:|
| Tests backend (cumulés) | 49/49 |
| Retrieval Hit@5 | 100 % |
| Retrieval Recall@5 | 100 % |

**Statut :** implémentation terminée et validée fonctionnellement. L'évaluation comparative complète, prévue sur 30 questions, reste à finaliser en raison des erreurs intermittentes de l'API Gemini. Les résultats de recherche sémantique sont préliminaires.

### Agent LangGraph et mémoire conversationnelle — Phase 4

- Orchestration du pipeline RAG et Text-to-SQL avec LangGraph.
- Mémoire conversationnelle à court terme.
- Contextualisation des questions de suivi.
- Gestion des ambiguïtés et des erreurs d'exécution.
- Reformulation facultative des résultats SQL par le LLM.
- Validation fonctionnelle : 65/65 tests unitaires réussis (49 précédents et 16 nouveaux).

**Limites :** la mémoire conversationnelle exploite les quatre derniers tours utiles et disparaît au redémarrage. La synthèse par Gemini est facultative et limitée aux agrégats numériques scalaires ; le résultat SQL exact reste la référence.

## Installation locale

**Prérequis :** Python 3.12, Docker Desktop avec Docker Compose, Git et un export Synthea FHIR R4. Les commandes suivantes s'exécutent depuis la racine du dépôt dans **Windows PowerShell**.

### 1. Configurer Python et PostgreSQL

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r data/ingestion/requirements.txt

if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

Dans `.env`, configurer les paramètres de PostgreSQL :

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

À exécuter **une seule fois sur une base neuve** :

```powershell
docker compose cp data/sql/schema.sql db:/tmp/clinanalytics-schema.sql
docker compose exec db psql -U clinanalytics_admin -d clinanalytics -v ON_ERROR_STOP=1 -f /tmp/clinanalytics-schema.sql
```

`schema.sql` n'est pas une migration idempotente : ne pas le relancer si les tables existent.

### 3. Importer les données FHIR

Télécharger un export FHIR R4 depuis [Synthea](https://synthetichealth.github.io/downloads.html) et placer ses fichiers JSON dans `data/raw/fhir/`.

```powershell
python -m data.ingestion.check_parser
python -m data.ingestion.check_mapper
python -m data.ingestion.check_validator
python -m data.ingestion.import_fhir --dry-run
python -m data.ingestion.import_fhir
```

Le dry run annule les données insérées, mais les séquences PostgreSQL peuvent avancer. Les scripts de contrôle utilisent les effectifs du jeu de référence et doivent être adaptés à un autre export. Le téléchargement Synthea utilisé initialement ne dispose pas d'une empreinte d'archive consignée : un autre export peut produire des effectifs différents.

### 4. Utiliser le Text-to-SQL

Configurer le rôle SQL `clinanalytics_reader`, les dépendances et la clé Gemini selon le [guide de la Phase 2](docs/phase2_text_to_sql.md), puis exécuter :

```powershell
python -m backend.app.check_db
python -m backend.app.check_llm
python -m backend.app.cli "Combien de patients sont enregistrés ?"
```

**Tests et évaluation :**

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

Installer les dépendances de la phase 4, puis lancer l'assistant :

```powershell
python -m pip install -r backend/requirements-agent.txt
python -m backend.app.agent.cli --debug
```

Pour activer la reformulation facultative par Gemini :

```powershell
python -m backend.app.agent.cli --synthesize --debug
```

Utiliser `/new` pour ouvrir une nouvelle conversation et `exit` pour quitter. Voir le [guide de la Phase 4](docs/phase4_agent.md).

Pour arrêter PostgreSQL sans effacer les données :

```powershell
docker compose down
```

Ne pas ajouter `-v` si les données doivent être conservées.

## Structure du dépôt

```text
clinanalytics-ai/
├── backend/              # Text-to-SQL, RAG et agent LangGraph
├── evaluation/           # Évaluations Text-to-SQL et RAG
├── knowledge/            # Corpus de connaissances cliniques
├── data/
│   ├── ingestion/        # Parsing, mapping, validation et import FHIR
│   ├── sql/              # Initialisation, schémas et permissions
│   ├── raw/fhir/         # Données locales non versionnées
│   └── processed/        # Données locales non versionnées
├── docs/                 # Documentation technique
├── docker-compose.yml
├── .env.example
└── README.md
```

## Roadmap

| Phase | État |
|---|---|
| 1. FHIR Data Engineering | ETL validé ; documentation et réimportation à finaliser |
| 2. Text-to-SQL | Baseline évaluée ; clôture GitHub à effectuer |
| 3. RAG et couche sémantique | Fonctionnel ; évaluation comparative complète à finaliser |
| 4. Agent LangGraph | Validée ; mémoire conversationnelle opérationnelle |
| 5. Sécurité, fiabilité et traçabilité renforcées | À faire |
| 6. Statistiques et visualisations | À faire |
| 7. API FastAPI et interface React | À faire |
| 8. Benchmark comparatif et livraison | À faire |

## Documentation

- [Data Engineering et ETL](docs/data_engineering.md)
- [Dictionnaire de données et mapping FHIR](docs/data_dictionary.md)
- [Qualité des données et limites](docs/data_quality.md)
- [Text-to-SQL : architecture, sécurité et évaluation](docs/phase2_text_to_sql.md)
- [RAG et enrichissement sémantique](docs/phase3_rag.md)
- [Agent LangGraph et mémoire conversationnelle](docs/phase4_agent.md)

## Sécurité et limites

L'import local utilise un compte administrateur, **distinct** du rôle `clinanalytics_reader` réservé à l'analyse. Le pipeline, y compris l'agent LangGraph, applique une validation SQL, des transactions en lecture seule et des limites d'exécution. Les secrets, données brutes et résultats locaux ne doivent pas être publiés.

Le modèle relationnel est un sous-ensemble de FHIR adapté à ce projet. Les résultats sont obtenus sur des données synthétiques et ne sont pas validés pour un usage clinique.
