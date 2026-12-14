
import re
from urllib.parse import quote

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from app.schemas.agent_contracts import IntakeRequest
from app.services.chat_intake_service import extract_chat_intent
from app.services.case_management_service import get_all_cases
from app.services.chat_response_service import (
    case_status_filter,
    find_cases,
    format_case_list,
    format_case_status,
    format_exception_explanation,
    format_reconciliation_result,
)
from app.services.chat_session_service import (
    create_or_get_session,
    get_session_context,
    save_chat_turn,
)
from app.services.identifier_resolver import resolve_identifiers
from app.services.workflow_service import execute_reconciliation
from app.services.batch_service import get_latest_transaction_result
from app.services.exception_explanation_service import (
    explain_last_reconciliation,
    explain_saved_transaction_result,
)


router = APIRouter(
    prefix="/api/chat",
    tags=["Chat"],
)


class ChatMessageRequest(BaseModel):
    message: str = Field(min_length=1)
    session_id: str | None = None


def make_case_review_link(case_id: str) -> dict[str, str]:
    return {
        "url": f"/?case_id={quote(case_id, safe='')}",
        "label": "Open case review",
    }


@router.post("/")
async def chat(request: ChatMessageRequest):

    try:
        # 1. Create a new chat session or retrieve an existing one.
        session = await run_in_threadpool(
            create_or_get_session,
            request.session_id,
        )

        session_id = session["session_id"]

        # 2. Load previous transaction and conversation context.
        previous_context = await run_in_threadpool(
            get_session_context,
            session_id,
        )

        # 3. Extract intent and identifiers using Gemini.
        extracted = await run_in_threadpool(
            extract_chat_intent,
            request.message,
            previous_context,
        )

        intent = extracted.intent
        
        # Explain the previous reconciliation without rerunning it.
        if intent == "EXPLAIN_EXCEPTION":
            transaction_id = extracted.transaction_id
            if not transaction_id:
                match = re.search(
                    r"\bTXN[A-Z0-9_-]+\b",
                    request.message,
                    re.IGNORECASE,
                )
                transaction_id = match.group(0) if match else None

            saved_result = None
            if transaction_id:
                saved_result = await run_in_threadpool(
                    get_latest_transaction_result,
                    transaction_id,
                )

            if saved_result:
                explanation = explain_saved_transaction_result(saved_result)
            elif (
                transaction_id
                and str(
                    previous_context.get("last_transaction_id") or ""
                ).strip().casefold()
                == transaction_id.strip().casefold()
                and previous_context.get("last_decision")
            ):
                explanation = await run_in_threadpool(
                    explain_last_reconciliation,
                    previous_context,
                )
            elif transaction_id:
                explanation = {
                    "found": False,
                    "message": (
                        f"I couldn't find a saved reconciliation result "
                        f"for transaction {transaction_id}. Reconcile it "
                        "first, then ask me to explain the result."
                    ),
                }
            else:
                explanation = await run_in_threadpool(
                    explain_last_reconciliation,
                    previous_context,
                )

            assistant_message = format_exception_explanation(explanation)
            case_link = None
            if (
                explanation.get("human_intervention_required")
                or explanation.get("technical_error")
                or explanation.get("outcome") == "MANUAL_REVIEW"
            ):
                saved_workflow_result = (
                    (saved_result or {}).get("result") or {}
                )
                case_id = saved_workflow_result.get("case_id")
                if not case_id and explanation.get("transaction_id"):
                    cases = await run_in_threadpool(get_all_cases)
                    matching_cases = await run_in_threadpool(
                        find_cases,
                        cases,
                        {
                            "transaction_id": explanation["transaction_id"],
                        },
                    )
                    case_id = (
                        matching_cases[0].get("case_id")
                        if matching_cases
                        else None
                    )
                if case_id:
                    case_link = make_case_review_link(case_id)
                    assistant_message += (
                        " Open the case link below to verify the evidence "
                        "and record an operations decision."
                    )

            context_updates = None
            if explanation.get("found"):
                context_updates = {
                    "last_transaction_id": explanation.get(
                        "transaction_id"
                    ),
                    "last_loan_id": explanation.get("loan_id"),
                    "last_customer_id": explanation.get("customer_id"),
                    "last_run_id": explanation.get("run_id"),
                    "last_workflow_status": explanation.get(
                        "workflow_status"
                    ),
                    "last_decision": explanation.get("decision"),
                    "last_comparison": explanation.get("comparison"),
                    "last_sop_guidance": explanation.get("sop_guidance"),
                }

            await run_in_threadpool(
                save_chat_turn,
                session_id,
                request.message,
                assistant_message,
                context_updates,
            )

            return {
                "session_id": session_id,
                "message": assistant_message,
                "intent": intent,
                "workflow_triggered": False,
                "explanation_result": explanation,
                "case_link": case_link,
            }

        if intent == "LIST_EXCEPTIONS":
            cases = await run_in_threadpool(get_all_cases)
            statuses, status_label = case_status_filter(request.message)
            if statuses is not None:
                cases = [
                    case
                    for case in cases
                    if case.get("case_status") in statuses
                ]

            assistant_message = format_case_list(cases, status_label)
            await run_in_threadpool(
                save_chat_turn,
                session_id,
                request.message,
                assistant_message,
            )

            return {
                "session_id": session_id,
                "message": assistant_message,
                "intent": intent,
                "workflow_triggered": False,
            }

        if intent == "CHECK_STATUS":
            explicit_identifiers = (
                {"case_id": extracted.case_id}
                if extracted.case_id
                else {
                    "transaction_id": extracted.transaction_id,
                    "loan_id": extracted.loan_id,
                    "customer_id": extracted.customer_id,
                }
            )
            has_explicit_identifiers = any(explicit_identifiers.values())
            identifiers = explicit_identifiers

            if not has_explicit_identifiers:
                identifiers = {
                    "transaction_id": previous_context.get(
                        "last_transaction_id"
                    ),
                    "loan_id": previous_context.get("last_loan_id"),
                    "customer_id": previous_context.get(
                        "last_customer_id"
                    ),
                }

            if not any(identifiers.values()):
                assistant_message = (
                    "Which case or transaction should I check? "
                    "Please provide its case ID or transaction ID."
                )
                matched_cases = []
            else:
                cases = await run_in_threadpool(get_all_cases)
                matched_cases = find_cases(cases, identifiers)
                assistant_message = format_case_status(matched_cases)

                previous_result_matches = (
                    not extracted.case_id
                    and bool(previous_context.get("last_decision"))
                    and all(
                        not value
                        or str(value).strip().casefold()
                        == str(
                            previous_context.get(f"last_{key}") or ""
                        ).strip().casefold()
                        for key, value in explicit_identifiers.items()
                    )
                )
                if (
                    not matched_cases
                    and previous_result_matches
                ):
                    assistant_message = format_reconciliation_result(
                        previous_context.get("last_transaction_id"),
                        {
                            "decision": previous_context["last_decision"],
                            "status": previous_context.get(
                                "last_workflow_status"
                            ),
                        },
                    )

            await run_in_threadpool(
                save_chat_turn,
                session_id,
                request.message,
                assistant_message,
            )

            return {
                "session_id": session_id,
                "message": assistant_message,
                "intent": intent,
                "workflow_triggered": False,
            }


        # 4. Handle unsupported or unclear requests.
        if intent == "UNKNOWN":
            assistant_message = (
                "I can reconcile a transaction, check a case or transaction "
                "status, explain the latest result, or list active exceptions. "
                "Tell me what you would like to check."
            )

            await run_in_threadpool(
                save_chat_turn,
                session_id,
                request.message,
                assistant_message,
            )

            return {
                "session_id": session_id,
                "message": assistant_message,
                "intent": intent,
                "workflow_triggered": False,
            }

        if intent != "RECONCILE_TRANSACTION":
            assistant_message = (
                "I can currently reconcile one transaction at a time. "
                "Send me its transaction ID, or ask me to check a case "
                "or list active exceptions."
            )

            await run_in_threadpool(
                save_chat_turn,
                session_id,
                request.message,
                assistant_message,
            )

            return {
                "session_id": session_id,
                "message": assistant_message,
                "intent": intent,
                "workflow_triggered": False,
            }

        if extracted.clarification_required:
            missing_information = [
                item.replace("_", " ").lower()
                for item in extracted.missing_information
            ]
            assistant_message = (
                "I need more information before starting reconciliation: "
                + ", ".join(missing_information)
                + "."
            )

            await run_in_threadpool(
                save_chat_turn,
                session_id,
                request.message,
                assistant_message,
            )

            return {
                "session_id": session_id,
                "message": assistant_message,
                "intent": intent,
                "clarification_required": True,
                "missing_information": extracted.missing_information,
                "workflow_triggered": False,
            }

        # 5. Resolve identifiers using local Excel and CSV files.
        identifiers = await run_in_threadpool(
            resolve_identifiers,
            extracted.transaction_id,
            extracted.loan_id,
            extracted.customer_id,
        )

        if not identifiers["found"]:
            assistant_message = identifiers["message"]

            await run_in_threadpool(
                save_chat_turn,
                session_id,
                request.message,
                assistant_message,
            )

            return {
                "session_id": session_id,
                "message": assistant_message,
                "intent": intent,
                "clarification_required": True,
                "candidates": identifiers.get("candidates", []),
                "workflow_triggered": False,
            }

        # 6. Validate the complete request.
        intake_request = IntakeRequest.model_validate({
            "transaction_id": identifiers["transaction_id"],
            "loan_id": identifiers["loan_id"],
            "customer_id": identifiers["customer_id"],
            "source_mode": "MOCK",
        })

        # 7. Run the existing seven-agent ADK workflow.
        result = await execute_reconciliation(
            intake_request.model_dump()
        )

        assistant_message = format_reconciliation_result(
            identifiers["transaction_id"],
            result,
        )
        decision = result.get("decision") or {}
        case_link = None
        if (
            result.get("human_review_required")
            or decision.get("outcome") == "MANUAL_REVIEW"
        ) and result.get("case_id"):
            case_link = make_case_review_link(result["case_id"])
            assistant_message += (
                " Open the case link below to verify the evidence and "
                "record an operations decision."
            )

        # 8. Save useful context for follow-up questions.
        context_updates = {
            "last_transaction_id": identifiers["transaction_id"],
            "last_loan_id": identifiers["loan_id"],
            "last_customer_id": identifiers["customer_id"],
            "last_run_id": result.get("run_id"),
            "last_workflow_status": result.get("status"),
            "last_decision": result.get("decision"),
            "last_comparison": result.get("comparison"),
            "last_sop_guidance": result.get("sop_guidance"),
        }

        await run_in_threadpool(
            save_chat_turn,
            session_id,
            request.message,
            assistant_message,
            context_updates,
        )

        return {
            "session_id": session_id,
            "message": assistant_message,
            "intent": intent,
            "workflow_triggered": True,
            "workflow_result": result,
            "case_link": case_link,
        }

    except FileNotFoundError as exc:
        raise HTTPException(status_code=500, detail=str(exc))

    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail=f"Chat processing failed: {str(exc)}",
        )
