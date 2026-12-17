from datetime import datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


def current_utc_time():
    return datetime.now(timezone.utc)


class CaseStatus(str, Enum):
    OPEN = "OPEN"
    UNDER_REVIEW = "UNDER_REVIEW"
    WAITING_FOR_INFORMATION = "WAITING_FOR_INFORMATION"
    PENDING_FINANCE_APPROVAL = "PENDING_FINANCE_APPROVAL"
    CORRECTION_IN_PROGRESS = "CORRECTION_IN_PROGRESS"
    PENDING_VERIFICATION = "PENDING_VERIFICATION"
    RESOLVED = "RESOLVED"
    REJECTED = "REJECTED"
    ESCALATED = "ESCALATED"


class ReviewerDecision(str, Enum):
    APPROVE = "APPROVE"
    REJECT = "REJECT"
    REQUEST_INFORMATION = "REQUEST_INFORMATION"
    ESCALATE = "ESCALATE"


class CaseRecord(BaseModel):
    case_id: str
    transaction_id: str | None = None
    loan_id: str | None = None
    customer_id: str | None = None

    exception_type: str
    category: str
    priority: str
    description: str
    recommended_action: str

    case_status: CaseStatus = CaseStatus.OPEN
    assigned_to: str | None = None

    # Legacy review fields - retained for compatibility.
    reviewer_decision: ReviewerDecision | None = None
    reviewer_comment: str | None = None

    # Separate Operations Review record.
    operations_review: dict[str, Any] | None = None
    operations_review_status: str | None = None
    operations_reviewer: str | None = None

    # Separate Finance Approval record.
    finance_approval: dict[str, Any] | None = None
    finance_approval_status: str | None = None
    finance_approver: str | None = None

    # Execution and verification tracking.
    refund_execution_status: str | None = None
    refund_id: str | None = None
    refund_verification_status: str | None = None

    original_reconciliation_result: dict[str, Any] = Field(
        default_factory=dict
    )

    created_at: datetime = Field(default_factory=current_utc_time)
    updated_at: datetime = Field(default_factory=current_utc_time)


class ReviewRequest(BaseModel):
    reviewer_name: str = Field(min_length=1)
    decision: ReviewerDecision
    comments: str = Field(min_length=1)


class AssignCaseRequest(BaseModel):
    reviewer_name: str = Field(min_length=1)
    reviewer_role: str = Field(
        default="OPERATIONS_REVIEWER",
        pattern="^(OPERATIONS_REVIEWER|FINANCE_APPROVER|OPERATIONS_MANAGER|LMS_OPERATIONS|LOAN_OPERATIONS)$",
    )