
from collections.abc import AsyncGenerator

from google.adk.agents import BaseAgent, InvocationContext
from google.adk.events import Event, EventActions
from google.genai import types

from app.services.normalization_service import normalize_evidence


class NormalizerAgent(BaseAgent):

    async def _run_async_impl(
        self,
        ctx: InvocationContext
    ) -> AsyncGenerator[Event, None]:

        state = ctx.session.state

        try:
            if state.get("status") != "RUNNING":
                raise ValueError(
                    "Normalization cannot start because evidence "
                    "retrieval requires review or failed."
                )

            canonical = normalize_evidence(
                ext_raw=state.get("ext_raw"),
                lms_raw=state.get("lms_raw", []),
                loan_raw=state.get("loan_raw"),
            )

            canonical_data = canonical.model_dump(mode="json")

            state_delta = {
                "canonical": canonical_data,
                "current_stage": "NORMALIZED",
                "checkpoint": "NORMALIZED",
                "status": "RUNNING",
            }

            message = (
                "Normalization completed successfully. "
                f"External payments: {len(canonical.external_payments)}. "
                f"LMS postings: {len(canonical.lms_postings)}. "
                f"Loan available: {canonical.loan is not None}."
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
                "code": "NORMALIZATION_FAILED",
                "category": "DATA_QUALITY",
                "message": str(exc),
                "retryable": False,
                "node": self.name,
            })

            yield Event(
                author=self.name,
                actions=EventActions(
                    state_delta={
                        "status": "REVIEW_REQUIRED",
                        "current_stage": "NORMALIZATION_FAILED",
                        "checkpoint": "NORMALIZATION_FAILED",
                        "errors": existing_errors,
                    }
                ),
                content=types.Content(
                    role="assistant",
                    parts=[
                        types.Part(
                            text=f"Normalization requires review: {exc}"
                        )
                    ]
                )
            )


normalizer_agent = NormalizerAgent(
    name="normalizer_agent",
    description=(
        "Converts raw external payment, LMS posting, and loan "
        "evidence into a validated canonical structure."
    )
)
