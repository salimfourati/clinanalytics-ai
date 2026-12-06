from collections import Counter
from decimal import Decimal

from data.ingestion.mapper import TABLE_NAMES


PRIMARY_KEYS = {
    "patients": "patient_id",
    "organizations": "organization_id",
    "encounters": "encounter_id",
    "conditions": "condition_id",
    "observations": "observation_id"
}

VALUE_TYPES = {
    "valueQuantity",
    "valueCodeableConcept",
    "valueString"
}


# =====================================================
# 1. CUSTOM EXCEPTION
# =====================================================

class ValidationError(ValueError):
    pass


# =====================================================
# 2. DATA QUALITY VALIDATOR
# =====================================================

class DataValidator:

    def __init__(self, organization_index: dict):

        self.organization_ids = {
            organization_id
            for matches in organization_index.values()
            for organization_id in matches
        }

        self.seen_keys = {
            table: set()
            for table in TABLE_NAMES
        }

        self.row_counts = Counter()
        self.warnings = Counter()

        self.validated_bundles = 0


    # =================================================
    # 3. UNIQUE IDENTIFIERS
    # =================================================

    def validate_unique_keys(
        self,
        rows: dict
    ) -> dict:

        local_keys = {
            table: set()
            for table in TABLE_NAMES
        }

        for table in TABLE_NAMES:

            for row in rows[table]:

                if table == "observation_components":

                    index = row.get("component_index")

                    if type(index) is not int or index < 0:
                        raise ValidationError(
                            "Invalid component index"
                        )

                    key = (
                        row.get("observation_id"),
                        index
                    )

                    if not key[0]:
                        raise ValidationError(
                            "Missing component observation ID"
                        )

                else:

                    key = row.get(PRIMARY_KEYS[table])

                    if not isinstance(key, str) or not key.strip():
                        raise ValidationError(
                            f"Missing or invalid ID in {table}"
                        )

                if (
                    key in local_keys[table]
                    or key in self.seen_keys[table]
                ):
                    raise ValidationError(
                        f"Duplicate key in {table}: {key}"
                    )

                local_keys[table].add(key)

        return local_keys


    # =================================================
    # 4. REFERENTIAL INTEGRITY
    # =================================================

    def validate_references(self, rows: dict):

        patients = {
            row["patient_id"]
            for row in rows["patients"]
        }

        encounters = {
            row["encounter_id"]: row
            for row in rows["encounters"]
        }

        observations = {
            row["observation_id"]: row
            for row in rows["observations"]
        }

        for encounter in rows["encounters"]:

            if encounter["patient_id"] not in patients:
                raise ValidationError(
                    "Encounter references unknown patient"
                )

            if (
                encounter["organization_id"]
                not in self.organization_ids
            ):
                raise ValidationError(
                    "Encounter references unknown organization"
                )

        for table in ("conditions", "observations"):

            for row in rows[table]:

                patient_id = row["patient_id"]
                encounter_id = row["encounter_id"]

                if patient_id not in patients:
                    raise ValidationError(
                        f"{table}: unknown patient"
                    )

                if encounter_id not in encounters:
                    raise ValidationError(
                        f"{table}: unknown encounter"
                    )

                if (
                    encounters[encounter_id]["patient_id"]
                    != patient_id
                ):
                    raise ValidationError(
                        f"{table}: patient-encounter mismatch"
                    )

        for component in rows["observation_components"]:

            if component["observation_id"] not in observations:
                raise ValidationError(
                    "Component references unknown observation"
                )


    # =================================================
    # 5. TEMPORAL CONSISTENCY
    # =================================================

    def validate_dates(self, rows: dict):

        for patient in rows["patients"]:

            birth = patient["birth_date"]
            deceased = patient["deceased_at"]

            if birth is None:
                self.warnings["patient.missing_birth_date"] += 1

            if (
                birth is not None
                and deceased is not None
                and deceased.date() < birth
            ):
                self.warnings["patient.death_before_birth"] += 1

        for encounter in rows["encounters"]:

            start = encounter["start_at"]
            end = encounter["end_at"]

            if start is None:
                self.warnings["encounter.missing_start"] += 1

            if end is None:
                self.warnings["encounter.missing_end"] += 1

            if (
                start is not None
                and end is not None
                and end < start
            ):
                self.warnings["encounter.end_before_start"] += 1

        for condition in rows["conditions"]:

            onset = condition["onset_at"]
            abatement = condition["abatement_at"]

            if onset is None:
                self.warnings["condition.missing_onset"] += 1

            if (
                onset is not None
                and abatement is not None
                and abatement < onset
            ):
                self.warnings["condition.abatement_before_onset"] += 1

        for observation in rows["observations"]:

            if observation["observed_at"] is None:
                self.warnings["observation.missing_date"] += 1


    # =================================================
    # 6. CLINICAL CODINGS
    # =================================================

    def validate_codings(self, rows: dict):

        tables = (
            "encounters",
            "conditions",
            "observations",
            "observation_components"
        )

        for table in tables:

            for row in rows[table]:

                if not row.get("code"):
                    self.warnings[f"{table}.missing_code"] += 1

                if not row.get("code_system"):
                    self.warnings[f"{table}.missing_code_system"] += 1

                if not row.get("description"):
                    self.warnings[f"{table}.missing_description"] += 1


    # =================================================
    # 7. OBSERVATION VALUES
    # =================================================

    def validate_value(
        self,
        row: dict,
        table: str,
        allow_components: bool = False
    ):

        value_type = row["value_type"]
        numeric_value = row["numeric_value"]
        text_value = row["text_value"]

        allowed_types = VALUE_TYPES.copy()

        if allow_components:
            allowed_types.add("component")

        if value_type not in allowed_types:
            raise ValidationError(
                f"{table}: unsupported value type {value_type}"
            )

        # Numerical measurement
        if value_type == "valueQuantity":

            if numeric_value is None:

                self.warnings[
                    f"{table}.missing_numeric_value"
                ] += 1

            elif not isinstance(numeric_value, Decimal):
                raise ValidationError(
                    f"{table}: expected Decimal"
                )

            elif not numeric_value.is_finite():
                raise ValidationError(
                    f"{table}: non-finite numeric value"
                )

            if not row["unit"] and not row["unit_code"]:

                self.warnings[
                    f"{table}.missing_unit"
                ] += 1

            if (
                row["comparator"] is not None
                and row["comparator"] not in {
                    "<", "<=", ">=", ">"
                }
            ):
                raise ValidationError(
                    f"{table}: invalid quantity comparator"
                )

        # Coded qualitative result
        elif value_type == "valueCodeableConcept":

            if not row["value_code"]:

                self.warnings[
                    f"{table}.missing_value_code"
                ] += 1

            if not row["value_code_system"]:

                self.warnings[
                    f"{table}.missing_value_code_system"
                ] += 1

        # Text result
        elif value_type == "valueString":

            if not isinstance(text_value, str):
                raise ValidationError(
                    f"{table}: expected string value"
                )

            if not text_value.strip():

                self.warnings[
                    f"{table}.empty_text_value"
                ] += 1

        # Non-numeric observations must not contain
        # a numerical value
        if (
            value_type != "valueQuantity"
            and numeric_value is not None
        ):
            raise ValidationError(
                f"{table}: incompatible numeric value"
            )

        # Validate preservation of the original value
        if value_type == "component":

            if row["value_raw"] is not None:
                raise ValidationError(
                    "Unexpected top-level component value"
                )

        else:

            raw = row["value_raw"]

            if not isinstance(raw, dict) or value_type not in raw:
                raise ValidationError(
                    f"{table}: missing original FHIR value"
                )


    # =================================================
    # 8. OBSERVATION COMPONENTS
    # =================================================

    def validate_observations(self, rows: dict):

        components_by_observation = Counter()

        for component in rows["observation_components"]:

            self.validate_value(
                component,
                "observation_components"
            )

            components_by_observation[
                component["observation_id"]
            ] += 1

        for observation in rows["observations"]:

            self.validate_value(
                observation,
                "observations",
                allow_components=True
            )

            component_count = components_by_observation[
                observation["observation_id"]
            ]

            if (
                observation["value_type"] == "component"
                and component_count == 0
            ):
                raise ValidationError(
                    "Composite observation without components"
                )

            if (
                observation["value_type"] != "component"
                and component_count > 0
            ):
                raise ValidationError(
                    "Unexpected components for current MVP"
                )


    # =================================================
    # 9. VALIDATE AN ENTIRE BUNDLE
    # =================================================

    def validate_bundle(
        self,
        rows: dict,
        source: str
    ):

        try:

            if set(rows) != set(TABLE_NAMES):
                raise ValidationError(
                    "Unexpected table structure"
                )

            local_keys = self.validate_unique_keys(rows)

            self.validate_references(rows)
            self.validate_dates(rows)
            self.validate_codings(rows)
            self.validate_observations(rows)

        except ValidationError as error:

            raise ValidationError(
                f"{source}: {error}"
            ) from error

        # Register validated keys and rows
        for table in TABLE_NAMES:

            self.seen_keys[table].update(
                local_keys[table]
            )

            self.row_counts[table] += len(
                rows[table]
            )

        self.validated_bundles += 1


    # =================================================
    # 10. VALIDATION REPORT
    # =================================================

    def report(self) -> dict:

        return {
            "validated_bundles": self.validated_bundles,
            "row_counts": dict(self.row_counts),
            "total_rows": sum(self.row_counts.values()),
            "warning_counts": dict(self.warnings),
            "total_warnings": sum(self.warnings.values())
        }