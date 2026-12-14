
from app.schemas.sop_decision import (
    SOPDecision,
    ProposedAction,
    PolicyStatus,
)
from app.services.sop_service import validate_sop_decision


decision = SOPDecision(
    exception_type="DUPLICATE_LMS_POSTINGS_FOUND",
    proposed_action=ProposedAction.AUTO_INVESTIGATE,
    action_reason=(
        "One external payment has two LMS posting records. "
        "Investigate whether the postings are duplicates."
    ),
    evidence_sufficient=False,
    human_intervention_required=True,
    approval_required=False,
    required_actions=[
        "Compare LMS posting IDs",
        "Compare amounts and currencies",
        "Check posting dates",
        "Prepare investigation summary",
    ],
    policy_reference="UC-RECON-SOP-1.0",
    policy_status=PolicyStatus.SAMPLE_FOR_DEVELOPMENT,
)

validated = validate_sop_decision(decision)

print(validated.model_dump(mode="json"))
