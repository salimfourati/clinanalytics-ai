"""Contrats HTTP : seuls les champs nécessaires à l'interface sont exposés."""
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from backend.app.config import MAX_QUESTION_LENGTH


class SessionRef(BaseModel):
    model_config = ConfigDict(extra="forbid")
    session_id: UUID


class ChatRequest(SessionRef):
    question: str = Field(min_length=1, max_length=MAX_QUESTION_LENGTH)

    @field_validator("question")
    @classmethod
    def normalize_question(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Question vide")
        return value


class SessionResponse(BaseModel):
    session_id: UUID
    expires_in_seconds: int
    max_turns: int


class HealthResponse(BaseModel):
    status: Literal["ready"]
    data_scope: Literal["synthetic"] = "synthetic"


class Source(BaseModel):
    id: str
    title: str
    category: str
    similarity: float | None = None


class SQLResult(BaseModel):
    sql: str
    columns: list[str]
    rows: list[list[Any]]
    truncated: bool
    returned_count: int


class ChartResponse(BaseModel):
    kind: Literal["bar", "line", "histogram", "scatter", "box"]
    title: str
    scope_notice: str | None = None
    figure: dict[str, Any]
    points: int


class AnalyticsResponse(BaseModel):
    status: str
    summary: str = ""
    statistics: dict[str, Any] | None = None
    chart: ChartResponse | None = None
    warnings: list[str] = Field(default_factory=list)


class ChatResponse(BaseModel):
    request_id: UUID
    session_id: UUID
    outcome: str
    status: str | None = None
    answer: str
    explanation: str | None = None
    result: SQLResult | None = None
    analytics: AnalyticsResponse | None = None
    sources: list[Source] = Field(default_factory=list)
    steps: list[str] = Field(default_factory=list)
    model_calls: int | None = None
    latency_s: float
    audit_written: bool
    turns_remaining: int
