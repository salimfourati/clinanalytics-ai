# Analyses temporelles et continuité conversationnelle

L'assistant utilise les données et le périmètre explicitement demandés. En
l'absence d'un filtre facultatif de population, d'établissement ou de période,
il couvre tout l'historique disponible correspondant aux autres critères.
Une ambiguïté portant sur la définition d'un indicateur, la mesure, l'unité
ou la granularité reste un motif de clarification.

Le résolveur de conversation reçoit les échanges récents et, en cas de
clarification successive, un ancrage de la demande analytique. Il doit
fusionner les précisions pertinentes sans imposer les filtres d'une question
indépendante. La réponse du modèle reste soumise à validation et peut être
incorrecte. Une demande de reformulation du seul résultat précédent conserve
le traitement du correctif de réponses textuelles.

Le backend fournit un calendrier UTC calculé à partir de son horloge. Les
périodes relatives usuelles disposent de bornes explicites, inclusives au
début et exclusives à la fin. Le modèle peut les utiliser pour produire
des dates littérales dans le SQL. Le mois courant est le mois civil UTC,
et non le dernier mois présent dans le jeu de données synthétiques.

Les expressions EXTRACT et DATE_TRUNC sont autorisées avec une unité
calendaire limitée et une colonne de date/heure réelle du schéma clinique.
Les expressions imbriquées, paramètres de fuseau, colonnes non temporelles,
autres fonctions non autorisées, requêtes d'écriture et accès hors du schéma
restent bloqués. PostgreSQL demeure en lecture seule. Les séries temporelles
sont ordonnées localement en UTC ; aucune période ni valeur manquante n'est
inventée. Les textes de synthèse ne décrivent que les périodes retournées.

## Mise en service

Appliquer le correctif après celui des réponses textuelles. Arrêter l'API
avant de reconstruire l'index, puis exécuter depuis la racine du dépôt.

```powershell
docker compose ps
python -m backend.app.rag.index
python -m backend.app.rag.check_index
python -m pytest -q backend/tests
```

La réindexation remplace transactionnellement la petite collection
de connaissances. Elle ne réimporte pas les ressources cliniques.
Redémarrer ensuite Uvicorn et ouvrir une nouvelle conversation.

Les nouveaux tests couvrent les bornes de calendrier, la grammaire
temporelle autorisée et refusée, l'ordre des périodes, les graphiques et les
synthèses de séries, ainsi que la conservation d'un ancrage lors de
clarifications successives. Ils utilisent des doubles pour Gemini et
PostgreSQL ; ils ne démontrent pas la capacité du modèle à traiter toutes
les reformulations possibles.

Les deux benchmarks de la phase 8 doivent être repris sous de nouveaux noms
si l'on souhaite mesurer cette version finale. Les rapports anciens
documentent la version précédente ; le changement de corpus impose une
nouvelle empreinte. Les questions relatives au calendrier dépendent de la
date UTC d'exécution. Préférer une même date d'exécution pour les comparaisons.
