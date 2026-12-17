
from typing import AsyncGenerator

from google.adk.agents import BaseAgent
from google.adk.agents.invocation_context import InvocationContext
from google.adk.events import Event, EventActions

from app.services.decision_router_service import route_decision
from app.schemas.run_state import DecisionResult


class DecisionRouterAgent(BaseAgent):

    async def _run_async_impl(
        self,
        ctx: InvocationContext,
    ) -> AsyncGenerator[Event, None]:

        state = ctx.session.state

        comparison = state.get("comparison")
        rule_results = state.get("rule_results")
        errors = state.get("errors", [])

        # STEP 1: Handle existing technical errors

        technical_errors = [
            error for error in errors
            if error.get("category") == "TECHNICAL"
        ]

        if technical_errors:
            print(
                f"[{self.name}] Technical error detected. "
                "Business decision routing skipped."
            )

            yield Event(
                author=self.name,
                actions=EventActions(
                    state_delta={
                        "status": "TECHNICAL_ERROR",
                        "current_stage": "DECISION_ROUTING_FAILED",
                        "checkpoint": "DECISION_ROUTING_FAILED",
                    }
                ),
            )
            return

        # STEP 2: Validate required inputs

        if comparison is None or rule_results is None:
            error = {
                "code": "DECISION_ROUTER_INPUT_MISSING",
                "category": "TECHNICAL",
                "message": (
                    "Matcher comparison or rule evaluation "
                    "results are missing."
                ),
                "retryable": False,
                "node": self.name,
            }

            yield Event(
                author=self.name,
                actions=EventActions(
                    state_delta={
                        "status": "TECHNICAL_ERROR",
                        "current_stage": "DECISION_ROUTING_FAILED",
                        "checkpoint": "DECISION_ROUTING_FAILED",
                        "errors": errors + [error],
                    }
                ),
            )

            print(
                f"[{self.name}] Required decision inputs are missing."
            )
            return

        # STEP 3: Execute deterministic decision routing

        try:
            decision_data = route_decision(
                comparison=comparison,
                rule_results=rule_results,
            )

            # STEP 4: Collect evidence references

            evidence_refs = list(dict.fromkeys(
                ref
                for rule in rule_results
                for ref in rule.get("evidence_refs", [])
            ))

            # STEP 5: Validate complete decision using Pydantic

            decision = DecisionResult(
                outcome=decision_data["outcome"],
                reason_codes=decision_data["reason_codes"],
                rule_results=rule_results,
                evidence_refs=evidence_refs,
                next_action=decision_data["next_action"],
                review_queue=decision_data["review_queue"],
            )

            # STEP 6: Determine workflow status

            outcome = decision.outcome

            if outcome == "MATCHED":
                workflow_status = "COMPLETED"
                human_review_required = False

            elif outcome == "EXCEPTION":
                workflow_status = "EXCEPTION"
                human_review_required = False

            else:
                workflow_status = "REVIEW_REQUIRED"
                human_review_required = True

            # STEP 7: Update ADK shared state

            state_delta = {
                "decision": decision.model_dump(mode="json"),
                "current_stage": "DECISION_ROUTED",
                "checkpoint": "DECISION_ROUTED",
                "status": workflow_status,
                "human_review_required": human_review_required,
            }

            yield Event(
                author=self.name,
                actions=EventActions(
                    state_delta=state_delta
                ),
            )

            print(
                f"[{self.name}] Decision routing completed. "
                f"Outcome: {outcome}. "
                f"Workflow status: {workflow_status}. "
                f"Rules: {len(decision.rule_results)}. "
                f"Evidence references: {len(decision.evidence_refs)}."
            )

        # STEP 8: Handle unexpected technical exceptions

        except Exception as exc:

            technical_error = {
                "code": "DECISION_ROUTER_FAILED",
                "category": "TECHNICAL",
                "message": str(exc),
                "retryable": False,
                "node": self.name,
            }

            yield Event(
                author=self.name,
                actions=EventActions(
                    state_delta={
                        "status": "TECHNICAL_ERROR",
                        "current_stage": "DECISION_ROUTING_FAILED",
                        "checkpoint": "DECISION_ROUTING_FAILED",
                        "errors": errors + [technical_error],
                    }
                ),
            )

            print(
                f"[{self.name}] Technical error during decision routing: "
                f"{exc}"
            )


# ADK Agent Registration

decision_router_agent = DecisionRouterAgent(
    name="decision_router_agent",
    description=(
        "Determines the final UC-RECON workflow outcome "
        "using deterministic business rules and matcher results."
    ),
)
