from collections import Counter
from pprint import pprint

from data.ingestion.parser import (
    iter_bundles,
    build_organization_index
)

from data.ingestion.mapper import map_bundle


EXPECTED_COUNTS = {
    "patients": 112,
    "organizations": 280,
    "encounters": 7548,
    "conditions": 4017,
    "observations": 60184,
    "observation_components": 25622
}

EXPECTED_OBSERVATION_TYPES = {
    "valueQuantity": 47687,
    "valueCodeableConcept": 9626,
    "component": 2851,
    "valueString": 20
}

EXPECTED_COMPONENT_TYPES = {
    "valueCodeableConcept": 18864,
    "valueQuantity": 5698,
    "valueString": 1060
}


def main():

    print("Building organization index...")

    organization_index = build_organization_index()

    table_counts = Counter()
    observation_types = Counter()
    component_types = Counter()

    missing_numeric = Counter()

    sample_observation = None
    sample_component = None

    print("Mapping FHIR resources...")

    for bundle in iter_bundles():

        try:
            rows = map_bundle(
                bundle,
                organization_index
            )

        except Exception as error:
            raise RuntimeError(
                f"Mapping failed in {bundle.path.name}"
            ) from error

        # Count relational rows
        for table_name, records in rows.items():

            table_counts[table_name] += len(records)

        # Inspect observation values
        for observation in rows["observations"]:

            value_type = observation["value_type"]

            observation_types[value_type] += 1

            if (
                value_type == "valueQuantity"
                and observation["numeric_value"] is None
            ):
                missing_numeric["observations"] += 1

            # Save one height measurement example
            if (
                sample_observation is None
                and observation["code"] == "8302-2"
                and observation["code_system"] == "http://loinc.org"
                and value_type == "valueQuantity"
            ):
                sample_observation = observation

        # Inspect observation components
        for component in rows["observation_components"]:

            value_type = component["value_type"]

            component_types[value_type] += 1

            if (
                value_type == "valueQuantity"
                and component["numeric_value"] is None
            ):
                missing_numeric["components"] += 1

            # Save one systolic blood pressure example
            if (
                sample_component is None
                and component["code"] == "8480-6"
                and component["code_system"] == "http://loinc.org"
                and value_type == "valueQuantity"
            ):
                sample_component = component

    print("\n=== MAPPED TABLES ===")

    for table_name, expected in EXPECTED_COUNTS.items():

        actual = table_counts[table_name]

        status = "OK" if actual == expected else "ERROR"

        print(
            f"{table_name}: "
            f"{actual} / {expected} [{status}]"
        )

    print(f"\nTotal rows: {sum(table_counts.values())}")

    print("\n=== OBSERVATION VALUE TYPES ===")

    for value_type, count in observation_types.items():
        print(f"{value_type}: {count}")

    print("\n=== COMPONENT VALUE TYPES ===")

    for value_type, count in component_types.items():
        print(f"{value_type}: {count}")

    print("\n=== MISSING NUMERIC VALUES ===")

    print(
        f"Observations: "
        f"{missing_numeric['observations']}"
    )

    print(
        f"Components: "
        f"{missing_numeric['components']}"
    )

    print("\n=== SAMPLE OBSERVATION ===")
    pprint(sample_observation)

    print("\n=== SAMPLE COMPONENT ===")
    pprint(sample_component)

    # Check results against the initial FHIR audit
    if table_counts != Counter(EXPECTED_COUNTS):
        raise ValueError("Unexpected mapped table counts")

    if observation_types != Counter(
        EXPECTED_OBSERVATION_TYPES
    ):
        raise ValueError("Unexpected observation value counts")

    if component_types != Counter(
        EXPECTED_COMPONENT_TYPES
    ):
        raise ValueError("Unexpected component value counts")

    print("\nMapper validation: SUCCESS")


if __name__ == "__main__":
    main()