# Phase 3 — RAG et recherche sémantique clinique

## Objectif

Améliorer la génération des requêtes SQL en fournissant
au LLM un contexte métier adapté aux données cliniques.

## Architecture

Question utilisateur → Embedding → Recherche vectorielle
→ Enrichissement du contexte → LLM → Validation SQL
→ Exécution PostgreSQL.

## Implémentation

- Construction d'un corpus de 18 documents de connaissances.
- Vectorisation avec multilingual-e5-small (384 dimensions).
- Stockage des embeddings dans PostgreSQL avec pgvector.
- Recherche des cinq documents les plus pertinents
  par similarité cosinus.
- Intégration des terminologies et règles métier cliniques.
- Intégration du RAG au pipeline Text-to-SQL existant.

## Résultats préliminaires

- Tests unitaires : 49/49 réussis.
- Retrieval Hit@5 : 100 %.
- Retrieval Recall@5 : 100 %.
- Amélioration observée de la génération SQL grâce
  au contexte clinique.

## Limites

L'évaluation comparative complète reste à finaliser
en raison des erreurs intermittentes de l'API Gemini.
Les résultats obtenus sont préliminaires.