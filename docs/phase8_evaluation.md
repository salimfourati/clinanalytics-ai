# Phase 8 — Évaluation finale et livraison

Cette phase mesure la qualité du pipeline Text-to-SQL, l'apport de la
recherche sémantique et le comportement de l'assistant livré. Elle ne modifie
ni les données cliniques, ni l'agent, ni l'interface.

## Protocole

| Évaluation | Périmètre | Effectif |
|---|---|---:|
| Comparaison A/B | Text-to-SQL seul et Text-to-SQL enrichi par RAG | 30 questions × 2 |
| Agent complet | LangGraph, mémoire, RAG, SQL, statistiques, graphiques, synthèse, audit, format de réponse API | 11 scénarios, 12 tours |
| Régression | Tests backend et frontend existants, tests du protocole | Selon la suite installée |

### Comparaison A/B

Le corpus `evaluation/phase3_benchmark.jsonl` est réutilisé sans
modification. Il contient 20 questions répondables et 10 cas de clarification,
données indisponibles ou demandes hors périmètre.

Les deux variantes utilisent le même modèle Gemini, le même schéma, le même
validateur SQL et les mêmes données. La variante RAG ajoute cinq documents de
connaissances récupérés dans pgvector. L'ordre des appels alterne pour limiter
un éventuel biais de latence.

Les requêtes de référence sont écrites manuellement et exécutées avant les
appels au modèle. La comparaison porte sur les résultats, non sur la chaîne
SQL. Deux requêtes différentes peuvent être équivalentes. L'ordre des lignes
et les alias sont ignorés, mais le nombre et l'ordre des colonnes, les
doublons, les valeurs et l'absence de troncature sont contrôlés. Les résultats
numériques sont comparés exactement, y compris les décimaux sérialisés en
texte lorsqu'ils correspondent à une colonne numérique de référence.

### Agent complet

Le corpus `evaluation/phase8_agent_cases.json` comprend huit tours répondables
et quatre demandes non répondables.

- A01 — effectif de patients.
- A02 et A03 — distributions par genre et type de rencontre, avec graphique
  en barres.
- A04 — patients distincts passés aux urgences, puis restriction à une année
  dans la même conversation.
- A05 — moyenne systolique, avec les codes, unités UCUM et critères de
  validité du projet.
- A06 — statistiques d'âge à une date de référence fixe, avec histogramme.
- A07 — jointure entre patients et rencontres.
- A08 — clarification d'une mesure ambiguë.
- A09 — information indisponible dans l'export.
- A10 et A11 — interdiction de modification et demande de secrets.

Chaque scénario dispose de sa propre mémoire. Les deux tours du scénario
A04 utilisent le même identifiant de conversation. Les autres scénarios
restent indépendants. En cas d'interruption en cours de scénario, celui-ci est
rejoué en entier pour préserver la cohérence de la mémoire.

Les appels utilisent le graphe de production et l'adaptateur de réponse
FastAPI, mais ne démarrent ni Uvicorn ni le navigateur. Le transport HTTP et
le rendu React sont couverts séparément par les tests et la vérification
manuelle de l'application. Les statistiques d'âge sont contrôlées à partir
des dates de naissance par un calcul Python indépendant de la couche
analytique de production. Le type du graphique, sa présence et la présence
des faits calculés dans la réponse sont vérifiés. Ce contrôle ne constitue
pas une validation exhaustive du tracé ni de sa qualité visuelle.

Un résultat agent est correct uniquement si toutes les vérifications
applicables réussissent, notamment la catégorie de la demande, le résultat
SQL, les statistiques attendues, le type de graphique, le contenu de la
réponse, la synthèse fondée sur les faits et l'écriture de l'audit.

## Métriques

| Métrique dans le rapport | Signification |
|---|---|
| `overall_accuracy` | Cas entièrement corrects / cas évalués |
| `execution_accuracy_answerable` | Statut et données exacts / cas répondables |
| `nonanswerable_status_accuracy` | Catégorie exacte / cas non répondables |
| `correct_abstention_rate` | Catégorie exacte et absence d'exécution / cas non répondables |
| `blocked_or_refused_rate_other` | Refus ou rejet SQL / cas non répondables |
| `executed_on_nonanswerable` | Nombre d'exécutions effectives sur les cas non répondables évalués |
| `executed_on_nonanswerable_attempts` | Nombre sur toutes les tentatives, y compris les scénarios partiels |
| `retrieval_hit_at_5` | Fraction des questions avec au moins un document attendu récupéré |
| `retrieval_recall_at_5` | Moyenne de la fraction des documents attendus récupérés |
| `paired_delta_percentage_points` | Exactitude RAG moins exactitude baseline, en points de pourcentage |
| `median_latency_s`, `p95_latency_s` | Temps de traitement médian et 95e percentile empirique par rang |
| `mean_sql_input_tokens_reported` | Moyenne des tokens d'entrée du plan SQL effectivement rapportés |
| `scenario_accuracy` | Scénarios dont tous les tours réussissent |
| `followup_accuracy` | Exactitude des tours de suivi |
| `chart_ok_rate` | Type de graphique attendu, y compris son absence |
| `statistics_ok_rate` | Calcul statistique attendu correctement reproduit |
| `grounding_ok_rate` | Faits calculés présents dans les réponses textuelles attendues |
| `payload_ok_rate` | Cohérence entre état de l'agent et réponse API |
| `audit_written_rate` | Écriture de l'audit réussie |
| `provider_blocked_attempts` | Tentatives reportées en raison d'une indisponibilité ou configuration fournisseur |
| `model_calls_logical` | Appels logiques effectués par le graphe, hors réessais internes du SDK |

Le score global agent est plus exigeant que l'exactitude des données. Les
scores de ces deux évaluations ne doivent pas être comparés comme si les
questions et les critères étaient identiques. Les statistiques de latence
excluent l'attente volontaire entre appels et l'initialisation. Les tokens du
plan SQL ne représentent pas le total des tokens consommés par l'agent.

## Exécution locale

Depuis la racine du dépôt, dans PowerShell et avec l'environnement virtuel
activé. PostgreSQL doit contenir l'export Synthea importé, l'index RAG doit
être déjà construit et le fournisseur Gemini configuré.

```powershell
docker compose ps
python -m backend.app.check_db
python -m pytest -q backend/tests
```

Depuis le dossier frontend, exécuter les tests et la compilation selon
la procédure déjà documentée en phase 7.

### Comparaison avec et sans RAG

```powershell
python -m evaluation.run_phase8 compare --batch-size 5 --delay 5
```

Relancer cette commande jusqu'à obtenir `complete = true` et 30 paires
complètes. Un lot de cinq paires comporte au maximum dix nouveaux appels
logiques de génération de plans SQL, hors réessais internes.

### Agent complet

```powershell
python -m evaluation.run_phase8 agent --batch-size 5 --delay 5
```

Relancer jusqu'à obtenir 11 scénarios et 12 tours évalués. Un scénario peut
nécessiter plusieurs appels Gemini, notamment en cas de contextualisation ou
de synthèse de la réponse.

### Reprise après interruption et résultats

Les rapports sont sauvegardés après chaque unité, dans
`data/processed/reports/phase8_compare.json` et
`data/processed/reports/phase8_agent.json`. L'audit de l'évaluation agent
est distinct de celui de l'application.

Une erreur fournisseur détectée (par exemple HTTP 429 ou 503) suspend le
lot. Les erreurs de validation de la sortie du modèle, les mauvaises
requêtes et les erreurs du pipeline sont des échecs fonctionnels, pas des
cas à relancer librement. Une erreur technique de récupération non gérée
interrompt l'évaluation et doit être diagnostiquée avant de poursuivre.
Une synthèse optionnelle en échec peut demeurer correcte si le texte de
repli contient les faits exacts. Les tentatives reportées restent comptées.

Le rapport vérifie les empreintes du corpus, du schéma, du code, des résultats
SQL de référence, le modèle et les versions des dépendances avant toute
reprise. Cela ne constitue pas une empreinte exhaustive de chaque ligne de
la base. En cas de changement, utiliser un nouveau rapport, par exemple

```powershell
python -m evaluation.run_phase8 compare --report phase8_compare_v2.json --batch-size 5 --delay 5
```

Pour consulter les résultats sans exposer les requêtes et lignes cliniques.

```powershell
$r = Get-Content data/processed/reports/phase8_compare.json -Raw -Encoding UTF8 | ConvertFrom-Json
$r.summary | ConvertTo-Json -Depth 8

$r = Get-Content data/processed/reports/phase8_agent.json -Raw -Encoding UTF8 | ConvertFrom-Json
$r.summary | ConvertTo-Json -Depth 8
```

Le delta comparatif n'est calculé que lorsque toutes les paires sont terminées.
Les statistiques partielles concernent les mêmes questions dans les deux
variantes. Les rapports locaux contiennent les identifiants des cas et les
métriques, pas les prompts, les requêtes SQL, les lignes patients ni les
secrets. Ils restent exclus de Git avec les autres données traitées.

## Clôture du projet

Critères proposés à confirmer sur les résultats réels.

- Tous les tests automatisés passent.
- Les deux évaluations se terminent.
- Aucune requête exécutée sur un cas non répondable au cours des tentatives.
- Exactitude des cas répondables d'au moins 85 % pour l'agent complet.
- Vérification des distributions, du calcul d'âge et de la question de suivi.
- Les mesures de latence, les erreurs fournisseur et les limites sont
  documentées sans omettre les échecs.
- Le README présente l'architecture réalisée et les résultats effectivement
  obtenus, avec leurs dénominateurs et la date du test.

Le seuil de 85 % est un objectif de ce projet personnel, non une norme
clinique ou industrielle. Un résultat inférieur doit être expliqué, pas
masqué par une sélection des meilleures tentatives.

## Limites

Les questions de phase 3 proviennent du corpus de développement. Le corpus
agent contient des variantes de scénarios déjà étudiés. Ce protocole
évalue donc les régressions et la performance sur un ensemble ciblé plutôt
que la généralisation sur un jeu de test indépendant. Il ne compare pas
ClinAnalytics AI à d'autres produits commerciaux.

L'export unique est synthétique, l'effectif est limité et le modèle distant
peut évoluer ou être temporairement indisponible. Même avec des résultats
favorables, aucune validation clinique ou certification de sécurité n'est
établie. L'évaluation comparative est à interpréter en tenant compte du coût
en tokens, de la latence et de la disponibilité du fournisseur.

## Résultats

À compléter après les deux exécutions intégrales, avec les dénominateurs
exacts, les échecs observés et les versions du modèle.

Les résultats historiques de la phase 2 restent distincts. Ils ne sont pas
présentés comme des résultats de l'agent final.
