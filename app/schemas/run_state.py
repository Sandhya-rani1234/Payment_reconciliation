
from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class AgentError(BaseModel):
    code: str
    category: Literal["BUSINESS", "TECHNICAL", "DATA_QUALITY"]
    message: str
    retryable: bool = False
    node: str


class EvidenceRef(BaseModel):
    source_alias: str
    source_record_id: str
    retrieved_at: datetime
    field_path: str | None = None
    value_hash: str | None = None


class RuleEvaluation(BaseModel):
    rule_id: str
    rule_version: str
    result: Literal["PASS", "FAIL", "UNKNOWN"]
    rationale_code: str
    evidence_refs: list[str] = Field(default_factory=list)


class DecisionResult(BaseModel):
    outcome: Literal["MATCHED", "EXCEPTION", "MANUAL_REVIEW"]
    reason_codes: list[str] = Field(default_factory=list)
    rule_results: list[RuleEvaluation] = Field(default_factory=list)
    evidence_refs: list[str] = Field(default_factory=list)
    next_action: str
    review_queue: str | None = None


class RunState(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # -------------------------------------------------
    # Run identification
    # -------------------------------------------------

    run_id: str
    correlation_id: str
    use_case_id: str = "UC-RECON"
    case_key: str

    # -------------------------------------------------
    # Source configuration
    # -------------------------------------------------

    source_mode: Literal["MOCK", "TEST_API", "TEST_DB"] = "MOCK"

    # -------------------------------------------------
    # Workflow tracking
    # -------------------------------------------------

    current_stage: str = "RECEIVED"

    status: Literal[
        "RECEIVED",
        "RUNNING",
        "COMPLETED",
        "REVIEW_REQUIRED",
        "EXCEPTION",
        "TECHNICAL_ERROR",
    ] = "RECEIVED"

    rules_version: str | None = None

    # -------------------------------------------------
    # Source data
    # -------------------------------------------------

    ext_raw: dict[str, Any] | None = None
    lms_raw: list[dict[str, Any]] = Field(default_factory=list)
    loan_raw: dict[str, Any] | None = None
    loan_record_count: int = 0

    # -------------------------------------------------
    # Normalized and comparison data
    # -------------------------------------------------

    canonical: dict[str, Any] | None = None
    comparison: dict[str, Any] | None = None

    # -------------------------------------------------
    # Decisions and evidence
    # -------------------------------------------------

    rule_results: list[RuleEvaluation] = Field(default_factory=list)
    decision: DecisionResult | None = None
    evidence: list[EvidenceRef] = Field(default_factory=list)

    # -------------------------------------------------
    # Error and recovery handling
    # -------------------------------------------------

    errors: list[AgentError] = Field(default_factory=list)
    checkpoint: str | None = None
    state_version: int = 1

    # -------------------------------------------------
    # Case and transaction identifiers
    # -------------------------------------------------

    case_id: str | None = None
    case_ids: list[str] = Field(default_factory=list)

    transaction_id: str | None = None
    loan_id: str | None = None
    customer_id: str | None = None
    exception_type: str | None = None

    # -------------------------------------------------
    # Human review and approval lifecycle
    # -------------------------------------------------

    human_review_required: bool = False
    human_review_status: str | None = None
    approval_status: str | None = None

    # -------------------------------------------------
    # SOP guidance and decision
    # -------------------------------------------------

    sop_guidance: dict[str, Any] | None = None
    sop_status: str | None = None
    sop_version: str | None = None
    sop_decision: dict[str, Any] | None = None
    sop_decision_status: str | None = None

    # -------------------------------------------------
    # Investigation
    # -------------------------------------------------

    investigation_result: dict[str, Any] | None = None
    investigation_status: str | None = None

    # -------------------------------------------------
    # Automated action execution
    # -------------------------------------------------

    automated_actions: list[dict[str, Any]] = Field(
        default_factory=list
    )

    action_execution_status: str | None = None

    action_execution_summary: dict[str, Any] = Field(
        default_factory=dict
    )

    financial_action_performed: bool = False

    # -------------------------------------------------
    # Candidate evidence and retrieval metadata
    # -------------------------------------------------

    candidate_evidence: dict[str, Any] = Field(
        default_factory=dict
    )

    evidence_metadata: dict[str, Any] = Field(
        default_factory=dict
    )

    # -------------------------------------------------
    # Audit timestamps
    # -------------------------------------------------

    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )

    updated_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )
    
    recommended_disposition: str | None = None
    recommendation_reason: str | None = None
    automatic_refund_allowed: bool = False
    next_actor: str | None = None

    operations_review_id: str | None = None
    operations_review_status: str | None = None
    operations_reviewer: str | None = None
    operations_decision: str | None = None
    operations_checks: dict[str, bool] = Field(
                default_factory=dict
                )

    finance_approval_id: str | None = None
    finance_approval_status: str | None = None
    finance_approver: str | None = None
    finance_decision: str | None = None

    refund_execution_status: str = "NOT_STARTED"
    refund_id: str | None = None
    refund_verification_status: str = "NOT_STARTED"
