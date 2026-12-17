from enum import Enum

from pydantic import BaseModel, Field


class PostingCorrectionDecision(str, Enum):
    APPROVE = "APPROVE"
    REJECT = "REJECT"
    REQUEST_INFORMATION = "REQUEST_INFORMATION"


class OperationsPostingCorrectionRequest(BaseModel):
    reviewer_name: str = Field(min_length=1)
    posting_ids: list[str] = Field(min_length=1)
    duplicate_verified: bool
    comments: str = Field(min_length=1)
    evidence_refs: list[str] = Field(min_length=1)


class FinancePostingCorrectionRequest(BaseModel):
    approver_name: str = Field(min_length=1)
    decision: PostingCorrectionDecision
    comments: str = Field(min_length=1)


class VerifyPostingCorrectionRequest(BaseModel):
    reviewer_name: str = Field(min_length=1)
    comments: str = Field(min_length=1)
    evidence_refs: list[str] = Field(min_length=1)
