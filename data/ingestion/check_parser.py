from collections import Counter

from data.ingestion.parser import (
    iter_bundles,
    build_organization_index,
    resolve_reference
)


def main():

    print("Building organization index...")

    organization_index = build_organization_index()

    print(
        f"Organization identifier keys: "
        f"{len(organization_index)}"
    )

    resource_counts = Counter()
    resolved_references = Counter()

    bundle_count = 0

    for bundle in iter_bundles():

        bundle_count += 1

        # Map each encounter to its patient
        encounter_patients = {}

        for resource in bundle.resources:

            resource_type = resource["resourceType"]

            resource_counts[resource_type] += 1

            if resource_type != "Encounter":
                continue

            patient_id = resolve_reference(
                bundle,
                resource["subject"]["reference"],
                "Patient",
                organization_index
            )

            resolve_reference(
                bundle,
                resource["serviceProvider"]["reference"],
                "Organization",
                organization_index
            )

            encounter_patients[resource["id"]] = patient_id

            resolved_references["Encounter → Patient"] += 1

            resolved_references[
                "Encounter → Organization"
            ] += 1

        # Resolve conditions and observations
        for resource in bundle.resources:

            resource_type = resource["resourceType"]

            if resource_type not in {
                "Condition",
                "Observation"
            }:
                continue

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

            # Check patient-encounter consistency
            if encounter_patients[encounter_id] != patient_id:

                raise ValueError(
                    f"Patient-encounter mismatch: "
                    f"{resource['id']}"
                )

            resolved_references[
                f"{resource_type} → Patient"
            ] += 1

            resolved_references[
                f"{resource_type} → Encounter"
            ] += 1

    print("\n=== PARSER RESULTS ===")

    print(f"Bundles parsed: {bundle_count}")

    print("\nResources extracted:")

    for resource_type, count in resource_counts.items():
        print(f"{resource_type}: {count}")

    print("\nResolved references:")

    for reference_type, count in resolved_references.items():
        print(f"{reference_type}: {count}")

    print(
        f"\nTotal resources: "
        f"{sum(resource_counts.values())}"
    )

    print(
        f"Total resolved references: "
        f"{sum(resolved_references.values())}"
    )

    print("\nParser validation: SUCCESS")


if __name__ == "__main__":
    main()