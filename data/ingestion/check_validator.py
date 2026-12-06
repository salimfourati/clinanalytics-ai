import json
from pathlib import Path
from copy import deepcopy

from data.ingestion.parser import (
    iter_bundles,
    build_organization_index
)

from data.ingestion.mapper import map_bundle

from data.ingestion.validator import (
    DataValidator,
    ValidationError
)


EXPECTED_COUNTS = {
    "patients": 112,
    "organizations": 280,
    "encounters": 7548,
    "conditions": 4017,
    "observations": 60184,
    "observation_components": 25622
}


def expect_rejection(
    rows,
    organization_index,
    expected_error
):

    validator = DataValidator(organization_index)

    try:

        validator.validate_bundle(
            rows,
            "negative_test"
        )

    except ValidationError as error:

        if expected_error not in str(error):
            raise AssertionError(
                f"Unexpected validation error: {error}"
            ) from error

        return

    raise AssertionError(
        "Invalid data was not rejected"
    )


def main():

    print("Building organization index...")

    organization_index = build_organization_index()

    validator = DataValidator(organization_index)

    sample_rows = None

    print("Mapping and validating FHIR resources...")

    for bundle in iter_bundles():

        rows = map_bundle(
            bundle,
            organization_index
        )

        validator.validate_bundle(
            rows,
            source=bundle.path.name
        )

        if sample_rows is None and rows["observations"]:
            sample_rows = deepcopy(rows)

    report = validator.report()

    print("\n=== VALIDATION RESULTS ===")

    print(
        f"Validated bundles: "
        f"{report['validated_bundles']}"
    )

    print("\n=== VALIDATED ROWS ===")

    for table, count in report["row_counts"].items():

        expected = EXPECTED_COUNTS[table]

        status = "OK" if count == expected else "ERROR"

        print(
            f"{table}: "
            f"{count} / {expected} [{status}]"
        )

    print(f"\nTotal rows: {report['total_rows']}")

    print("\n=== DATA QUALITY WARNINGS ===")

    if report["warning_counts"]:

        for warning, count in sorted(
            report["warning_counts"].items()
        ):
            print(f"{warning}: {count}")

    else:
        print("No warnings detected")

    print(
        f"\nTotal warnings: "
        f"{report['total_warnings']}"
    )

    # Reconciliation with the source audit
    if report["row_counts"] != EXPECTED_COUNTS:
        raise ValidationError(
            "Unexpected validated row counts"
        )

    if report["validated_bundles"] != 114:
        raise ValidationError(
            "Unexpected number of Bundles"
        )

    # =============================================
    # NEGATIVE TESTS
    # =============================================

    print("\n=== NEGATIVE TESTS ===")

    if sample_rows is None:
        raise AssertionError("No sample available")

    # Test 1: Duplicate identifier
    invalid_rows = deepcopy(sample_rows)

    invalid_rows["observations"].append(
        deepcopy(invalid_rows["observations"][0])
    )

    expect_rejection(
        invalid_rows,
        organization_index,
        "Duplicate key"
    )

    print("Duplicate identifier: PASS")

    # Test 2: Invalid patient reference
    invalid_rows = deepcopy(sample_rows)

    invalid_rows["observations"][0]["patient_id"] = (
        "unknown-patient-test"
    )

    expect_rejection(
        invalid_rows,
        organization_index,
        "unknown patient"
    )

    print("Invalid patient reference: PASS")

    # Test 3: Unsupported value type
    invalid_rows = deepcopy(sample_rows)

    invalid_rows["observations"][0]["value_type"] = (
        "unsupported_type"
    )

    expect_rejection(
        invalid_rows,
        organization_index,
        "unsupported value type"
    )

    print("Invalid observation value type: PASS")

    # =============================================
    # EXPORT REPORT
    # =============================================

    output_dir = Path("data/processed/reports")

    output_dir.mkdir(
        parents=True,
        exist_ok=True
    )

    report["negative_tests_passed"] = 3

    output_file = output_dir / "validation_report.json"

    with output_file.open("w", encoding="utf-8") as file:

        json.dump(
            report,
            file,
            indent=2,
            ensure_ascii=False
        )

    print(f"\nReport saved to: {output_file}")

    print("\nValidator execution: SUCCESS")


if __name__ == "__main__":
    main()