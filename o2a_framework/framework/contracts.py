"""Versioned contracts shared by every layer (plan section 3).

Nothing here knows any business domain: use-case field names live only in the
use-case package YAML.
"""
from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

CONTRACT_VERSION = "1.0"


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


class FailureCode(str, Enum):
    SOURCE_NOT_FOUND = "SOURCE_NOT_FOUND"
    SCHEMA_VALIDATION_FAILED = "SCHEMA_VALIDATION_FAILED"
    EXTRACTION_FAILED = "EXTRACTION_FAILED"
    REQUIRED_FIELD_MISSING = "REQUIRED_FIELD_MISSING"
    DUPLICATE_RECORDS = "DUPLICATE_RECORDS"
    DEPENDENCY_UNAVAILABLE = "DEPENDENCY_UNAVAILABLE"


# Business findings are recorded as evidence; only these are technical errors.
TECHNICAL_CODES = {FailureCode.DEPENDENCY_UNAVAILABLE, FailureCode.SCHEMA_VALIDATION_FAILED}


class ErrorEnvelope(BaseModel):
    """Normalized error envelope returned by every adapter and agent."""
    code: FailureCode
    message: str
    source: Optional[str] = None
    retryable: bool = False
    attempts: int = 1


class SourceSpec(BaseModel):
    alias: str
    adapter: Literal["db", "api", "document", "event"]
    description: str = ""
    config: dict[str, Any] = Field(default_factory=dict)
    params: dict[str, str] = Field(default_factory=dict)   # name -> template, e.g. "{input.id}"
    required: bool = True
    timeout_s: float = 5.0
    max_retries: int = 2           # transient DB/API errors retried at most twice
    side_effect: bool = False      # POST/write calls: never replayed after success


class EvidenceRef(BaseModel):
    ref_id: str
    source: str
    locator: str
    version: Optional[str] = None
    content_hash: str
    fetched_at: str = Field(default_factory=utcnow)


class AgentRequest(BaseModel):
    contract_version: str = CONTRACT_VERSION
    correlation_id: str
    case_key: str
    use_case: str
    step_id: str
    agent: str
    params: dict[str, Any] = Field(default_factory=dict)


class AgentResult(BaseModel):
    contract_version: str = CONTRACT_VERSION
    step_id: str
    agent: str
    status: Literal["OK", "NOT_FOUND", "ERROR", "WAIT", "SKIPPED"]
    data: Any = None
    evidence_refs: list[EvidenceRef] = Field(default_factory=list)
    error: Optional[ErrorEnvelope] = None
    source_mode: Literal["mock", "live", "n/a"] = "n/a"
    started_at: str = Field(default_factory=utcnow)
    duration_ms: int = 0

    @property
    def technical_failure(self) -> bool:
        return self.status == "ERROR" and self.error is not None and self.error.code in TECHNICAL_CODES


class EventEnvelope(BaseModel):
    event_id: str
    event_type: str
    case_key: str
    use_case: Optional[str] = None
    correlation_id: Optional[str] = None
    occurred_at: str = Field(default_factory=utcnow)
    document_type: Optional[str] = None
    document_version: Optional[str] = None
    payload_ref: Optional[str] = None
    payload: dict[str, Any] = Field(default_factory=dict)


class RuleOutcome(str, Enum):
    PASS = "PASS"
    FAIL = "FAIL"
    UNKNOWN = "UNKNOWN"


class RuleTraceEntry(BaseModel):
    rule_id: str
    sop_ref: str
    description: str
    outcome: RuleOutcome
    detail: str
    inputs: dict[str, Any] = Field(default_factory=dict)


class NextAction(BaseModel):
    type: str
    owner: str
    instructions: str
    due_within_hours: Optional[int] = None


class ApprovalRecord(BaseModel):
    gate: str
    decision: str
    actor: str
    role: str
    level: Optional[str] = None
    comment: str = ""
    checklist: dict[str, bool] = Field(default_factory=dict)
    simulated: bool = False
    at: str = Field(default_factory=utcnow)


class DecisionResult(BaseModel):
    """Output contract (plan section 3, layer 6)."""
    contract_version: str = CONTRACT_VERSION
    correlation_id: str
    case_key: str
    use_case: str
    use_case_version: str
    rule_version: str
    status: str
    business_outcome: Optional[str] = None
    reason_code: Optional[str] = None
    next_action: Optional[NextAction] = None
    canonical: dict[str, Any] = Field(default_factory=dict)
    field_comparisons: list[dict[str, Any]] = Field(default_factory=list)
    rule_trace: list[RuleTraceEntry] = Field(default_factory=list)
    approvals: list[ApprovalRecord] = Field(default_factory=list)
    evidence_refs: list[EvidenceRef] = Field(default_factory=list)
    explanation: Optional[dict[str, Any]] = None
    execution_history: list[dict[str, Any]] = Field(default_factory=list)
    technical_error: Optional[ErrorEnvelope] = None
    pending_gate: Optional[dict[str, Any]] = None
    exception: Optional[dict[str, Any]] = None       # type, state (OPEN | CLOSED | HANDED_OFF), owner
    links: list[dict[str, Any]] = Field(default_factory=list)   # handoff / origin runs   # gate, role, required_level, checklist (when REVIEW_REQUIRED)
