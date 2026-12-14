
from enum import Enum
from pydantic import BaseModel, Field


class ProposedAction(str, Enum):
    AUTO_INVESTIGATE = "AUTO_INVESTIGATE"
    REQUEST_INFORMATION = "REQUEST_INFORMATION"
    CREATE_CASE = "CREATE_CASE"
    ESCALATE = "ESCALATE"
    HUMAN_APPROVAL_REQUIRED = "HUMAN_APPROVAL_REQUIRED"
    NO_ACTION = "NO_ACTION"


class PolicyStatus(str, Enum):
    APPROVED = "APPROVED"
    SAMPLE_FOR_DEVELOPMENT = "SAMPLE_FOR_DEVELOPMENT"
    NOT_FOUND = "NOT_FOUND"


class SOPDecision(BaseModel):
    exception_type: str

    proposed_action: ProposedAction

    action_reason: str

    evidence_sufficient: bool

    human_intervention_required: bool

    approval_required: bool = False

    required_actions: list[str] = Field(default_factory=list)

    policy_reference: str | None = None

    policy_status: PolicyStatus

    execution_allowed: bool = False
    
    recommended_disposition: str | None = None

    automatic_refund_allowed: bool = False

    next_actor: str | None = None

    recommendation_reason: str | None = None
