import csv
import json
import threading
from pathlib import Path
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation

from app.schemas.case import (
    CaseRecord,
    CaseStatus,
    ReviewerDecision,
)
from app.schemas.operations_review import (
    OperationsDecision,
)
from app.schemas.finance_approval import (
    FinanceDecision,
)
from app.schemas.manager_review import ManagerDecision
from app.schemas.posting_correction import PostingCorrectionDecision
from app.services.sop_service import retrieve_sop_guidance


BASE_DIR = Path(__file__).resolve().parents[1]
JSON_DIR = BASE_DIR / "data" / "json"

CASES_FILE = JSON_DIR / "cases.json"
AUDIT_FILE = JSON_DIR / "audit_log.json"
LMS_FILE = BASE_DIR / "data" / "excel" / "LMS_Postings.csv"
EXTERNAL_FILE = BASE_DIR / "data" / "excel" / "External_Payments_latest.csv"
_posting_correction_lock = threading.Lock()

CLASSIFIED_CASES_FILE = Path("exception_cases.json")


def now():
    return datetime.now(timezone.utc).isoformat()


def ensure_files():
    JSON_DIR.mkdir(parents=True, exist_ok=True)

    for path in (CASES_FILE, AUDIT_FILE):
        if not path.exists():
            path.write_text("[]", encoding="utf-8")


def read_json(path):
    ensure_files()

    with path.open("r", encoding="utf-8") as file:
        return json.load(file)


def write_json(path, data):
    ensure_files()

    temp_path = path.with_suffix(path.suffix + ".tmp")
    with temp_path.open("w", encoding="utf-8") as file:
        json.dump(data, file, indent=4, default=str)

    temp_path.replace(path)


def add_audit_event(case_id, action, performed_by, details):
    audit_records = read_json(AUDIT_FILE)

    audit_records.append({
        "case_id": case_id,
        "action": action,
        "performed_by": performed_by,
        "details": details,
        "timestamp": now(),
    })

    write_json(AUDIT_FILE, audit_records)


def get_all_cases():
    return read_json(CASES_FILE)


def get_case(case_id):
    for case in get_all_cases():
        if case["case_id"] == case_id:
            return case
    return None


def normalized_transaction_id(case):
    return str(case.get("transaction_id") or "").strip().upper()


def get_case_reason_codes(case):
    return merge_unique_values(
        case.get("exception_types"),
        case.get("exception_type"),
        (case.get("latest_reconciliation_result") or {})
        .get("decision", {})
        .get("reason_codes", []),
    )


def get_case_review_workflow(case):
    reason_codes = get_case_reason_codes(case)
    guidance = retrieve_sop_guidance(reason_codes)
    workflows = [
        procedure.get("review_workflow")
        for procedure in guidance.get("procedures", [])
        if procedure.get("review_workflow")
    ]
    if not workflows:
        return {
            "current_role": "OPERATIONS_REVIEWER",
            "operations_actions": [
                "Verify source evidence",
                "Request information",
                "Hold for further review",
                "Escalate unresolved findings",
            ],
            "next_role": "OPERATIONS_MANAGER",
            "escalate_when": "The evidence is incomplete or the decision is uncertain.",
            "closure_criteria": "Record an evidence-backed decision and independently verify resolution.",
        }

    actions = merge_unique_values(
        *(workflow.get("operations_actions", []) for workflow in workflows)
    )
    next_roles = merge_unique_values(
        *(workflow.get("next_role") for workflow in workflows)
    )
    escalation_conditions = merge_unique_values(
        *(workflow.get("escalate_when") for workflow in workflows)
    )
    closure_criteria = merge_unique_values(
        *(workflow.get("closure_criteria") for workflow in workflows)
    )
    return {
        "current_role": "OPERATIONS_REVIEWER",
        "operations_actions": actions,
        "next_role": next_roles[0] if len(next_roles) == 1 else next_roles,
        "escalate_when": escalation_conditions,
        "closure_criteria": closure_criteria,
        "procedures": workflows,
    }


def information_request_role(case):
    next_role = get_case_review_workflow(case).get("next_role")
    if isinstance(next_role, list):
        next_role = next_role[0] if next_role else None
    if next_role in {"FINANCE_APPROVER", "OPERATIONS_MANAGER"}:
        return "OPERATIONS_REVIEWER"
    return next_role or "OPERATIONS_REVIEWER"


def is_duplicate_posting_case(case):
    duplicate_codes = {
        "DUPLICATE_LMS_POSTINGS_FOUND",
        "DUPLICATE_POSTING",
    }
    return bool(duplicate_codes.intersection(
        code.upper() for code in get_case_reason_codes(case)
    ))


def read_csv_records(path):
    if not path.exists():
        raise FileNotFoundError(f"Required source file not found: {path}")
    with path.open("r", encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        if not reader.fieldnames:
            raise ValueError(f"Source file has no header: {path}")
        return list(reader.fieldnames), list(reader)


def write_csv_records_atomic(path, fieldnames, records):
    temporary_path = path.with_name(path.name + ".tmp")
    try:
        with temporary_path.open(
            "w",
            encoding="utf-8",
            newline="",
        ) as file:
            writer = csv.DictWriter(file, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(records)
        temporary_path.replace(path)
    finally:
        if temporary_path.exists():
            temporary_path.unlink()


def posting_business_signature(record):
    status = record.get("posting_status")
    if status is None:
        status = record.get("payment_status")
    return (
        str(record.get("transaction_id") or "").strip().upper(),
        str(record.get("loan_id") or "").strip().upper(),
        str(record.get("customer_id") or "").strip().upper(),
        str(record.get("amount") or "").strip(),
        str(record.get("currency") or "").strip().upper(),
        str(status or "").strip().upper(),
    )


def get_duplicate_posting_group(transaction_id):
    fieldnames, records = read_csv_records(LMS_FILE)
    normalized_id = str(transaction_id or "").strip().upper()
    matching = [
        record for record in records
        if str(record.get("transaction_id") or "").strip().upper()
        == normalized_id
    ]
    posting_ids = [
        str(record.get("lms_posting_id") or "").strip()
        for record in matching
    ]
    all_id_counts = {}
    for record in records:
        posting_id = str(record.get("lms_posting_id") or "").strip()
        if posting_id:
            all_id_counts[posting_id] = all_id_counts.get(posting_id, 0) + 1
    can_correct = (
        len(matching) > 1
        and all(posting_ids)
        and len(set(posting_ids)) == len(posting_ids)
        and all(all_id_counts.get(posting_id) == 1 for posting_id in posting_ids)
        and all(
            posting_business_signature(record)
            == posting_business_signature(matching[0])
            for record in matching
        )
        and all(
            posting_business_signature(record)[-1] == "POSTED"
            for record in matching
        )
    )
    return fieldnames, matching, can_correct


def verify_settled_payment_matches_postings(transaction_id, postings):
    _, payments = read_csv_records(EXTERNAL_FILE)
    matching_payments = [
        row for row in payments
        if str(row.get("transaction_id") or "").strip().upper()
        == str(transaction_id or "").strip().upper()
    ]
    if (
        len(matching_payments) != 1
        or str(matching_payments[0].get("payment_status") or "").strip().upper()
        not in {"SUCCESS", "SETTLED", "COMPLETED"}
    ):
        raise ValueError(
            "A single settled external payment is required before a posting correction."
        )
    payment_signature = posting_business_signature(matching_payments[0])[:5]
    if any(
        posting_business_signature(posting)[:5] != payment_signature
        for posting in postings
    ):
        raise ValueError(
            "The payment does not match every duplicate posting's transaction, loan, customer, amount and currency."
        )
    return matching_payments[0]


def get_duplicate_posting_candidates(case_id):
    case = next(
        (item for item in get_all_cases() if item.get("case_id") == case_id),
        None,
    )
    if case is None:
        return None
    if not is_duplicate_posting_case(case):
        raise ValueError("This case is not a duplicate LMS posting exception.")

    _, postings, can_correct = get_duplicate_posting_group(
        case.get("transaction_id")
    )
    return {
        "transaction_id": case.get("transaction_id"),
        "can_correct": can_correct,
        "message": (
            "Only identical POSTED entries can be selected for correction."
            if not can_correct
            else "Select duplicate row(s) to remove; at least one posting must remain."
        ),
        "postings": [
            {
                "lms_posting_id": record.get("lms_posting_id"),
                "amount": record.get("amount"),
                "currency": record.get("currency"),
                "posting_status": record.get("posting_status"),
                "posting_date": record.get("posting_date"),
                "loan_id": record.get("loan_id"),
                "customer_id": record.get("customer_id"),
            }
            for record in postings
        ],
    }


def submit_lms_posting_correction_review(case_id, request):
    cases = get_all_cases()
    case = next((item for item in cases if item.get("case_id") == case_id), None)
    if case is None:
        return None
    if not is_duplicate_posting_case(case):
        raise ValueError("This case is not a duplicate LMS posting exception.")
    if case.get("case_status") not in {
        CaseStatus.OPEN.value,
        CaseStatus.UNDER_REVIEW.value,
        CaseStatus.WAITING_FOR_INFORMATION.value,
    }:
        raise ValueError("Operations correction review is not available in this case status.")
    if request.duplicate_verified is not True:
        raise ValueError("Operations must confirm the duplicate posting evidence.")
    if str(case.get("finance_approver") or "").casefold() == request.reviewer_name.strip().casefold():
        raise ValueError("Operations Reviewer and Finance Approver must be different people.")

    _, postings, can_correct = get_duplicate_posting_group(
        case.get("transaction_id")
    )
    if not can_correct:
        raise ValueError(
            "The LMS rows are not an identical group of POSTED entries; no correction was made."
        )
    verify_settled_payment_matches_postings(case.get("transaction_id"), postings)
    selected_ids = [str(value).strip() for value in request.posting_ids]
    if (
        len(selected_ids) != len(set(selected_ids))
        or not selected_ids
        or len(selected_ids) >= len(postings)
    ):
        raise ValueError("Select unique duplicate rows and leave at least one posting.")
    rows_by_id = {
        str(record.get("lms_posting_id") or "").strip(): record
        for record in postings
    }
    if any(posting_id not in rows_by_id for posting_id in selected_ids):
        raise ValueError("A selected posting is not part of this transaction's duplicate group.")

    reviewer = request.reviewer_name.strip()
    review_data = {
        "reviewer_name": reviewer,
        "posting_ids": selected_ids,
        "posting_snapshots": [rows_by_id[posting_id] for posting_id in selected_ids],
        "comments": request.comments.strip(),
        "evidence_refs": merge_unique_values(request.evidence_refs),
        "reviewed_at": now(),
    }
    case["posting_correction_review"] = review_data
    case["operations_reviewer"] = reviewer
    case["assigned_role"] = "FINANCE_APPROVER"
    case["assigned_to"] = None
    case["case_status"] = CaseStatus.PENDING_FINANCE_APPROVAL.value
    case["updated_at"] = now()
    write_json(CASES_FILE, cases)
    add_audit_event(
        case_id,
        "LMS_POSTING_CORRECTION_RECOMMENDED",
        reviewer,
        {**review_data, "next_role": "FINANCE_APPROVER"},
    )
    return case


def submit_lms_posting_correction_approval(case_id, request):
    with _posting_correction_lock:
        return _apply_lms_posting_correction_approval(case_id, request)


def _apply_lms_posting_correction_approval(case_id, request):
    cases = get_all_cases()
    case = next((item for item in cases if item.get("case_id") == case_id), None)
    if case is None:
        return None
    review = case.get("posting_correction_review")
    if (
        case.get("case_status") != CaseStatus.PENDING_FINANCE_APPROVAL.value
        or not review
    ):
        raise ValueError("An Operations correction recommendation is required before Finance review.")
    approver = request.approver_name.strip()
    if review["reviewer_name"].casefold() == approver.casefold():
        raise ValueError("Finance Approver must be different from Operations Reviewer.")

    decision = request.decision
    approval = {
        "approver_name": approver,
        "decision": decision.value,
        "comments": request.comments.strip(),
        "approved_at": now(),
    }
    case["posting_correction_approval"] = approval
    case["finance_approver"] = approver
    case["finance_approval_status"] = decision.value

    if decision == PostingCorrectionDecision.REJECT:
        case["case_status"] = CaseStatus.REJECTED.value
        case["assigned_role"] = None
        case["updated_at"] = now()
        write_json(CASES_FILE, cases)
        add_audit_event(case_id, "LMS_POSTING_CORRECTION_REJECTED", approver, approval)
        return case
    if decision == PostingCorrectionDecision.REQUEST_INFORMATION:
        case["case_status"] = CaseStatus.WAITING_FOR_INFORMATION.value
        case["assigned_role"] = information_request_role(case)
        case["assigned_to"] = None
        case["updated_at"] = now()
        write_json(CASES_FILE, cases)
        add_audit_event(case_id, "LMS_POSTING_CORRECTION_INFO_REQUESTED", approver, approval)
        return case

    fieldnames, records = read_csv_records(LMS_FILE)
    transaction_id = normalized_transaction_id(case)
    matching = [
        record for record in records
        if str(record.get("transaction_id") or "").strip().upper()
        == transaction_id
    ]
    ids_to_remove = review["posting_ids"]
    snapshots = {
        str(row.get("lms_posting_id") or "").strip(): row
        for row in review.get("posting_snapshots", [])
    }
    current_by_id = {
        str(record.get("lms_posting_id") or "").strip(): record
        for record in matching
    }
    _, current_group, can_correct = get_duplicate_posting_group(transaction_id)
    if not can_correct:
        raise ValueError("The LMS duplicate group changed since Operations review; correction was not applied.")
    if any(
        posting_id not in current_by_id
        or current_by_id[posting_id] != snapshots.get(posting_id)
        for posting_id in ids_to_remove
    ):
        raise ValueError("A selected LMS row changed since Operations review; correction was not applied.")
    if len(ids_to_remove) >= len(current_group):
        raise ValueError("Finance approval cannot remove every posting for the transaction.")
    verify_settled_payment_matches_postings(transaction_id, current_group)

    case["case_status"] = CaseStatus.CORRECTION_IN_PROGRESS.value
    case["correction_execution_status"] = "IN_PROGRESS"
    case["assigned_role"] = "FINANCE_APPROVER"
    case["updated_at"] = now()
    write_json(CASES_FILE, cases)
    add_audit_event(
        case_id,
        "LMS_POSTING_CORRECTION_APPROVED",
        approver,
        {
            **approval,
            "posting_ids": ids_to_remove,
            "financial_action_performed": False,
        },
    )

    try:
        updated_records = [
            record for record in records
            if str(record.get("lms_posting_id") or "").strip()
            not in ids_to_remove
        ]
        write_csv_records_atomic(LMS_FILE, fieldnames, updated_records)
    except OSError as exc:
        case["case_status"] = CaseStatus.PENDING_FINANCE_APPROVAL.value
        case["correction_execution_status"] = "FAILED"
        case["updated_at"] = now()
        write_json(CASES_FILE, cases)
        add_audit_event(
            case_id,
            "LMS_POSTING_CORRECTION_FAILED",
            "SYSTEM",
            {"posting_ids": ids_to_remove, "error": str(exc)},
        )
        raise ValueError(f"The approved LMS correction could not be applied: {exc}") from exc

    case["case_status"] = CaseStatus.PENDING_VERIFICATION.value
    case["correction_execution_status"] = "APPLIED"
    case["correction_applied_at"] = now()
    case["assigned_role"] = "OPERATIONS_REVIEWER"
    case["assigned_to"] = None
    case["updated_at"] = now()
    write_json(CASES_FILE, cases)
    add_audit_event(
        case_id,
        "LMS_POSTING_ROWS_REMOVED",
        "SYSTEM",
        {
            "posting_ids": ids_to_remove,
            "source_file": LMS_FILE.name,
            "next_role": "OPERATIONS_REVIEWER",
        },
    )
    return case


def recover_interrupted_posting_corrections():
    cases = get_all_cases()
    if not any(
        case.get("case_status") == CaseStatus.CORRECTION_IN_PROGRESS.value
        for case in cases
    ):
        return cases
    changed = False
    recovered_events = []
    _, current_rows = read_csv_records(LMS_FILE)
    current_ids = {
        str(row.get("lms_posting_id") or "").strip()
        for row in current_rows
    }

    for case in cases:
        if case.get("case_status") != CaseStatus.CORRECTION_IN_PROGRESS.value:
            continue
        review = case.get("posting_correction_review") or {}
        selected_ids = {
            str(value).strip() for value in review.get("posting_ids", [])
        }
        present_ids = selected_ids.intersection(current_ids)
        if present_ids == selected_ids:
            case["case_status"] = CaseStatus.PENDING_FINANCE_APPROVAL.value
            case["correction_execution_status"] = "NOT_APPLIED"
            case["assigned_role"] = "FINANCE_APPROVER"
            action = "LMS_POSTING_CORRECTION_RECOVERED_NOT_APPLIED"
        elif not present_ids:
            case["case_status"] = CaseStatus.PENDING_VERIFICATION.value
            case["correction_execution_status"] = "APPLIED"
            case["assigned_role"] = "OPERATIONS_REVIEWER"
            case["correction_applied_at"] = now()
            action = "LMS_POSTING_CORRECTION_RECOVERED_APPLIED"
        else:
            case["case_status"] = CaseStatus.UNDER_REVIEW.value
            case["correction_execution_status"] = "PARTIALLY_APPLIED"
            case["assigned_role"] = "OPERATIONS_REVIEWER"
            action = "LMS_POSTING_CORRECTION_RECOVERED_PARTIAL"
        case["assigned_to"] = None
        case["updated_at"] = now()
        recovered_events.append({
            "case_id": case.get("case_id"),
            "action": action,
            "performed_by": "SYSTEM",
            "details": {
                "selected_posting_ids": sorted(selected_ids),
                "present_posting_ids": sorted(present_ids),
                "new_case_status": case["case_status"],
            },
            "timestamp": now(),
        })
        changed = True

    if changed:
        write_json(CASES_FILE, cases)
        audit_records = read_json(AUDIT_FILE)
        audit_records.extend(recovered_events)
        write_json(AUDIT_FILE, audit_records)
    return cases


def verify_lms_posting_correction(case_id, request):
    cases = get_all_cases()
    case = next((item for item in cases if item.get("case_id") == case_id), None)
    if case is None:
        return None
    if case.get("case_status") != CaseStatus.PENDING_VERIFICATION.value:
        raise ValueError("This case is not waiting for correction verification.")
    if not request.evidence_refs:
        raise ValueError("Verification evidence references are required.")
    verifier = request.reviewer_name.strip()
    prior_people = {
        str(case.get("finance_approver") or "").casefold(),
        str((case.get("posting_correction_review") or {}).get("reviewer_name") or "").casefold(),
    }
    if verifier.casefold() in prior_people:
        raise ValueError("The verifier must be different from the Operations Reviewer and Finance Approver.")

    transaction_id = normalized_transaction_id(case)
    rows = get_duplicate_posting_group(transaction_id)[1]
    if len(rows) != 1 or posting_business_signature(rows[0])[-1] != "POSTED":
        raise ValueError("Verification failed: the LMS must have exactly one remaining POSTED row for this transaction.")
    verify_settled_payment_matches_postings(transaction_id, rows)
    removed_ids = (
        case.get("posting_correction_review") or {}
    ).get("posting_ids", [])
    all_postings = read_csv_records(LMS_FILE)[1]
    if any(
        str(row.get("lms_posting_id") or "").strip() in removed_ids
        for row in all_postings
    ):
        raise ValueError("Verification failed: a selected duplicate LMS row is still present.")

    verification = {
        "reviewer_name": verifier,
        "comments": request.comments.strip(),
        "evidence_refs": merge_unique_values(request.evidence_refs),
        "verified_at": now(),
        "remaining_posting_id": rows[0].get("lms_posting_id"),
    }
    case["resolution_verification"] = verification
    case["case_status"] = CaseStatus.RESOLVED.value
    case["resolved_by"] = verifier
    case["resolved_at"] = verification["verified_at"]
    case["assigned_role"] = None
    case["updated_at"] = verification["verified_at"]
    write_json(CASES_FILE, cases)
    add_audit_event(
        case_id,
        "LMS_POSTING_CORRECTION_VERIFIED",
        verifier,
        verification,
    )
    return case


def merge_unique_values(*values):
    merged = []
    for value in values:
        items = value if isinstance(value, list) else str(value or "").split(",")
        for item in items:
            normalized = str(item or "").strip()
            if normalized and normalized not in merged:
                merged.append(normalized)
    return merged


def create_or_reuse_case_from_workflow(result):
    decision = result.get("decision") or {}
    transaction_id = str(
        result.get("transaction_id")
        or decision.get("transaction_id")
        or ""
    ).strip().upper()
    if not transaction_id:
        raise ValueError(
            "Cannot create an exception case without a transaction ID."
        )

    existing_cases = get_all_cases()
    cases, case_id_map = deduplicate_cases(existing_cases)
    remap_audit_case_ids(case_id_map)
    case_id = f"CASE-{transaction_id}"
    case = next(
        (
            item for item in cases
            if normalized_transaction_id(item) == transaction_id
        ),
        None,
    )
    reason_codes = merge_unique_values(decision.get("reason_codes") or [])
    exception_type = ", ".join(reason_codes) or "RECONCILIATION_EXCEPTION"
    sop_decision = result.get("sop_decision") or {}
    description = (
        sop_decision.get("action_reason")
        or decision.get("next_action")
        or "Reconciliation requires investigation."
    )
    recommended_action = (
        sop_decision.get("recommendation_reason")
        or "Review the agent investigation and follow the applicable SOP."
    )
    created = case is None

    if created:
        record = CaseRecord(
            case_id=case_id,
            transaction_id=transaction_id,
            loan_id=result.get("loan_id"),
            customer_id=result.get("customer_id"),
            exception_type=exception_type,
            category="RECONCILIATION_EXCEPTION",
            priority="HIGH",
            description=description,
            recommended_action=recommended_action,
            original_reconciliation_result=result,
        )
        case = record.model_dump(mode="json")
        cases.append(case)
    else:
        reason_codes = merge_unique_values(
            case.get("exception_types"),
            case.get("exception_type"),
            reason_codes,
        )
        case["case_id"] = case_id
        case["transaction_id"] = transaction_id
        case["exception_types"] = reason_codes
        case["exception_type"] = ", ".join(reason_codes)
        case["description"] = description
        case["recommended_action"] = recommended_action
        case["original_reconciliation_result"] = result
        case["updated_at"] = now()

    case["exception_types"] = reason_codes
    case["latest_reconciliation_result"] = result
    case["resolution_guidance"] = get_case_resolution_guidance([
        {"result": result}
    ])
    write_json(CASES_FILE, cases)
    return {"case_id": case_id, "created": created}


def prepare_information_request_draft(
    case_id,
    run_id,
    requested_evidence,
    request_summary,
):
    cases = get_all_cases()
    case = next(
        (item for item in cases if item.get("case_id") == case_id),
        None,
    )
    if case is None:
        raise ValueError(f"Case {case_id} was not found.")

    case["information_request_draft"] = {
        "status": "DRAFT",
        "run_id": run_id,
        "request_summary": request_summary,
        "requested_evidence": merge_unique_values(
            requested_evidence or []
        ),
        "prepared_at": now(),
        "sent": False,
    }
    case["updated_at"] = now()
    write_json(CASES_FILE, cases)
    return case_id


def update_case_resolution_from_workflow(result):
    transaction_id = str(result.get("transaction_id") or "").strip().upper()
    if not transaction_id:
        return None

    cases = get_all_cases()
    case = next(
        (
            item for item in cases
            if normalized_transaction_id(item) == transaction_id
        ),
        None,
    )
    if case is None:
        return None

    guidance = get_case_resolution_guidance([{"result": result}])
    case["resolution_guidance"] = guidance
    case["latest_reconciliation_result"] = result
    case["updated_at"] = now()
    if guidance["agent_resolved"]:
        case["case_status"] = CaseStatus.RESOLVED.value
        case["resolved_by"] = "SYSTEM_AGENT"
        case["resolved_at"] = now()
    elif (result.get("decision") or {}).get("outcome") != "MATCHED":
        if case.get("case_status") in {
            CaseStatus.RESOLVED.value,
            CaseStatus.REJECTED.value,
        }:
            case["case_status"] = CaseStatus.OPEN.value

    write_json(CASES_FILE, cases)
    return case


def record_agent_action_audit(case_id, run_id, action, reason_code):
    audit_records = read_json(AUDIT_FILE)
    details = {
        "run_id": run_id,
        "action": action,
        "reason_code": reason_code,
    }
    already_recorded = any(
        record.get("case_id") == case_id
        and record.get("action") == "AGENT_ACTION_COMPLETED"
        and record.get("performed_by") == "SYSTEM_AGENT"
        and record.get("details") == details
        for record in audit_records
    )
    if already_recorded:
        return False

    audit_records.append({
        "case_id": case_id,
        "action": "AGENT_ACTION_COMPLETED",
        "performed_by": "SYSTEM_AGENT",
        "details": details,
        "timestamp": now(),
    })
    write_json(AUDIT_FILE, audit_records)
    return True


def deduplicate_cases(cases):
    groups = {}
    for case in cases:
        transaction_id = normalized_transaction_id(case)
        key = ("transaction", transaction_id) if transaction_id else (
            "case",
            case.get("case_id"),
        )
        groups.setdefault(key, []).append(case)

    unique_cases = []
    case_id_map = {}

    for (key_type, key_value), records in groups.items():
        transaction_id = key_value if key_type == "transaction" else ""
        stable_case_id = f"CASE-{transaction_id}" if transaction_id else None
        ordered_records = sorted(
            records,
            key=lambda record: str(record.get("updated_at") or ""),
        )
        canonical = dict(ordered_records[-1])

        for record in ordered_records:
            for field, value in record.items():
                if canonical.get(field) in (None, "", [], {}) and value not in (
                    None,
                    "",
                    [],
                    {},
                ):
                    canonical[field] = value

        if transaction_id:
            canonical["transaction_id"] = transaction_id
            canonical["case_id"] = stable_case_id
            canonical["exception_types"] = merge_unique_values(
                *(record.get("exception_types") for record in records),
                *(record.get("exception_type") for record in records),
            )
            canonical["exception_type"] = ", ".join(
                canonical["exception_types"]
            )
            canonical["related_case_ids"] = sorted({
                record.get("case_id")
                for record in records
                if record.get("case_id")
                and record.get("case_id") != stable_case_id
            })
            descriptions = merge_unique_values(
                *(record.get("description") for record in records)
            )
            if descriptions:
                canonical["description"] = descriptions[0]
            created_values = [
                record.get("created_at")
                for record in records
                if record.get("created_at")
            ]
            if created_values:
                canonical["created_at"] = min(created_values)
            for record in records:
                previous_case_id = record.get("case_id")
                if previous_case_id:
                    case_id_map[previous_case_id] = stable_case_id
        elif canonical.get("case_id"):
            case_id_map[canonical["case_id"]] = canonical["case_id"]

        unique_cases.append(canonical)

    return unique_cases, case_id_map


def remap_audit_case_ids(case_id_map):
    if not case_id_map:
        return

    audit_records = read_json(AUDIT_FILE)
    changed = False
    for record in audit_records:
        previous_id = record.get("case_id")
        canonical_id = case_id_map.get(previous_id)
        if canonical_id and canonical_id != previous_id:
            record["case_id"] = canonical_id
            changed = True

    if changed:
        write_json(AUDIT_FILE, audit_records)


def get_case_resolution_guidance(items):
    reason_codes = []
    required_steps = []
    findings = []
    outcomes = []
    human_intervention_required = False
    auto_resolution_allowed = True
    proposed_actions = []
    investigation_statuses = []
    automated_actions = []

    for item in items:
        result = item.get("result") or {}
        decision = result.get("decision") or {}
        sop_decision = result.get("sop_decision") or {}
        investigation = result.get("investigation_result") or {}
        resolution = result.get("resolution_record") or {}
        outcome = str(decision.get("outcome") or "TECHNICAL_ERROR").upper()
        outcomes.append(outcome)

        reason_codes.extend(decision.get("reason_codes") or [])
        proposed_action = str(
            sop_decision.get("proposed_action") or ""
        ).upper()
        if proposed_action:
            proposed_actions.append(proposed_action)

        for step in sop_decision.get("required_actions") or []:
            step_text = str(step).strip()
            if step_text and step_text not in required_steps:
                required_steps.append(step_text)

        for finding in investigation.get("findings") or []:
            conclusion = str(finding.get("conclusion") or "").strip()
            if conclusion and conclusion not in findings:
                findings.append(conclusion)

        investigation_status = (
            investigation.get("investigation_status")
            or result.get("investigation_status")
        )
        if investigation_status:
            investigation_statuses.append(str(investigation_status))

        for action in result.get("automated_actions") or []:
            action_name = str(action.get("action") or "").strip()
            if action_name and action_name not in automated_actions:
                automated_actions.append(action_name)

        human_intervention_required = human_intervention_required or bool(
            result.get("human_review_required")
            or sop_decision.get("human_intervention_required")
            or investigation.get("human_intervention_required")
        )
        verified = (
            str(resolution.get("verification_status") or "").upper()
            == "VERIFIED"
        )
        closure_allowed = (
            result.get("case_closure_allowed") is True
            or resolution.get("case_closure_allowed") is True
        )
        auto_resolution_allowed = auto_resolution_allowed and (
            verified
            and closure_allowed
            and not result.get("financial_action_performed")
            and not human_intervention_required
        )

    reason_codes = merge_unique_values(reason_codes)
    required_steps = merge_unique_values(required_steps)
    outcomes = merge_unique_values(outcomes)
    proposed_actions = merge_unique_values(proposed_actions)
    investigation_statuses = merge_unique_values(investigation_statuses)

    machine_actions = {
        "GENERATE_INVESTIGATION_REPORT",
        "GENERATE_CURRENCY_COMPARISON_REPORT",
        "GENERATE_IDENTIFIER_COMPARISON_REPORT",
        "GENERATE_AMOUNT_COMPARISON_REPORT",
        "CREATE_OR_REUSE_EXCEPTION_CASE",
        "PREPARE_INFORMATION_REQUEST",
        "RECORD_AUDIT_EVENT",
    }
    next_steps = [
        step for step in required_steps
        if step.upper() not in machine_actions
    ]

    investigation_completed = any(
        status.upper() == "COMPLETED"
        for status in investigation_statuses
    )
    if human_intervention_required:
        if "AUTO_INVESTIGATE" in proposed_actions:
            if investigation_completed:
                next_steps.append(
                    "Review the agent's findings and verify the referenced source records."
                )
            else:
                next_steps.append(
                    "Complete the agent's read-only investigation using the source records."
                )
        next_steps.append(
            "An operations reviewer must verify the evidence and record a decision before this case can close."
        )
    elif not auto_resolution_allowed:
        next_steps.append(
            "Complete independent resolution verification before closing this case."
        )

    next_steps = merge_unique_values(next_steps)
    auto_resolved = (
        auto_resolution_allowed
        and not human_intervention_required
        and all(outcome == "EXCEPTION" for outcome in outcomes)
    )

    return {
        "outcome": (
            "MANUAL_REVIEW"
            if "MANUAL_REVIEW" in outcomes
            else "TECHNICAL_ERROR"
            if "TECHNICAL_ERROR" in outcomes
            else "EXCEPTION"
        ),
        "reason_codes": reason_codes,
        "agent_status": (
            "INVESTIGATION_COMPLETED"
            if investigation_completed
            else "INVESTIGATION_NOT_COMPLETED"
        ),
        "proposed_actions": proposed_actions,
        "automated_actions": automated_actions,
        "agent_findings": findings,
        "human_intervention_required": human_intervention_required,
        "case_closure_allowed": auto_resolution_allowed,
        "agent_resolved": auto_resolved,
        "next_steps": [] if auto_resolved else next_steps,
    }


def sync_cases_from_batch(batch):
    if not batch or not batch.get("batch_id"):
        return {
            "batch_id": None,
            "created": 0,
            "deduplicated": 0,
            "auto_resolved": 0,
            "current_exceptions": 0,
            "manual_review": 0,
            "historical_open": 0,
        }

    existing_cases = get_all_cases()
    cases, case_id_map = deduplicate_cases(existing_cases)
    remap_audit_case_ids(case_id_map)
    deduplicated_count = len(existing_cases) - len(cases)
    cases_by_transaction = {
        normalized_transaction_id(case): case
        for case in cases
        if normalized_transaction_id(case)
    }

    for case in cases:
        if (
            case.get("latest_batch_outcome")
            and case.get("source_batch_id") != batch["batch_id"]
        ):
            case["historical_batch_outcome"] = case["latest_batch_outcome"]
            case["historical_batch_id"] = case.get("source_batch_id")
        case["latest_batch_outcome"] = None
        case["is_latest_batch_exception"] = False

    latest_items_by_transaction = {}
    for item in batch.get("results") or []:
        transaction_id = str(item.get("transaction_id") or "").strip().upper()
        if not transaction_id:
            continue
        latest_items_by_transaction[transaction_id] = item

    unresolved_by_transaction = {}
    latest_outcomes = {}
    for transaction_id, item in latest_items_by_transaction.items():
        result = item.get("result") or {}
        decision = result.get("decision") or {}
        outcome = (
            "TECHNICAL_ERROR"
            if str(item.get("status") or "").upper() == "FAILED"
            else str(decision.get("outcome") or "UNKNOWN").upper()
        )
        latest_outcomes[transaction_id] = outcome
        if outcome in {"EXCEPTION", "MANUAL_REVIEW", "TECHNICAL_ERROR"}:
            unresolved_by_transaction[transaction_id] = item

    created = 0
    auto_resolved = 0
    for transaction_id, item in unresolved_by_transaction.items():
        case = cases_by_transaction.get(transaction_id)
        guidance = get_case_resolution_guidance([item])
        reason_codes = merge_unique_values(guidance["reason_codes"])
        exception_type = ", ".join(
            reason_codes or [guidance["outcome"]]
        )
        result = item.get("result") or {}
        decision = result.get("decision") or {}
        sop_decision = result.get("sop_decision") or {}
        investigation = result.get("investigation_result") or {}
        findings = guidance["agent_findings"]
        description = (
            findings[0]
            if findings
            else str(
                sop_decision.get("action_reason")
                or decision.get("next_action")
                or "Reconciliation requires investigation."
            )
        )
        recommended_action = (
            guidance["next_steps"][0]
            if guidance["next_steps"]
            else "Agent investigation and resolution were independently verified."
        )

        if case is None:
            case_record = CaseRecord(
                case_id=f"CASE-{transaction_id}",
                transaction_id=transaction_id,
                loan_id=item.get("loan_id"),
                customer_id=item.get("customer_id"),
                exception_type=exception_type,
                category=guidance["outcome"],
                priority="HIGH",
                description=description,
                recommended_action=recommended_action,
            )
            case = case_record.model_dump(mode="json")
            cases.append(case)
            cases_by_transaction[transaction_id] = case
            created += 1

        case["case_id"] = f"CASE-{transaction_id}"
        case["transaction_id"] = transaction_id
        case["exception_type"] = exception_type
        case["exception_types"] = reason_codes or [guidance["outcome"]]
        case["latest_batch_outcome"] = guidance["outcome"]
        case["source_batch_id"] = batch["batch_id"]
        case["is_latest_batch_exception"] = True
        case["description"] = description
        case["recommended_action"] = recommended_action
        case["resolution_guidance"] = guidance

        if guidance["agent_resolved"]:
            if case.get("case_status") != CaseStatus.RESOLVED.value:
                auto_resolved += 1
            case["case_status"] = CaseStatus.RESOLVED.value
            case["resolved_by"] = "SYSTEM_AGENT"
        elif case.get("case_status") in {
            CaseStatus.RESOLVED.value,
            CaseStatus.REJECTED.value,
        }:
            case["case_status"] = CaseStatus.OPEN.value

        case["updated_at"] = now()

    for transaction_id, case in cases_by_transaction.items():
        outcome = latest_outcomes.get(transaction_id)
        if outcome:
            item = latest_items_by_transaction[transaction_id]
            result = item.get("result") or {}
            investigation = result.get("investigation_result") or {}
            case["latest_reconciliation_result"] = {
                "batch_id": batch["batch_id"],
                "item_status": item.get("status"),
                "decision": result.get("decision") or {},
                "sop_decision": result.get("sop_decision") or {},
                "investigation_status": (
                    investigation.get("investigation_status")
                    or result.get("investigation_status")
                ),
                "investigation_result": investigation,
                "automated_actions": result.get("automated_actions", []),
                "resolution_record": result.get("resolution_record"),
            }
            case["last_reconciled_at"] = (
                batch.get("completed_at") or batch.get("started_at")
            )
            case["latest_batch_outcome"] = outcome
            case["source_batch_id"] = batch["batch_id"]
            if outcome == "MATCHED":
                case["resolution_guidance"] = {
                    "outcome": "MATCHED",
                    "agent_status": "RECONCILED",
                    "human_intervention_required": False,
                    "case_closure_allowed": False,
                    "agent_resolved": False,
                    "next_steps": [
                        "This transaction did not raise an exception in the latest batch. Verify the earlier case evidence before closing it."
                    ],
                }

    write_json(CASES_FILE, cases)
    return {
        "batch_id": batch["batch_id"],
        "created": created,
        "deduplicated": deduplicated_count,
        "auto_resolved": auto_resolved,
        "current_exceptions": sum(
            case.get("latest_batch_outcome") == "EXCEPTION"
            for case in cases
            if case.get("is_latest_batch_exception")
        ),
        "manual_review": sum(
            case.get("latest_batch_outcome") == "MANUAL_REVIEW"
            for case in cases
            if case.get("is_latest_batch_exception")
        ),
        "technical_errors": sum(
            case.get("latest_batch_outcome") == "TECHNICAL_ERROR"
            for case in cases
            if case.get("is_latest_batch_exception")
        ),
        "historical_open": sum(
            case.get("case_status") not in {
                CaseStatus.RESOLVED.value,
                CaseStatus.REJECTED.value,
            }
            and not case.get("is_latest_batch_exception")
            for case in cases
        ),
    }


def create_cases_from_classified_file():
    if not CLASSIFIED_CASES_FILE.exists():
        raise FileNotFoundError(
            "exception_cases.json not found. Run exception classification first."
        )

    with CLASSIFIED_CASES_FILE.open("r", encoding="utf-8") as file:
        classified_cases = json.load(file)

    existing_cases, case_id_map = deduplicate_cases(get_all_cases())
    remap_audit_case_ids(case_id_map)
    existing_ids = {case["case_id"] for case in existing_cases}
    existing_by_transaction = {
        normalized_transaction_id(case): case
        for case in existing_cases
        if normalized_transaction_id(case)
    }
    created_count = 0

    for item in classified_cases:
        transaction_id = str(item.get("transaction_id") or "").strip().upper()
        case_id = f"CASE-{transaction_id}" if transaction_id else item["case_id"]

        if transaction_id in existing_by_transaction:
            existing_case = existing_by_transaction[transaction_id]
            exception_types = merge_unique_values(
                existing_case.get("exception_types"),
                existing_case.get("exception_type"),
                item.get("exception_type"),
            )
            existing_case["exception_types"] = exception_types
            existing_case["exception_type"] = ", ".join(exception_types)
            related_case_ids = existing_case.get("related_case_ids") or []
            if item.get("case_id") and item["case_id"] != case_id:
                related_case_ids.append(item["case_id"])
            existing_case["related_case_ids"] = sorted(
                set(related_case_ids) - {case_id}
            )
            continue

        if case_id in existing_ids:
            continue

        case_data = {**item, "case_id": case_id}
        if transaction_id:
            case_data["transaction_id"] = transaction_id
        case = CaseRecord(**case_data)
        existing_cases.append(case.model_dump(mode="json"))
        existing_ids.add(case_id)
        if transaction_id:
            existing_by_transaction[transaction_id] = existing_cases[-1]

        add_audit_event(
            case_id=case_id,
            action="CASE_CREATED",
            performed_by="SYSTEM",
            details="Case created from reconciliation exception.",
        )
        created_count += 1

    write_json(CASES_FILE, existing_cases)

    return {
        "created": created_count,
        "total": len(existing_cases),
    }


def assign_case(case_id, reviewer_name, reviewer_role="OPERATIONS_REVIEWER"):
    cases = get_all_cases()

    for case in cases:
        if case["case_id"] != case_id:
            continue

        if case["case_status"] not in (
            CaseStatus.OPEN.value,
            CaseStatus.UNDER_REVIEW.value,
        ):
            raise ValueError(
                "Only OPEN or UNDER_REVIEW cases can be assigned."
            )

        previous_owner = case.get("assigned_to")
        case["assigned_to"] = reviewer_name
        case["assigned_role"] = reviewer_role
        case["case_status"] = CaseStatus.UNDER_REVIEW.value
        case["updated_at"] = now()

        write_json(CASES_FILE, cases)

        add_audit_event(
            case_id,
            "CASE_ASSIGNED",
            reviewer_name,
            f"Assigned case. Previous owner: {previous_owner}",
        )
        return case

    return None


def review_case(case_id, reviewer_name, decision, comments):
    """Legacy review endpoint retained for compatibility."""
    cases = get_all_cases()
    decision = ReviewerDecision(decision)

    allowed_statuses = {
        CaseStatus.OPEN.value,
        CaseStatus.UNDER_REVIEW.value,
        CaseStatus.WAITING_FOR_INFORMATION.value,
    }

    status_mapping = {
        ReviewerDecision.APPROVE: CaseStatus.PENDING_FINANCE_APPROVAL,
        ReviewerDecision.REJECT: CaseStatus.REJECTED,
        ReviewerDecision.REQUEST_INFORMATION: CaseStatus.WAITING_FOR_INFORMATION,
        ReviewerDecision.ESCALATE: CaseStatus.ESCALATED,
    }

    for case in cases:
        if case["case_id"] != case_id:
            continue

        if case["case_status"] not in allowed_statuses:
            raise ValueError(
                f"Cannot review a case in status {case['case_status']}."
            )

        if case.get("assigned_to") not in (None, reviewer_name):
            raise ValueError(
                "This case is assigned to another reviewer."
            )

        new_status = status_mapping[decision]

        case["assigned_to"] = reviewer_name
        case["reviewer_decision"] = decision.value
        case["reviewer_comment"] = comments
        case["case_status"] = new_status.value
        case["updated_at"] = now()

        write_json(CASES_FILE, cases)

        add_audit_event(
            case_id,
            "LEGACY_REVIEW_DECISION",
            reviewer_name,
            {
                "decision": decision.value,
                "comments": comments,
                "new_status": new_status.value,
            },
        )
        return case

    return None


def submit_operations_review(case_id, request):
    cases = get_all_cases()

    for case in cases:
        if case["case_id"] != case_id:
            continue

        if case["case_status"] not in (
            CaseStatus.OPEN.value,
            CaseStatus.UNDER_REVIEW.value,
            CaseStatus.WAITING_FOR_INFORMATION.value,
        ):
            raise ValueError(
                f"Operations review is not allowed for status "
                f"{case['case_status']}."
            )

        reviewer = request.reviewer_name.strip()

        if str(case.get("finance_approver") or "").casefold() == reviewer.casefold():
            raise ValueError(
                "Operations Reviewer and Finance Approver must be different people."
            )

        checks = request.checks.model_dump()
        all_checks_passed = all(checks.values())

        if (
            request.decision == OperationsDecision.RECOMMEND_REFUND
            and not all_checks_passed
        ):
            raise ValueError(
                "Cannot recommend a refund until all seven operations checks pass."
            )

        if (
            request.decision == OperationsDecision.RECOMMEND_REFUND
            and (not request.recommended_amount or not request.currency)
        ):
            raise ValueError(
                "Recommended amount and currency are required for a refund recommendation."
            )
        if (
            request.decision == OperationsDecision.RECOMMEND_REFUND
            and "PAYMENT_AFTER_LOAN_CLOSURE"
            not in {
                code.upper()
                for code in get_case_reason_codes(case)
            }
        ):
            raise ValueError(
                "A refund recommendation is available only for a post-closure payment case."
            )

        status_mapping = {
            OperationsDecision.RECOMMEND_REFUND:
                CaseStatus.PENDING_FINANCE_APPROVAL,
            OperationsDecision.REQUEST_INFORMATION:
                CaseStatus.WAITING_FOR_INFORMATION,
            OperationsDecision.HOLD:
                CaseStatus.UNDER_REVIEW,
            OperationsDecision.ESCALATE:
                CaseStatus.ESCALATED,
        }

        new_status = status_mapping[request.decision]

        review_data = {
            "reviewer_name": reviewer,
            "decision": request.decision.value,
            "checks": checks,
            "all_checks_passed": all_checks_passed,
            "comments": request.comments,
            "recommended_amount": request.recommended_amount,
            "currency": request.currency,
            "evidence_refs": request.evidence_refs,
            "reviewed_at": now(),
        }

        case["operations_review"] = review_data
        case["operations_review_status"] = request.decision.value
        case["operations_reviewer"] = reviewer
        case["case_status"] = new_status.value
        case["assigned_role"] = (
            "OPERATIONS_MANAGER"
            if request.decision == OperationsDecision.ESCALATE
            else "FINANCE_APPROVER"
            if request.decision == OperationsDecision.RECOMMEND_REFUND
            else (
                information_request_role(case)
            )
            if request.decision == OperationsDecision.REQUEST_INFORMATION
            else "OPERATIONS_REVIEWER"
        )
        if isinstance(case["assigned_role"], list):
            case["assigned_role"] = case["assigned_role"][0]
        case["assigned_to"] = None
        case["updated_at"] = now()

        write_json(CASES_FILE, cases)

        add_audit_event(
            case_id,
            "OPERATIONS_REVIEW_SUBMITTED",
            reviewer,
            {
                **review_data,
                "new_case_status": new_status.value,
            },
        )

        return case

    return None


def submit_manager_review(case_id, request):
    cases = get_all_cases()
    for case in cases:
        if case.get("case_id") != case_id:
            continue
        if case.get("case_status") != CaseStatus.ESCALATED.value:
            raise ValueError("Manager review is allowed only for ESCALATED cases.")
        manager = request.manager_name.strip()
        if manager.casefold() == str(
            case.get("operations_reviewer") or ""
        ).casefold():
            raise ValueError("The Operations Manager must be a different person from the Operations Reviewer.")

        if request.decision == ManagerDecision.RETURN_TO_OPERATIONS:
            new_status = CaseStatus.UNDER_REVIEW
            next_role = "OPERATIONS_REVIEWER"
        elif request.decision == ManagerDecision.REFER_TO_FINANCE:
            workflow = get_case_review_workflow(case)
            next_roles = workflow.get("next_role") or []
            if isinstance(next_roles, str):
                next_roles = [next_roles]
            if (
                "FINANCE_APPROVER" not in next_roles
                or is_duplicate_posting_case(case)
                or "PAYMENT_AFTER_LOAN_CLOSURE"
                in {code.upper() for code in get_case_reason_codes(case)}
            ):
                raise ValueError(
                    "This case cannot be referred for generic Finance approval; use the exception-specific workflow."
                )
            new_status = CaseStatus.PENDING_FINANCE_APPROVAL
            next_role = "FINANCE_APPROVER"
        else:
            new_status = CaseStatus.WAITING_FOR_INFORMATION
            next_role = information_request_role(case)

        review_data = {
            "manager_name": manager,
            "decision": request.decision.value,
            "comments": request.comments.strip(),
            "reviewed_at": now(),
            "next_role": next_role,
        }
        case["manager_review"] = review_data
        case["assigned_role"] = next_role
        case["assigned_to"] = None
        case["case_status"] = new_status.value
        case["updated_at"] = now()
        write_json(CASES_FILE, cases)
        add_audit_event(
            case_id,
            "OPERATIONS_MANAGER_REVIEW_SUBMITTED",
            manager,
            {**review_data, "new_case_status": new_status.value},
        )
        return case
    return None


def verify_case_resolution(case_id, request):
    cases = get_all_cases()
    case = next((item for item in cases if item.get("case_id") == case_id), None)
    if case is None:
        return None
    allowed_statuses = {
        CaseStatus.UNDER_REVIEW.value,
        CaseStatus.WAITING_FOR_INFORMATION.value,
        CaseStatus.PENDING_VERIFICATION.value,
    }
    if case.get("case_status") not in allowed_statuses:
        raise ValueError(
            "The case must be returned to Operations or waiting for verification before it can be closed."
        )
    if is_duplicate_posting_case(case):
        raise ValueError(
            "Duplicate LMS corrections must use the dedicated posting verification workflow."
        )
    if not request.source_action_completed:
        raise ValueError(
            "Confirm that the required source-owner action or documented no-change decision is complete."
        )

    operations_review = case.get("operations_review") or {}
    if (
        operations_review.get("decision") == OperationsDecision.RECOMMEND_REFUND.value
        and case.get("refund_verification_status") != "VERIFIED"
    ):
        raise ValueError(
            "A refund case cannot close until refund settlement and LMS/accounting verification are recorded."
        )

    workflow = case.get("review_workflow") or get_case_review_workflow(case)
    next_roles = workflow.get("next_role") or []
    if isinstance(next_roles, str):
        next_roles = [next_roles]
    if (
        "FINANCE_APPROVER" in next_roles
        and (case.get("finance_approval") or {}).get("approval_status")
        != "APPROVED_NOT_EXECUTED"
    ):
        raise ValueError("Finance approval is required before this financial case can close.")

    reviewer = request.reviewer_name.strip()
    prior_reviewers = {
        str(case.get("operations_reviewer") or "").casefold(),
        str(case.get("finance_approver") or "").casefold(),
        str((case.get("manager_review") or {}).get("manager_name") or "").casefold(),
    }
    if reviewer.casefold() in prior_reviewers:
        raise ValueError("The verifier must be independent from the prior case decision-makers.")

    verification = {
        "reviewer_name": reviewer,
        "comments": request.comments.strip(),
        "evidence_refs": merge_unique_values(request.evidence_refs),
        "source_action_completed": True,
        "verified_at": now(),
    }
    case["resolution_verification"] = verification
    case["case_status"] = CaseStatus.RESOLVED.value
    case["resolved_by"] = reviewer
    case["resolved_at"] = verification["verified_at"]
    case["assigned_to"] = None
    case["assigned_role"] = None
    case["updated_at"] = verification["verified_at"]
    write_json(CASES_FILE, cases)
    add_audit_event(case_id, "CASE_RESOLUTION_VERIFIED", reviewer, verification)
    return case


def verify_refund_resolution(case_id, request):
    cases = get_all_cases()
    case = next((item for item in cases if item.get("case_id") == case_id), None)
    if case is None:
        return None
    if (
        case.get("case_status") != CaseStatus.PENDING_VERIFICATION.value
        or (case.get("operations_review") or {}).get("decision")
        != OperationsDecision.RECOMMEND_REFUND.value
        or (case.get("finance_approval") or {}).get("decision")
        != FinanceDecision.APPROVE.value
    ):
        raise ValueError(
            "An Operations refund recommendation and Finance approval are required before refund verification."
        )
    if not request.settlement_verified or not request.accounting_verified:
        raise ValueError(
            "Refund settlement and LMS/accounting verification must both be confirmed."
        )
    verifier = request.reviewer_name.strip()
    prior_reviewers = {
        str(case.get("finance_approver") or "").casefold(),
        str(case.get("operations_reviewer") or "").casefold(),
    }
    if verifier.casefold() in prior_reviewers:
        raise ValueError(
            "Refund verification must be performed by someone other than the Operations Reviewer and Finance Approver."
        )

    verification = {
        "reviewer_name": verifier,
        "refund_reference": request.refund_reference.strip(),
        "settlement_verified": True,
        "accounting_verified": True,
        "comments": request.comments.strip(),
        "evidence_refs": merge_unique_values(request.evidence_refs),
        "verified_at": now(),
    }
    case["refund_id"] = verification["refund_reference"]
    case["refund_execution_status"] = "MANUALLY_EXECUTED"
    case["refund_verification_status"] = "VERIFIED"
    case["refund_verification"] = verification
    case["case_status"] = CaseStatus.RESOLVED.value
    case["resolved_by"] = verifier
    case["resolved_at"] = verification["verified_at"]
    case["assigned_to"] = None
    case["assigned_role"] = None
    case["updated_at"] = verification["verified_at"]
    write_json(CASES_FILE, cases)
    add_audit_event(case_id, "REFUND_SETTLEMENT_VERIFIED", verifier, verification)
    return case


def submit_finance_approval(case_id, request):
    cases = get_all_cases()

    for case in cases:
        if case["case_id"] != case_id:
            continue

        if case["case_status"] != CaseStatus.PENDING_FINANCE_APPROVAL.value:
            raise ValueError(
                "Finance approval is allowed only when the case is "
                "PENDING_FINANCE_APPROVAL."
            )

        operations_review = case.get("operations_review")
        manager_review = case.get("manager_review") or {}
        refund_flow = bool(
            operations_review
            and operations_review.get("decision")
            == OperationsDecision.RECOMMEND_REFUND.value
        )
        manager_finance_flow = (
            manager_review.get("decision") == ManagerDecision.REFER_TO_FINANCE.value
        )
        if not refund_flow and not manager_finance_flow:
            raise ValueError(
                "Operations Manager must refer this case to Finance, or Operations must recommend a refund."
            )
        if refund_flow and not operations_review.get("all_checks_passed"):
            raise ValueError("Operations verification checks are incomplete.")
        if refund_flow and "PAYMENT_AFTER_LOAN_CLOSURE" not in {
            code.upper() for code in get_case_reason_codes(case)
        }:
            raise ValueError(
                "A refund approval is available only for a post-closure payment case."
            )
        if manager_finance_flow:
            workflow = get_case_review_workflow(case)
            next_roles = workflow.get("next_role") or []
            if isinstance(next_roles, str):
                next_roles = [next_roles]
            reason_codes = {
                code.upper() for code in get_case_reason_codes(case)
            }
            if (
                "FINANCE_APPROVER" not in next_roles
                or is_duplicate_posting_case(case)
                or "PAYMENT_AFTER_LOAN_CLOSURE" in reason_codes
            ):
                raise ValueError(
                    "This case requires its exception-specific Finance workflow."
                )

        approver = request.approver_name.strip()
        prior_reviewers = {
            str(case.get("operations_reviewer") or "").casefold(),
            str(manager_review.get("manager_name") or "").casefold(),
        }
        if approver.casefold() in prior_reviewers:
            raise ValueError(
                "Finance Approver must be different from prior Operations decision-makers."
            )

        if request.decision == FinanceDecision.APPROVE:
            if refund_flow:
                recommended_amount = operations_review.get("recommended_amount")
                recommended_currency = operations_review.get("currency")

                if not request.approved_amount or not request.currency:
                    raise ValueError(
                        "Approved amount and currency are required."
                    )

                try:
                    approved = Decimal(request.approved_amount)
                    recommended = Decimal(recommended_amount)
                except (InvalidOperation, TypeError):
                    raise ValueError("Approved and recommended amounts must be valid numbers.")

                if not approved.is_finite() or approved <= 0:
                    raise ValueError("Approved amount must be greater than zero.")

                if approved != recommended:
                    raise ValueError(
                        "Approved amount must match the Operations recommended amount."
                    )

                if request.currency.upper() != str(recommended_currency).upper():
                    raise ValueError(
                        "Approved currency must match the Operations recommended currency."
                    )

                new_status = CaseStatus.PENDING_VERIFICATION
            else:
                new_status = CaseStatus.PENDING_VERIFICATION
            approval_status = "APPROVED_NOT_EXECUTED"

        elif request.decision == FinanceDecision.REJECT:
            new_status = (
                CaseStatus.REJECTED
                if refund_flow
                else CaseStatus.UNDER_REVIEW
            )
            approval_status = "REJECTED"

        else:
            new_status = CaseStatus.WAITING_FOR_INFORMATION
            approval_status = "REQUEST_INFORMATION"

        approval_data = {
            "approver_name": approver,
            "decision": request.decision.value,
            "comments": request.comments,
            "approved_amount": request.approved_amount,
            "currency": request.currency,
            "approval_status": approval_status,
            "approved_at": now(),
        }

        case["finance_approval"] = approval_data
        case["finance_approval_status"] = approval_status
        case["finance_approver"] = approver
        case["case_status"] = new_status.value
        if refund_flow and request.decision == FinanceDecision.APPROVE:
            case["refund_execution_status"] = "APPROVED_NOT_EXECUTED"
        case["assigned_role"] = (
            "OPERATIONS_REVIEWER"
            if new_status in {
                CaseStatus.UNDER_REVIEW,
                CaseStatus.WAITING_FOR_INFORMATION,
                CaseStatus.PENDING_VERIFICATION,
            }
            else "FINANCE_APPROVER"
        )
        case["assigned_to"] = None
        case["updated_at"] = now()

        write_json(CASES_FILE, cases)

        add_audit_event(
            case_id,
            "FINANCE_APPROVAL_SUBMITTED",
            approver,
            {
                **approval_data,
                "new_case_status": new_status.value,
                "financial_action_performed": False,
            },
        )

        return case

    return None


def get_audit_history(case_id):
    return [
        record
        for record in read_json(AUDIT_FILE)
        if record["case_id"] == case_id
    ]