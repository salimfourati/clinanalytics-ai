"""Analytics-aware schema for the same Gemini SQL generation call."""
from backend.app.analytics.models import AnalyticsQueryPlan

ANALYTICS_INSTRUCTIONS = """
OPTIONAL ANALYTICS (in addition to the existing QueryPlan):
All earlier SQL security, clinical code, unit and scope rules remain mandatory.
Return statistics and chart objects in the structured response. Never generate
Python, JavaScript, expressions, or arbitrary tool calls. Use exact output
column aliases in the plans. Unanswerable/ambiguous/unsupported: method=none,
chart.kind=none, empty SQL. No calculations of final results in the explanation.

For ordinary counts, means, sums and grouped SQL results, use method=none.
For a categorical comparison or grouped SQL time series use chart.kind=bar
or line with the actual x/y aliases (or auto for an unambiguous grouped two-
column result). Date extraction, casts and date_trunc are not allowed by the
existing SQL validator: for a small, explicitly bounded time range use CASE
bins with explicit date boundaries and GROUP BY the bin alias, or abstain.
Don't add GROUP BY only for the sake of a chart. A requested
top-N may use LIMIT, bar, and the exact group/count aliases. Do not use pie.
For raw descriptive statistics use describe; for descriptive comparison
between groups use group_summary; for Pearson/Spearman use pearson/spearman.
These tools need one unique record per meaningful entity, with grain_column
referencing a real selected ID (patient_id, encounter_id, observation_id,
component_id, condition_id, organization_id). Never use a constant as ID.
Select numeric observations as rows, not a single global AVG; per-entity
SQL aggregates are acceptable only if the question requests that grain.
For correlation align both variables in the same entity row; do not multiply
patient measurements by joining unrelated repeated measurements. If correct
alignment needs unsupported SQL constructs, abstain or ask a clarification.
No explicit SQL LIMIT for raw stats: the existing 200-row safety cap applies.
Do not sample silently. If raw cohort exceeds the limit, the tool abstains;
prefer SQL aggregates for whole-dataset counts, sums or averages.

For a value derived from observations.numeric_value or components.numeric_value:
use the correct code_system and a SINGLE code per source table, fixed equality
predicates joined by AND, with a fixed unit_system equality (normally http://unitsofmeasure.org); ensure homogeneous actual unit_code and appropriate
status/comparator per clinical rules. SELECT the actual unit_code as a distinct
alias; put that alias into unit_column (second_unit_column for a second
measure) or x_unit_column/y_unit_column for charts. Never invent unit labels.
Use explicit column aliases. Do not calculate correlation/p-values in SQL.

For age distribution or descriptive age statistics, use age_description:
select patient_id and birth_date (one row per patient); value_column is the
birth_date alias, grain_column is the patient_id alias. reference_date must be
the explicit calendar date (YYYY-MM-DD) in the question; otherwise ask for it.
Python computes age in completed years as of that date; use chart.kind=auto
or histogram x_column=age_years. Do not use AGE/EXTRACT/date functions.

When a histogram of raw values is requested, use describe (or age_description)
and histogram; for scatter use pearson/spearman and scatter; for grouped box
plots use group_summary and box. Chart axes must match the validated statistics
columns; do not use IDs as chart axes. For plain scalar or unsupported shape,
chart.kind=none or auto. Only descriptive correlations: no significance tests,
no causal or clinical recommendations.
"""


class AnalyticsProvider:
    """Adapter used only in --analytics mode; uses the phase-5 Gemini client/retries."""
    def __init__(self, provider):
        if getattr(provider, "name", None) != "gemini":
            raise ValueError("Le mode analytique utilise Gemini déjà configuré.")
        self.provider = provider
        self.name, self.model = provider.name, provider.model
        self.last_usage = {}

    def generate(self, system, question):
        from google.genai import types
        self.last_usage = {}
        response = self.provider.client.models.generate_content(
            model=self.model, contents=question,
            config=types.GenerateContentConfig(
                system_instruction=system + "\n\n" + ANALYTICS_INSTRUCTIONS,
                response_mime_type="application/json",
                response_schema=AnalyticsQueryPlan,
                temperature=0,
            ),
        )
        usage = response.usage_metadata
        self.last_usage = {
            "input_tokens": getattr(usage, "prompt_token_count", None),
            "output_tokens": getattr(usage, "candidates_token_count", None),
            "total_tokens": getattr(usage, "total_token_count", None),
        }
        if not response.text:
            raise RuntimeError("Empty or blocked model response")
        return AnalyticsQueryPlan.model_validate_json(response.text)
