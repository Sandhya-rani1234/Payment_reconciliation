
from decimal import Decimal, InvalidOperation
from typing import Any


def to_decimal(value: Any, field_name: str) -> Decimal:
    try:
        result = Decimal(str(value))

        if not result.is_finite():
            raise ValueError(f"{field_name} must be finite")

        return result

    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError(
            f"Invalid decimal value for {field_name}: {value}"
        ) from exc


def compare_canonical_evidence(
    canonical: dict[str, Any],
) -> dict[str, Any]:

    external_payments = canonical.get("external_payments", [])
    lms_postings = canonical.get("lms_postings", [])
    loan = canonical.get("loan")

    reason_codes: list[str] = []
    details: list[dict[str, Any]] = []

    # 1. Validate external payment evidence
    if len(external_payments) == 0:
        reason_codes.append("MISSING_EXTERNAL_PAYMENT")

    elif len(external_payments) > 1:
        reason_codes.append("DUPLICATE_EXTERNAL_PAYMENT")

    # 2. Validate loan evidence
    if loan is None:
        reason_codes.append("LOAN_NOT_FOUND")

    # 3. Validate LMS posting evidence
    if len(lms_postings) == 0:
        reason_codes.append("MISSING_LMS_POSTING")

    elif len(lms_postings) > 1:
        reason_codes.append("DUPLICATE_LMS_POSTING")

    # Compare only when exactly one external payment exists.
    if len(external_payments) == 1:
        payment = external_payments[0]

        if payment.get("payment_status") != "SUCCESS":
            reason_codes.append("PAYMENT_NOT_SUCCESSFUL")

        for posting in lms_postings:

            posting_id = posting.get("lms_posting_id")

            if posting.get("posting_status") != "POSTED":
                reason_codes.append("LMS_NOT_POSTED")

            if payment.get("transaction_id") != posting.get("transaction_id"):
                reason_codes.append("TRANSACTION_ID_MISMATCH")

            if payment.get("loan_id") != posting.get("loan_id"):
                reason_codes.append("LOAN_ID_MISMATCH")

            if payment.get("customer_id") != posting.get("customer_id"):
                reason_codes.append("CUSTOMER_ID_MISMATCH")

            if payment.get("currency") != posting.get("currency"):
                reason_codes.append("CURRENCY_MISMATCH")

            payment_amount = to_decimal(
                payment.get("amount"), "payment amount"
            )

            posting_amount = to_decimal(
                posting.get("amount"), "posting amount"
            )

            if payment_amount != posting_amount:
                reason_codes.append("AMOUNT_MISMATCH")

            details.append({
                "lms_posting_id": posting_id,
                "payment_amount": str(payment_amount),
                "posting_amount": str(posting_amount),
                "amount_match": payment_amount == posting_amount,
                "currency_match": (
                    payment.get("currency") == posting.get("currency")
                ),
                "posting_status": posting.get("posting_status"),
            })

    # 4. Verify loan identifiers against the request evidence
    if loan is not None and external_payments:
        payment = external_payments[0]

        if loan.get("loan_id") != payment.get("loan_id"):
            reason_codes.append("LOAN_ID_MISMATCH")

        if loan.get("customer_id") != payment.get("customer_id"):
            reason_codes.append("CUSTOMER_ID_MISMATCH")

    # Remove repeated reason codes while preserving their order.
    reason_codes = list(dict.fromkeys(reason_codes))

    # 5. Determine matching-stage status
    manual_review_codes = {
        "MISSING_EXTERNAL_PAYMENT",
        "DUPLICATE_EXTERNAL_PAYMENT",
        "LOAN_NOT_FOUND",
    }

    if any(code in manual_review_codes for code in reason_codes):
        match_status = "MANUAL_REVIEW"

    elif reason_codes:
        match_status = "EXCEPTION"

    else:
        match_status = "MATCHED"

    return {
        "match_status": match_status,
        "reason_codes": reason_codes,
        "external_payment_count": len(external_payments),
        "lms_posting_count": len(lms_postings),
        "loan_available": loan is not None,
        "posting_comparisons": details,
    }
