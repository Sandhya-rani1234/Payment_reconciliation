
from collections.abc import AsyncGenerator

from google.adk.agents import BaseAgent, InvocationContext
from google.adk.events import Event, EventActions
from google.genai import types

from app.services.matching_service import compare_canonical_evidence


class MatcherAgent(BaseAgent):

    async def _run_async_impl(
        self,
        ctx: InvocationContext
    ) -> AsyncGenerator[Event, None]:

        state = ctx.session.state

        try:
            if state.get("status") != "RUNNING":
                raise ValueError(
                    "Matching cannot start because an earlier stage "
                    "did not complete successfully."
                )

            canonical = state.get("canonical")

            if not canonical:
                raise ValueError(
                    "Canonical evidence is missing from shared state."
                )

            comparison = compare_canonical_evidence(canonical)

            state_delta = {
                "comparison": comparison,
                "current_stage": "MATCHING_COMPLETED",
                "checkpoint": "MATCHING_COMPLETED",
                "status": "RUNNING",
            }

            message = (
                f"Matching completed. "
                f"Match status: {comparison['match_status']}. "
                f"External payments: "
                f"{comparison['external_payment_count']}. "
                f"LMS postings: {comparison['lms_posting_count']}. "
                f"Reason codes: "
                f"{comparison['reason_codes']}."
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
                "code": "MATCHING_FAILED",
                "category": "DATA_QUALITY",
                "message": str(exc),
                "retryable": False,
                "node": self.name,
            })

            yield Event(
                author=self.name,
                actions=EventActions(
                    state_delta={
                        "status": "TECHNICAL_ERROR",
                        "current_stage": "MATCHING_FAILED",
                        "checkpoint": "MATCHING_FAILED",
                        "errors": existing_errors,
                    }
                ),
                content=types.Content(
                    role="assistant",
                    parts=[
                        types.Part(text=f"Matching failed: {exc}")
                    ]
                )
            )


matcher_agent = MatcherAgent(
    name="matcher_agent",
    description=(
        "Compares normalized external payment, LMS posting, "
        "and loan evidence and identifies matching exceptions."
    )
)
