BEGIN;

-- =====================================================
-- 1. PATIENTS
-- =====================================================

CREATE TABLE clinical.patients (
    patient_id TEXT PRIMARY KEY,
    gender TEXT,
    birth_date DATE,
    deceased_at TIMESTAMPTZ,
    city TEXT,
    state TEXT,
    country TEXT,
    marital_status TEXT
);


-- =====================================================
-- 2. ORGANIZATIONS
-- =====================================================

CREATE TABLE clinical.organizations (
    organization_id TEXT PRIMARY KEY,
    identifier_system TEXT,
    identifier_value TEXT,
    name TEXT,
    active BOOLEAN,
    organization_type TEXT,
    city TEXT,
    state TEXT,
    country TEXT
);


-- =====================================================
-- 3. ENCOUNTERS
-- =====================================================

CREATE TABLE clinical.encounters (
    encounter_id TEXT PRIMARY KEY,

    patient_id TEXT NOT NULL
        REFERENCES clinical.patients(patient_id),

    organization_id TEXT NOT NULL
        REFERENCES clinical.organizations(organization_id),

    status TEXT,
    encounter_class TEXT,
    class_system TEXT,

    code TEXT,
    code_system TEXT,
    description TEXT,
    code_codings JSONB,

    start_at TIMESTAMPTZ,
    end_at TIMESTAMPTZ,

    reason_codes JSONB,

    UNIQUE (encounter_id, patient_id)
);


-- =====================================================
-- 4. CONDITIONS
-- =====================================================

CREATE TABLE clinical.conditions (
    condition_id TEXT PRIMARY KEY,

    patient_id TEXT NOT NULL
        REFERENCES clinical.patients(patient_id),

    encounter_id TEXT NOT NULL,

    code TEXT,
    code_system TEXT,
    description TEXT,
    code_codings JSONB,

    clinical_status TEXT,
    verification_status TEXT,
    category TEXT,

    onset_at TIMESTAMPTZ,
    abatement_at TIMESTAMPTZ,
    recorded_at TIMESTAMPTZ,

    FOREIGN KEY (encounter_id, patient_id)
        REFERENCES clinical.encounters(
            encounter_id, patient_id
        )
);


-- =====================================================
-- 5. OBSERVATIONS
-- =====================================================

CREATE TABLE clinical.observations (
    observation_id TEXT PRIMARY KEY,

    patient_id TEXT NOT NULL
        REFERENCES clinical.patients(patient_id),

    encounter_id TEXT NOT NULL,

    status TEXT,
    category TEXT,

    code TEXT,
    code_system TEXT,
    description TEXT,
    code_codings JSONB,

    observed_at TIMESTAMPTZ,
    issued_at TIMESTAMPTZ,

    value_type TEXT NOT NULL CHECK (
        value_type IN (
            'valueQuantity',
            'valueCodeableConcept',
            'valueString',
            'component'
        )
    ),

    numeric_value NUMERIC,
    unit TEXT,
    unit_code TEXT,
    unit_system TEXT,
    comparator TEXT,

    text_value TEXT,
    value_code TEXT,
    value_code_system TEXT,

    value_raw JSONB,

    FOREIGN KEY (encounter_id, patient_id)
        REFERENCES clinical.encounters(
            encounter_id, patient_id
        )
);


-- =====================================================
-- 6. OBSERVATION COMPONENTS
-- =====================================================

CREATE TABLE clinical.observation_components (
    component_id BIGINT
        GENERATED ALWAYS AS IDENTITY PRIMARY KEY,

    observation_id TEXT NOT NULL
        REFERENCES clinical.observations(observation_id),

    component_index INTEGER NOT NULL
        CHECK (component_index >= 0),

    code TEXT,
    code_system TEXT,
    description TEXT,
    code_codings JSONB,

    value_type TEXT NOT NULL CHECK (
        value_type IN (
            'valueQuantity',
            'valueCodeableConcept',
            'valueString'
        )
    ),

    numeric_value NUMERIC,
    unit TEXT,
    unit_code TEXT,
    unit_system TEXT,
    comparator TEXT,

    text_value TEXT,
    value_code TEXT,
    value_code_system TEXT,

    value_raw JSONB,

    UNIQUE (observation_id, component_index)
);


-- =====================================================
-- 7. INDEXES
-- =====================================================

CREATE INDEX idx_encounters_patient
    ON clinical.encounters(patient_id);

CREATE INDEX idx_encounters_organization
    ON clinical.encounters(organization_id);

CREATE INDEX idx_encounters_start
    ON clinical.encounters(start_at);

CREATE INDEX idx_encounters_class
    ON clinical.encounters(encounter_class);


CREATE INDEX idx_conditions_patient
    ON clinical.conditions(patient_id);

CREATE INDEX idx_conditions_encounter
    ON clinical.conditions(encounter_id);

CREATE INDEX idx_conditions_code
    ON clinical.conditions(code_system, code);


CREATE INDEX idx_observations_patient_date
    ON clinical.observations(patient_id, observed_at);

CREATE INDEX idx_observations_encounter
    ON clinical.observations(encounter_id);

CREATE INDEX idx_observations_code
    ON clinical.observations(code_system, code);


CREATE INDEX idx_components_code
    ON clinical.observation_components(code_system, code);


COMMIT;