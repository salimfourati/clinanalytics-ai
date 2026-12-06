from datetime import date, datetime
from decimal import Decimal

from data.ingestion.parser import (
    FHIRBundle,
    resolve_reference
)


SYNTHEA_SYSTEM = "https://github.com/synthetichealth/synthea"
LOINC_SYSTEM = "http://loinc.org"
SNOMED_SYSTEM = "http://snomed.info/sct"

TABLE_NAMES = (
    "patients",
    "organizations",
    "encounters",
    "conditions",
    "observations",
    "observation_components"
)


# =====================================================
# 1. HELPER FUNCTIONS
# =====================================================

def first_item(items: list | None) -> dict:

    return items[0] if items else {}


def parse_date(value: str | None) -> date | None:

    if not value:
        return None

    return date.fromisoformat(value)


def parse_datetime(value: str | None) -> datetime | None:

    if not value:
        return None

    result = datetime.fromisoformat(
        value.replace("Z", "+00:00")
    )

    if result.tzinfo is None:
        raise ValueError(f"Missing timezone: {value}")

    return result


def select_coding(
    codings: list[dict],
    preferred_system: str | None = None
) -> dict:

    # Select a coding from the preferred system
    if preferred_system:
        for coding in codings:
            if (
                coding.get("system") == preferred_system
                and coding.get("code")
            ):
                return coding

    # Otherwise, select the first usable coding
    for coding in codings:
        if coding.get("code") and coding.get("system"):
            return coding

    for coding in codings:
        if coding.get("code"):
            return coding

    return {}


def extract_concept(
    concept: dict | list | None,
    preferred_system: str | None = None
) -> dict:

    if isinstance(concept, list):
        concepts = concept
    else:
        concepts = [concept or {}]

    codings = [
        coding
        for item in concepts
        for coding in item.get("coding", [])
    ]

    primary = select_coding(
        codings,
        preferred_system
    )

    fallback_text = next(
        (
            item["text"]
            for item in concepts
            if primary in item.get("coding", [])
            and item.get("text")
        ),
        None
    )

    if not primary:
        fallback_text = next(
            (
                item["text"]
                for item in concepts
                if item.get("text")
            ),
            None
        )

    return {
        "code": primary.get("code"),
        "code_system": primary.get("system"),
        "description": (
            primary.get("display") or fallback_text
        ),
        "code_codings": codings
    }


def extract_code(concept: dict | list | None) -> str | None:

    return extract_concept(concept)["code"]


def extract_address(resource: dict) -> dict:

    address = first_item(resource.get("address"))

    return {
        "city": address.get("city"),
        "state": address.get("state"),
        "country": address.get("country")
    }


def extract_organization_identifier(resource: dict) -> dict:

    identifiers = {
        (item.get("system"), item.get("value"))
        for item in resource.get("identifier", [])
        if (
            item.get("system") == SYNTHEA_SYSTEM
            and item.get("value")
        )
    }

    if len(identifiers) != 1:
        raise ValueError(
            f"Expected one Synthea identifier for "
            f"Organization {resource['id']}"
        )

    system, value = next(iter(identifiers))

    return {
        "identifier_system": system,
        "identifier_value": value
    }


# =====================================================
# 2. MAP FHIR VALUES
# =====================================================

def map_value(
    resource: dict,
    allow_components: bool = False
) -> dict:

    result = {
        "value_type": None,
        "numeric_value": None,
        "unit": None,
        "unit_code": None,
        "unit_system": None,
        "comparator": None,
        "text_value": None,
        "value_code": None,
        "value_code_system": None,
        "value_raw": None
    }

    value_fields = [
        key for key in resource
        if key.startswith("value")
    ]

    # Observation containing components only
    if (
        allow_components
        and resource.get("component")
        and not value_fields
    ):
        result["value_type"] = "component"
        return result

    # Current dataset supports one value per element
    if len(value_fields) != 1:
        raise ValueError(
            f"Expected exactly one FHIR value: "
            f"{value_fields}"
        )

    if allow_components and resource.get("component"):
        raise ValueError(
            "Mixed top-level value and components "
            "not supported by the current MVP"
        )

    value_type = value_fields[0]
    value = resource[value_type]

    result["value_type"] = value_type
    result["value_raw"] = {value_type: value}

    # Case A: Numerical value
    if value_type == "valueQuantity":

        numeric = value.get("value")

        result.update({
            "numeric_value": (
                Decimal(str(numeric))
                if numeric is not None
                else None
            ),
            "unit": value.get("unit"),
            "unit_code": value.get("code"),
            "unit_system": value.get("system"),
            "comparator": value.get("comparator")
        })

    # Case B: Coded qualitative value
    elif value_type == "valueCodeableConcept":

        concept = extract_concept(value)

        result.update({
            "text_value": concept["description"],
            "value_code": concept["code"],
            "value_code_system": concept["code_system"]
        })

    # Case C: Free text
    elif value_type == "valueString":

        result["text_value"] = value

    else:
        raise ValueError(
            f"Unsupported FHIR value type: {value_type}"
        )

    return result


# =====================================================
# 3. MAP PATIENT
# =====================================================

def map_patient(resource: dict) -> dict:

    return {
        "patient_id": resource["id"],
        "gender": resource.get("gender"),
        "birth_date": parse_date(
            resource.get("birthDate")
        ),
        "deceased_at": parse_datetime(
            resource.get("deceasedDateTime")
        ),
        "marital_status": extract_code(
            resource.get("maritalStatus")
        ),
        **extract_address(resource)
    }


# =====================================================
# 4. MAP ORGANIZATION
# =====================================================

def map_organization(resource: dict) -> dict:

    return {
        "organization_id": resource["id"],
        "name": resource.get("name"),
        "active": resource.get("active"),
        "organization_type": extract_code(
            resource.get("type")
        ),
        **extract_organization_identifier(resource),
        **extract_address(resource)
    }


# =====================================================
# 5. MAP ENCOUNTER
# =====================================================

def map_encounter(
    resource: dict,
    bundle: FHIRBundle,
    organization_index: dict
) -> dict:

    patient_id = resolve_reference(
        bundle,
        resource["subject"]["reference"],
        "Patient",
        organization_index
    )

    organization_id = resolve_reference(
        bundle,
        resource["serviceProvider"]["reference"],
        "Organization",
        organization_index
    )

    encounter_class = resource.get("class", {})
    period = resource.get("period", {})

    return {
        "encounter_id": resource["id"],
        "patient_id": patient_id,
        "organization_id": organization_id,
        "status": resource.get("status"),
        "encounter_class": encounter_class.get("code"),
        "class_system": encounter_class.get("system"),
        "start_at": parse_datetime(
            period.get("start")
        ),
        "end_at": parse_datetime(
            period.get("end")
        ),
        "reason_codes": resource.get("reasonCode", []),
        **extract_concept(
            resource.get("type"),
            SNOMED_SYSTEM
        )
    }


# =====================================================
# 6. MAP CONDITION
# =====================================================

def map_condition(
    resource: dict,
    bundle: FHIRBundle,
    organization_index: dict
) -> dict:

    patient_id = resolve_reference(
        bundle,
        resource["subject"]["reference"],
        "Patient",
        organization_index
    )

    encounter_id = resolve_reference(
        bundle,
        resource["encounter"]["reference"],
        "Encounter",
        organization_index
    )

    return {
        "condition_id": resource["id"],
        "patient_id": patient_id,
        "encounter_id": encounter_id,
        "clinical_status": extract_code(
            resource.get("clinicalStatus")
        ),
        "verification_status": extract_code(
            resource.get("verificationStatus")
        ),
        "category": extract_code(
            resource.get("category")
        ),
        "onset_at": parse_datetime(
            resource.get("onsetDateTime")
        ),
        "abatement_at": parse_datetime(
            resource.get("abatementDateTime")
        ),
        "recorded_at": parse_datetime(
            resource.get("recordedDate")
        ),
        **extract_concept(
            resource.get("code"),
            SNOMED_SYSTEM
        )
    }


# =====================================================
# 7. MAP OBSERVATION
# =====================================================

def map_observation(
    resource: dict,
    bundle: FHIRBundle,
    organization_index: dict
) -> dict:

    patient_id = resolve_reference(
        bundle,
        resource["subject"]["reference"],
        "Patient",
        organization_index
    )

    encounter_id = resolve_reference(
        bundle,
        resource["encounter"]["reference"],
        "Encounter",
        organization_index
    )

    return {
        "observation_id": resource["id"],
        "patient_id": patient_id,
        "encounter_id": encounter_id,
        "status": resource.get("status"),
        "category": extract_code(
            resource.get("category")
        ),
        "observed_at": parse_datetime(
            resource.get("effectiveDateTime")
        ),
        "issued_at": parse_datetime(
            resource.get("issued")
        ),
        **extract_concept(
            resource.get("code"),
            LOINC_SYSTEM
        ),
        **map_value(
            resource,
            allow_components=True
        )
    }


# =====================================================
# 8. MAP OBSERVATION COMPONENT
# =====================================================

def map_observation_component(
    observation_id: str,
    component: dict,
    component_index: int
) -> dict:

    return {
        "observation_id": observation_id,
        "component_index": component_index,
        **extract_concept(
            component.get("code"),
            LOINC_SYSTEM
        ),
        **map_value(component)
    }


# =====================================================
# 9. MAP AN ENTIRE FHIR BUNDLE
# =====================================================

def map_bundle(
    bundle: FHIRBundle,
    organization_index: dict
) -> dict[str, list[dict]]:

    rows = {
        table: []
        for table in TABLE_NAMES
    }

    for resource in bundle.resources:

        resource_type = resource["resourceType"]

        if resource_type == "Patient":

            rows["patients"].append(
                map_patient(resource)
            )

        elif resource_type == "Organization":

            rows["organizations"].append(
                map_organization(resource)
            )

        elif resource_type == "Encounter":

            rows["encounters"].append(
                map_encounter(
                    resource,
                    bundle,
                    organization_index
                )
            )

        elif resource_type == "Condition":

            rows["conditions"].append(
                map_condition(
                    resource,
                    bundle,
                    organization_index
                )
            )

        elif resource_type == "Observation":

            rows["observations"].append(
                map_observation(
                    resource,
                    bundle,
                    organization_index
                )
            )

            for index, component in enumerate(
                resource.get("component", [])
            ):

                rows["observation_components"].append(
                    map_observation_component(
                        resource["id"],
                        component,
                        index
                    )
                )

    return rows