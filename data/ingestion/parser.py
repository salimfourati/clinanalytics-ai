import json
from pathlib import Path
from dataclasses import dataclass
from collections import defaultdict
from typing import Iterator


DATA_DIR = Path(__file__).resolve().parents[1] / "raw" / "fhir"

TARGET_TYPES = {
    "Patient",
    "Organization",
    "Encounter",
    "Condition",
    "Observation"
}


# =====================================================
# 1. DATA STRUCTURE
# =====================================================

@dataclass
class FHIRBundle:

    path: Path
    bundle_type: str
    resources: list[dict]
    reference_index: dict[str, dict]


# =====================================================
# 2. READ AND PARSE A FHIR BUNDLE
# =====================================================

def parse_bundle(file_path: Path) -> FHIRBundle:

    with file_path.open("r", encoding="utf-8-sig") as file:
        data = json.load(file)

    if data.get("resourceType") != "Bundle":
        raise ValueError(f"Not a FHIR Bundle: {file_path}")

    bundle_type = data.get("type")

    if bundle_type not in {"transaction", "batch"}:
        raise ValueError(
            f"Unsupported Bundle type: {bundle_type}"
        )

    resources = []
    reference_index = {}

    for entry in data.get("entry", []):

        resource = entry.get("resource", {})
        resource_type = resource.get("resourceType")

        if resource_type not in TARGET_TYPES:
            continue

        resource_id = resource.get("id")
        full_url = entry.get("fullUrl")

        if not resource_id or not full_url:
            raise ValueError(
                f"Missing id or fullUrl in {file_path.name}"
            )

        if full_url in reference_index:
            raise ValueError(
                f"Duplicate fullUrl: {full_url}"
            )

        resources.append(resource)
        reference_index[full_url] = resource

    return FHIRBundle(
        path=file_path,
        bundle_type=bundle_type,
        resources=resources,
        reference_index=reference_index
    )


# =====================================================
# 3. ITERATE OVER ALL FHIR BUNDLES
# =====================================================

def iter_bundles(
    data_dir: Path = DATA_DIR
) -> Iterator[FHIRBundle]:

    files = sorted(data_dir.rglob("*.json"))

    if not files:
        raise FileNotFoundError(
            f"No FHIR files found in {data_dir}"
        )

    for file_path in files:
        yield parse_bundle(file_path)


# =====================================================
# 4. BUILD THE GLOBAL ORGANIZATION INDEX
# =====================================================

def build_organization_index(
    data_dir: Path = DATA_DIR
) -> dict[tuple[str, str], set[str]]:

    index = defaultdict(set)

    for bundle in iter_bundles(data_dir):

        for resource in bundle.resources:

            if resource["resourceType"] != "Organization":
                continue

            for identifier in resource.get("identifier", []):

                system = identifier.get("system")
                value = identifier.get("value")

                if system and value:

                    index[(system, value)].add(
                        resource["id"]
                    )

    return dict(index)


# =====================================================
# 5. RESOLVE FHIR REFERENCES
# =====================================================

def resolve_reference(
    bundle: FHIRBundle,
    reference: str | None,
    expected_type: str,
    organization_index: dict
) -> str:

    if not reference:
        raise ValueError(
            f"Missing reference to {expected_type}"
        )

    # Case A: Direct reference within the Bundle

    if reference in bundle.reference_index:

        resource = bundle.reference_index[reference]

        if resource["resourceType"] != expected_type:
            raise ValueError(
                f"Unexpected resource type for {reference}"
            )

        return resource["id"]

    # Case B: Conditional reference to an Organization

    prefix = "Organization?identifier="

    if (
        expected_type == "Organization"
        and reference.startswith(prefix)
    ):

        identifier = reference[len(prefix):]

        system, separator, value = identifier.partition("|")

        if not separator or not system or not value:
            raise ValueError(
                f"Invalid conditional reference: {reference}"
            )

        matches = organization_index.get(
            (system, value),
            set()
        )

        if len(matches) != 1:
            raise ValueError(
                f"Expected exactly one Organization, "
                f"found {len(matches)} for {reference}"
            )

        return next(iter(matches))

    raise ValueError(
        f"Unresolved reference to {expected_type}: "
        f"{reference} in {bundle.path.name}"
    )