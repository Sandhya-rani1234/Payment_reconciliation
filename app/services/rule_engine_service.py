
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any

from app.schemas.run_state import RuleEvaluation


RULES_VERSION = "1.1"


def make_evaluation(
    rule_id: str,
    result: str,
    rationale_code: str,
    evidence_refs: list[str],
) -> RuleEvaluation:
    return RuleEvaluation(
        rule_id=rule_id,
        rule_version=RULES_VERSION,
        result=result,
        rationale_code=rationale_code,
        evidence_refs=evidence_refs,
    )


def safe_decimal(value: Any) -> Decimal | None:
    if value is None:
        return None

    try:
        amount = Decimal(str(value))

        if not amount.is_finite():
            return None

        return amount

    except (InvalidOperation, TypeError, ValueError):
        return None


def safe_datetime(value: Any) -> datetime | None:
    """Parse canonical ISO dates and normalize timezone-aware values to UTC."""
    if value is None or str(value).strip() == "":
        return None

    try:
        parsed = value if isinstance(value, datetime) else datetime.fromisoformat(
            str(value).strip().replace("Z", "+00:00")
        )
        if parsed.tzinfo is not None:
            return parsed.astimezone(timezone.utc).replace(tzinfo=None)
        return parsed
    except (TypeError, ValueError):
        return None


def evaluate_reconciliation_rules(
    canonical: dict[str, Any],
    comparison: dict[str, Any],
) -> list[RuleEvaluation]:

    evaluations: list[RuleEvaluation] = []

    payments = canonical.get("external_payments", [])
    postings = canonical.get("lms_postings", [])
    loan = canonical.get("loan")

    payment_refs = [
        f"EXT:{payment.get('transaction_id', 'UNKNOWN')}"
        for payment in payments
    ]

    posting_refs = [
        f"LMS:{posting.get('lms_posting_id', 'UNKNOWN')}"
        for posting in postings
    ]

    loan_refs = (
        [f"LOAN:{loan.get('loan_id', 'UNKNOWN')}"]
        if loan else []
    )

    # RULE 001: Exactly one external payment must be available.
    if len(payments) == 1:
        result = "PASS"
        rationale = "ONE_EXTERNAL_PAYMENT_FOUND"
    elif len(payments) == 0:
        result = "UNKNOWN"
        rationale = "EXTERNAL_PAYMENT_NOT_FOUND"
    else:
        result = "FAIL"
        rationale = "MULTIPLE_EXTERNAL_PAYMENTS_FOUND"

    evaluations.append(
        make_evaluation(
            "RECON-001",
            result,
            rationale,
            payment_refs,
        )
    )

    # RULE 002: Loan evidence must be available.
    if loan is None:
        result = "UNKNOWN"
        rationale = "LOAN_EVIDENCE_MISSING"
    else:
        result = "PASS"
        rationale = "LOAN_EVIDENCE_AVAILABLE"

    evaluations.append(
        make_evaluation(
            "RECON-002",
            result,
            rationale,
            loan_refs,
    )
    )

    # RULE 003: External payment must have SUCCESS status.
    if len(payments) != 1:
        result = "UNKNOWN"
        rationale = "PAYMENT_STATUS_CANNOT_BE_VERIFIED"
    elif payments[0].get("payment_status") == "SUCCESS":
        result = "PASS"
        rationale = "PAYMENT_SUCCESSFUL"
    elif not payments[0].get("payment_status"):
        result = "UNKNOWN"
        rationale = "PAYMENT_STATUS_MISSING"
    else:
        result = "FAIL"
        rationale = "PAYMENT_NOT_SUCCESSFUL"

    evaluations.append(
        make_evaluation(
            "RECON-003",
            result,
            rationale,
            payment_refs,
        )
    )

    # RULE 004: Exactly one LMS posting must exist.
    if len(postings) == 1:
        result = "PASS"
        rationale = "ONE_LMS_POSTING_FOUND"
    elif len(postings) == 0:
        result = "UNKNOWN"
        rationale = "LMS_POSTING_NOT_FOUND"
    else:
        result = "FAIL"
        rationale = "DUPLICATE_LMS_POSTINGS_FOUND"

    evaluations.append(
        make_evaluation(
            "RECON-004",
            result,
            rationale,
            posting_refs,
        )
    )

    # RULE 005: The LMS posting must have POSTED status.
    if not postings:
        result = "UNKNOWN"
        rationale = "LMS_POSTING_STATUS_UNAVAILABLE"
    elif any(not p.get("posting_status") for p in postings):
        result = "UNKNOWN"
        rationale = "LMS_POSTING_STATUS_MISSING"
    elif all(p.get("posting_status") == "POSTED" for p in postings):
        result = "PASS"
        rationale = "ALL_LMS_POSTINGS_POSTED"
    else:
        result = "FAIL"
        rationale = "LMS_POSTING_NOT_POSTED"

    evaluations.append(
        make_evaluation(
            "RECON-005",
            result,
            rationale,
            posting_refs,
        )
    )

    # RULE 006: Payment and LMS amounts must agree.
    if len(payments) != 1 or len(postings) != 1:
        result = "UNKNOWN"
        rationale = "AMOUNT_COMPARISON_REQUIRES_ONE_PAYMENT_AND_ONE_POSTING"
    else:
        payment_amount = safe_decimal(payments[0].get("amount"))
        posting_amount = safe_decimal(postings[0].get("amount"))

        if payment_amount is None or posting_amount is None:
            result = "UNKNOWN"
            rationale = "AMOUNT_EVIDENCE_INVALID_OR_MISSING"
        elif payment_amount == posting_amount:
            result = "PASS"
            rationale = "PAYMENT_AND_POSTING_AMOUNTS_MATCH"
        else:
            result = "FAIL"
            rationale = "PAYMENT_AND_POSTING_AMOUNTS_DIFFER"

    evaluations.append(
        make_evaluation(
            "RECON-006",
            result,
            rationale,
            payment_refs + posting_refs,
        )
    )

    # RULE 007: Payment and LMS currencies must agree.
    if len(payments) != 1 or len(postings) != 1:
        result = "UNKNOWN"
        rationale = "CURRENCY_COMPARISON_REQUIRES_ONE_PAYMENT_AND_ONE_POSTING"
    else:
        payment_currency = payments[0].get("currency")
        posting_currency = postings[0].get("currency")

        if not payment_currency or not posting_currency:
            result = "UNKNOWN"
            rationale = "CURRENCY_EVIDENCE_MISSING"
        elif payment_currency == posting_currency:
            result = "PASS"
            rationale = "PAYMENT_AND_POSTING_CURRENCIES_MATCH"
        else:
            result = "FAIL"
            rationale = "PAYMENT_AND_POSTING_CURRENCIES_DIFFER"

    evaluations.append(
        make_evaluation(
            "RECON-007",
            result,
            rationale,
            payment_refs + posting_refs,
        )
    )

    # RULE 008: Payment and loan identifiers must agree.
    if len(payments) != 1 or loan is None:
        result = "UNKNOWN"
        rationale = "LOAN_IDENTITY_COMPARISON_EVIDENCE_MISSING"
    elif (
        payments[0].get("loan_id") == loan.get("loan_id")
        and payments[0].get("customer_id") == loan.get("customer_id")
    ):
        result = "PASS"
        rationale = "PAYMENT_AND_LOAN_IDENTIFIERS_MATCH"
    else:
        result = "FAIL"
        rationale = "PAYMENT_AND_LOAN_IDENTIFIERS_DIFFER"

    evaluations.append(
        make_evaluation(
            "RECON-008",
            result,
            rationale,
            payment_refs + loan_refs,
        )
    )

    # RULE 009: A payment received after a confirmed loan closure is a
    # dedicated business exception. Do not infer closure from a date alone:
    # Loan Master must explicitly report CLOSED. Missing dates are UNKNOWN.
    if loan is None:
        result = "UNKNOWN"
        rationale = "LOAN_CLOSURE_EVIDENCE_MISSING"
    else:
        loan_status = str(loan.get("loan_status") or "").strip().upper()
        closing_date = safe_datetime(loan.get("loan_closing_date"))
        payment_dates = [
            safe_datetime(payment.get("payment_date"))
            for payment in payments
        ]

        if loan_status != "CLOSED":
            result = "PASS"
            rationale = "LOAN_NOT_CONFIRMED_CLOSED"
        elif len(payments) != 1 or closing_date is None or payment_dates[0] is None:
            result = "UNKNOWN"
            rationale = "POST_CLOSURE_DATE_EVIDENCE_INCOMPLETE"
        elif payment_dates[0] > closing_date:
            result = "FAIL"
            rationale = "PAYMENT_AFTER_LOAN_CLOSURE"
        else:
            result = "PASS"
            rationale = "PAYMENT_ON_OR_BEFORE_LOAN_CLOSURE"

    evaluations.append(
        make_evaluation(
            "RECON-009",
            result,
            rationale,
            payment_refs + loan_refs,
        )
    )

    return evaluations
