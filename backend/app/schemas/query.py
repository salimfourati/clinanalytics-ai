from typing import Literal
from pydantic import BaseModel, Field, model_validator

class QueryPlan(BaseModel):
    status: Literal['answerable', 'ambiguous', 'unanswerable', 'unsupported']
    sql: str = Field(description='Single PostgreSQL SELECT, or empty string if not answerable')
    explanation: str = Field(description='Brief explanation or clarification question, in user language')

    @model_validator(mode='after')
    def check_status(self):
        if self.status == 'answerable' and not self.sql.strip():
            raise ValueError('Answerable plan requires SQL')
        if self.status != 'answerable' and self.sql.strip():
            raise ValueError('Non-answerable plan must have empty SQL')
        if not self.explanation.strip():
            raise ValueError('Explanation required')
        return self
