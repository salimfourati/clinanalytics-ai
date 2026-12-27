"""Restricted analytics intent: the model chooses methods and columns, never Python code."""
from typing import Literal
from pydantic import BaseModel, Field, model_validator
from backend.app.schemas.query import QueryPlan

Method = Literal["none", "describe", "group_summary", "pearson", "spearman", "age_description"]
ChartKind = Literal["none", "auto", "bar", "line", "histogram", "scatter", "box"]


class StatisticsSpec(BaseModel):
    method: Method = "none"
    value_column: str = Field(default="", max_length=100)
    second_column: str = Field(default="", max_length=100)
    group_column: str = Field(default="", max_length=100)
    grain_column: str = Field(default="", max_length=100, description="Alias of a unique real entity ID")
    unit_column: str = Field(default="", max_length=100, description="Alias of actual unit_code for numeric clinical measurements")
    second_unit_column: str = Field(default="", max_length=100)
    reference_date: str = Field(default="", max_length=10, description="Explicit YYYY-MM-DD date for age_description")

    @model_validator(mode="after")
    def validate_method(self):
        if self.method != "none" and not (self.value_column and self.grain_column):
            raise ValueError("Statistics require value_column and grain_column")
        if self.method in ("pearson", "spearman") and (
            not self.second_column or self.second_column == self.value_column
        ):
            raise ValueError("Correlation requires two distinct value columns")
        if self.method == "group_summary" and not self.group_column:
            raise ValueError("Group summary requires a group_column")
        if self.method == "age_description" and not self.reference_date:
            raise ValueError("Age needs an explicit reference date")
        return self


class ChartSpec(BaseModel):
    kind: ChartKind = "auto"
    x_column: str = Field(default="", max_length=100)
    y_column: str = Field(default="", max_length=100)
    x_unit_column: str = Field(default="", max_length=100)
    y_unit_column: str = Field(default="", max_length=100)

    @model_validator(mode="after")
    def validate_axes(self):
        if self.kind in ("bar", "line", "scatter", "box") and (
            not self.x_column or not self.y_column or self.x_column == self.y_column
        ):
            raise ValueError("Chart requires two distinct columns")
        if self.kind == "histogram" and not self.x_column:
            raise ValueError("Histogram requires x_column")
        if self.kind == "auto" and bool(self.x_column) != bool(self.y_column):
            raise ValueError("Auto chart accepts either two axes or no axes")
        return self


class AnalyticsQueryPlan(QueryPlan):
    statistics: StatisticsSpec = Field(default_factory=StatisticsSpec)
    chart: ChartSpec = Field(default_factory=ChartSpec)

    @model_validator(mode="after")
    def validate_analytics_status(self):
        if self.status != "answerable" and (
            self.statistics.method != "none" or self.chart.kind not in ("none", "auto")
        ):
            raise ValueError("Unanswerable requests cannot request analytics")
        return self
