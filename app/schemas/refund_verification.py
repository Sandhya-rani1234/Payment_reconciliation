from pydantic import BaseModel, Field


class RefundVerificationRequest(BaseModel):
    reviewer_name: str = Field(min_length=1)
    refund_reference: str = Field(min_length=1)
    settlement_verified: bool
    accounting_verified: bool
    comments: str = Field(min_length=1)
    evidence_refs: list[str] = Field(min_length=1)
