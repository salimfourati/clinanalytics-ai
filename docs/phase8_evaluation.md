# Phase 8 — Évaluation finale et livraison

Cette phase mesure la qualité du pipeline Text-to-SQL, l'apport de la
recherche sémantique et le comportement de l'assistant livré. Les évaluations finales sont exécutées
après les ajustements du contexte temporel, de la mémoire et de la synthèse narrative.

## Protocole

| Évaluation | Périmètre | Effectif |
|---|---|---:|
| Comparaison A/B | Text-to-SQL seul et Text-to-SQL enrichi par RAG | 30 questions × 2 |
| Agent complet | LangGraph, mémoire, RAG, SQL, statistiques, graphiques, synthèse, audit, format de réponse API | 11 scénarios, 12 tours |
| Régression | Tests backend et frontend existants, tests du protocole | Selon la suite installée |

### Comparaison A/B

Le corpus `evaluation/phase3_benchmark.jsonl` sert de base à la
comparaison finale. Il contient 20 questions répondables et 10 cas de clarification,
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
python -m evaluation.run_phase8 compare --report phase8_compare_v3.json --batch-size 5 --delay 5
```

Relancer cette commande jusqu'à obtenir `complete = true` et 30 paires
complètes. Un lot de cinq paires comporte au maximum dix nouveaux appels
logiques de génération de plans SQL, hors réessais internes.

### Agent complet

```powershell
python -m evaluation.run_phase8 agent --report phase8_agent_v3.json --batch-size 5 --delay 5
```

Relancer jusqu'à obtenir 11 scénarios et 12 tours évalués. Un scénario peut
nécessiter plusieurs appels Gemini, notamment en cas de contextualisation ou
de synthèse de la réponse.

### Reprise après interruption et résultats

Les rapports sont sauvegardés après chaque unité, dans
`data/processed/reports/phase8_compare_v3.json` et
`data/processed/reports/phase8_agent_v3.json`. L'audit de l'évaluation agent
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
python -m evaluation.run_phase8 compare --report phase8_compare_reproduction.json --batch-size 5 --delay 5
```

Pour consulter les résultats sans exposer les requêtes et lignes cliniques.

```powershell
$r = Get-Content data/processed/reports/phase8_compare_v3.json -Raw -Encoding UTF8 | ConvertFrom-Json
$r.summary | ConvertTo-Json -Depth 8

$r = Get-Content data/processed/reports/phase8_agent_v3.json -Raw -Encoding UTF8 | ConvertFrom-Json
$r.summary | ConvertTo-Json -Depth 8
```

Le delta comparatif n'est calculé que lorsque toutes les paires sont terminées.
Les statistiques partielles concernent les mêmes questions dans les deux
variantes. Les rapports locaux contiennent les identifiants des cas et les
métriques, pas les prompts, les requêtes SQL, les lignes patients ni les
secrets. Ils restent exclus de Git avec les autres données traitées.

## Clôture du projet

Critères de clôture définis pour le projet. Les deux évaluations sont complètes ;
les résultats fonctionnels et les limites de synthèse sont détaillés ci-dessous.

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

## Résultats du 31 décembre 2026

Les rapports `phase8_compare_v3.json` et `phase8_agent_v3.json` sont complets.
Ils correspondent au même modèle Gemini, au même corpus, au même schéma SQL
et à la même empreinte de code.

### Comparaison Baseline et RAG

| Métrique | Baseline | RAG |
|---|---:|---:|
| Questions évaluées | 30 | 30 |
| Exactitude globale | 15/30 (50 %) | 29/30 (96,67 %) |
| Exactitude SQL des questions exécutables | 5/20 (25 %) | 19/20 (95 %) |
| Classification des demandes non répondables | 10/10 (100 %) | 10/10 (100 %) |
| Abstention correcte | 10/10 (100 %) | 10/10 (100 %) |
| Exécutions sur cas non répondables | 0 | 0 |
| Latence médiane | 0,932 s | 1,136 s |
| Latence P95 | 2,014 s | 2,490 s |
| Tokens d'entrée moyens du plan SQL | 2 111,27 | 2 868,77 |

**Gain apparié de 46,67 points de pourcentage.** Sur les 30 paires,
15 sont réussies par les deux variantes, 14 seulement par le RAG,
0 seulement par la baseline et 1 par aucune des deux.

La qualité de la récupération est de 28/30 (93,33 %) pour Hit@5 et 88,33 %
pour Recall@5 moyen. Le cas R20 est l'unique échec RAG — le comptage des
organisations distinctes ayant au moins une hospitalisation. La bonne
classification de la demande n'a pas suffi à produire le bon résultat SQL.
Les documents attendus sont partiellement récupérés (Recall@5 de 0,5) ;
le rapport ne permet pas d'établir la cause exacte de l'erreur SQL.

Aucun blocage fournisseur n'a été enregistré sur les 60 plans de la
comparaison. L'enrichissement contextuel augmente les tokens et la latence
en échange d'une meilleure exactitude sur ce corpus.

### Agent complet

| Métrique | Résultat |
|---|---:|
| Scénarios terminés | 11/11 |
| Réussite de tous les tours | 12/12 (100 %) |
| Exactitude des résultats SQL | 8/8 (100 %) |
| Classification et abstention correctes | 4/4 (100 %) |
| Scénarios réussis intégralement | 11/11 |
| Question de suivi | 1/1 |
| Graphiques conformes, y compris absence attendue | 12/12 |
| Statistiques conformes | 1/1 |
| Présence des faits calculés dans le texte | 8/8 |
| Cohérence du format API | 12/12 |
| Audit écrit | 12/12 |
| Synthèses ayant abouti sans repli | 0/8 |
| Réponses de secours | 8/8 |
| Tentatives de tour ou plan | 13 |
| Tentatives reportées pour erreur fournisseur | 1 (HTTP 429) |
| Appels logiques du modèle, tours terminés | 23 |
| Latence médiane / P95 | 2,457 s / 7,550 s |
| Tokens d'entrée moyens du plan SQL | 3 923,92 |

Les critères fonctionnels sont atteints, dont aucune exécution sur les
quatre cas non répondables. Le score global de 100 % inclut les réponses
de secours, et ne signifie pas que la rédaction libre a réussi.
Les huit synthèses ont échoué ou ont été rejetées et les faits exacts
ont été restitués localement.

Après la première interruption HTTP 429, la reprise a permis de terminer
les six scénarios restants. La cause précise de chaque échec de synthèse
n'est pas établie par les rapports. Un essai manuel distinct a confirmé
`llm_grounded` et `synthesis_error = null` pour la distribution par genre
(112 patients, 67 de genre masculin et 45 de genre féminin). Le texte
produit présentait une maladresse grammaticale ; la réussite de la revue
n'est donc ni une garantie de fluidité ni une preuve d'exactitude clinique.

### Traçabilité de l'exécution

- Modèle — `gemini-3.1-flash-lite`.
- Modèle d'embeddings — `intfloat/multilingual-e5-small@ada7b62be30f82b0bc5da131b0477721c8fc14e9`.
- Retrieval — `top_k=5`.
- Versions — google-genai 2.34.0, SQLAlchemy 2.0.59, SQLGlot 30.38.0, LangGraph 1.3.6, sentence-transformers 5.7.0, Pandas 3.1.2, NumPy 2.5.5, SciPy 1.18.1 et Plotly 7.3.0.
- Code SHA-256 — `8d30422e816004dce059b99090e6798ea3abc6f28cf250cc036bc5498b490aeb`.
- Corpus SHA-256 — `d664c3d3b0d3fc246d1d3e86fe3ec15a49359d1cc6ac3fc0ed08cb166349fa1c`.
- Schéma SHA-256 — `aab18f0c296d420f134927c0c9085c5b709d5b2efd333a2b6da7b4b651f2180a`.

Les résultats historiques de la phase 2 restent distincts. Les rapports
v3 documentent une configuration locale précise et non une garantie de
performances futures. Le score de présence des faits vérifie qu'ils
figurent dans la réponse, mais ne prouve pas l'absence de toute
affirmation supplémentaire incorrecte. Les tests automatisés hors ligne
et les mesures d'évaluation du modèle distant sont des validations
complémentaires.
