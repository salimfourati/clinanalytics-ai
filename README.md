# ClinAnalytics AI

**FHIR-based Agentic Healthcare Data Analyst**

Projet personnel d'intelligence artificielle appliquée à l'analyse conversationnelle de données de santé synthétiques. L'objectif est de permettre à un utilisateur de poser des questions en langage naturel, d'obtenir des résultats calculés à partir d'une base clinique et de comprendre les sources, les règles métier et les requêtes SQL utilisées.

> État : Phase 1 — ETL FHIR R4 vers PostgreSQL opérationnel. L'importation réelle et le rollback ont été vérifiés. Le test de réimportation reste à documenter. Les fonctionnalités IA et l'interface sont à développer.

## Objectifs et périmètre

- Transformer des Bundles FHIR R4 en données relationnelles exploitables.
- Développer un système Text-to-SQL puis une couche sémantique RAG et un agent contrôlé.
- Produire des analyses statistiques et des visualisations traçables.
- Évaluer la justesse des résultats, le traitement des ambiguïtés et la sécurité des requêtes.

Le projet utilise des données synthétiques uniquement. Il ne vise ni le diagnostic, ni la recommandation thérapeutique, ni la mise en production clinique. Il ne constitue pas un serveur FHIR complet.

## Architecture

**Implémenté — Phase 1 :**

```mermaid
flowchart TD
    A[Bundles Synthea FHIR R4] --> B[Parser Python]
    B --> C[Mapper relationnel]
    C --> D[Validator]
    D --> E[Loader psycopg]
    E --> F[(PostgreSQL 16 / clinical)]
    G[import_fhir.py] -. orchestre .-> B
    G -. orchestre .-> C
    G -. orchestre .-> D
    G -. orchestre .-> E
```

**Architecture cible (non encore implémentée) :** React / TypeScript → FastAPI → agent LangGraph / LLM → outils SQL, statistiques et visualisation. PostgreSQL hébergera les données cliniques et pgvector les embeddings des connaissances (schémas, définitions métier, exemples SQL), pas les dossiers patients. Le fournisseur LLM reste à choisir. L'agent devra utiliser un rôle SQL de lecture restreinte.

## Technologies

| Phase 1 — en usage | Suite — envisagée |
|---|---|
| Python 3.12 (environnement de développement), JSON, FHIR R4 | FastAPI, Pydantic, React, TypeScript, Vite |
| PostgreSQL 16, pgvector, Docker Compose | LangGraph, LangChain, embeddings, RAG |
| psycopg 3, python-dotenv | SQLAlchemy, SQLGlot, Pandas, SciPy, Plotly |
| SQL, Git, scripts d'audit et de contrôle | Pytest, évaluation Text-to-SQL, CI |

## Données et résultats de la Phase 1

Source : [Synthea — Synthetic Patient Records](https://synthetichealth.github.io/downloads.html), export FHIR R4. Le jeu utilisé contient 114 Bundles (112 `transaction`, 2 `batch`). Les ressources Patient, Organization, Encounter, Condition et Observation sont retenues ; les composants des observations sont extraits séparément.

| Table | Lignes importées |
|---|---:|
| patients | 112 |
| organizations | 280 |
| encounters | 7 548 |
| conditions | 4 017 |
| observations | 60 184 |
| observation_components | 25 622 |
| **Total** | **97 763** |

143 498 références résolues, aucune référence invalide détectée ; 0 warning selon les règles actuelles ; 3 tests négatifs réussis ; 100 % de réconciliation des nombres de lignes. Dry run : 20,36 s, rollback vérifié. Import réel : 91,44 s. Ces durées sont deux observations locales, pas un benchmark. Les contrôles ne démontrent pas la validité médicale ni l'exactitude de chaque champ.

## Organisation du dépôt

```text
clinanalytics-ai/
├── .env.example
├── .gitignore
├── docker-compose.yml
├── README.md
├── backend/                     # socle initial, API à développer
├── data/
│   ├── __init__.py
│   ├── raw/fhir/                # local, ignoré par Git
│   ├── processed/               # local, ignoré par Git
│   ├── ingestion/
│   │   ├── __init__.py
│   │   ├── explore_fhir.py
│   │   ├── inspect_fhir.py
│   │   ├── audit_fhir.py
│   │   ├── parser.py
│   │   ├── mapper.py
│   │   ├── validator.py
│   │   ├── loader.py
│   │   ├── import_fhir.py
│   │   ├── check_parser.py
│   │   ├── check_mapper.py
│   │   ├── check_validator.py
│   │   └── requirements.txt
│   └── sql/
│       ├── 00_init.sql
│       └── schema.sql
└── docs/
    ├── data_engineering.md
    ├── data_dictionary.md
    └── data_quality.md
```

Arborescence centrée sur la Phase 1 ; les dossiers vides et futurs modules ne sont pas forcément visibles dans Git.

## Installation et reproduction locale (Windows PowerShell)

Prérequis : Git, Python 3.12, Docker Desktop avec Docker Compose, accès au dépôt et aux données Synthea. Exécuter les commandes depuis la racine du dépôt. Si nécessaire, cloner le dépôt depuis son URL GitHub avant de commencer.

### 1. Environnement Python

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r data/ingestion/requirements.txt
```

### 2. Configuration PostgreSQL

Créer `.env` à partir de `.env.example` uniquement s'il n'existe pas déjà :

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

Configuration attendue (exemple, remplacer le mot de passe) :

```dotenv
POSTGRES_DB=clinanalytics
POSTGRES_USER=clinanalytics_admin
POSTGRES_PASSWORD=change_me
POSTGRES_PORT=15432
```

Le port hôte `15432` doit être libre ; le port interne PostgreSQL est `5432`. Ne jamais versionner `.env`. Le mot de passe initial est appliqué lors de la création du volume, pas à chaque redémarrage.

```powershell
docker compose config --quiet
docker compose up -d
docker compose ps
```

Attendre que le service `db` soit `healthy`. Vérifier PostgreSQL et pgvector :

```powershell
docker compose exec db psql -U clinanalytics_admin -d clinanalytics -c "SELECT extname, extversion FROM pg_extension WHERE extname='vector';"
docker compose exec db psql -U clinanalytics_admin -d clinanalytics -c "SELECT '[1,2,3]'::vector <-> '[1,2,4]'::vector AS distance;"
```

La distance attendue vaut `1`. `00_init.sql` crée les schémas `clinical`, `knowledge`, `app` et l'extension `vector` au premier démarrage d'un volume neuf. Sur un volume déjà initialisé, vérifier leur existence ; ne pas effacer le volume pour relancer l'initialisation.

### 3. Créer le schéma clinique (une seule fois sur une base neuve)

```powershell
docker compose cp data/sql/schema.sql db:/tmp/clinanalytics-schema.sql
docker compose exec db psql -U clinanalytics_admin -d clinanalytics -v ON_ERROR_STOP=1 -f /tmp/clinanalytics-schema.sql
docker compose exec db psql -U clinanalytics_admin -d clinanalytics -c '\dt clinical.*'
```

Si les six tables existent déjà, ne pas réexécuter `schema.sql` : il ne s'agit pas d'une migration idempotente. Aucun redémarrage du conteneur n'est requis.

### 4. Préparer les données

Télécharger un export FHIR R4 depuis la page Synthea (jeu de démonstration de 100 patients utilisé comme point de départ), puis extraire les JSON dans `data/raw/fhir/`. Le jeu observé contient 112 patients ; l'intitulé de téléchargement ne suffit pas à garantir les mêmes effectifs pour un autre export. Le nom exact de l'archive et son empreinte ne sont pas consignés.

```powershell
(Get-ChildItem data/raw/fhir -Recurse -Filter *.json -File).Count
python data/ingestion/explore_fhir.py
python data/ingestion/inspect_fhir.py
python data/ingestion/audit_fhir.py
```

### 5. Contrôler et charger

```powershell
python -m data.ingestion.check_parser
python -m data.ingestion.check_mapper
python -m data.ingestion.check_validator
python -m data.ingestion.import_fhir --dry-run
python -m data.ingestion.import_fhir
```

Les scripts `check_mapper` et `check_validator` contiennent les effectifs de référence de ce jeu ; les adapter de manière explicite si le jeu change. Le dry run réalise les insertions puis les annule : il ne doit pas modifier les lignes persistantes (les séquences peuvent avancer).

Pour tester une réimportation du même jeu, exécuter de nouveau `python -m data.ingestion.import_fhir` et vérifier la stabilité des six compteurs.

### 6. Interroger la base

```powershell
docker compose exec db psql -U clinanalytics_admin -d clinanalytics -P pager=off
```

```sql
SELECT gender, COUNT(*) AS patient_count
FROM clinical.patients GROUP BY gender;

SELECT encounter_class, COUNT(*) AS encounter_count
FROM clinical.encounters GROUP BY encounter_class
ORDER BY encounter_count DESC;
```

Quitter `psql` avec `\q`. Pour arrêter les services sans supprimer les données : `docker compose down` (sans `-v`).

## Roadmap

| Phase | État |
|---|---|
| 1 — FHIR Data Engineering | ETL et premier import validés ; clôture documentaire et réimportation à finaliser |
| 2 — LLM, Structured Outputs et Text-to-SQL | À faire |
| 3 — RAG et Semantic Layer | À faire |
| 4 — Agent contrôlé avec LangGraph | À faire |
| 5 — Sécurité, fiabilité et traçabilité | À faire |
| 6 — Statistiques et visualisation | À faire |
| 7 — API FastAPI et interface React | À faire |
| 8 — Benchmark et livraison | À faire |

## Documentation technique

- [Data Engineering — architecture et ETL](docs/data_engineering.md)
- [Data Dictionary — mapping FHIR et modèle relationnel](docs/data_dictionary.md)
- [Data Quality — audits, tests et limites](docs/data_quality.md)

## Sécurité et limites

Le chargement local utilise temporairement un compte administrateur. Ne pas utiliser ce compte pour un futur agent LLM. Les secrets, données brutes, exemples et rapports locaux ne doivent pas être publiés. Le modèle analytique est sélectif, spécifique à ce jeu et ne remplace pas un système clinique. Les données synthétiques ne sont pas représentatives d'une population réelle.
