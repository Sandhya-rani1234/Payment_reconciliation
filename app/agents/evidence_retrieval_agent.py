
from collections.abc import AsyncGenerator

from google.adk.agents import BaseAgent, InvocationContext
from google.adk.events import Event, EventActions
from google.genai import types

from app.services.evidence_retrieval_service import retrieve_evidence


class EvidenceRetrievalAgent(BaseAgent):
    """Retrieves reconciliation evidence from local Excel and CSV files."""

    async def _run_async_impl(
        self,
        ctx: InvocationContext
    ) -> AsyncGenerator[Event, None]:

        try:
            state = ctx.session.state

            transaction_id = state.get("transaction_id")
            loan_id = state.get("loan_id")
            customer_id = state.get("customer_id")

            if not any([transaction_id, loan_id, customer_id]):
                raise ValueError(
                    "At least one identifier is required for evidence retrieval."
                )

            # 1. Retrieve evidence from local files
            evidence = retrieve_evidence(
                transaction_id=transaction_id,
                loan_id=loan_id,
                customer_id=customer_id,
            )

            # 2. Prepare shared state updates
            state_delta = {
                "ext_raw": evidence["ext_raw"],
                "lms_raw": evidence["lms_raw"],
                "loan_raw": evidence["loan_raw"],
                "loan_record_count": evidence["loan_record_count"],

                # New candidate evidence for investigation
                "candidate_evidence": evidence["candidate_evidence"],
                "evidence_metadata": evidence["evidence_metadata"],

                "current_stage": "EVIDENCE_RETRIEVED",
                "checkpoint": "EVIDENCE_RETRIEVED",
            }

            # 3. Determine whether canonical normalization can proceed
            if (
                evidence["ext_raw"]["record_count"] != 1
                or evidence["loan_record_count"] != 1
            ):
                state_delta["status"] = "REVIEW_REQUIRED"
            else:
                state_delta["status"] = "RUNNING"

            # 4. Prepare execution message
            message = (
                "Evidence retrieval completed. "
                f"External payment records: "
                f"{evidence['ext_raw']['record_count']}. "
                f"LMS posting records: {len(evidence['lms_raw'])}. "
                f"Loan records: {evidence['loan_record_count']}. "
                f"External candidates: "
                f"{evidence['evidence_metadata']['external_candidate_count']}. "
                f"LMS candidates: "
                f"{evidence['evidence_metadata']['lms_candidate_count']}."
            )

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
                actions=EventActions(
                    state_delta={
                        "status": "TECHNICAL_ERROR",
                        "current_stage": "EVIDENCE_RETRIEVAL_FAILED",
                    }
                ),
                content=types.Content(
                    role="model",
                    parts=[
                        types.Part.from_text(
                            text=f"Evidence retrieval failed: {str(exc)}"
                        )
                    ]
                )
            )


evidence_retrieval_agent = EvidenceRetrievalAgent(
    name="evidence_retrieval_agent",
    description=(
        "Retrieves External Payment, LMS Posting and Loan records "
        "from local CSV and Excel files."
    )
)
