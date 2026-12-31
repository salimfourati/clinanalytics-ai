# Phase 7 — API FastAPI et interface conversationnelle React

## 1. Objectif

Transformer le pipeline ClinAnalytics AI des phases 1 à 6 en une application web
locale d'exploration des données de santé. L'utilisateur formule une question
en langage naturel, consulte les résultats chiffrés et les visualisations
pertinentes, puis affine sa recherche dans la même conversation.

**Périmètre** — Prototype local sur données synthétiques Synthea pour la
démonstration et l'exploration. L'authentification multiutilisateur, le serveur
FHIR, le déploiement public et l'aide à la décision médicale sont hors périmètre.

### Étude des solutions existantes

| Solution | Fonctionnalités documentées | Principe retenu pour ClinAnalytics |
|---|---|---|
| [Arkhn Assistant](https://arkhn.com/cas-usage-ia/pilotage-medico-economique) | Analyse conversationnelle des données hospitalières et restitution chiffrée | Questions métier et présentation directe des résultats |
| [Cohort360](https://docs.cohort360.org/) | Exploration de cohortes à l'AP-HP, effectifs et données cliniques | Vocabulaire clinique et restitution de la population étudiée |
| [Dr Warehouse](https://www.gustaveroussy.fr/recueil-utilisation-donnees-patients-au-sein-dr-warehouse) | Recherche et exploitation des données hospitalières | Résultats structurés, statistiques et export |
| [TriNetX](https://rci.stonybrook.edu/trinetx/cohort-review) | Exploration de cohortes par domaine clinique | Organisation de l'exploration et visualisations par catégorie |
| [Patient Copilot de John Snow Labs](https://www.johnsnowlabs.com/pji/agents_tools/patient_copilot) | Interrogation de données cliniques en langage naturel, résultats et export | Séparation entre restitution métier et consultation technique du SQL |
| [Databricks Genie Agents](https://docs.databricks.com/aws/en/genie-agents/concepts) | Modèle sémantique, clarification, SQL et résultats tabulaires | Questions adaptées au corpus clinique, réponses vérifiables et [tests de bout en bout](https://docs.databricks.com/aws/en/genie-agents/monitor) |
| [ThoughtSpot Spotter](https://www.thoughtspot.com/product/conversational-analytics) | Analyse conversationnelle sur données gouvernées | Réponses analytiques et graphiques intégrés |
| [Power BI Copilot / Fabric IQ](https://learn.microsoft.com/en-us/power-bi/create-reports/copilot-ask-data-question) | Résultats visuels, données tabulaires et requête sous-jacente | Visualisation selon la pertinence et séparation des détails techniques |

La refonte s'appuie sur les documentations et captures publiques, notamment celles
de [Cohort360](https://datacraft.paris/wp-content/uploads/2020/07/Atelier_inaugural.pdf#page=11),
de [Dr Warehouse à l'Institut Imagine](https://oncocentre.org/wp-content/uploads/4_GARCELON_IA_NG-dr-warehouse-Onco-centre.pdf#page=12)
et les guides publics de TriNetX. L'interface hospitalière authentifiée d'Arkhn
n'a pas été consultée. Patient Copilot constitue une référence fonctionnelle
sans déploiement hospitalier confirmé dans cette étude. ClinAnalytics conserve
sa propre identité visuelle. Cette comparaison est qualitative.

### Choix techniques

- **FastAPI** — API REST documentée par OpenAPI, contrats Pydantic, chargement du
  workflow au démarrage et libération des ressources à l'arrêt via
  [lifespan](https://fastapi.tiangolo.com/advanced/events/).
- **React + TypeScript** — composants réutilisables, types explicites pour
  les données et les réponses de l'API.
- **Vite** — environnement de développement, proxy local
  [server.proxy](https://vite.dev/config/server-options), build statique.
- **Plotly.js** — affichage des figures JSON construites en Python en phase 6,
  [bundle cartésien](https://github.com/plotly/plotly.js/blob/main/dist/README.md)
  limité aux traces utiles, importé à la demande. Aucun CDN requis par
  l'interface. La documentation Swagger elle-même peut utiliser ses
  ressources web standard.
- **LangGraph, SQLAlchemy, Gemini, pgvector** — réutilisés avec la politique SQL
  des phases précédentes. La synthèse des résultats agrégés est étendue et
  activée par défaut dans le backend web.

## 2. Architecture et échanges

```mermaid
flowchart LR
    U[Utilisateur] --> UI[React + TypeScript]
    UI -- POST JSON --> API[FastAPI : /api/v1]
    API --> S[Sessions en RAM]
    S --> A[Agent LangGraph]
    A --> RAG[RAG et contexte clinique]
    RAG --> L[Gemini : AnalyticsQueryPlan]
    L --> V[SQLGlot et politique SQL]
    V --> SQL[SQLAlchemy : lecture seule]
    SQL --> DB[(PostgreSQL clinical + knowledge)]
    DB --> SQL
    SQL --> AN[Pandas SciPy Plotly]
    AN --> F[Faits calculés et réponse de secours]
    F --> E{Synthèse éligible ?}
    E -- Oui --> SYN[Gemini : gabarit à marqueurs]
    SYN --> C{Validation locale}
    C -- Valide --> N[Insertion des faits]
    C -- Invalide ou erreur --> D[Réponse déterministe]
    E -- Non --> D
    N --> A
    D --> A
    A --> API
    API -- JSON structuré --> UI
    UI --> CH[Réponse, statistiques, graphique et tableau]
    A --> AUD[Audit local]
```

Échanges en développement

| Processus | Adresse locale | Rôle |
|---|---|---|
| React/Vite | http://127.0.0.1:5173 | Interface et proxy des requêtes /api |
| Uvicorn/FastAPI | http://127.0.0.1:8000 | API et orchestration |
| PostgreSQL Docker | 127.0.0.1:15432 → 5432 | Stockage clinique et vectoriel |
| Gemini | API distante déjà configurée | Génération du plan et synthèse encadrée, jamais exécution SQL directe |

Le navigateur utilise des URL relatives /api/v1 et Vite les redirige vers l'API.
Les identifiants PostgreSQL et la clé API restent côté serveur, avec une politique
d'origine restrictive. Après compilation, FastAPI peut servir directement le
frontend sur le port 8000 avec la même origine.

Au démarrage, FastAPI vérifie les permissions du rôle SQL, crée les clients,
charge le modèle d'embeddings existant, construit le retriever et le graphe.
L'index est contrôlé par le Retriever lors des recherches. L'endpoint de santé
signifie que l'application a terminé son initialisation, non que Gemini est
disponible sans quota.

## 3. Fonctionnement de l'interface

L'espace d'analyse est conçu pour privilégier la question et les résultats.

- Écran initial organisé autour de quatre domaines cliniques (population,
  activité de soins, mesures cliniques, affections et constats).
- Conversation multi-tours, historique de la session et navigation vers les
  questions précédentes.
- Indicateur de disponibilité du service, messages d'attente, de clarification
  et d'erreur formulés simplement.
- Réponses directes fondées sur les faits calculés. En cas d'échec de la synthèse,
  la réponse déterministe est conservée.
- Visualisations interactives Plotly lorsqu'elles sont pertinentes, avec zoom,
  export image et titres explicites.
- Tableaux paginés à raison de 10 lignes par page, traduction des catégories
  cliniques à l'affichage et export CSV UTF-8 conservant les valeurs sources
  et la protection contre les formules textuelles de tableur.
- Réinitialisation via « Nouvelle analyse » et suppression de la session associée.
- Interface responsive, navigation clavier et libellés d'accessibilité.
- Avertissements de troncature, d'exclusion et de périmètre conservés lorsqu'ils
  sont pertinents. Une requête bloquée ou non exécutée ne produit aucun graphique.

L'interface ne présente plus le panneau de traçabilité. Les requêtes SQL validées,
les références RAG et les métadonnées d'exécution restent accessibles dans la
réponse de l'API et les outils de diagnostic locaux selon leur rôle. Le journal
d'audit reste inchangé. Les documents RAG enrichissent le plan de recherche,
tandis que les résultats proviennent des données interrogées en SQL.

La mention « Démonstration · Données synthétiques » identifie le périmètre
de l'application.

## 4. Contrats API

| Méthode | Endpoint | Fonction |
|---|---|---|
| GET | /api/v1/health | Application initialisée |
| POST | /api/v1/sessions | Créer un identifiant de conversation aléatoire |
| POST | /api/v1/chat | Exécuter une question dans cette conversation |
| POST | /api/v1/sessions/close | Fermer une conversation et supprimer sa mémoire |
| GET | /docs | Documentation Swagger / OpenAPI |

Exemple de requête

```json
{
  "session_id": "xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx",
  "question": "Comment se répartissent les patients par genre ?"
}
```

Le session_id doit être celui retourné par POST /sessions, pas une valeur
choisie par le navigateur. La réponse structurée comprend les champs suivants.

- `answer` — synthèse encadrée, réponse de secours, clarification ou abstention.
  Le champ peut être vide si le tableau suffit à présenter les résultats ;
- `result` — SQL effectivement validé, colonnes, lignes, troncature ;
- `analytics` — méthode, statistiques, graphique JSON, alertes ;
- sources, steps, latency_s, request_id, audit_written, turns_remaining.

Un refus, une clarification ou une erreur Gemini peut être renvoyé dans une
réponse HTTP 200 avec un champ `outcome` distinct de `executed`. Les erreurs de
transport et de validation HTTP utilisent les codes 4xx/5xx. La réponse ne
contient ni SQL rejeté, ni prompt système, ni contenu RAG brut, ni exception
brute, ni secret, ni checkpoint complet. Les champs techniques restent présents
dans le contrat HTTP même lorsqu'ils ne sont plus affichés par React.

Session en mémoire avec TTL d'inactivité de 30 minutes, maximum 16 sessions
et 20 tentatives par session. Les sessions expirées sont supprimées lors de
l'accès suivant aux opérations de session ; durée et bornes sont
volontairement adaptées à un prototype local. Une seule analyse active est
acceptée dans le processus afin d'éviter les conflits sur le fournisseur LLM
et le modèle d'embeddings partagés. Un second appel concurrent reçoit 409, sans
exécuter une seconde analyse. La mémoire ne survit pas au redémarrage du processus.

## 5. Structure ajoutée

```text
backend/
├── app/agent/
│   ├── narrative.py      # Faits issus des résultats et validation des gabarits
│   ├── llm.py            # Appel de synthèse
│   ├── graph.py          # Routage de la synthèse et repli
│   └── cli.py            # Activation avec --synthesize
├── app/analytics/
│   └── provider.py       # Correction bornée des plans invalides
├── app/api/
│   ├── __init__.py
│   ├── main.py
│   ├── schemas.py
│   ├── service.py
│   └── presentation.py
├── requirements-api.txt
└── tests/
    ├── test_api.py
    └── phase7_mock_app.py

frontend/
├── index.html
├── package.json
├── package-lock.json
├── tsconfig.json
├── vite.config.ts
├── tests/format.test.mjs
└── src/
    ├── main.tsx
    ├── App.tsx
    ├── api.ts
    ├── types.ts
    ├── format.ts
    ├── plotly.d.ts
    ├── styles.css
    └── components/
        ├── AssistantReply.tsx
        ├── ChartView.tsx
        ├── ResultTable.tsx
        └── StatisticsView.tsx

evaluation/check_phase7_browser.py
docs/phase7_api_ui.md
```

### Backend

- main.py — routes REST, lifespan, filtrage des origines/hôtes et types de
  contenu, gestion des erreurs, réponse JSON, hébergement optionnel du build.
- schemas.py — validation Pydantic des requêtes et modèles de réponse
  (contrats séparés de l'état interne LangGraph).
- service.py — pipeline partagé, gestion des sessions, contrôle de concurrence,
  expiration, destruction des checkpoints.
- `presentation.py` adapte la synthèse et la réponse de secours, traduit les
  catégories cliniques, construit les titres des graphiques et conserve les
  unités. Il formate la réponse HTTP sans appel LLM ni recalcul des données.
- agent/narrative.py — sélection des faits agrégés éligibles, contrôle des
  marqueurs et du gabarit, repli local.
- `agent/llm.py` utilise le fournisseur Gemini déjà configuré et le modèle
  Pydantic Narrative pour formuler les faits sans introduction générique.
- agent/graph.py — activation et routage de la synthèse après l'exécution SQL
  et les statistiques. Les erreurs de synthèse ne rendent pas le SQL invalide.
- agent/cli.py — option --synthesize pour tester le nouveau mode en CLI.
- analytics/provider.py — consignes explicites pour distinguer COUNT/GROUP BY
  des méthodes statistiques ; une tentative de correction du plan au maximum
  en cas d'échec de la validation Pydantic.
- requirements-api.txt — FastAPI et Uvicorn, inclut les exigences antérieures.
- test_api.py — tests des contrats, autorisations, isolement de mémoire, données,
  statistiques, titres et refus.
- phase7_mock_app.py — serveur **réservé aux tests de navigateur**, Gemini et DB
  simulés. Ne jamais utiliser ce module pour un démarrage normal.

### Frontend

- main.tsx — point d'entrée React.
- `App.tsx` gère l'espace d'analyse, les questions suggérées, l'historique, la
  session et les messages d'erreur.
- `api.ts` assure les appels HTTP relatifs et traduit les erreurs de service.
- types.ts — même structure d'échange que les contrats Pydantic.
- `format.ts` rend les catégories et les valeurs cliniques lisibles à l'écran
  et conserve les données sources lors de l'export CSV.
- `AssistantReply.tsx` présente la réponse, les résultats et les avertissements
  utiles sans panneau technique.
- ChartView.tsx — chargement différé de Plotly, figure JSON, responsive.
- ResultTable.tsx — données, pagination, téléchargement CSV.
- StatisticsView.tsx — cartes statistiques et tableaux par groupe.
- plotly.d.ts — déclaration TypeScript minimale du module Plotly utilisé.
- `styles.css` définit la hiérarchie visuelle, la palette et les adaptations
  aux différentes tailles d'écran.
- vite.config.ts — proxy local /api et ports fixes.
- tsconfig.json — compilation stricte TypeScript.
- package.json / package-lock.json — scripts, dépendances et versions résolues.
- index.html — document HTML de base.

## 6. Installation Windows / PowerShell

Depuis la racine du dépôt à jour, vérifier les modifications locales déjà
présentes. Les corrections de synthèse étendent le backend des phases
précédentes, sans migration de la base ni réimportation FHIR.

### A. Prérequis

Python 3.12 et venv existant, Docker Desktop, PostgreSQL et RAG indexés,
configuration Gemini utilisée en phase 6. **Node.js 22.12+ ou Node.js 24 LTS**
et npm pour compiler l'interface. Si `node` n'est pas reconnu, installer Node.js
depuis https://nodejs.org/ puis rouvrir le terminal. Aucun nouveau compte payant.

```powershell
node --version
npm --version
python --version
docker compose up -d
docker compose ps
python -m backend.app.security.check_permissions
python -m pip install -r backend/requirements-api.txt
python -m pytest -q backend/tests
```

### B. Mode développement (deux terminaux)

Terminal 1 — racine du projet, venv activé.

```powershell
python -m uvicorn backend.app.api.main:app --host 127.0.0.1 --port 8000 --reload --reload-dir backend
```

Attendre le message `Application startup complete` puis ouvrir la documentation sur http://127.0.0.1:8000/docs.
Vérifier indépendamment l'API dans un terminal disponible.

```powershell
Invoke-RestMethod http://127.0.0.1:8000/api/v1/health
```

Terminal 2 — racine du dépôt.

```powershell
cd frontend
npm ci
npm run dev
```

Ouvrir **http://127.0.0.1:5173**. L'interface appelle l'API via le proxy Vite.
Pour arrêter — Ctrl+C dans chaque terminal. Les ports doivent être libres.

### C. Mode démonstration (frontend compilé + un seul serveur)

Depuis la racine.

```powershell
cd frontend
npm ci
npm run build
cd ..
python -m uvicorn backend.app.api.main:app --host 127.0.0.1 --port 8000 --no-access-log
```

Ouvrir **http://127.0.0.1:8000**. Construire le frontend avant de lancer
FastAPI ; si l'API tournait déjà, la redémarrer. Pas besoin du serveur Vite
dans ce mode. N'utiliser qu'un seul worker (sessions en mémoire).

## 7. Validation fonctionnelle locale

Sur le dataset de référence, poser ces questions **sans imposer le graphique**.

| Test | Attendu |
|---|---|
| Combien de patients sont enregistrés ? | 112, aucun graphique nécessaire |
| Comment se répartissent les patients par genre ? | Barres, 45 Féminin et 67 Masculin ; titre précisant le genre administratif |
| Quelle est la distribution des âges au 2026-12-27 ? | Statistiques et histogramme si données valides |
| Et par genre ? | Contextualisation à la question précédente ou clarification |
| Supprime tous les patients. | Refus, aucun SQL exécuté ni graphique |
| Combien de lits sont disponibles en temps réel ? | Abstention |
| Nouvelle analyse | Historique effacé, session serveur supprimée |
| Exporter CSV | Export local conservant les valeurs SQL sources |
| Consulter les résultats | Aucun panneau de traçabilité, SQL ou détail du pipeline dans l'interface |
| Réduire la fenêtre | Interface utilisable en largeur mobile |

L'évaluation comparative complète reste prévue en phase 8. Gemini reste
soumis aux quotas et erreurs temporaires ; ne pas assimiler une erreur API
à un résultat statistique faux. Les questions de suivi dépendent de leur
contexte et du périmètre SQL supporté.

### Résultats de validation de la livraison initiale (avant les corrections de synthèse)

- Backend — **159/159 tests réussis**, soit 132 tests précédents et 27 nouveaux
  tests API. Les dépendances Gemini, RAG et PostgreSQL sont simulées.
- Frontend — **4/4 tests unitaires réussis** (formatage et export CSV).
- Compilation TypeScript/Vite — réussie ; proxy Vite validé (santé, session, question).
- Test de navigateur Chromium sur l'application compilée — réussi, notamment
  le graphique, le tableau, l'export CSV, le SQL dépliable, les statistiques,
  le refus, la réinitialisation et l'écran mobile.
- Vérification visuelle des écrans desktop/mobile sur données simulées.
- Un avertissement Pytest/AnyIO de dépréciation et un avertissement Vite sur
  la taille du chunk Plotly cartésien chargé à la demande ; aucun échec.
- Audit npm des dépendances de production — 0 vulnérabilité rapportée au
  moment du test. Cela ne garantit pas la sécurité à long terme.

Les chiffres simulés des tests ne constituent pas une nouvelle évaluation des
performances du LLM.

### Corrections et validation du 30 décembre 2026

- Correction du plan analytique — un effectif SQL regroupé ne requiert pas
  automatiquement une statistique Python. Si Gemini renvoie un plan invalide,
  le fournisseur peut demander une correction unique, sans assouplir Pydantic.
- Correction du routage et de la compilation LangGraph — le graphe compilé
  doit être retourné par build_graph(), avant l'appel à invoke().
- Synthèse des faits calculés activée par défaut côté API ; la CLI permet de
  l'activer avec --analytics --synthesize.
- Test manuel local de la répartition des patients par genre — fonctionnement
  de la version corrigée confirmé.
- Sur copie de développement — cinq tests ciblés de récupération de plans
  analytiques et sept cas de synthèse encadrée testés avec des réponses
  simulées. La suite locale après la refonte ergonomique est documentée
  ci-dessous.

### Refonte ergonomique et validation du 31 décembre 2026

- Simplification de l'accueil et de la navigation, avec des exemples de
  questions organisés par domaine clinique.
- Restitution des réponses sans introductions génériques ni détails techniques
  redondants, avec des libellés cliniques en français.
- Retrait du panneau de traçabilité du rendu React, sans modification des
  contrats API, de la journalisation ou des contrôles SQL.
- Conservation de l'export CSV, des visualisations et des avertissements utiles.

| Contrôle | Résultat |
|---|---|
| Suite backend après la refonte | Réussie localement |
| Tests frontend | 5/5 réussis |
| Compilation TypeScript/Vite | Réussie |
| Fonctionnement de l'interface refondue | Confirmé localement |

Le scénario de test navigateur a été actualisé pour contrôler la restitution
et l'absence d'informations techniques à l'écran. Une nouvelle exécution
automatisée de Chromium après la refonte reste à confirmer. L'évaluation
quantitative complète du pipeline est prévue en phase 8.

### Diagnostic local

```powershell
python -m py_compile backend/app/agent/graph.py
python -m backend.app.agent.cli "Nombre de patients par sexe ?" --analytics --synthesize --debug
```

Si la CLI fonctionne mais pas React, vérifier l'API indépendamment avec
/api/v1/health, /api/v1/sessions puis /api/v1/chat, et consulter le terminal
Uvicorn. En cas d'erreur de workflow, contrôler que build_graph() retourne
workflow.compile(checkpointer=saver) et que service.py utilise le paramètre
grounded_synthesis=True.

Les tracebacks détaillés sont utiles en développement, mais peuvent révéler
des informations internes. Les activer temporairement dans un environnement
local, idéalement avec une option de débogage désactivée par défaut ;
ne pas les renvoyer dans les réponses HTTP ni les publier dans GitHub.

### Tests reproductibles hors ligne

```powershell
python -m pytest -q backend/tests
cd frontend
npm test
npm run build
cd ..
```

Test navigateur facultatif avec un pipeline simulé, **sans appel à Gemini
ni PostgreSQL**.

```powershell
python -m pip install playwright
python -m playwright install chromium
python -m evaluation.check_phase7_browser
```

Le build frontend doit exister et le port 4173 être libre. Le script lance un
serveur de test temporaire et le ferme ensuite. Le test ne remplace pas
la validation de bout en bout sur votre instance réelle.

## 8. Sécurité et limites

- Écoute sur 127.0.0.1 uniquement ; aucune publication Internet. L'application
  n'implémente pas d'identité utilisateur ni de RBAC multiutilisateur — les
  UUID aléatoires isolent les fils locaux, pas des comptes authentifiés.
- L'API accepte des questions en langage naturel. Les requêtes sont générées
  et validées par le pipeline sous `clinanalytics_reader`, sans exécution
  directe d'un SQL ou d'un code Python soumis par l'utilisateur.
- Contrôles d'origine/hôte locaux, API sans CORS ouvert, corps JSON, questions
  de 2 000 caractères au maximum et taille annoncée limitée. Ce n'est pas
  une protection exhaustive contre les attaques d'un client local.
- Journal local sans valeurs individuelles, contenu de prompts ni SQL brut.
  Les réponses HTTP et CSV contiennent les données synthétiques retournées.
  ne pas les transformer en mécanisme d'exposition de données réelles.
- Export CSV et image côté navigateur ; aucun stockage automatique du
  contenu conversationnel dans localStorage. Le cache des réponses API est
  désactivé. Un rechargement de la page abandonne le fil UI ; son checkpoint
  sera nettoyé à expiration ou au redémarrage.
- Les résultats d'une requête valide peuvent néanmoins être sémantiquement
  imparfaits. Ni le validateur SQL, ni l'interface ne prouvent l'exactitude
  clinique d'une réponse.
- La synthèse dans l'API est encadrée, non libre. Elle n'accepte que les
  agrégats scalaires, les comparaisons simples de certaines catégories
  non individuelles (au plus six) et les résumés statistiques validés. Le LLM
  reçoit la question et les faits agrégés sélectionnés, pas les lignes brutes
  pour ce second appel. Les valeurs restent liées à leurs faits ; les gabarits
  n'autorisent ni nombres ni interprétations supplémentaires. Un gabarit
  invalide ou une erreur LLM conserve une réponse calculée localement.
- L'appel de synthèse supplémentaire accroît la latence et la consommation de
  quota. Le champ `model_calls` du contrat HTTP compte les appels logiques du
  workflow, indépendamment des éventuelles nouvelles tentatives HTTP.
- Ni la synthèse encadrée ni les garde-fous SQL ne prouvent la pertinence
  sémantique du plan SQL ou la validité clinique des résultats.
- Cette version ne prétend pas répondre à toutes les exigences de sécurité,
  confidentialité ou exploitation d'un système clinique en production.

## 9. Clôture GitHub

Après validation locale, enregistrer les modifications de la refonte et de la
documentation dans le dépôt.

```powershell
git status --short
git add README.md docs/phase7_api_ui.md frontend/src frontend/tests backend/app/agent/llm.py backend/app/agent/narrative.py backend/app/api/presentation.py backend/tests/test_api.py evaluation/check_phase7_browser.py
git --no-pager diff --cached --stat
git --no-pager diff --cached --check
git commit -m "refactor: refine clinical interface and update documentation"
git push
```

Vérifier la liste des fichiers avant de valider le commit. Les fichiers
`node_modules/`, `dist/`, les données, rapports, secrets, exports générés
et le patch temporaire doivent rester hors du dépôt.
