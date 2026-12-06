# Phase 1 — Data Engineering

[Retour au README](../README.md)

## 1. Objectif

Construire un pipeline ETL reproductible convertissant un export FHIR R4 de Synthea en une base relationnelle adaptée aux requêtes analytiques. La transformation est indépendante du futur backend et du LLM. Les fichiers sources restent inchangés.

## 2. Infrastructure

| Composant | Configuration de développement |
|---|---|
| Machine hôte | Windows, PowerShell, Python dans `.venv` |
| Docker Compose | Service `db`, conteneur `clinanalytics-db` |
| Image | `pgvector/pgvector:pg16` |
| PostgreSQL | 16.16 observé, Debian Linux dans le conteneur |
| Base | `clinanalytics` |
| Port hôte | `127.0.0.1:15432` |
| Port conteneur | `5432` |
| Volume | `postgres_data` |
| Schémas | `clinical` (données), `knowledge` (RAG futur), `app` (application future) |

```mermaid
flowchart LR
    A[Python sur Windows] -->|psycopg TCP 127.0.0.1:15432| B[Port publié Docker]
    B -->|5432| C[(PostgreSQL)]
    C --- D[(Volume postgres_data)]
```

Docker redirige le port publié vers PostgreSQL. Le port 5433 initialement envisagé était déjà occupé sur Windows ; le passage à 15432 a résolu le conflit sans modifier le port interne. Le binding à `127.0.0.1` limite l'exposition au réseau local de la machine hôte. Si le backend est conteneurisé plus tard sur le même réseau Compose, il pourra joindre `db:5432`.

`00_init.sql` est monté dans le répertoire d'initialisation de l'image ; il s'exécute sur un volume neuf. `schema.sql` crée les six tables et leurs index dans une transaction séparée. Le compte de chargement est administrateur pour le MVP ; un rôle de lecture restreinte devra être créé avant le Text-to-SQL.

## 3. Source et périmètre

- Export Synthea FHIR R4, données synthétiques, 114 fichiers JSON.
- 112 Bundles `transaction` contenant les dossiers patients.
- Deux Bundles `batch` : `hospitalInformation1795617000174.json` (280 Organization, 281 Location) et `practitionerInformation1795617000174.json` (280 Practitioner, 280 PractitionerRole).
- 72 141 ressources retenues : Patient, Organization, Encounter, Condition, Observation.
- 25 622 composants d'observations supplémentaires, extraits de 2 851 observations composées.

Les instructions `request.method`, `request.url` ou `ifNoneExist` ne sont pas exécutées comme des requêtes HTTP : le pipeline exploite le contenu des ressources. Les autres types (Procedure, MedicationRequest, Claim, etc.) sont hors périmètre du MVP.

## 4. Modules et flux de traitement

| Module | Entrée | Sortie / responsabilité |
|---|---|---|
| `explore_fhir.py` | JSON | Inventaire des Bundles et ressources |
| `inspect_fhir.py` | JSON | Champs, identifiants, formats de référence, exemples |
| `audit_fhir.py` | JSON | Audit des références et types de valeurs |
| `parser.py` | Chemins des JSON | Objets `FHIRBundle`, index local et global |
| `mapper.py` | Bundle + index | Dictionnaire de lignes par table |
| `validator.py` | Lignes transformées | Contrôles, compteurs, warnings, exceptions |
| `loader.py` | Connexion et lignes | UPSERT paramétrés et compteurs SQL |
| `import_fhir.py` | Dataset + configuration | Orchestration, réconciliation, commit/rollback |
| `check_*.py` | Dataset | Tests d'intégration locaux par module |

### 4.1 Extract — parser

`parse_bundle()` charge un fichier, vérifie le type Bundle (`batch` ou `transaction`), sélectionne les ressources cibles et construit un index des `fullUrl` propres au Bundle. Un objet `FHIRBundle` (dataclass) contient le chemin, le type, les ressources et cet index.

`iter_bundles()` est un générateur (`yield`) : il produit les Bundles successivement et évite de stocker l'intégralité des objets sources en mémoire. La liste des chemins, l'index des organisations et les clés déjà rencontrées restent toutefois en mémoire.

`build_organization_index()` crée un dictionnaire global `(identifier.system, identifier.value) -> set[organization_id]`. Les recherches dans les dictionnaires sont en temps moyen constant ; plusieurs correspondances sont considérées comme ambiguës.

**Références supportées :**

| Format | Résolution |
|---|---|
| `urn:uuid:...` | Correspondance exacte avec `entry.fullUrl` dans le Bundle ; contrôle du type cible ; récupération de `resource.id` |
| `Organization?identifier=system|value` | Recherche dans l'index global des identifiants ; exactement une organisation doit correspondre |

Le résolveur n'effectue aucun appel à un serveur FHIR. Les références absentes, non résolues, ambiguës ou de type incorrect déclenchent une exception. Il ne prétend pas couvrir les références absolues, relatives, contenues ou versionnées de tous les exports FHIR.

### 4.2 Transform — mapper

`map_bundle()` distribue les ressources vers les fonctions `map_patient`, `map_organization`, `map_encounter`, `map_condition`, `map_observation`, `map_observation_component`.

- Les identifiants et références deviennent des chaînes de caractères utilisées comme clés relationnelles.
- Les dates sont converties en `date` / `datetime` avec fuseau ; les valeurs numériques en `Decimal` à partir du nombre lu dans le JSON.
- Les concepts principaux sont projetés vers `code`, `code_system`, `description` et les codifications complètes vers `code_codings` (JSONB).
- Le mapper privilégie LOINC pour Observation et ses composants, SNOMED CT pour Condition et les types Encounter. Si aucun code préféré n'est disponible, il sélectionne une autre codification exploitable. Il ne traduit pas les terminologies.
- Les observations numériques, qualitatives et textuelles sont stockées selon leur type. Les observations composées génèrent une ligne parente et des lignes enfants indexées à partir de zéro.
- Les valeurs absentes restent `None` (SQL NULL) et ne sont pas remplacées par zéro. Les unités originales sont conservées sans conversion.

Le mapper ne dépend ni de Docker, ni de psycopg, ni de SQL. Le détail champ par champ est dans [data_dictionary.md](data_dictionary.md).

### 4.3 Validate — contrôles

Une instance `DataValidator` est créée pour chaque exécution ; elle conserve des ensembles de clés et des compteurs globaux. Les données sont vérifiées avant leur insertion, Bundle par Bundle. Le contrôle porte notamment sur les doublons, les références, la cohérence patient-consultation, les types de valeurs, la présence de composants, les dates et les codifications. Une erreur bloquante interrompt le pipeline ; les warnings sont comptabilisés sans correction automatique.

Les règles et preuves de test sont détaillées dans [data_quality.md](data_quality.md).

### 4.4 Load — PostgreSQL

`connect_db()` charge `.env` avec python-dotenv et ouvre une connexion psycopg 3. `adapt_value()` utilise `Jsonb` pour les colonnes JSON. Les dates, Decimal, booléens et valeurs nulles sont transmis via les adaptateurs du driver.

`build_upsert_query()` construit les instructions `INSERT ... ON CONFLICT ... DO UPDATE` ; les identifiants SQL sont composés avec `sql.Identifier`, les valeurs sont transmises séparément via des paramètres. Les tables autorisées sont définies explicitement dans `CONFLICT_KEYS`.

`load_table()` utilise `executemany` par lots de 1 000 lignes maximum par table et Bundle. Cette taille est un choix initial, non optimisé par benchmark. Le nombre d'appels réseau ne se déduit pas directement du nombre de lots.

Ordre d'insertion : les Bundles `batch` d'abord, puis les `transaction`. Au sein de chaque Bundle : patients, organizations, encounters, conditions, observations, observation_components. Les parents sont ainsi disponibles avant les enfants dans ce jeu.

### 4.5 Orchestration et atomicité

```mermaid
flowchart TD
    A[Construire index des organisations] --> B[Ouvrir connexion et transaction]
    B --> C[Batch puis transaction : parser / mapper / valider / charger]
    C --> D{Tous les Bundles traités ?}
    D -- Non --> C
    D -- Oui --> E{Compteurs validés = chargés = base ?}
    E -- Non --> H[Rollback]
    E -- Oui --> F{Dry run ?}
    F -- Oui --> H
    F -- Non --> G[Commit]
    C -. Exception .-> H
```

Une transaction unique couvre toutes les écritures. En cas d'exception, le context manager psycopg annule la transaction et ferme la connexion. Le dry run réalise les opérations d'écriture puis effectue explicitement un rollback. Les séquences d'identité PostgreSQL ne sont pas transactionnelles au même sens que les lignes : les valeurs réservées peuvent être perdues lors d'un rollback.

La réconciliation exige l'égalité des compteurs du validator, du loader (lignes traitées, pas uniquement insérées) et de la base entière. Le pipeline suppose un jeu statique dédié et un seul processus d'importation. Il ne prend pas en charge les données supplémentaires d'un autre export, les suppressions, le versionnement ni le chargement concurrent.

Les clés de conflit sont les identifiants primaires, sauf pour les composants : `(observation_id, component_index)`. Cela vise l'idempotence logique sur un même jeu. Un nouveau chargement peut néanmoins effectuer des écritures physiques et avancer la séquence des composants ; la stabilité de contenu reste à tester.

## 5. Exécution et vérification

Voir les étapes de configuration et commandes dans le [README](../README.md). Les rapports d'exploration et de validation sont locaux ; `check_validator.py` produit `data/processed/reports/validation_report.json`. Le rapport de l'orchestrateur est affiché dans le terminal ; aucune persistance automatique de ce rapport n'a encore été implémentée.

Mesures observées sur la machine de développement : dry run 20,36 s ; import réel 91,44 s. Les deux opérations ont réconcilié 97 763 lignes. Le dry run a laissé les tables vides. Les écarts de temps n'ont pas fait l'objet d'un profilage ; on ne peut pas les attribuer au seul commit.

## 6. Limites et suites

- Jeu synthétique réduit, sans garantie de représentativité clinique.
- Modèle analytique sélectif, pas de validation exhaustive de profils FHIR, pas de serveur FHIR ni de normalisation inter-terminologies.
- Pas de gestion des mises à jour complexes ou des suppressions ; pas de staging, de reprise partielle ou de journal d'import persistant.
- Les valeurs JSONB gardent certaines structures d'origine, pas les documents FHIR complets. Les fichiers sources doivent rester disponibles pour une traçabilité complète.
- Les questionnaires et textes libres peuvent contenir des informations sensibles ; usage synthétique uniquement et politique de minimisation requise avant tout usage réel.
- Avant d'intégrer le LLM : rôle de lecture dédié, validation SQL, limites d'exécution, couche sémantique, journalisation et tests de sécurité.
