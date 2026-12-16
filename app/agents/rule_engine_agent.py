
from collections.abc import AsyncGenerator

from google.adk.agents import BaseAgent, InvocationContext
from google.adk.events import Event, EventActions
from google.genai import types

from app.services.rule_engine_service import (
    RULES_VERSION,
    evaluate_reconciliation_rules,
)


class RuleEngineAgent(BaseAgent):

    async def _run_async_impl(
        self,
        ctx: InvocationContext
    ) -> AsyncGenerator[Event, None]:

        state = ctx.session.state

        try:
            if state.get("status") != "RUNNING":
                raise ValueError(
                    "Rule evaluation cannot start because "
                    "an earlier workflow stage did not complete."
                )

            canonical = state.get("canonical")
            comparison = state.get("comparison")

            if canonical is None:
                raise ValueError("Canonical evidence is missing.")

            if comparison is None:
                raise ValueError("Matcher comparison is missing.")

            evaluations = evaluate_reconciliation_rules(
                canonical=canonical,
                comparison=comparison,
            )

            rule_results = [
                evaluation.model_dump(mode="json")
                for evaluation in evaluations
            ]

            state_delta = {
                "rule_results": rule_results,
                "rules_version": RULES_VERSION,
                "current_stage": "RULES_EVALUATED",
                "checkpoint": "RULES_EVALUATED",
                "status": "RUNNING",
            }

            counts = {
                "PASS": 0,
                "FAIL": 0,
                "UNKNOWN": 0,
            }

            for evaluation in evaluations:
                counts[evaluation.result] += 1

            message = (
                "Rule evaluation completed. "
                f"Total: {len(evaluations)}. "
                f"PASS: {counts['PASS']}. "
                f"FAIL: {counts['FAIL']}. "
                f"UNKNOWN: {counts['UNKNOWN']}."
            )

            yield Event(
                author=self.name,
                actions=EventActions(state_delta=state_delta),
                content=types.Content(
                    role="assistant",
                    parts=[types.Part(text=message)]
                )
            )

        except Exception as exc:
            existing_errors = list(state.get("errors", []))

            existing_errors.append({
                "code": "RULE_EVALUATION_FAILED",
                "category": "TECHNICAL",
                "message": str(exc),
                "retryable": False,
                "node": self.name,
            })

            yield Event(
                author=self.name,
                actions=EventActions(
                    state_delta={
                        "status": "TECHNICAL_ERROR",
                        "current_stage": "RULE_EVALUATION_FAILED",
                        "checkpoint": "RULE_EVALUATION_FAILED",
                        "errors": existing_errors,
                    }
                ),
                content=types.Content(
                    role="assistant",
                    parts=[
                        types.Part(
                            text=f"Rule evaluation failed: {exc}"
                        )
                    ]
                )
            )


rule_engine_agent = RuleEngineAgent(
    name="rule_engine_agent",
    description=(
        "Evaluates deterministic UC-RECON business rules "
        "and produces PASS, FAIL, or UNKNOWN results."
    )
)
