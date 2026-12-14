
from typing import AsyncGenerator

from google.adk.agents import BaseAgent
from google.adk.agents.invocation_context import InvocationContext
from google.adk.events import Event, EventActions

from app.schemas.sop_decision import (
    SOPDecision,
    ProposedAction,
    PolicyStatus,
)
from app.services.sop_service import validate_sop_decision


class SOPDecisionAgent(BaseAgent):

    async def _run_async_impl(
        self,
        ctx: InvocationContext,
    ) -> AsyncGenerator[Event, None]:

        state = ctx.session.state

        decision = state.get("decision")
        sop_guidance = state.get("sop_guidance") or {}

        if not decision:
            yield Event(
                author=self.name,
                actions=EventActions(
                    state_delta={
                        "sop_decision": None,
                        "sop_decision_status": "SKIPPED",
                        "current_stage": "SOP_DECISION_SKIPPED",
                    }
                ),
            )
            return

        try:
            outcome = str(
                decision.get("outcome", "UNKNOWN")
            ).upper()

            reason_codes = decision.get("reason_codes", [])

            if not isinstance(reason_codes, list):
                reason_codes = []

            # Successfully reconciled transactions need no SOP action.
            if outcome == "MATCHED":

                sop_decision = SOPDecision(
                    exception_type="NONE",
                    proposed_action=ProposedAction.NO_ACTION,
                    action_reason=(
                        "Reconciliation matched successfully. "
                        "No exception investigation is required."
                    ),
                    evidence_sufficient=True,
                    human_intervention_required=False,
                    approval_required=False,
                    policy_status=PolicyStatus.NOT_FOUND,
                    execution_allowed=False,
                    recommended_disposition="NO_ACTION",
                    next_actor="NONE",
                    recommendation_reason=(
                        "No reconciliation exception was identified."
                    ),
                )

            elif outcome == "MANUAL_REVIEW":
                manual_steps = []
                for procedure in sop_guidance.get("procedures") or []:
                    manual_steps.extend(
                        procedure.get("investigation_steps") or []
                    )
                manual_steps = list(dict.fromkeys(manual_steps))
                policy_status_value = str(
                    sop_guidance.get("sop_status", "NOT_FOUND")
                ).upper()
                if policy_status_value not in {
                    "APPROVED",
                    "SAMPLE_FOR_DEVELOPMENT",
                }:
                    policy_status_value = "NOT_FOUND"

                sop_decision = SOPDecision(
                    exception_type=(
                        ", ".join(reason_codes) or "UNKNOWN"
                    ),
                    proposed_action=ProposedAction.ESCALATE,
                    action_reason=(
                        "The reconciliation result requires manual review. "
                        "Automated actions are disabled for this outcome."
                    ),
                    evidence_sufficient=False,
                    human_intervention_required=True,
                    approval_required=False,
                    required_actions=manual_steps,
                    policy_reference=(
                        f"{sop_guidance.get('sop_id', 'UNKNOWN')}-"
                        f"{sop_guidance.get('sop_version', 'UNKNOWN')}"
                        if sop_guidance.get("found")
                        else None
                    ),
                    policy_status=PolicyStatus(policy_status_value),
                    execution_allowed=False,
                    recommended_disposition="MANUAL_REVIEW",
                    automatic_refund_allowed=False,
                    next_actor="HUMAN_REVIEWER",
                    recommendation_reason=(
                        "Manual review outcomes must remain with an operator."
                    ),
                )

            else:
                procedures = sop_guidance.get(
                    "procedures", []
                )

                if not isinstance(procedures, list):
                    procedures = []

                requested_codes = {
                    str(code).strip().upper()
                    for code in reason_codes
                    if code
                }

                applicable_procedures = [
                    procedure
                    for procedure in procedures
                    if isinstance(procedure, dict)
                    and str(
                        procedure.get("reason_code", "")
                    ).strip().upper() in requested_codes
                ]

                policy_status_value = str(
                    sop_guidance.get(
                        "sop_status",
                        "NOT_FOUND",
                    )
                ).upper()

                valid_policy_statuses = {
                    "APPROVED",
                    "SAMPLE_FOR_DEVELOPMENT",
                    "NOT_FOUND",
                }

                if policy_status_value not in valid_policy_statuses:
                    policy_status_value = "NOT_FOUND"

                policy_status = PolicyStatus(
                    policy_status_value
                )

                # Missing guidance must always go to human review.
                if (
                    not sop_guidance.get("found")
                    or not applicable_procedures
                ):

                    sop_decision = SOPDecision(
                        exception_type=(
                            ", ".join(reason_codes) or "UNKNOWN"
                        ),
                        proposed_action=ProposedAction.ESCALATE,
                        action_reason=(
                            "No applicable SOP procedure was found "
                            "for the identified exception. "
                            "Manual investigation is required."
                        ),
                        evidence_sufficient=False,
                        human_intervention_required=True,
                        approval_required=False,
                        required_actions=[
                            "Identify the applicable SOP procedure",
                            "Review the exception manually",
                            "Collect supporting evidence",
                        ],
                        policy_reference=None,
                        policy_status=PolicyStatus.NOT_FOUND,
                        execution_allowed=False,
                        recommended_disposition="ESCALATE",
                        next_actor="HUMAN_REVIEWER",
                        recommendation_reason=(
                            "The workflow cannot safely proceed "
                            "without applicable SOP guidance."
                        ),
                    )

                else:
                    # Process all applicable procedures.
                    all_investigation_steps = []
                    all_required_actions = []
                    recommendations = []

                    for procedure in applicable_procedures:

                        investigation_steps = procedure.get(
                            "investigation_steps", []
                        )

                        automated_actions = procedure.get(
                            "automated_actions", []
                        )

                        recommended_action = procedure.get(
                            "recommended_action",
                            "Follow the applicable SOP procedure.",
                        )

                        all_investigation_steps.extend(
                            investigation_steps
                            if isinstance(investigation_steps, list)
                            else []
                        )

                        all_required_actions.extend(
                            automated_actions
                            if isinstance(automated_actions, list)
                            else []
                        )

                        recommendations.append(
                            str(recommended_action)
                        )

                    # Remove duplicate steps while preserving order.
                    all_investigation_steps = list(
                        dict.fromkeys(all_investigation_steps)
                    )

                    all_required_actions = list(
                        dict.fromkeys(all_required_actions)
                    )
                    approval_required = any(
                        bool(procedure.get("human_approval_required"))
                        for procedure in applicable_procedures
                    )

                    has_investigation_steps = bool(
                        all_investigation_steps
                    )

                    proposed_action = (
                        ProposedAction.AUTO_INVESTIGATE
                        if has_investigation_steps
                        else ProposedAction.HUMAN_APPROVAL_REQUIRED
                    )

                    exception_type = ", ".join(
                        str(code) for code in reason_codes
                    ) or "UNKNOWN"

                    policy_reference = (
                        f"{sop_guidance.get('sop_id', 'UNKNOWN')}-"
                        f"{sop_guidance.get('sop_version', 'UNKNOWN')}"
                    )

                    sop_decision = SOPDecision(
                        exception_type=exception_type,
                        proposed_action=proposed_action,
                        action_reason=" | ".join(
                            dict.fromkeys(recommendations)
                        ),
                        evidence_sufficient=False,
                        human_intervention_required=approval_required,
                        approval_required=approval_required,
                        required_actions=(
                            all_investigation_steps
                            + all_required_actions
                        ),
                        policy_reference=policy_reference,
                        policy_status=policy_status,
                        execution_allowed=False,
                        recommended_disposition=(
                            proposed_action.value
                        ),
                        automatic_refund_allowed=False,
                        next_actor=(
                            "HUMAN_REVIEWER"
                            if approval_required
                            else "INVESTIGATION_AGENT"
                        ),
                        recommendation_reason=(
                            "Applicable SOP procedures authorize read-only "
                            "investigation and listed non-financial actions. "
                            "Financial source records will not be changed."
                        ),
                    )

            # Validate policy status and proposed action.
            validated_decision = validate_sop_decision(
                sop_decision
            )

            result = validated_decision.model_dump(
                mode="json"
            )

            yield Event(
                author=self.name,
                actions=EventActions(
                    state_delta={
                        "sop_decision": result,
                        "sop_decision_status": "COMPLETED",
                        "human_review_required": (
                            validated_decision.human_intervention_required
                        ),
                        "recommended_disposition": (
                            validated_decision.recommended_disposition
                        ),
                        "recommendation_reason": (
                            validated_decision.recommendation_reason
                        ),
                        "automatic_refund_allowed": False,
                        "next_actor": validated_decision.next_actor,
                        "current_stage": "SOP_DECISION_COMPLETED",
                        "checkpoint": "SOP_DECISION_COMPLETED",
                    }
                ),
            )

            print(
                f"[{self.name}] SOP decision completed. "
                f"Action: {validated_decision.proposed_action.value}. "
                f"Policy: {validated_decision.policy_status.value}. "
                f"Execution allowed: "
                f"{validated_decision.execution_allowed}."
            )

        except Exception as exc:

            error = {
                "code": "SOP_DECISION_FAILED",
                "category": "TECHNICAL",
                "message": str(exc),
                "retryable": False,
                "node": self.name,
            }

            yield Event(
                author=self.name,
                actions=EventActions(
                    state_delta={
                        "sop_decision_status": "TECHNICAL_ERROR",
                        "errors": state.get("errors", []) + [error],
                        "human_review_required": True,
                        "automatic_refund_allowed": False,
                        "current_stage": "SOP_DECISION_FAILED",
                    }
                ),
            )

            print(
                f"[{self.name}] SOP decision failed: {exc}"
            )


sop_decision_agent = SOPDecisionAgent(
    name="sop_decision_agent",
    description=(
        "Evaluates all applicable local SOP procedures, "
        "validates proposed operational actions, and routes "
        "financial decisions for human review."
    ),
)
