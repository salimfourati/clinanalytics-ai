import json
from pathlib import Path
from collections import Counter

DATA_DIR = Path("data/raw/fhir")

files = sorted(DATA_DIR.rglob("*.json"))

print(f"Nombre de fichiers JSON : {len(files)}")

if not files:
    raise SystemExit("Aucun fichier FHIR trouvé.")

resource_counts = Counter()
bundle_types = Counter()

for file in files:

    with file.open("r", encoding="utf-8-sig") as f:
        data = json.load(f)

    if data.get("resourceType") == "Bundle":

        bundle_types[data.get("type", "unknown")] += 1

        for entry in data.get("entry", []):
            resource = entry.get("resource", {})
            resource_type = resource.get("resourceType")

            if resource_type:
                resource_counts[resource_type] += 1

    else:
        resource_type = data.get("resourceType")

        if resource_type:
            resource_counts[resource_type] += 1

print("\nTypes de Bundles :")

for bundle_type, count in bundle_types.items():
    print(f"{bundle_type}: {count}")

print("\nTypes de ressources FHIR :")

for resource_type, count in resource_counts.most_common():
    print(f"{resource_type}: {count}")