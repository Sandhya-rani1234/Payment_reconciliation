
from typing import AsyncGenerator

from google.adk.agents import BaseAgent
from google.adk.agents.invocation_context import InvocationContext
from google.adk.events import Event, EventActions

from app.services.sop_service import retrieve_sop_guidance


class SOPAgent(BaseAgent):

    async def _run_async_impl(
        self,
        ctx: InvocationContext,
    ) -> AsyncGenerator[Event, None]:

        state = ctx.session.state

        decision = state.get("decision")

        if not decision:
            print(
                f"[{self.name}] Decision not found. "
                "SOP retrieval skipped."
            )

            yield Event(
                author=self.name,
                actions=EventActions(
                    state_delta={
                        "sop_status": "SKIPPED",
                        "sop_guidance": None,
                        "current_stage": "SOP_RETRIEVAL_SKIPPED",
                    }
                ),
            )
            return

        try:
            outcome = decision.get("outcome")
            reason_codes = decision.get("reason_codes", [])

            # SOP guidance is relevant to exceptions and reviews.
            if outcome == "MATCHED":
                guidance = {
                    "found": False,
                    "message": (
                        "No exception SOP procedure required "
                        "for a successfully matched transaction."
                    ),
                    "procedures": [],
                }
            else:
                guidance = retrieve_sop_guidance(reason_codes)

            yield Event(
                author=self.name,
                actions=EventActions(
                    state_delta={
                        "sop_guidance": guidance,
                        "sop_status": (
                            "FOUND"
                            if guidance.get("found")
                            else "NOT_FOUND"
                        ),
                        "sop_version": guidance.get("sop_version"),
                        "current_stage": "SOP_RETRIEVED",
                        "checkpoint": "SOP_RETRIEVED",
                    }
                ),
            )

            print(
                f"[{self.name}] SOP retrieval completed. "
                f"Outcome: {outcome}. "
                f"Guidance found: {guidance.get('found')}."
            )

        except Exception as exc:

            error = {
                "code": "SOP_RETRIEVAL_FAILED",
                "category": "TECHNICAL",
                "message": str(exc),
                "retryable": False,
                "node": self.name,
            }

            yield Event(
                author=self.name,
                actions=EventActions(
                    state_delta={
                        "sop_status": "TECHNICAL_ERROR",
                        "errors": state.get("errors", []) + [error],
                        "current_stage": "SOP_RETRIEVAL_FAILED",
                    }
                ),
            )

            print(
                f"[{self.name}] SOP retrieval failed: {exc}"
            )


sop_agent = SOPAgent(
    name="sop_agent",
    description=(
        "Retrieves applicable local SOP procedures "
        "based on UC-RECON decision reason codes."
    ),
)
