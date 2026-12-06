# Phase 1 — Data Dictionary

[Retour au README](../README.md)

## 1. Modèle analytique

Le schéma `clinical` contient six tables. Les cinq ressources FHIR cibles produisent cinq tables principales ; les composants d'Observation produisent une table enfant. Les nombres de lignes ci-dessous ont été réconciliés lors de l'importation réelle.

```mermaid
erDiagram
    PATIENTS ||--o{ ENCOUNTERS : patient_id
    ORGANIZATIONS ||--o{ ENCOUNTERS : organization_id
    PATIENTS ||--o{ CONDITIONS : patient_id
    PATIENTS ||--o{ OBSERVATIONS : patient_id
    ENCOUNTERS ||--o{ CONDITIONS : encounter_id
    ENCOUNTERS ||--o{ OBSERVATIONS : encounter_id
    OBSERVATIONS ||--o{ OBSERVATION_COMPONENTS : observation_id
```

Les relations vers Encounter dans Condition et Observation sont imposées par une clé étrangère composite `(encounter_id, patient_id)` pour garantir que la consultation appartient au patient référencé. Les cardinalités décrivent le modèle SQL du MVP, pas les cardinalités universelles FHIR.

| Table | Grain (une ligne représente…) | Lignes |
|---|---|---:|
| `patients` | un Patient | 112 |
| `organizations` | une Organization | 280 |
| `encounters` | un Encounter | 7 548 |
| `conditions` | une Condition | 4 017 |
| `observations` | une Observation, simple ou composée | 60 184 |
| `observation_components` | un composant d'une Observation | 25 622 |
| **Total** | | **97 763** |

## 2. Conventions de mapping

- PK : clé primaire, implicitement NOT NULL ; FK : clé étrangère. Les autres colonnes sont nullable sauf indication contraire. Les chemins FHIR sont relatifs à `entry.resource` sauf mention explicite.
- `TEXT` pour les identifiants et codes, qui ne sont pas nécessairement des UUID ou des nombres.
- `TIMESTAMPTZ` pour les dates-heures avec fuseau ; PostgreSQL conserve l'instant, pas nécessairement la représentation textuelle ou le fuseau d'origine. `DATE` pour la date de naissance.
- `NUMERIC` pour les mesures ; `Decimal(str(value))` limite les nouvelles approximations, mais la lecture initiale du JSON peut déjà avoir converti certains nombres en float.
- `JSONB` pour certaines structures complexes ; ne représente pas une archive intégrale du JSON FHIR ni sa forme textuelle exacte.
- Pour les concepts principaux, une codification est sélectionnée (LOINC pour Observation, SNOMED CT pour Condition et Encounter lorsqu'ils existent, puis première codification exploitable). Les autres codifications du concept sont conservées dans `code_codings`. Pour les catégories, statuts et autres champs simples, seule la projection choisie est conservée.
- Les adresses sont projetées à partir de la première adresse disponible, sans rue ni coordonnées. Les noms et identifiants administratifs des patients ne sont pas projetés dans `patients`. Les textes libres cliniques peuvent néanmoins contenir des informations sensibles : usage synthétique uniquement.

## 3. clinical.patients

Source : `Patient`. PK : `patient_id`. L'âge n'est pas stocké : il doit être calculé à une date de référence explicite.

| Colonne | Type SQL | Source FHIR / règle | Description |
|---|---|---|---|
| patient_id | TEXT PK | `id` | Identifiant logique |
| gender | TEXT | `gender` | Genre administratif FHIR |
| birth_date | DATE | `birthDate` | Date de naissance |
| deceased_at | TIMESTAMPTZ | `deceasedDateTime` | Date-heure de décès si disponible |
| city | TEXT | `address[0].city` | Ville |
| state | TEXT | `address[0].state` | État/région |
| country | TEXT | `address[0].country` | Pays |
| marital_status | TEXT | `maritalStatus.coding[].code` | Code de statut marital sélectionné |

Le modèle ne prend pas en charge les dates FHIR partielles, ni la variante `deceasedBoolean` ; elles ne sont pas apparues dans le jeu inspecté. Un décès absent n'est pas une preuve indépendante de survie.

## 4. clinical.organizations

Source : `Organization`. PK : `organization_id`. Les organisations proviennent du Bundle hospitalInformation ; toutes ne sont pas nécessairement utilisées par les consultations retenues.

| Colonne | Type SQL | Source FHIR / règle | Description |
|---|---|---|---|
| organization_id | TEXT PK | `id` | Identifiant logique |
| identifier_system | TEXT | `identifier[].system` (Synthea) | Système de l'identifiant métier |
| identifier_value | TEXT | `identifier[].value` (Synthea) | Valeur de l'identifiant métier |
| name | TEXT | `name` | Nom de l'organisation |
| active | BOOLEAN | `active` | État déclaré |
| organization_type | TEXT | `type[].coding[].code` | Type sélectionné |
| city | TEXT | `address[0].city` | Ville |
| state | TEXT | `address[0].state` | État/région |
| country | TEXT | `address[0].country` | Pays |

L'index de résolution utilise le couple système/valeur. Le mapper exige exactement un identifiant Synthea distinct par organisation ; le DDL n'impose pas de contrainte d'unicité sur ce couple. Les extensions d'utilisation Synthea ne sont pas importées ; ne pas les confondre avec des compteurs calculés sur nos consultations.

## 5. clinical.encounters

Source : `Encounter`. PK : `encounter_id`. FK obligatoires vers Patient et Organization. Contrainte unique additionnelle `(encounter_id, patient_id)` pour les FK composites des tables enfants.

| Colonne | Type SQL | Source FHIR / règle | Description |
|---|---|---|---|
| encounter_id | TEXT PK | `id` | Identifiant consultation/séjour |
| patient_id | TEXT FK NOT NULL | `subject.reference` | ID du Patient résolu |
| organization_id | TEXT FK NOT NULL | `serviceProvider.reference` | ID de l'Organization résolue |
| status | TEXT | `status` | Statut Encounter |
| encounter_class | TEXT | `class.code` | Classe du contact |
| class_system | TEXT | `class.system` | Système de codification de la classe |
| code | TEXT | `type[].coding[].code` | Code principal du type |
| code_system | TEXT | `type[].coding[].system` | Système du code |
| description | TEXT | `type[].coding[].display` ou `text` | Libellé principal |
| code_codings | JSONB | `type[].coding[]` | Codifications aplaties des types |
| start_at | TIMESTAMPTZ | `period.start` | Début |
| end_at | TIMESTAMPTZ | `period.end` | Fin |
| reason_codes | JSONB | `reasonCode` (ou `[]`) | Motifs de consultation |

La durée peut être calculée par `end_at - start_at` lorsque les dates sont présentes et cohérentes. Aucun temps d'attente, service hospitalier ni parcours intra-hospitalier n'est explicitement modélisé.

## 6. clinical.conditions

Source : `Condition`. PK : `condition_id`. FK obligatoire `patient_id`, et FK composite `(encounter_id, patient_id)` vers encounters. `encounter_id` est NOT NULL dans ce MVP.

| Colonne | Type SQL | Source FHIR / règle | Description |
|---|---|---|---|
| condition_id | TEXT PK | `id` | Identifiant de la condition |
| patient_id | TEXT FK NOT NULL | `subject.reference` | ID du Patient résolu |
| encounter_id | TEXT FK NOT NULL | `encounter.reference` | ID de l'Encounter résolu |
| code | TEXT | `code.coding[].code` | Code principal |
| code_system | TEXT | `code.coding[].system` | Système du code |
| description | TEXT | `code.coding[].display` ou `code.text` | Libellé |
| code_codings | JSONB | `code.coding[]` | Codifications du concept |
| clinical_status | TEXT | `clinicalStatus.coding[].code` | État clinique sélectionné |
| verification_status | TEXT | `verificationStatus.coding[].code` | État de vérification sélectionné |
| category | TEXT | `category[].coding[].code` | Catégorie sélectionnée |
| onset_at | TIMESTAMPTZ | `onsetDateTime` | Début de la condition |
| abatement_at | TIMESTAMPTZ | `abatementDateTime` | Fin/résolution renseignée |
| recorded_at | TIMESTAMPTZ | `recordedDate` | Date d'enregistrement |

Une Condition ne représente pas exclusivement une maladie. Des constats, situations cliniques et déterminants sociaux peuvent également être présents. La future couche sémantique devra définir les ensembles de codes et les règles de statut, de période et de dénominateur adaptés à chaque question.

## 7. clinical.observations

Source : `Observation`. PK : `observation_id`. FK obligatoire `patient_id` et FK composite `(encounter_id, patient_id)` vers encounters. `encounter_id` est NOT NULL dans ce MVP.

| Colonne | Type SQL | Source FHIR / règle | Description |
|---|---|---|---|
| observation_id | TEXT PK | `id` | Identifiant de l'observation |
| patient_id | TEXT FK NOT NULL | `subject.reference` | ID du Patient résolu |
| encounter_id | TEXT FK NOT NULL | `encounter.reference` | ID de l'Encounter résolu |
| status | TEXT | `status` | Statut du résultat |
| category | TEXT | `category[].coding[].code` | Catégorie sélectionnée |
| code | TEXT | `code.coding[].code` | Code de l'observation |
| code_system | TEXT | `code.coding[].system` | Système de codification |
| description | TEXT | `code.coding[].display` ou `code.text` | Libellé |
| code_codings | JSONB | `code.coding[]` | Codifications du concept |
| observed_at | TIMESTAMPTZ | `effectiveDateTime` | Date de la mesure/observation |
| issued_at | TIMESTAMPTZ | `issued` | Date d'émission |
| value_type | TEXT NOT NULL CHECK | clé `value[x]` ou `component` | Type projeté |
| numeric_value | NUMERIC | `valueQuantity.value` | Valeur numérique |
| unit | TEXT | `valueQuantity.unit` | Libellé d'unité |
| unit_code | TEXT | `valueQuantity.code` | Code d'unité |
| unit_system | TEXT | `valueQuantity.system` | Système d'unité |
| comparator | TEXT | `valueQuantity.comparator` | Comparateur éventuel |
| text_value | TEXT | `valueString` ou libellé de `valueCodeableConcept` | Résultat textuel/qualitatif |
| value_code | TEXT | `valueCodeableConcept.coding[].code` | Code du résultat qualitatif |
| value_code_system | TEXT | `valueCodeableConcept.coding[].system` | Système du résultat |
| value_raw | JSONB | `{value_type: valeur FHIR}` | Structure de valeur d'origine ; NULL pour parent composé |

CHECK : `value_type` doit être `valueQuantity`, `valueCodeableConcept`, `valueString` ou `component`.

| Type observé | Lignes | Principe |
|---|---:|---|
| valueQuantity | 47 687 | Mesure numérique et unité |
| valueCodeableConcept | 9 626 | Résultat codé, éventuellement libellé |
| valueString | 20 | Texte |
| component | 2 851 | Valeurs dans la table enfant, pas de valeur principale |

Le modèle actuel ne prend pas en charge les autres variantes FHIR `value[x]`, les absences de valeur sans composant, ni la coexistence d'une valeur principale et de composants. Ces cas sont rejetés explicitement par le mapper.

## 8. clinical.observation_components

Source : `Observation.component[]`. Une ligne par élément, indexé à partir de zéro. PK technique `component_id` générée par PostgreSQL ; unicité logique `(observation_id, component_index)` utilisée pour l'UPSERT. Le contexte patient, consultation, statut et date est hérité de l'observation parente via jointure.

| Colonne | Type SQL | Source / règle | Description |
|---|---|---|---|
| component_id | BIGINT IDENTITY PK | Généré par PostgreSQL | Identifiant technique |
| observation_id | TEXT FK NOT NULL | `Observation.id` | ID de l'observation parente |
| component_index | INTEGER NOT NULL CHECK | Position dans `component[]` | Index >= 0 |
| code | TEXT | `component[].code.coding[].code` | Code du composant |
| code_system | TEXT | `component[].code.coding[].system` | Système du code |
| description | TEXT | `component[].code.coding[].display` ou `code.text` | Libellé |
| code_codings | JSONB | `component[].code.coding[]` | Codifications |
| value_type | TEXT NOT NULL CHECK | clé `component[].value[x]` | Type projeté |
| numeric_value | NUMERIC | `component[].valueQuantity.value` | Valeur numérique |
| unit | TEXT | `component[].valueQuantity.unit` | Libellé d'unité |
| unit_code | TEXT | `component[].valueQuantity.code` | Code d'unité |
| unit_system | TEXT | `component[].valueQuantity.system` | Système d'unité |
| comparator | TEXT | `component[].valueQuantity.comparator` | Comparateur éventuel |
| text_value | TEXT | `component[].valueString` ou libellé codé | Résultat qualitatif/textuel |
| value_code | TEXT | `component[].valueCodeableConcept.coding[].code` | Code du résultat |
| value_code_system | TEXT | `component[].valueCodeableConcept.coding[].system` | Système du résultat |
| value_raw | JSONB | `{value_type: valeur du composant}` | Structure de valeur d'origine |

CHECK : `value_type` doit être `valueQuantity`, `valueCodeableConcept` ou `valueString`.

| Type observé | Lignes |
|---|---:|
| valueCodeableConcept | 18 864 |
| valueQuantity | 5 698 |
| valueString | 1 060 |
| **Total** | **25 622** |

Les composants incluent des mesures physiologiques (1 777 systoliques et 1 777 diastoliques) et des questionnaires portant notamment sur les déterminants sociaux de la santé. Une question clinique ne doit pas interpréter automatiquement tous ces composants comme des résultats de laboratoire.

## 9. Index SQL

En plus des index implicites des clés primaires et contraintes UNIQUE, `schema.sql` crée les index B-tree suivants :

| Table | Index | Colonnes |
|---|---|---|
| encounters | idx_encounters_patient | patient_id |
| encounters | idx_encounters_organization | organization_id |
| encounters | idx_encounters_start | start_at |
| encounters | idx_encounters_class | encounter_class |
| conditions | idx_conditions_patient | patient_id |
| conditions | idx_conditions_encounter | encounter_id |
| conditions | idx_conditions_code | code_system, code |
| observations | idx_observations_patient_date | patient_id, observed_at |
| observations | idx_observations_encounter | encounter_id |
| observations | idx_observations_code | code_system, code |
| observation_components | idx_components_code | code_system, code |

Ils visent les filtres usuels et jointures ; leur bénéfice n'a pas été mesuré. PostgreSQL choisit le plan selon les statistiques et les coûts. Aucun index vectoriel sur les dossiers patients n'est prévu.

## 10. Terminologies et règles analytiques à retenir

| Système | Utilité | Exemple observé |
|---|---|---|
| `http://loinc.org` | Identification des observations et questionnaires | `8302-2` Body Height ; `8480-6` systolique ; `8462-4` diastolique |
| `http://snomed.info/sct` | Concepts cliniques et autres constats | `314529007` Medication review due (situation) |
| `http://unitsofmeasure.org` | UCUM : unités de mesure | `cm` pour la taille |
| `http://terminology.hl7.org/CodeSystem/v3-ActCode` | Classes Encounter | `AMB` |

Règles pour la future couche sémantique :

- Identifier un concept par le couple `(code_system, code)` et tenir compte des codifications alternatives si nécessaire.
- Ne pas agréger des unités différentes sans conversion explicitement validée. Examiner `unit_system`, `unit_code`, `comparator` et `status`.
- Distinguer moyenne des mesures, moyenne par patient et dernière mesure par patient. Les patients fréquemment mesurés peuvent dominer une moyenne brute.
- Compter des patients distincts lorsqu'une question porte sur les personnes, et non les lignes Condition ou Encounter.
- Définir la population, la période et la date de référence pour l'âge, les conditions actives ou les hospitalisations en cours. Ne pas déduire une hospitalisation actuelle du seul code IMP.
- Ne pas interpréter les résultats synthétiques comme des estimations médicales de population réelle.

Ces règles sont des exigences analytiques identifiées ; leur intégration dans le RAG ou le moteur SQL n'est pas encore implémentée.
