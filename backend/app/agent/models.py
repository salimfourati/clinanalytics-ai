"""Contrats structurés des échanges du workflow conversationnel."""
from typing import Literal, NotRequired, TypedDict
from pydantic import BaseModel, Field, model_validator

from backend.app.config import MAX_QUESTION_LENGTH

HISTORY_LIMIT = 4


class Resolution(BaseModel):
    status: Literal["ready", "ambiguous"]
    question: str = Field(max_length=MAX_QUESTION_LENGTH)
    clarification: str = Field(max_length=500)

    @model_validator(mode="after")
    def validate_resolution(self):
        if self.status == "ready" and (not self.question.strip() or self.clarification.strip()):
            raise ValueError("Ready resolution needs a question and no clarification")
        if self.status == "ambiguous" and (self.question.strip() or not self.clarification.strip()):
            raise ValueError("Ambiguous resolution needs a clarification and no question")
        return self


class Narrative(BaseModel):
    template: str = Field(
        max_length=350,
        description="Response template using exactly the markers specified in the instructions."
    )


class Turn(TypedDict):
    question: str
    status: str
    clarification: str
    context_question: NotRequired[str]


class AgentState(TypedDict, total=False):
    user_question: str
    text_only: bool
    resolved_question: str
    history: list[Turn]
    retrieval: list[dict]
    retrieval_s: float
    result: dict
    analytics: dict
    answer: str
    answer_mode: str
    synthesis_error: str
    model_calls: int
    steps: list[str]


class FactNarrative(BaseModel):
    template: str = Field(max_length=700, description="Natural narrative with the supplied factual placeholders, each used exactly once")


class NarrativeReview(BaseModel):
    accepted: bool = Field(strict=True, description="True only if every claim is supported by the supplied facts")
