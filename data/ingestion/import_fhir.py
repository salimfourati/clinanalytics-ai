import argparse
from collections import Counter
from time import perf_counter

from data.ingestion.parser import (
    iter_bundles,
    build_organization_index
)

from data.ingestion.mapper import map_bundle

from data.ingestion.validator import (
    DataValidator,
    ValidationError
)

from data.ingestion.loader import (
    connect_db,
    load_bundle,
    count_database_rows
)


def main():

    argument_parser = argparse.ArgumentParser(
        description="Import Synthea FHIR data into PostgreSQL"
    )

    argument_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Test the complete import without saving rows"
    )

    args = argument_parser.parse_args()

    start_time = perf_counter()

    print("=== CLINANALYTICS AI — FHIR ETL ===")

    if args.dry_run:
        print("Mode: DRY RUN")
    else:
        print("Mode: DATABASE IMPORT")

    print("\nBuilding organization index...")

    organization_index = build_organization_index()

    validator = DataValidator(
        organization_index
    )

    loaded_counts = Counter()

    print("Connecting to PostgreSQL...")

    with connect_db() as connection:

        initial_counts = count_database_rows(
            connection
        )

        print(f"Initial database counts: {initial_counts}")

        # Load organizations before patient transactions
        for bundle_type in ("batch", "transaction"):

            print(f"\nProcessing {bundle_type} Bundles...")

            for bundle in iter_bundles():

                if bundle.bundle_type != bundle_type:
                    continue

                # Extracted by iter_bundles()

                # Transform
                rows = map_bundle(
                    bundle,
                    organization_index
                )

                # Validate
                validator.validate_bundle(
                    rows,
                    source=bundle.path.name
                )

                # Load
                counts = load_bundle(
                    connection,
                    rows
                )

                loaded_counts.update(counts)

                if validator.validated_bundles % 10 == 0:

                    print(
                        f"Processed "
                        f"{validator.validated_bundles} Bundles"
                    )

        # Reconciliation before committing
        report = validator.report()

        expected_counts = report["row_counts"]

        database_counts = count_database_rows(
            connection
        )

        print("\n=== DATABASE RECONCILIATION ===")

        for table, expected in expected_counts.items():

            actual = database_counts[table]

            status = (
                "OK" if actual == expected else "ERROR"
            )

            print(
                f"{table}: "
                f"{actual} / {expected} [{status}]"
            )

        if dict(loaded_counts) != expected_counts:

            raise ValidationError(
                "Mismatch between validated and loaded rows"
            )

        if database_counts != expected_counts:

            raise ValidationError(
                "Database reconciliation failed"
            )

        if args.dry_run:

            connection.rollback()

    # Connection context commits automatically
    # when no exception has occurred.

    elapsed = perf_counter() - start_time

    print("\n=== IMPORT SUMMARY ===")

    print(
        f"Bundles processed: "
        f"{report['validated_bundles']}"
    )

    print(
        f"Total rows processed: "
        f"{report['total_rows']}"
    )

    print(
        f"Warnings: "
        f"{report['total_warnings']}"
    )

    print(f"Execution time: {elapsed:.2f} seconds")

    if args.dry_run:

        print("\nDRY RUN SUCCESS — changes rolled back")

    else:

        print("\nFHIR IMPORT SUCCESS — changes committed")


if __name__ == "__main__":
    main()