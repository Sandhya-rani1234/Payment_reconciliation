from enum import Enum
from pydantic import BaseModel, Field


class OperationsDecision(str, Enum):
    RECOMMEND_REFUND = "RECOMMEND_REFUND"
    REQUEST_INFORMATION = "REQUEST_INFORMATION"
    HOLD = "HOLD"
    ESCALATE = "ESCALATE"


class OperationsChecks(BaseModel):
    closure_timing_verified: bool
    closure_statement_verified: bool = False
    settlement_verified: bool
    suspense_verified: bool
    previous_refund_checked: bool
    refund_destination_verified: bool = False
    sop_reviewed: bool


class OperationsReviewRequest(BaseModel):
    reviewer_name: str = Field(min_length=1)
    decision: OperationsDecision
    checks: OperationsChecks
    comments: str = Field(min_length=1)
    recommended_amount: str | None = None
    currency: str | None = None
    evidence_refs: list[str] = Field(default_factory=list)