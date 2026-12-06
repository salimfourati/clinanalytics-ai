import json
from pathlib import Path
from collections import Counter, defaultdict

DATA_DIR = Path("data/raw/fhir")

files = sorted(DATA_DIR.rglob("*.json"))


def read_entries(file):
    with file.open("r", encoding="utf-8-sig") as f:
        return json.load(f).get("entry", [])


# 1. Index global des identifiants des organisations

organizations = defaultdict(set)

for file in files:
    for entry in read_entries(file):

        resource = entry["resource"]

        if resource["resourceType"] != "Organization":
            continue

        for identifier in resource.get("identifier", []):

            key = (
                identifier.get("system"),
                identifier.get("value")
            )

            organizations[key].add(resource["id"])


# 2. Audit des références et des composants

checks = Counter()
issues = Counter()
component_values = Counter()
component_codes = Counter()
value_patterns = Counter()

total_components = 0


for file in files:

    entries = read_entries(file)

    # Index des références à l'intérieur du Bundle
    reference_index = defaultdict(set)

    for entry in entries:

        resource = entry["resource"]
        full_url = entry.get("fullUrl")

        if full_url:
            reference_index[full_url].add(
                (resource["resourceType"], resource["id"])
            )

    def resolve(reference, expected_type):

        matches = reference_index.get(reference, set())

        if len(matches) == 1:

            resource_type, resource_id = next(iter(matches))

            if resource_type == expected_type:
                return resource_id

        return None

    for entry in entries:

        resource = entry["resource"]
        resource_type = resource["resourceType"]

        if resource_type not in [
            "Encounter", "Condition", "Observation"
        ]:
            continue

        # Vérification du patient
        patient_ref = resource.get("subject", {}).get("reference")

        key = f"{resource_type}.subject"

        checks[key] += 1

        if not resolve(patient_ref, "Patient"):
            issues[key] += 1

        # Vérification de l'organisation
        if resource_type == "Encounter":

            ref = resource.get(
                "serviceProvider", {}
            ).get("reference", "")

            key = "Encounter.serviceProvider"
            checks[key] += 1

            prefix = "Organization?identifier="

            if ref.startswith(prefix) and "|" in ref:

                system, value = ref[len(prefix):].split("|", 1)

                matches = organizations.get((system, value), set())

                if len(matches) != 1:
                    issues[key] += 1

            else:
                issues[key] += 1

        # Vérification de la consultation
        else:

            encounter_ref = resource.get(
                "encounter", {}
            ).get("reference")

            key = f"{resource_type}.encounter"
            checks[key] += 1

            if not resolve(encounter_ref, "Encounter"):
                issues[key] += 1

        # Analyse des composants des observations
        if resource_type == "Observation":

            components = resource.get("component", [])

            top_values = [
                k for k in resource if k.startswith("value")
            ]

            pattern = (
                tuple(sorted(top_values)),
                bool(components)
            )

            value_patterns[pattern] += 1

            for component in components:

                total_components += 1

                value_fields = [
                    k for k in component
                    if k.startswith("value")
                ]

                component_values.update(
                    value_fields or ["No value"]
                )

                for coding in component.get(
                    "code", {}
                ).get("coding", []):

                    component_codes[
                        (
                            coding.get("system"),
                            coding.get("code"),
                            coding.get("display")
                        )
                    ] += 1


# 3. Rapport

print("\n=== REFERENCE INTEGRITY ===")

for key, count in checks.items():
    print(
        f"{key}: checked={count}, "
        f"invalid={issues[key]}"
    )

print("\n=== OBSERVATION VALUE PATTERNS ===")

for pattern, count in value_patterns.items():
    print(f"{pattern}: {count}")

print("\n=== OBSERVATION COMPONENTS ===")
print(f"Total components: {total_components}")

print("\nComponent value types:")

for key, count in component_values.most_common():
    print(f"{key}: {count}")

print("\nMost frequent component codes:")

for key, count in component_codes.most_common(15):
    print(f"{key}: {count}")