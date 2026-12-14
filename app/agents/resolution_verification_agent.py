
from datetime import datetime, timezone
from typing import AsyncGenerator

from google.adk.agents import BaseAgent
from google.adk.agents.invocation_context import InvocationContext
from google.adk.events import Event, EventActions

from app.schemas.resolution import (
    ResolutionRecord,
    ResolutionStatus,
)


class ResolutionVerificationAgent(BaseAgent):

    async def _run_async_impl(
        self,
        ctx: InvocationContext,
    ) -> AsyncGenerator[Event, None]:

        state = ctx.session.state

        try:
            sop_decision = state.get("sop_decision") or {}
            if hasattr(sop_decision, "model_dump"):
                sop_decision = sop_decision.model_dump()

            decision = state.get("decision") or {}
            sop_guidance = state.get("sop_guidance") or {}
            outcome = str(decision.get("outcome") or "UNKNOWN").upper()
            investigation = state.get("investigation_result") or {}
            case_id = (
                state.get("case_id")
                or state.get("transaction_id")
                or state.get("run_id")
                or "UNASSIGNED"
            )

            exception_type = (
                state.get("exception_type")
                or (
                    decision.get("reason_codes", ["UNKNOWN"])[0]
                    if decision.get("reason_codes")
                    else "UNKNOWN"
                )
            )

            execution_status = state.get(
                "action_execution_status",
                "NOT_STARTED",
            )

            financial_action_performed = bool(
                state.get("financial_action_performed", False)
            )
            findings = investigation.get("findings") or []
            closure_policy = (
                sop_guidance.get("automatic_case_closure") or {}
            )
            required_policy_conditions = {
                "INVESTIGATION_COMPLETE",
                "EVIDENCE_SUFFICIENT",
                "NO_UNRESOLVED_FINDINGS",
                "SAFE_ACTIONS_COMPLETED",
                "NO_FINANCIAL_ACTION",
                "NO_HUMAN_APPROVAL_REQUIRED",
            }
            configured_conditions = set(
                closure_policy.get("required_conditions") or []
            )
            failed_payment_found = any(
                finding.get("reason_code")
                == "FAILED_PAYMENT_WITH_LMS_POSTING"
                and bool(finding.get("payment_statuses"))
                and all(
                    str(status).upper() == "FAILED"
                    for status in finding.get("payment_statuses") or []
                )
                for finding in findings
            )
            condition_results = {
                "PAYMENT_FAILED": failed_payment_found,
                "NO_LMS_POSTING": (
                    investigation.get("lms_posting_count") == 0
                ),
            }
            procedure_conditions = [
                condition
                for procedure in sop_guidance.get("procedures") or []
                for condition in procedure.get("auto_resolve_when") or []
            ]
            procedure_conditions_met = all(
                condition_results.get(condition, False)
                for condition in procedure_conditions
            )
            verified_no_issue = (
                closure_policy.get("enabled") is True
                and required_policy_conditions.issubset(
                    configured_conditions
                )
                and procedure_conditions_met
                and bool(findings)
                and all(
                    str(item.get("finding_status") or "").upper()
                    == "NOT_FOUND"
                    for item in findings
                )
                and investigation.get("investigation_status") == "COMPLETED"
                and investigation.get("evidence_sufficient") is True
                and state.get("human_review_required") is False
                and execution_status == "COMPLETED"
                and not financial_action_performed
                and outcome == "EXCEPTION"
                and not sop_decision.get("approval_required")
                and not sop_decision.get("human_intervention_required")
            )

            # Approval alone is not proof of remediation.
            # This prototype does not execute financial actions.
            if outcome == "MATCHED":
                resolution_status = ResolutionStatus.VERIFIED
                verification_status = "VERIFIED"
                summary = "Reconciliation matched; no exception remediation was required."
            elif verified_no_issue:
                resolution_status = ResolutionStatus.VERIFIED
                verification_status = "VERIFIED"
                summary = (
                    "The agent completed the applicable SOP checks, "
                    "found no unresolved discrepancy, and performed only "
                    "non-financial actions."
                )
            elif financial_action_performed:
                resolution_status = (
                    ResolutionStatus.PENDING_VERIFICATION
                )
                verification_status = "PENDING_VERIFICATION"
                summary = (
                    "A financial action is reported as performed. "
                    "Independent evidence is required before closure."
                )
            elif execution_status == "TECHNICAL_ERROR":
                resolution_status = ResolutionStatus.ESCALATED
                verification_status = "NOT_VERIFIED"
                summary = (
                    "Action execution encountered a technical error. "
                    "Manual review is required."
                )
            elif execution_status in {
                "BLOCKED",
                "NOT_STARTED",
            }:
                resolution_status = ResolutionStatus.PENDING_APPROVAL
                verification_status = "NOT_VERIFIED"
                summary = (
                    "No remediation has been performed. "
                    "The exception remains open for review."
                )
            else:
                resolution_status = (
                    ResolutionStatus.PENDING_VERIFICATION
                )
                verification_status = "NOT_VERIFIED"
                summary = (
                    "Operational actions were recorded, but no "
                    "independent remediation evidence is available. "
                    "Human verification is required."
                )

            record = ResolutionRecord(
                case_id=str(case_id),
                exception_type=str(exception_type),
                resolution_status=resolution_status,
                execution_status=str(execution_status),
                verification_status=verification_status,
                resolution_summary=summary,
                resolved_by=(
                    "SYSTEM_AGENT"
                    if verified_no_issue
                    else None
                ),
                verified_at=(
                    datetime.now(timezone.utc).isoformat()
                    if outcome == "MATCHED" or verified_no_issue
                    else None
                ),
                case_closure_allowed=verified_no_issue,
            )

            yield Event(
                author=self.name,
                actions=EventActions(
                    state_delta={
                        "resolution_record": record.model_dump(
                            mode="json"
                        ),
                        "resolution_status": resolution_status.value,
                        "resolution_verification_status": (
                            verification_status
                        ),
                        "case_closure_allowed": (
                            verified_no_issue
                        ),
                        "current_stage": "RESOLUTION_VERIFICATION_COMPLETED",
                        "checkpoint": "RESOLUTION_VERIFICATION_COMPLETED",
                        "status": (
                            "COMPLETED"
                            if outcome == "MATCHED" or verified_no_issue
                            else "REVIEW_REQUIRED"
                        ),
                        "human_review_required": not (
                            outcome == "MATCHED" or verified_no_issue
                        ),
                        "next_actor": (
                            "NONE"
                            if outcome == "MATCHED" or verified_no_issue
                            else sop_decision.get("next_actor")
                            or "HUMAN_REVIEWER"
                        ),
                    }
                ),
            )

            print(
                f"[{self.name}] Resolution status: "
                f"{resolution_status.value}; "
                f"case closure allowed: {record.case_closure_allowed}."
            )

        except Exception as exc:
            error = {
                "code": "RESOLUTION_VERIFICATION_FAILED",
                "category": "TECHNICAL",
                "message": str(exc),
                "retryable": False,
                "node": self.name,
            }

            yield Event(
                author=self.name,
                actions=EventActions(
                    state_delta={
                        "resolution_status": "VERIFICATION_FAILED",
                        "resolution_verification_status": (
                            "TECHNICAL_ERROR"
                        ),
                        "case_closure_allowed": False,
                        "human_review_required": True,
                        "errors": state.get("errors", []) + [error],
                        "current_stage": "RESOLUTION_VERIFICATION_FAILED",
                        "status": "TECHNICAL_ERROR",
                    }
                ),
            )


resolution_verification_agent = ResolutionVerificationAgent(
    name="resolution_verification_agent",
    description=(
        "Checks action execution and resolution evidence. "
        "Never closes a case without independent verification."
    ),
)
