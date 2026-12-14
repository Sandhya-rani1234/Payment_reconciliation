
from enum import Enum
from pydantic import BaseModel, Field


class ResolutionStatus(str, Enum):
    NOT_STARTED = "NOT_STARTED"
    PENDING_APPROVAL = "PENDING_APPROVAL"
    APPROVED_FOR_EXECUTION = "APPROVED_FOR_EXECUTION"
    EXECUTION_IN_PROGRESS = "EXECUTION_IN_PROGRESS"
    EXECUTION_COMPLETED = "EXECUTION_COMPLETED"
    PENDING_VERIFICATION = "PENDING_VERIFICATION"
    VERIFICATION_FAILED = "VERIFICATION_FAILED"
    VERIFIED = "VERIFIED"
    WAITING_FOR_INFORMATION = "WAITING_FOR_INFORMATION"
    ESCALATED = "ESCALATED"


class VerificationCheck(BaseModel):
    check_name: str
    passed: bool
    details: str
    evidence_refs: list[str] = Field(default_factory=list)


class ResolutionRecord(BaseModel):
    case_id: str
    exception_type: str

    resolution_status: ResolutionStatus = (
        ResolutionStatus.NOT_STARTED
    )

    action_type: str | None = None
    execution_reference: str | None = None

    execution_status: str = "NOT_STARTED"
    verification_status: str = "NOT_STARTED"

    verification_checks: list[VerificationCheck] = Field(
        default_factory=list
    )

    resolution_summary: str | None = None
    resolved_by: str | None = None
    verified_at: str | None = None

    case_closure_allowed: bool = False
