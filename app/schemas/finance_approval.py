from enum import Enum
from pydantic import BaseModel, Field


class FinanceDecision(str, Enum):
    APPROVE = "APPROVE"
    REJECT = "REJECT"
    REQUEST_INFORMATION = "REQUEST_INFORMATION"


class FinanceApprovalRequest(BaseModel):
    approver_name: str = Field(min_length=1)
    decision: FinanceDecision
    comments: str = Field(min_length=1)
    approved_amount: str | None = None
    currency: str | None = None