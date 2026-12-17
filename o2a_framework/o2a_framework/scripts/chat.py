"""Plain-language descriptions used by the reconciliation console."""
from __future__ import annotations

STATUS_LABELS = {
    "COMPLETED": "Completed",
    "REVIEW_REQUIRED": "Waiting for review",
    "EXCEPTION": "Needs investigation",
    "WAITING_FOR_EVENT": "Waiting for a provider update",
    "WAITING_FOR_DOCUMENT": "Waiting for a document",
    "TECHNICAL_ERROR": "Paused because of a technical issue",
}

STAGE_LABELS = {
    "ops_review": "Operations review",
    "finance_approval": "Finance approval",
    "assess": "Evidence and policy checks",
    "execute_refund": "Refund processing",
    "settle_and_verify": "Refund verification",
}

REASON_LABELS = {
    "ALL_FIELDS_MATCH": "The payment and LMS records match.",
    "AMOUNT_MISMATCH": "The payment amount differs from the LMS posting.",
    "CURRENCY_MISMATCH": "The payment currency differs from the LMS posting.",
    "LOAN_ID_MISMATCH": "The loan IDs differ between the payment and LMS records.",
    "WRONG_CURRENCY": "The payment and LMS currencies do not match.",
    "PAYMENT_NOT_SUCCESSFUL": "The provider has not marked the payment as successful.",
    "PENDING_PAYMENT_STATUS": "The provider has not confirmed the payment as successful.",
    "PAYMENT_AFTER_LOAN_CLOSURE": "The payment arrived after the loan was closed.",
    "PAID_AFTER_LOAN_CLOSURE_REFUND_ELIGIBLE":
        "The payment arrived after closure and passed the refund eligibility checks.",
    "PAID_BEFORE_CLOSURE": "The payment arrived before the loan closed.",
    "SETTLEMENT_UNCONFIRMED":
        "The provider has not confirmed settlement, so a refund cannot be recommended yet.",
    "SETTLEMENT_AMOUNT_MISMATCH": "The settled amount does not match the payment amount.",
    "LMS_POSTING_MISMATCH": "The LMS posting does not fully match the payment.",
    "FUNDS_NOT_IN_SUSPENSE": "The full payment amount is not held in the required suspense account.",
    "DUPLICATE_REFUND_PREVENTED": "A refund already exists, so another refund is blocked.",
    "MISSING_LMS_POSTING": "No matching LMS posting was found.",
    "DUPLICATE_LMS_POSTINGS_FOUND": "More than one LMS posting was found for this transaction.",
}

OWNER_LABELS = {
    "ops_reviewer": "Operations reviewer",
    "finance_approver": "Finance approver",
    "reconciliation_team": "Reconciliation team",
    "loan_servicing": "Loan servicing",
    "platform_support": "Platform support",
    "finance_ops": "Finance operations",
}


def describe_status(status: str) -> str:
    return STATUS_LABELS.get(status, status.replace("_", " ").capitalize())


def describe_stage(result) -> str:
    pending_gate = result.pending_gate or {}
    gate = pending_gate.get("gate")
    if gate:
        return STAGE_LABELS.get(gate, gate.replace("_", " ").capitalize())
    if result.status == "WAITING_FOR_EVENT":
        return "Provider refund settlement"
    if result.status == "WAITING_FOR_DOCUMENT":
        return "Closure document review"
    if result.status == "COMPLETED":
        return "Finished"
    if result.status == "EXCEPTION":
        return "Exception handling"
    for entry in reversed(result.execution_history):
        stage = STAGE_LABELS.get(entry.get("node"))
        if stage:
            return stage
    return "Not started"


def describe_transaction(result) -> str:
    status = describe_status(result.status)
    stage = describe_stage(result)
    parts = [f"{result.case_key} — Status: {status} ({result.status}). Stage: {stage}."]

    reason = result.reason_code
    if reason:
        explanation = REASON_LABELS.get(reason, reason.replace("_", " ").capitalize())
        parts.append(explanation)

    canonical = result.canonical
    if canonical.get("amount") is not None:
        parts.append(
            f"Amount: {canonical.get('currency') or 'Currency unknown'} {canonical['amount']}."
        )
    if canonical.get("settlement_status"):
        parts.append(f"Settlement: {canonical['settlement_status'].replace('_', ' ').lower()}.")
    if canonical.get("loan_id") and canonical.get("loan_status"):
        parts.append(f"Loan {canonical['loan_id']} is {canonical['loan_status'].lower()}.")

    if result.next_action:
        owner = OWNER_LABELS.get(
            result.next_action.owner,
            result.next_action.owner.replace("_", " "),
        )
        parts.append(f"Next: {owner} should {result.next_action.instructions}")

    return " ".join(parts)
