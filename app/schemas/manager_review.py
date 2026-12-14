from enum import Enum

from pydantic import BaseModel, Field


class ManagerDecision(str, Enum):
    RETURN_TO_OPERATIONS = "RETURN_TO_OPERATIONS"
    REQUEST_INFORMATION = "REQUEST_INFORMATION"
    REFER_TO_FINANCE = "REFER_TO_FINANCE"


class ManagerReviewRequest(BaseModel):
    manager_name: str = Field(min_length=1)
    decision: ManagerDecision
    comments: str = Field(min_length=1)