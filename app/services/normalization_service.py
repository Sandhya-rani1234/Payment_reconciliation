
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from app.schemas.canonical import (
    CanonicalEvidence,
    CanonicalLMSPosting,
    CanonicalLoan,
    CanonicalPayment,
)


def normalize_text(value: Any, field_name: str) -> str:
    if value is None or str(value).strip() == "":
        raise ValueError(f"Missing required field: {field_name}")

    return str(value).strip().upper()


def normalize_optional_text(value: Any) -> str | None:
    if value is None or str(value).strip() == "":
        return None

    return str(value).strip()


def normalize_decimal(value: Any, field_name: str) -> Decimal | None:
    if value is None or str(value).strip() == "":
        return None

    try:
        result = Decimal(str(value).strip())

        if not result.is_finite():
            raise ValueError(f"{field_name} must be a finite number")

        return result

    except (InvalidOperation, ValueError) as exc:
        raise ValueError(
            f"Invalid decimal value for {field_name}: {value}"
        ) from exc


def normalize_required_decimal(value: Any, field_name: str) -> Decimal:
    result = normalize_decimal(value, field_name)

    if result is None:
        raise ValueError(f"Missing required amount: {field_name}")

    return result


def normalize_datetime(value: Any) -> datetime | None:
    if value is None or str(value).strip() == "":
        return None

    if isinstance(value, datetime):
        return value

    if isinstance(value, date):
        return datetime.combine(value, datetime.min.time())

    try:
        return datetime.fromisoformat(str(value).strip())
    except ValueError as exc:
        raise ValueError(f"Invalid date/datetime value: {value}") from exc


def normalize_optional_int(value: Any, field_name: str) -> int | None:
    if value is None or str(value).strip() == "":
        return None

    try:
        decimal_value = Decimal(str(value).strip())

        if not decimal_value.is_finite():
            raise ValueError

        if decimal_value != decimal_value.to_integral_value():
            raise ValueError

        return int(decimal_value)

    except (InvalidOperation, ValueError) as exc:
        raise ValueError(
            f"Invalid integer value for {field_name}: {value}"
        ) from exc


def normalize_late_payment(value: Any) -> bool | None:
    if value is None or str(value).strip() == "":
        return None

    normalized = str(value).strip().lower()

    if normalized in {"yes", "true", "1", "10"}:
        return True

    if normalized in {"no", "false", "0"}:
        return False

    return None


def normalize_external_payment(row: dict[str, Any]) -> CanonicalPayment:
    return CanonicalPayment(
        transaction_id=normalize_text(
            row.get("transaction_id"), "transaction_id"
        ),
        loan_id=normalize_text(row.get("loan_id"), "loan_id"),
        customer_id=normalize_text(row.get("customer_id"), "customer_id"),
        amount=normalize_required_decimal(row.get("amount"), "payment amount"),
        currency=normalize_text(row.get("currency"), "currency"),
        payment_status=normalize_text(
            row.get("payment_status"), "payment_status"
        ),
        payment_date=normalize_datetime(row.get("payment_date")),
        payment_method=normalize_optional_text(row.get("payment_method")),
        late_payment=normalize_late_payment(row.get("penalty")),
    )


def normalize_lms_posting(row: dict[str, Any]) -> CanonicalLMSPosting:
    return CanonicalLMSPosting(
        lms_posting_id=normalize_text(
            row.get("lms_posting_id"), "lms_posting_id"
        ),
        transaction_id=normalize_text(
            row.get("transaction_id"), "transaction_id"
        ),
        loan_id=normalize_text(row.get("loan_id"), "loan_id"),
        customer_id=normalize_text(row.get("customer_id"), "customer_id"),
        amount=normalize_required_decimal(row.get("amount"), "LMS amount"),
        currency=normalize_text(row.get("currency"), "currency"),
        posting_status=normalize_text(
            row.get("posting_status"), "posting_status"
        ),
        posting_date=normalize_datetime(row.get("posting_date")),
        late_payment=normalize_late_payment(row.get("penalty")),
    )


def normalize_loan(row: dict[str, Any]) -> CanonicalLoan:
    return CanonicalLoan(
        loan_id=normalize_text(row.get("Loan Id"), "Loan Id"),
        customer_id=normalize_text(
            row.get("Customer Id"), "Customer Id"
        ),
        loan_status=normalize_text(
            row.get("Loan Status"), "Loan Status"
        ),
        loan_date=normalize_datetime(row.get("Loan_date")),
        loan_closing_date=normalize_datetime(
            row.get("Loan_Closing_Date")
        ),
        due_date=normalize_datetime(row.get("Due_Date")),
        emi_amount=normalize_decimal(row.get("EMI_Amount"), "EMI_Amount"),
        outstanding_amount=normalize_decimal(
            row.get("Outstanding Amount"), "Outstanding Amount"
        ),
        total_amount=normalize_decimal(
            row.get("Total_amount"), "Total_amount"
        ),
        penalty_amount=normalize_decimal(
            row.get("if_Penalty"), "if_Penalty"
        ),
        loan_currency=normalize_optional_text(
            row.get("Loan_currency")
        ),
        emi_pending=normalize_optional_int(
            row.get("EMI_pending"), "EMI_pending"
        ),
        tenure_months=normalize_optional_int(
            row.get("Tenure(in month)"), "Tenure(in month)"
        ),
    )


def normalize_evidence(
    ext_raw: dict[str, Any] | None,
    lms_raw: list[dict[str, Any]],
    loan_raw: dict[str, Any] | None,
) -> CanonicalEvidence:

    external_records = (ext_raw or {}).get("records", [])

    external_payments = [
        normalize_external_payment(row)
        for row in external_records
    ]

    lms_postings = [
        normalize_lms_posting(row)
        for row in lms_raw
    ]

    loan = normalize_loan(loan_raw) if loan_raw else None

    return CanonicalEvidence(
        external_payments=external_payments,
        lms_postings=lms_postings,
        loan=loan,
    )
