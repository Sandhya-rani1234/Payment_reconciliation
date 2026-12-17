
import uuid

from google.adk.apps import App
from google.adk.runners import InMemoryRunner
from google.genai import types

from app.services.case_management_service import (
    create_or_reuse_case_from_workflow,
    update_case_resolution_from_workflow,
)
from app.workflow.uc_recon_workflow import uc_recon_workflow


async def execute_reconciliation(intake_request: dict) -> dict:
    """
    Execute the existing UC-RECON ADK workflow
    using a validated intake request.
    """

    app = App(
        name="payment_reconciliation",
        root_agent=uc_recon_workflow,
    )

    runner = InMemoryRunner(app=app)

    user_id = "recon_chat_user"
    session_id = f"chat-{uuid.uuid4().hex}"

    try:
        session = await runner.session_service.create_session(
            app_name=app.name,
            user_id=user_id,
            session_id=session_id,
            state={
                "intake_request": intake_request,
            },
        )

        async for event in runner.run_async(
            user_id=user_id,
            session_id=session.id,
            new_message=types.Content(
                role="user",
                parts=[
                    types.Part.from_text(
                        text=(
                            "Start reconciliation for transaction "
                            f"{intake_request['transaction_id']}"
                        )
                    )
                ],
            ),
        ):
            if event.content and event.content.parts:
                for part in event.content.parts:
                    if part.text:
                        print(f"[{event.author}] {part.text}")

        updated_session = await runner.session_service.get_session(
            app_name=app.name,
            user_id=user_id,
            session_id=session.id,
        )

        state = updated_session.state

        result = {
            "run_id": state.get("run_id"),
            "transaction_id": state.get("transaction_id"),
            "case_id": state.get("case_id"),
            "loan_id": state.get("loan_id"),
            "customer_id": state.get("customer_id"),
            "current_stage": state.get("current_stage"),
            "status": state.get("status"),

            # Existing decision-router output
            "human_review_required": state.get(
                "human_review_required"
            ),

            "comparison": state.get("comparison"),
            "decision": state.get("decision"),

            # SOP retrieval output
            "sop_guidance": state.get("sop_guidance"),
            "sop_status": state.get("sop_status"),

            # New SOP decision-agent output
            "sop_decision": state.get("sop_decision"),
            "sop_decision_status": state.get(
                "sop_decision_status"
            ),

            "investigation_result": state.get("investigation_result"),
            "investigation_status": state.get("investigation_status"),

            "automated_actions": state.get("automated_actions", []),
            "blocked_actions": state.get("blocked_actions", []),
            "action_execution_status": state.get(
                "action_execution_status"
            ),
            "action_execution_summary": state.get(
                "action_execution_summary"
            ),
            "resolution_record": state.get("resolution_record"),
            "resolution_status": state.get("resolution_status"),
            "case_closure_allowed": state.get(
                "case_closure_allowed",
                False,
            ),
            "financial_action_performed": state.get(
                "financial_action_performed",
                False,
            ),
            "errors": state.get("errors", []),
        }
        decision = result.get("decision") or {}
        if (
            not result["case_id"]
            and decision.get("outcome") != "MATCHED"
            and result["transaction_id"]
        ):
            case = create_or_reuse_case_from_workflow(result)
            result["case_id"] = case["case_id"]

        if result["case_id"]:
            update_case_resolution_from_workflow(result)
        return result

    finally:
        await runner.close()
