# Phase 1 — Data Quality et validation

[Retour au README](../README.md)

## 1. Objectif et méthode

Les contrôles ont été réalisés sur le jeu synthétique Synthea FHIR R4 utilisé localement. Les résultats documentés proviennent des sorties terminal communiquées pendant le développement. Les scripts sont des contrôles d'intégration et d'audit, non une certification de conformité FHIR ni une validation médicale.

Le pipeline applique une stratégie fail-fast pour les violations structurelles. Les anomalies de complétude ou de cohérence temporelle sont comptabilisées comme warnings. Il ne corrige, n'impute ni ne supprime automatiquement les valeurs inhabituelles.

## 2. Inventaire de la source

| Indicateur | Valeur observée |
|---|---:|
| Fichiers JSON / Bundles | 114 |
| Bundles transaction | 112 |
| Bundles batch | 2 |
| Types de ressources FHIR observés | 24 |
| Ressources cibles | 72 141 |
| Composants extraits | 25 622 |

| Ressource cible | Occurrences | ID uniques | Doublons |
|---|---:|---:|---:|
| Patient | 112 | 112 | 0 |
| Organization | 280 | 280 | 0 |
| Encounter | 7 548 | 7 548 | 0 |
| Condition | 4 017 | 4 017 | 0 |
| Observation | 60 184 | 60 184 | 0 |

La présence de plusieurs Encounter ou Observation pour un même patient est normale : une FK peut se répéter. Le contrôle d'unicité s'applique à la clé propre de chaque ressource et à `(observation_id, component_index)` pour les composants. Les IDs FHIR répétés entre Bundles sont rejetés dans ce jeu statique ; les versions et déduplications inter-échanges ne sont pas gérées.

## 3. Audit des références

| Référence | Contrôlées | Invalides |
|---|---:|---:|
| Encounter.subject → Patient | 7 548 | 0 |
| Encounter.serviceProvider → Organization | 7 548 | 0 |
| Condition.subject → Patient | 4 017 | 0 |
| Condition.encounter → Encounter | 4 017 | 0 |
| Observation.subject → Patient | 60 184 | 0 |
| Observation.encounter → Encounter | 60 184 | 0 |
| **Total** | **143 498** | **0** |

`check_parser.py` a confirmé la résolution de ces 143 498 références, avec 280 clés d'identifiants d'organisations et aucune incohérence patient-consultation déclenchant une erreur. Les références aux ressources hors périmètre (Practitioner, Location, etc.) ne sont pas validées par cet audit.

## 4. Audit des valeurs

### Observations principales

| Structure FHIR | Nombre |
|---|---:|
| valueQuantity sans composant | 47 687 |
| valueCodeableConcept sans composant | 9 626 |
| valueString sans composant | 20 |
| Composants sans valeur principale | 2 851 |
| **Total** | **60 184** |

### Composants

| Type | Nombre |
|---|---:|
| valueCodeableConcept | 18 864 |
| valueQuantity | 5 698 |
| valueString | 1 060 |
| **Total** | **25 622** |

Les composants comprennent notamment 1 777 occurrences de pression systolique (LOINC 8480-6) et 1 777 diastoliques (8462-4). Les autres composants comportent des informations variées, dont des déterminants sociaux de la santé. Aucune conversion automatique d'unité n'est effectuée.

## 5. Règles du validator

| Dimension | Contrôle implémenté | Niveau |
|---|---|---|
| Unicité | ID texte non vide ; doublons locaux ou entre Bundles | ERROR |
| Unicité | Composant : ID parent présent, index entier >= 0, couple unique | ERROR |
| Structure | Six collections de lignes attendues | ERROR |
| Références | Patient et Encounter existants dans le Bundle ; Organization présente dans l'index global | ERROR |
| Cohérence | Patient associé à l'Encounter identique à celui de Condition/Observation | ERROR |
| Références | Observation parente existante pour chaque composant | ERROR |
| Validité | Type de valeur supporté ; valeur numérique Decimal finie si présente ; comparateur autorisé | ERROR |
| Validité | Valeur textuelle de type str ; pas de valeur numérique pour les types non numériques | ERROR |
| Traçabilité | `value_raw` présent et contenant la clé du type, sauf parent composé | ERROR |
| Structure | Parent composé avec au moins un composant ; pas de composants associés à un parent simple dans le MVP | ERROR |
| Complétude | Date de naissance, début/fin Encounter, début Condition, date Observation | WARNING |
| Cohérence temporelle | Décès avant naissance, fin Encounter avant début, abatement avant onset | WARNING |
| Codifications | Code, système ou description manquants | WARNING |
| Valeurs | Valeur numérique manquante, unité absente, résultat qualitatif sans code/système, texte vide | WARNING |

Les warnings sont comptés par règle et occurrence, non par nombre distinct de ressources. L'absence de warnings indique seulement que les contrôles implémentés n'ont pas signalé d'anomalie. Par exemple, aucune vérification exhaustive des plages physiologiques, de la pertinence des codes, de l'ordre chronologique des événements par rapport à la naissance/décès, ni de l'exactitude de toutes les valeurs source n'est réalisée.

## 6. Tests effectués

| Test | Résultat | Preuve / périmètre |
|---|---|---|
| Connexion PostgreSQL | PASS | PostgreSQL 16.16 accessible ; connexion psycopg confirmée par l'import |
| Création des tables | PASS | Six tables vérifiées par le développeur |
| Parser | PASS | 114 Bundles, 72 141 ressources, 143 498 références résolues |
| Mapper | PASS déclaré | Test `check_mapper.py` annoncé réussi ; sortie détaillée non conservée dans cet échange |
| Validator | PASS | 114 Bundles, 97 763 lignes, 0 warning |
| Doublon injecté | PASS | Ressource Observation dupliquée rejetée |
| Référence patient invalide injectée | PASS | Observation avec patient inconnu rejetée |
| Type de valeur invalide injecté | PASS | Type non supporté rejeté |
| Dry run | PASS | Réconciliation réussie ; rollback exécuté |
| Vérification après rollback | PASS | Six compteurs à zéro, comme avant le dry run |
| Import réel | PASS | Réconciliation réussie ; commit confirmé |
| Requêtes analytiques | PASS partiel | Résultats démographiques et Encounter lisibles ; filtres complets de certaines requêtes à revérifier |
| Réimportation identique | À confirmer | UPSERT implémenté ; résultat du second import non communiqué |
| Égalité exhaustive champ par champ | Non testé | Les compteurs ne garantissent pas la fidélité de toutes les valeurs |

Les trois tests négatifs sont effectués sur des copies en mémoire des lignes d'un Bundle ; ils ne modifient pas les fichiers sources ni la base de données. Le rapport `data/processed/reports/validation_report.json` est produit par `check_validator.py` et reste local.

## 7. Réconciliation et performances

| Table | Attendu source + composants | Validé | Importé | Écart |
|---|---:|---:|---:|---:|
| patients | 112 | 112 | 112 | 0 |
| organizations | 280 | 280 | 280 | 0 |
| encounters | 7 548 | 7 548 | 7 548 | 0 |
| conditions | 4 017 | 4 017 | 4 017 | 0 |
| observations | 60 184 | 60 184 | 60 184 | 0 |
| observation_components | 25 622 | 25 622 | 25 622 | 0 |
| **Total** | **97 763** | **97 763** | **97 763** | **0** |

Taux de réconciliation des nombres de lignes : 100 %. Il ne s'agit pas d'une métrique d'exactitude clinique ou de précision d'un modèle IA.

| Exécution locale | Lignes traitées | Durée | Persistance |
|---|---:|---:|---|
| Dry run | 97 763 | 20,36 s | Non (rollback) |
| Premier import | 97 763 | 91,44 s | Oui (commit) |
| Second import | À confirmer | À mesurer | À confirmer |

Les durées couvrent l'exécution instrumentée de l'orchestrateur (indexation, parsing, mapping, validation, chargement, réconciliation et fin de transaction). Aucun profilage, contrôle des conditions d'exécution ou test de charge n'a été réalisé. L'écart entre les deux durées ne peut pas être imputé uniquement au commit.

## 8. Premières analyses SQL

### Résultats confirmés par les sorties terminal

| Genre administratif | Patients |
|---|---:|
| male | 67 |
| female | 45 |
| **Total** | **112** |

| Classe Encounter | Nombre |
|---|---:|
| AMB | 7 011 |
| EMER | 220 |
| IMP | 166 |
| HH | 98 |
| VR | 53 |
| **Total** | **7 548** |

Des résultats Condition montrent la présence de concepts comme Medication review due (112 patients), Gingivitis (97), Stress (92) et Full-time employment (91). Ils illustrent pourquoi la table Condition ne doit pas être assimilée à une liste de maladies.

Les sorties terminal ont également affiché 1 424 mesures de taille (moyenne 158,43) et 1 777 mesures systoliques (moyenne 115,05). Toutefois, certaines lignes des requêtes copiées étaient tronquées ou mélangées ; les unités, comparateurs et filtres complets doivent être confirmés avant de considérer ces moyennes comme des références du futur benchmark.

### Requêtes de contrôle à exécuter

```sql
SELECT code, unit, unit_code, unit_system, COUNT(*) AS n
FROM clinical.observations
WHERE code_system = 'http://loinc.org' AND code = '8302-2'
GROUP BY code, unit, unit_code, unit_system;

SELECT code, unit, unit_code, unit_system, COUNT(*) AS n
FROM clinical.observation_components
WHERE code_system = 'http://loinc.org' AND code = '8480-6'
GROUP BY code, unit, unit_code, unit_system;
```

Après contrôle des unités, les requêtes suivantes sélectionnent explicitement les mesures compatibles. Elles calculent des moyennes de mesures et non des moyennes par patient. Leur résultat exact n'est pas encore certifié par la sortie terminal transmise.

```sql
SELECT COUNT(*) AS measurement_count,
       ROUND(AVG(numeric_value), 2) AS average_height_cm
FROM clinical.observations
WHERE code_system = 'http://loinc.org' AND code = '8302-2'
  AND unit_system = 'http://unitsofmeasure.org' AND unit_code = 'cm'
  AND comparator IS NULL AND numeric_value IS NOT NULL AND status = 'final';

SELECT COUNT(*) AS measurement_count,
       ROUND(AVG(c.numeric_value), 2) AS average_systolic
FROM clinical.observation_components c
JOIN clinical.observations o ON o.observation_id = c.observation_id
WHERE c.code_system = 'http://loinc.org' AND c.code = '8480-6'
  AND c.unit_system = 'http://unitsofmeasure.org' AND c.unit_code = 'mm[Hg]'
  AND c.comparator IS NULL AND c.numeric_value IS NOT NULL AND o.status = 'final';
```

## 9. Vérification finale de la réimportation

Exécuter depuis la racine du dépôt avec PostgreSQL démarré :

```powershell
python -m data.ingestion.import_fhir
python -c "from data.ingestion.loader import connect_db, count_database_rows; conn=connect_db(); print(count_database_rows(conn)); conn.close()"
```

Critère d'acceptation : succès de l'import et stabilité des six compteurs (97 763 lignes au total). Reporter la durée observée et passer le statut du test à PASS uniquement après exécution réussie. La stabilité des compteurs valide l'absence de lignes supplémentaires pour ce jeu, pas l'égalité exhaustive du contenu. Un contrôle plus avancé comparerait des empreintes déterministes des lignes, en tenant compte des identifiants techniques, et testerait les échecs transactionnels.

## 10. Limites et prochaines actions

- Documenter le test de réimportation et, si nécessaire, vérifier les moyennes avec les filtres complets.
- Enregistrer le nom exact, l'empreinte SHA-256 de l'archive source et les versions résolues des dépendances pour améliorer la reproductibilité.
- Transformer progressivement les scripts de contrôle en tests automatisés Pytest avec données de test minimales et fixtures ; CI à développer.
- Définir un rôle de lecture restreinte avant l'accès LLM, et compléter les contrôles sur les requêtes et les résultats.
- Construire le benchmark Text-to-SQL à partir de questions explicites et de requêtes de référence vérifiées ; inclure des cas ambigus, impossibles et interdits.
- Ne pas interpréter les données synthétiques comme des données cliniques réelles, ni utiliser ce pipeline avec des données personnelles sans mesures adaptées de sécurité et de minimisation.
