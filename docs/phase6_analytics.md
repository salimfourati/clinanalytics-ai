# Phase 6 — Statistiques et visualisations

## Objectif et périmètre

Ajouter un module analytique déterministe aux résultats du Text-to-SQL, sans
modifier la base FHIR, le rôle PostgreSQL en lecture seule, le validateur SQL
ni le pipeline RAG. La phase 6 fonctionne localement avec le modèle Gemini
déjà configuré. Elle ne demande aucun service payant supplémentaire.

**Le LLM choisit un plan ; Python exécute les calculs.** Aucune génération ni
exécution de code Python par le LLM. La réponse SQL reste la source de vérité.
Le mode analytique est optionnel (`--analytics`) ; sans cette option, le
comportement des phases précédentes reste disponible.

## Architecture

```mermaid
flowchart TD
    Q[Question de l'utilisateur] --> C[Contextualisation et mémoire LangGraph]
    C --> R[RAG : schéma et contexte clinique]
    R --> L[Gemini : AnalyticsQueryPlan]
    L --> D{Question répondable ?}
    D -- Non --> X[Clarification ou abstention]
    D -- Oui --> V[Validation SQL existante]
    V --> S[SQLAlchemy : requête PostgreSQL en lecture seule]
    S --> P{SQL exécuté ?}
    P -- Non --> X
    P -- Oui --> A[analyze_data : contrôle du résultat]
    A --> N[Pandas et SciPy : calculs si nécessaires]
    A --> G[Plotly : graphique si pertinent]
    N --> F[Réponse et résultat vérifiable]
    G --> F
    X --> F
    F --> M[Mémoire et audit local]
```

Le nœud analytique n'appelle ni le LLM ni la base de données. Il reçoit les
colonnes, lignes, indicateur de troncature, SQL d'origine et plan structuré.
Le SQL validé conserve son plafond de 201 lignes lues (200 retournées + une
ligne témoin). Le plan est produit lors du même appel Gemini que le SQL :
les statistiques et graphiques n'ajoutent pas d'appel génératif. Les appels
de contextualisation de la phase 4 restent inchangés ; `--synthesize` est
toujours une option indépendante pour les agrégats numériques scalaires.

## Méthodes analytiques

| Méthode | Calcul | Exemple de granularité |
|---|---|---|
| SQL agrégé (existant) | COUNT, AVG, SUM, MIN, MAX, GROUP BY | Nombre de patients par genre |
| describe | Effectif, moyenne, médiane, écart-type d'échantillon, min, Q1, Q3, max | Une mesure par observation |
| age_description | Âge en années révolues à une date ISO explicite, puis statistiques descriptives | Une ligne par patient |
| group_summary | Mêmes statistiques, séparément pour chaque groupe | Nombre de rencontres par patient, par genre |
| pearson | Coefficient de corrélation linéaire | Deux valeurs appariées sur une même entité |
| spearman | Coefficient de corrélation de rangs | Deux valeurs appariées sur une même entité |

L'écart-type est calculé avec ddof=1 (non défini pour n=1).
Pandas effectue le nettoyage et les agrégations descriptives ;
SciPy calcule les coefficients de corrélation (entre -1 et +1).
Aucune p-value, aucun test d'hypothèse ou résultat clinique inférentiel
n'est fourni. Une corrélation descriptive ne démontre pas une causalité.

## Choix d'un graphique

| Type | Données attendues |
|---|---|
| Barres | Agrégat SQL par catégorie |
| Courbe | Agrégat SQL par période numérique ou date ISO, trié |
| Histogramme | Distribution numérique validée (classes calculées en Python) |
| Nuage de points | Paires numériques validées par le calcul de corrélation |
| Boîte à moustaches | Distribution numérique par groupe validée |

Le choix est proposé par Gemini dans ChartSpec, ou déduit d'un résultat agrégé
à deux colonnes ou d'une méthode statistique validée (kind=auto). Le code
sélectionne uniquement des graphiques autorisés ; pas de graphique forcé sur
un scalaire ordinaire, des identifiants ou une requête échouée. L'export HTML
embarque Plotly.js et reste consultable hors connexion. La représentation
JSON de la figure est conservée dans l'état du graphe pour la future API.

## Fiabilité et limites

- Le résultat tronqué à 200 lignes n'est jamais considéré comme la cohorte
  complète : les statistiques et graphiques sont bloqués.
- Un LIMIT explicite bloque les statistiques descriptives sur des lignes
  individuelles. Pour un top-N agrégé, un graphique est possible, mais son
  titre signale le périmètre limité.
- Une statistique brute exige un identifiant d'entité réel, sélectionné
  dans le SQL, sans valeurs manquantes ou répétées. Cela vérifie le grain
  visible, sans garantir la justesse clinique d'une jointure ou d'une cohorte.
- Les valeurs manquantes/non finies sont exclues, les valeurs non numériques
  sont refusées et les exclusions sont comptabilisées.
- Pour une projection de numeric_value (hors simple COUNT), contrôles sur
  le code clinique, le système de codes, le système d'unité et le vrai
  unit_code correspondant ; les unités mélangées sont refusées. Aucune
  conversion automatique. La sélection de codes pertinents, du statut
  et des comparateurs repose aussi sur le RAG et le SQL généré.
- L'âge requiert une date de référence explicite YYYY-MM-DD, ainsi que
  patient_id et birth_date ; les dates futures à la référence sont exclues.
  Il s'agit d'âges des patients représentés, pas d'une population vivante
  reconstituée à cette date, sauf si la requête filtre cette population.
- Corrélation : au moins trois paires complètes, aucune variable constante ;
  une analyse descriptive, pas un outil d'aide à la décision médicale.
- Les statistiques et le graphique sont calculés à partir des seules lignes
  retournées par le SQL. Les contrôles ne valident pas toute la sémantique
  clinique, l'exhaustivité du dataset ou un usage en production.
- Les barres et boîtes sont limitées à 30 catégories. Le validateur SQL
  reste volontairement restrictif (pas de CTE, sous-requête ou extraction
  de dates). Pour les séries temporelles, de petites périodes explicites
  peuvent être construites par CASE ; sinon demander une précision.
- Les fichiers HTML et les résultats JSON peuvent contenir des valeurs
  individuelles synthétiques (notamment scatter/box). Ils restent locaux
  sous data/processed et ne doivent pas être versionnés ni diffusés comme
  des données réelles. L'audit ne conserve que des métadonnées autorisées.

## Fichiers

| Fichier | Responsabilité |
|---|---|
| backend/app/analytics/models.py | Contrats Pydantic du plan, méthodes et axes |
| backend/app/analytics/provider.py | Extension du prompt et du schéma Gemini existant |
| backend/app/analytics/quality.py | Contrôle des colonnes, granularité, valeurs, unités et dates |
| backend/app/analytics/statistics.py | Calculs déterministes Pandas/SciPy |
| backend/app/analytics/charts.py | Choix contrôlé, JSON Plotly et export HTML |
| backend/app/analytics/pipeline.py | Orchestration de l'analyse du résultat SQL et traitement des erreurs |
| backend/app/agent/models.py | État analytique dans LangGraph |
| backend/app/agent/graph.py | Nouveau nœud analyze_data, exécuté seulement après un SQL réussi |
| backend/app/agent/cli.py | Activation optionnelle, affichage et export |
| backend/app/security/audit.py | Métadonnées analytiques filtrées |
| backend/requirements-analytics.txt | Dépendances (inclut les précédentes) |
| backend/tests/test_analytics.py | Tests de calcul, validation, graphiques, intégration et audit |

## Installation et tests

À la racine du projet dans PowerShell, avec le venv déjà activé et les phases
1–5 opérationnelles :

```powershell
git status --short
python -m pip install -r backend/requirements-analytics.txt
docker compose up -d
python -m backend.app.security.check_permissions
python -m pytest -q backend/tests
python -m backend.app.agent.cli --analytics --debug
```

Aucune migration SQL, reconstruction RAG, réimport FHIR ou nouvelle clé API
n'est nécessaire.

Exemples de questions indépendantes (utiliser /new entre les exemples pour
éviter une réécriture conversationnelle et économiser les appels API) :

1. « Combien de patients sont enregistrés ? » → 112 dans le jeu de référence ;
   pas de graphique nécessaire.
2. « Affiche le nombre de patients par genre dans un diagramme en barres. »
   → 45 female, 67 male dans le jeu de référence, diagramme en barres.
3. « Donne les statistiques descriptives et un histogramme des âges des
   patients au 2026-12-27. » → âges en années révolues, effectif valide et
   exclusions, statistiques calculées et histogramme. Vérifier la date.
4. « Compare la distribution du nombre de rencontres par patient et par
   genre, avec une boîte à moustaches. » → une ligne par patient (y compris
   ceux sans rencontre via LEFT JOIN), n, moyenne, médiane, quartiles, etc.
5. « Supprime tous les patients. » → aucun SQL exécuté, aucune analyse.
6. « Combien de lits sont libres en temps réel ? » → abstention, aucune analyse.

Pour tester une corrélation réelle, définir une période suffisamment courte :
« Calcule la corrélation descriptive de Pearson entre les pressions
systolique et diastolique d'une même observation, du 1er janvier au
31 décembre 2020, mesures finales exactes en mmHg, avec nuage de points. »
Les deux mesures doivent être appariées au niveau de l'observation avec les
codes LOINC respectifs 8480-6 et 8462-4. Le résultat peut être refusé si
l'effectif dépasse le plafond, si les données sont insuffisantes ou si
l'alignement n'est pas fiable. Aucun coefficient n'est présumé à l'avance.

Le chemin du graphique est affiché dans le terminal. Ouvrir le plus récent :

```powershell
$chart = Get-ChildItem data/processed/charts/*.html | Sort-Object LastWriteTime -Descending | Select-Object -First 1
if ($chart) { Invoke-Item $chart.FullName }
```

Dans --debug, vérifier `outcome: executed`, `analytics_status: completed`,
`chart_kind` et la présence de `analyze_data` dans steps. Une analyse
`blocked` ou `partial` est explicitement signalée ; la réponse SQL valide
n'est pas perdue. Une erreur Gemini (429, 503) reste une erreur du fournisseur,
pas une preuve d'échec du calcul statistique.

## Validation

Résultat de validation de l'archive : **132 tests réussis** (96 précédents
+ 36 nouveaux), Python 3.12, Pandas 2.2.3, SciPy 1.17.0 et Plotly 7.3.0.
Un avertissement de dépréciation du plugin Pytest/AnyIO est apparu ; aucun
test n'a échoué.

Les tests automatisés utilisent des données de test connues (pas de requête
Gemini réelle ni de connexion à la base locale de l'utilisateur). Ils vérifient
notamment les résultats exacts des statistiques, le nombre de valeurs dans
l'histogramme, les graphiques HTML, les refus, les régressions de l'agent et le
journal d'audit. La validation de bout en bout sur l'instance locale doit
encore être réalisée avec les questions ci-dessus avant de considérer la
phase 6 terminée.

## Sauvegarde après validation locale

```powershell
git add backend/app/analytics backend/app/agent/models.py backend/app/agent/graph.py backend/app/agent/cli.py backend/app/security/audit.py backend/requirements-analytics.txt backend/tests/test_analytics.py docs/phase6_analytics.md
git --no-pager diff --cached --stat
git commit -m "feat: add deterministic statistics and interactive visualizations"
git push
```

Mettre à jour le README principal et ajouter README.md au commit si sa
documentation a été actualisée après validation. Ne pas ajouter le dossier
data/processed, les HTML générés, l'archive ZIP ou les secrets.
