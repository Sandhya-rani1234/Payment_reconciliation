from typing import Literal
from pydantic import BaseModel, Field, ConfigDict


class IntakeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    transaction_id: str = Field(min_length=1)
    loan_id: str = Field(min_length=1)
    customer_id: str = Field(min_length=1)
    source_mode: Literal["MOCK", "TEST_API", "TEST_DB"] = "MOCK"