import json
from pathlib import Path
from collections import Counter, defaultdict

DATA_DIR = Path("data/raw/fhir")

TARGET_TYPES = [
    "Patient",
    "Encounter",
    "Condition",
    "Observation",
    "Organization"
]

field_counts = defaultdict(Counter)
id_counts = defaultdict(Counter)
reference_examples = defaultdict(set)
observation_values = Counter()
resource_examples = {}
component_count = 0

for file in sorted(DATA_DIR.rglob("*.json")):

    with file.open("r", encoding="utf-8-sig") as f:
        bundle = json.load(f)

    entries = bundle.get("entry", [])

    # Examiner le contenu des Bundles batch
    if bundle.get("type") == "batch":

        counts = Counter(
            entry.get("resource", {}).get("resourceType")
            for entry in entries
        )

        print(f"\nBatch : {file.name}")
        print(dict(counts))

    for entry in entries:

        resource = entry.get("resource", {})
        resource_type = resource.get("resourceType")

        if resource_type not in TARGET_TYPES:
            continue

        # Identifier les champs disponibles
        field_counts[resource_type].update(resource.keys())

        # Compter les identifiants
        resource_id = resource.get("id")

        if resource_id:
            id_counts[resource_type][resource_id] += 1

        # Conserver un exemple complet par type
        if resource_type not in resource_examples:
            resource_examples[resource_type] = entry

        # Examiner les références importantes
        for field in ["subject", "encounter", "serviceProvider"]:

            reference = resource.get(field, {}).get("reference")

            if reference:
                key = f"{resource_type}.{field}"

                if len(reference_examples[key]) < 3:
                    reference_examples[key].add(reference)

        # Examiner les différents types de valeurs cliniques
        if resource_type == "Observation":

            value_fields = [
                key for key in resource
                if key.startswith("value")
            ]

            if value_fields:
                observation_values.update(value_fields)
            else:
                observation_values["No top-level value"] += 1

            if resource.get("component"):
                component_count += 1


print("\n=== UNIQUE RESOURCE IDS ===")

for resource_type in TARGET_TYPES:

    counts = id_counts[resource_type]

    total = sum(counts.values())
    unique = len(counts)

    print(
        f"{resource_type}: "
        f"total={total}, "
        f"unique={unique}, "
        f"duplicates={total - unique}"
    )


print("\n=== AVAILABLE FIELDS ===")

for resource_type in TARGET_TYPES:

    print(f"\n{resource_type}:")

    for field, count in field_counts[resource_type].most_common():
        print(f"  {field}: {count}")


print("\n=== REFERENCE EXAMPLES ===")

for key, references in reference_examples.items():

    print(f"\n{key}:")

    for reference in sorted(references):
        print(f"  {reference}")


print("\n=== OBSERVATION VALUE TYPES ===")

for value_type, count in observation_values.most_common():
    print(f"{value_type}: {count}")

print(f"Observations with components: {component_count}")


# Exporter un exemple de chaque ressource
output_dir = Path("data/processed/examples")
output_dir.mkdir(parents=True, exist_ok=True)

for resource_type, entry in resource_examples.items():

    output_file = output_dir / f"{resource_type}.json"

    with output_file.open("w", encoding="utf-8") as f:
        json.dump(entry, f, indent=2, ensure_ascii=False)

print(f"\nExamples saved to: {output_dir}")