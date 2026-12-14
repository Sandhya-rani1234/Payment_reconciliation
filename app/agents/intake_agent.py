from uuid import uuid4
from collections.abc import AsyncGenerator

from google.adk.agents import BaseAgent, InvocationContext
from google.adk.events import Event, EventActions
from google.genai import types

from app.schemas.run_state import RunState
from app.schemas.agent_contracts import IntakeRequest


class IntakeAgent(BaseAgent):
    """Validates a reconciliation request and initializes shared state."""

    async def _run_async_impl(
        self,
        ctx: InvocationContext
    ) -> AsyncGenerator[Event, None]:

        try:
            # Read the request already stored in the ADK session
            request_data = ctx.session.state.get("intake_request")

            if not request_data:
                raise ValueError("Missing intake_request")

            request = IntakeRequest.model_validate(request_data)

            # Generate unique identifiers
            run_id = f"RUN-{uuid4().hex[:12].upper()}"
            correlation_id = f"CORR-{uuid4().hex[:12].upper()}"

            # Create Pydantic shared state
            run_state = RunState(
                    run_id=run_id,
                    correlation_id=correlation_id,
                    case_key=request.transaction_id,
                    source_mode=request.source_mode,
                    current_stage="INTAKE_COMPLETED",
                    status="RUNNING",
                    transaction_id=request.transaction_id,
                    loan_id=request.loan_id,
                    customer_id=request.customer_id,
            )

            # Prepare ADK state changes
            state_delta = run_state.model_dump(mode="json")

            state_delta["checkpoint"] = "INTAKE_COMPLETED"

            message = (
                f"Intake completed successfully. "
                f"Run ID: {run_id}. "
                f"Transaction: {request.transaction_id}. "
                f"Next stage: EVIDENCE_RETRIEVAL."
            )

            # Emit state changes through an ADK event
            yield Event(
                author=self.name,
                actions=EventActions(state_delta=state_delta),
                content=types.Content(
                    role="model",
                    parts=[types.Part.from_text(text=message)]
                )
            )

        except Exception as exc:
            yield Event(
                author=self.name,
                content=types.Content(
                    role="model",
                    parts=[
                        types.Part.from_text(
                            text=f"Intake failed: {str(exc)}"
                        )
                    ]
                )
            )


intake_agent = IntakeAgent(
    name="intake_agent",
    description=(
        "Validates reconciliation requests "
        "and initializes workflow shared state."
    )
)