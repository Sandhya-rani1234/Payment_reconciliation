
import json
from pathlib import Path
from typing import Any

from app.schemas.sop_decision import (
    SOPDecision,
    ProposedAction,
    PolicyStatus,
)


SOP_FILE = (
    Path(__file__).resolve().parents[1]
    / "data"
    / "sop"
    / "uc_recon_sop.json"
)

TRUSTED_POLICY_STATUSES = {
    PolicyStatus.APPROVED,
    PolicyStatus.SAMPLE_FOR_DEVELOPMENT,
}

AUTOMATABLE_ACTIONS = {
    ProposedAction.AUTO_INVESTIGATE,
    ProposedAction.REQUEST_INFORMATION,
    ProposedAction.CREATE_CASE,
}


def load_sop() -> dict[str, Any]:
    """Load the local UC-RECON SOP configuration."""

    if not SOP_FILE.exists():
        raise FileNotFoundError(
            f"SOP configuration not found: {SOP_FILE}"
        )

    with SOP_FILE.open("r", encoding="utf-8") as file:
        return json.load(file)


def retrieve_sop_guidance(
    reason_codes: list[str],
) -> dict[str, Any]:

    sop = load_sop()
    procedures = sop.get("procedures", {})
    reason_code_aliases = sop.get("reason_code_aliases", {})

    matched_procedures = []

    for reason_code in reason_codes:

        procedure_code = (
            reason_code
            if reason_code in procedures
            else reason_code_aliases.get(reason_code, reason_code)
        )
        procedure = procedures.get(procedure_code)

        if procedure:
            workflow = sop.get("exception_workflows", {}).get(
                procedure_code,
                {},
            )
            matched_procedures.append({
                "reason_code": reason_code,
                "procedure_code": procedure_code,
                "investigation_reason_code": procedure.get(
                    "investigation_reason_code",
                    procedure_code,
                ),
                "review_workflow": workflow,
                **procedure,
            })

    if not matched_procedures:
        return {
            "sop_id": sop["sop_id"],
            "sop_version": sop["sop_version"],
            "sop_status": sop.get("status"),
            "automatic_case_closure": sop.get(
                "automatic_case_closure",
                {},
            ),
            "found": False,
            "procedures": [],
            "message": (
                "No matching SOP procedure was found. "
                "Manual verification against the approved SOP is required."
            ),
        }

    return {
        "sop_id": sop["sop_id"],
        "sop_version": sop["sop_version"],
        "sop_status": sop.get("status"),
        "automatic_case_closure": sop.get(
            "automatic_case_closure",
            {},
        ),
        "found": True,
        "procedures": matched_procedures,
        "message": "Applicable SOP guidance retrieved successfully.",
    }


def validate_sop_decision(
    decision: SOPDecision,
) -> SOPDecision:
    if decision.policy_status not in TRUSTED_POLICY_STATUSES:
        decision.execution_allowed = False
        decision.human_intervention_required = True
        return decision

    if decision.proposed_action not in AUTOMATABLE_ACTIONS:
        decision.execution_allowed = False
        decision.human_intervention_required = True
        return decision

    decision.execution_allowed = True
    return decision
