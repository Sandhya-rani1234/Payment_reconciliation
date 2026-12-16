
from decimal import Decimal, InvalidOperation

from app.data.loaders.excel_loader import load_workbook
from app.schemas.base import parse_date


FILES = {
    "lms_postings": "LMS_Postings.csv",
    "external_payments": "External_Payments_latest.csv",
    "loan_details": "Loan_data.xlsx",
}


def normalize(value):
    """Normalize identifiers, statuses, and currency values."""
    if value is None:
        return ""

    return str(value).strip().upper()


def to_decimal(value):
    """Convert financial values to Decimal safely."""
    if value is None or str(value).strip() == "":
        return None

    try:
        return Decimal(str(value).strip())
    except InvalidOperation:
        return None


def is_late_payment(value):
    """Interpret the source late-payment indicator."""
    if value is None:
        return None

    value = str(value).strip().lower()

    if value in ("10", "yes", "true"):
        return True

    if value in ("0", "no", "false"):
        return False

    return None


def reconciliation_key(record):
    return (
        normalize(record.get("transaction_id")),
        normalize(record.get("loan_id")),
        normalize(record.get("customer_id")),
    )


def reconcile_payments(
    external_df,
    lms_df,
    loan_df,
):
    """
    Reconcile external payments against LMS postings.

    One result is produced for each external payment.
    LMS postings without a corresponding external payment
    are also reported.
    """

    # Build lookup dictionaries.
    external_groups = {}
    lms_groups = {}
    loan_lookup = {}

    for _, row in external_df.iterrows():
        record = row.to_dict()
        key = reconciliation_key(record)
        external_groups.setdefault(key, []).append(record)

    for _, row in lms_df.iterrows():
        record = row.to_dict()
        key = reconciliation_key(record)
        lms_groups.setdefault(key, []).append(record)

    for _, row in loan_df.iterrows():
        record = row.to_dict()

        key = (
            normalize(record.get("Loan Id")),
            normalize(record.get("Customer Id")),
        )

        loan_lookup.setdefault(key, []).append(record)

    results = []
    processed_lms_keys = set()

    # Process every external payment.
    for key, external_records in external_groups.items():

        transaction_id, loan_id, customer_id = key

        if len(external_records) > 1:
            results.append({
                "transaction_id": transaction_id,
                "loan_id": loan_id,
                "customer_id": customer_id,
                "status": "DUPLICATE_EXTERNAL_PAYMENT",
                "reason": "Multiple external payment records have the same matching key.",
            })
            continue

        external = external_records[0]
        lms_records = lms_groups.get(key, [])

        if len(lms_records) > 1:
            processed_lms_keys.add(key)

            results.append({
                "transaction_id": transaction_id,
                "loan_id": loan_id,
                "customer_id": customer_id,
                "status": "DUPLICATE_LMS_POSTING",
                "reason": "Multiple LMS postings have the same matching key.",
            })
            continue

        if not lms_records:
            results.append({
                "transaction_id": transaction_id,
                "loan_id": loan_id,
                "customer_id": customer_id,
                "status": "MISSING_LMS_POSTING",
                "reason": "External payment has no matching LMS posting.",
                "external_amount": str(to_decimal(external.get("amount"))),
                "external_status": normalize(
                    external.get("payment_status")
                ),
                "late_payment": is_late_payment(
                    external.get("penalty")
                ),
            })
            continue

        lms = lms_records[0]
        processed_lms_keys.add(key)

        # Check whether the loan exists.
        loan_records = loan_lookup.get(
            (loan_id, customer_id), []
        )

        if not loan_records:
            results.append({
                "transaction_id": transaction_id,
                "loan_id": loan_id,
                "customer_id": customer_id,
                "status": "LOAN_NOT_FOUND",
                "reason": "No loan record matches the loan ID and customer ID.",
            })
            continue

        if len(loan_records) > 1:
            results.append({
                "transaction_id": transaction_id,
                "loan_id": loan_id,
                "customer_id": customer_id,
                "status": "DUPLICATE_LOAN_RECORD",
                "reason": "Multiple loan records match the loan ID and customer ID.",
            })
            continue

        # Compare payment amounts.
        external_amount = to_decimal(external.get("amount"))
        lms_amount = to_decimal(lms.get("amount"))

        if external_amount is None or lms_amount is None:
            results.append({
                "transaction_id": transaction_id,
                "loan_id": loan_id,
                "customer_id": customer_id,
                "status": "INVALID_AMOUNT",
                "reason": "Payment amount is missing or invalid.",
            })
            continue

        if external_amount != lms_amount:
            results.append({
                "transaction_id": transaction_id,
                "loan_id": loan_id,
                "customer_id": customer_id,
                "status": "AMOUNT_MISMATCH",
                "reason": "External payment amount differs from LMS posting amount.",
                "external_amount": str(external_amount),
                "lms_amount": str(lms_amount),
            })
            continue

        # Compare currencies.
        external_currency = normalize(external.get("currency"))
        lms_currency = normalize(lms.get("currency"))

        if external_currency != lms_currency:
            results.append({
                "transaction_id": transaction_id,
                "loan_id": loan_id,
                "customer_id": customer_id,
                "status": "CURRENCY_MISMATCH",
                "reason": "External payment currency differs from LMS currency.",
                "external_currency": external_currency,
                "lms_currency": lms_currency,
            })
            continue

        # Check payment and posting statuses.
        payment_status = normalize(
            external.get("payment_status")
        )
        posting_status = normalize(
            lms.get("posting_status")
        )

        if payment_status != "SUCCESS":
            results.append({
                "transaction_id": transaction_id,
                "loan_id": loan_id,
                "customer_id": customer_id,
                "status": "PAYMENT_NOT_SUCCESSFUL",
                "reason": "External payment status is not SUCCESS.",
                "payment_status": payment_status,
            })
            continue

        if posting_status != "POSTED":
            results.append({
                "transaction_id": transaction_id,
                "loan_id": loan_id,
                "customer_id": customer_id,
                "status": "LMS_NOT_POSTED",
                "reason": "LMS posting status is not POSTED.",
                "posting_status": posting_status,
            })
            continue

        payment_date = parse_date(external.get("payment_date"))
        loan_status = normalize(loan_records[0].get("Loan Status"))
        loan_closing_date = parse_date(
            loan_records[0].get("Loan_Closing_Date")
        )

        if (
            loan_status == "CLOSED"
            and payment_date is not None
            and loan_closing_date is not None
            and payment_date > loan_closing_date
        ):
            results.append({
                "transaction_id": transaction_id,
                "loan_id": loan_id,
                "customer_id": customer_id,
                "status": "PAYMENT_AFTER_LOAN_CLOSURE",
                "reason": "Payment date is after the loan closing date.",
                "payment_date": payment_date.isoformat(),
                "loan_closing_date": loan_closing_date.isoformat(),
            })
            continue

        # Payment and LMS posting match.
        results.append({
            "transaction_id": transaction_id,
            "loan_id": loan_id,
            "customer_id": customer_id,
            "status": "MATCHED",
            "reason": "External payment and LMS posting match.",
            "amount": str(external_amount),
            "currency": external_currency,
            "late_payment": is_late_payment(
                external.get("penalty")
            ),
        })

    # Find LMS postings without a corresponding external payment.
    for key, lms_records in lms_groups.items():

        if key in external_groups:
            continue

        for lms in lms_records:
            results.append({
                "transaction_id": normalize(
                    lms.get("transaction_id")
                ),
                "loan_id": normalize(lms.get("loan_id")),
                "customer_id": normalize(lms.get("customer_id")),
                "status": "MISSING_EXTERNAL_PAYMENT",
                "reason": "LMS posting has no matching external payment.",
                "lms_amount": str(to_decimal(lms.get("amount"))),
            })

    return results


def run_reconciliation():
    """Load source files and execute reconciliation."""

    lms_df = load_workbook(FILES["lms_postings"])
    external_df = load_workbook(FILES["external_payments"])
    loan_df = load_workbook(FILES["loan_details"])

    return reconcile_payments(
        external_df=external_df,
        lms_df=lms_df,
        loan_df=loan_df,
    )
