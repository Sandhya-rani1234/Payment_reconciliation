from fastapi import APIRouter, HTTPException

from app.schemas.case import (
    AssignCaseRequest,
    ReviewRequest,
)
from app.schemas.operations_review import OperationsReviewRequest
from app.schemas.finance_approval import FinanceApprovalRequest
from app.schemas.manager_review import ManagerReviewRequest
from app.schemas.posting_correction import (
    FinancePostingCorrectionRequest,
    OperationsPostingCorrectionRequest,
    VerifyPostingCorrectionRequest,
)
from app.schemas.verify_case_resolution import VerifyCaseResolutionRequest
from app.schemas.refund_verification import RefundVerificationRequest
from app.services.batch_service import get_latest_batch

from app.services.case_management_service import (
    get_all_cases,
    get_case,
    get_case_review_workflow,
    assign_case,
    review_case,
    submit_operations_review,
    submit_finance_approval,
    submit_manager_review,
    get_duplicate_posting_candidates,
    submit_lms_posting_correction_review,
    submit_lms_posting_correction_approval,
    verify_lms_posting_correction,
    verify_case_resolution,
    verify_refund_resolution,
    recover_interrupted_posting_corrections,
    get_audit_history,
    create_cases_from_classified_file,
    sync_cases_from_batch,
)


router = APIRouter(
    prefix="/api/cases",
    tags=["Case Management"],
)


@router.post("/import")
def import_cases():
    try:
        return create_cases_from_classified_file()
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/")
def list_cases():
    recover_interrupted_posting_corrections()
    return [
        {**case, "review_workflow": get_case_review_workflow(case)}
        for case in get_all_cases()
    ]


@router.post("/sync-latest-batch")
def sync_latest_batch_cases():
    batch = get_latest_batch()
    if not batch:
        return {
            "batch_id": None,
            "created": 0,
            "deduplicated": 0,
            "auto_resolved": 0,
            "current_exceptions": 0,
            "manual_review": 0,
            "technical_errors": 0,
            "historical_open": 0,
        }

    return sync_cases_from_batch(batch)


@router.get("/{case_id}")
def case_details(case_id: str):
    recover_interrupted_posting_corrections()
    case = get_case(case_id)

    if not case:
        raise HTTPException(status_code=404, detail="Case not found")

    return {
        **case,
        "review_workflow": get_case_review_workflow(case),
    }


@router.post("/{case_id}/assign")
def assign_reviewer(case_id: str, request: AssignCaseRequest):
    try:
        case = assign_case(
            case_id,
            request.reviewer_name,
            request.reviewer_role,
        )

        if not case:
            raise HTTPException(status_code=404, detail="Case not found")

        return case

    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/{case_id}/operations-review")
def operations_review(case_id: str, request: OperationsReviewRequest):
    try:
        case = submit_operations_review(case_id, request)

        if not case:
            raise HTTPException(status_code=404, detail="Case not found")

        return {
            "message": "Operations review recorded.",
            "case": case,
            "financial_action_performed": False,
        }

    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/{case_id}/finance-approval")
def finance_approval(case_id: str, request: FinanceApprovalRequest):
    try:
        case = submit_finance_approval(case_id, request)

        if not case:
            raise HTTPException(status_code=404, detail="Case not found")

        return {
            "message": "Finance decision recorded.",
            "case": case,
            "financial_action_performed": False,
            "execution_status": "NOT_EXECUTED",
        }

    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/{case_id}/duplicate-posting-candidates")
def duplicate_posting_candidates(case_id: str):
    try:
        candidates = get_duplicate_posting_candidates(case_id)
        if candidates is None:
            raise HTTPException(status_code=404, detail="Case not found")
        return candidates
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/{case_id}/operations-posting-correction")
def operations_posting_correction(
    case_id: str,
    request: OperationsPostingCorrectionRequest,
):
    try:
        case = submit_lms_posting_correction_review(case_id, request)
        if case is None:
            raise HTTPException(status_code=404, detail="Case not found")
        return {
            "message": "Operations correction recommendation recorded; Finance approval is required before any LMS row is removed.",
            "case": case,
            "source_changed": False,
        }
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/{case_id}/finance-posting-correction")
def finance_posting_correction(
    case_id: str,
    request: FinancePostingCorrectionRequest,
):
    try:
        case = submit_lms_posting_correction_approval(case_id, request)
        if case is None:
            raise HTTPException(status_code=404, detail="Case not found")
        applied = request.decision.value == "APPROVE"
        return {
            "message": (
                "Finance approved the selected local LMS row removal. Independent Operations verification is still required."
                if applied
                else "Finance decision recorded; no LMS row was removed."
            ),
            "case": case,
            "source_changed": applied,
            "verification_required": applied,
        }
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/{case_id}/verify-posting-correction")
def verify_posting_correction(
    case_id: str,
    request: VerifyPostingCorrectionRequest,
):
    try:
        case = verify_lms_posting_correction(case_id, request)
        if case is None:
            raise HTTPException(status_code=404, detail="Case not found")
        return {
            "message": "The duplicate posting correction was independently verified and the case is resolved.",
            "case": case,
        }
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/{case_id}/verify-resolution")
def verify_case_resolution_route(
    case_id: str,
    request: VerifyCaseResolutionRequest,
):
    try:
        case = verify_case_resolution(case_id, request)
        if case is None:
            raise HTTPException(status_code=404, detail="Case not found")
        return {
            "message": "Case resolution verified and closed.",
            "case": case,
        }
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/{case_id}/verify-refund")
def verify_refund_route(
    case_id: str,
    request: RefundVerificationRequest,
):
    try:
        case = verify_refund_resolution(case_id, request)
        if case is None:
            raise HTTPException(status_code=404, detail="Case not found")
        return {
            "message": "Refund settlement and LMS/accounting verification recorded; the case is resolved.",
            "case": case,
            "refund_executed_by_app": False,
        }
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/{case_id}/manager-review")
def manager_review(case_id: str, request: ManagerReviewRequest):
    try:
        case = submit_manager_review(case_id, request)
        if not case:
            raise HTTPException(status_code=404, detail="Case not found")
        return {
            "message": "Operations Manager review recorded.",
            "case": case,
        }
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


# Retained for compatibility with your existing frontend.
@router.post("/{case_id}/review")
def submit_review(case_id: str, request: ReviewRequest):
    try:
        case = review_case(
            case_id=case_id,
            reviewer_name=request.reviewer_name,
            decision=request.decision,
            comments=request.comments,
        )

        if not case:
            raise HTTPException(status_code=404, detail="Case not found")

        return case

    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/{case_id}/audit")
def case_audit_history(case_id: str):
    if not get_case(case_id):
        raise HTTPException(status_code=404, detail="Case not found")

    return get_audit_history(case_id)