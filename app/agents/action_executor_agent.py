
from typing import AsyncGenerator, Any

from google.adk.agents import BaseAgent
from google.adk.agents.invocation_context import InvocationContext
from google.adk.events import Event, EventActions

from app.services.action_executor_service import execute_sop_actions


def normalize_text(value: Any) -> str:
    return str(value or "").strip().upper()


def get_procedures_for_state(
    sop_guidance: dict,
    reason_codes: list[str],
) -> list[dict]:
    """Return matching procedures from SOP guidance."""

    procedures = sop_guidance.get("procedures", [])

    if isinstance(procedures, dict):
        items = [
            {"reason_code": code, **data}
            for code, data in procedures.items()
            if isinstance(data, dict)
        ]
    elif isinstance(procedures, list):
        items = procedures
    else:
        return []

    requested_codes = {
        normalize_text(code) for code in reason_codes if code
    }

    return [
        procedure
        for procedure in items
        if normalize_text(procedure.get("reason_code"))
        in requested_codes
    ]


class ActionExecutorAgent(BaseAgent):

    async def _run_async_impl(
        self,
        ctx: InvocationContext,
    ) -> AsyncGenerator[Event, None]:

        state = ctx.session.state

        try:
            sop_decision = state.get("sop_decision") or {}
            sop_guidance = state.get("sop_guidance") or {}
            decision = state.get("decision") or {}

            if hasattr(sop_decision, "model_dump"):
                sop_decision = sop_decision.model_dump()

            if not isinstance(sop_decision, dict):
                sop_decision = {}

            outcome = normalize_text(decision.get("outcome"))
            execution_allowed = bool(
                sop_decision.get("execution_allowed", False)
            )

            proposed_action = normalize_text(
                sop_decision.get("proposed_action")
            )

            reason_codes = decision.get("reason_codes", [])

            procedures = get_procedures_for_state(
                sop_guidance,
                reason_codes,
            )

            if outcome == "MATCHED":
                yield Event(
                    author=self.name,
                    actions=EventActions(
                        state_delta={
                            "automated_actions": [],
                            "blocked_actions": [],
                            "failed_actions": [],
                            "action_execution_status": "SKIPPED",
                            "action_execution_summary": {
                                "executed": 0,
                                "blocked": 0,
                                "message": "No exception actions are required for a matched transaction.",
                            },
                            "financial_action_performed": False,
                            "human_review_required": False,
                            "current_stage": "ACTION_EXECUTION_SKIPPED",
                        }
                    ),
                )
                return

            if outcome == "MANUAL_REVIEW" or not execution_allowed:
                yield Event(
                    author=self.name,
                    actions=EventActions(
                        state_delta={
                            "automated_actions": [],
                            "action_execution_status": "BLOCKED",
                            "action_execution_summary": {
                                "executed": 0,
                                "blocked": len(procedures),
                                "message": (
                                    "Manual-review outcomes or SOP decisions "
                                    "without execution authorization cannot "
                                    "run automated actions."
                                ),
                            },
                            "human_review_required": True,
                            "current_stage": "ACTION_EXECUTION_BLOCKED",
                            "checkpoint": "ACTION_EXECUTION_BLOCKED",
                        }
                    ),
                )
                return

            if proposed_action not in {
                "AUTO_INVESTIGATE",
                "REQUEST_INFORMATION",
                "CREATE_CASE",
            }:
                yield Event(
                    author=self.name,
                    actions=EventActions(
                        state_delta={
                            "automated_actions": [],
                            "action_execution_status": "BLOCKED",
                            "action_execution_summary": {
                                "executed": 0,
                                "blocked": len(procedures),
                                "message": (
                                    "Proposed action is not an "
                                    "automatable operational action."
                                ),
                            },
                            "human_review_required": True,
                            "current_stage": "ACTION_EXECUTION_BLOCKED",
                        }
                    ),
                )
                return

            transaction_id = str(state.get("transaction_id") or "")
            run_id = str(state.get("run_id") or transaction_id)
            workflow_result = {
                "run_id": run_id,
                "transaction_id": transaction_id,
                "loan_id": state.get("loan_id"),
                "customer_id": state.get("customer_id"),
                "decision": decision,
                "sop_decision": sop_decision,
                "sop_guidance": sop_guidance,
                "investigation_result": state.get("investigation_result"),
            }
            executed_actions, blocked_actions, failed_actions = (
                execute_sop_actions(
                    workflow_result,
                    procedures,
                    run_id,
                )
            )

            summary = {
                "executed": len(executed_actions),
                "blocked": len(blocked_actions),
                "failed": len(failed_actions),
                "financial_action_performed": False,
            }
            execution_status = (
                "TECHNICAL_ERROR"
                if failed_actions
                else "COMPLETED_WITH_BLOCKS"
                if blocked_actions
                else "COMPLETED"
            )
            case_id = next(
                (
                    action.get("reference")
                    for action in executed_actions
                    if action.get("action")
                    == "CREATE_OR_REUSE_EXCEPTION_CASE"
                ),
                state.get("case_id"),
            )

            yield Event(
                author=self.name,
                actions=EventActions(
                    state_delta={
                        "automated_actions": executed_actions,
                        "blocked_actions": blocked_actions,
                        "failed_actions": failed_actions,
                        "case_id": case_id,
                        "action_execution_status": execution_status,
                        "action_execution_summary": summary,
                        "financial_action_performed": False,
                        "human_review_required": (
                            bool(state.get("human_review_required"))
                            or bool(blocked_actions)
                            or bool(failed_actions)
                        ),
                        "current_stage": "ACTION_EXECUTION_COMPLETED",
                        "checkpoint": "ACTION_EXECUTION_COMPLETED",
                    }
                ),
            )

            print(
                f"[{self.name}] Completed "
                f"{len(executed_actions)} authorized non-financial actions; "
                f"blocked {len(blocked_actions)} actions."
            )

        except Exception as exc:
            error = {
                "code": "ACTION_EXECUTION_FAILED",
                "category": "TECHNICAL",
                "message": str(exc),
                "retryable": False,
                "node": self.name,
            }

            yield Event(
                author=self.name,
                actions=EventActions(
                    state_delta={
                        "action_execution_status": "TECHNICAL_ERROR",
                        "errors": state.get("errors", []) + [error],
                        "financial_action_performed": False,
                        "current_stage": "ACTION_EXECUTION_FAILED",
                    }
                ),
            )


action_executor_agent = ActionExecutorAgent(
    name="action_executor_agent",
    description=(
        "Records permitted operational actions from local SOP "
        "guidance. Blocks all financial actions."
    ),
)
