
from pathlib import Path

import pandas as pd


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = PROJECT_ROOT / "app" / "data" / "excel"

EXTERNAL_FILE = DATA_DIR / "External_Payments_latest.csv"
LMS_FILE = DATA_DIR / "LMS_Postings.csv"
LOAN_FILE = DATA_DIR / "Loan_data.xlsx"


def normalize_key(value):
    if value is None or pd.isna(value):
        return ""
    return str(value).strip().upper()


def clean_records(records):
    cleaned = []

    for record in records:
        row = {}

        for key, value in record.items():
            if pd.isna(value):
                row[key] = None
            elif hasattr(value, "isoformat"):
                row[key] = value.isoformat()
            else:
                row[key] = value

        cleaned.append(row)

    return cleaned


def record_match_reasons(record, transaction_id, loan_id, customer_id):
    """Return every supplied identifier that matches a record."""

    reasons = []

    if (
        transaction_id
        and normalize_key(record.get("transaction_id")) == transaction_id
    ):
        reasons.append("TRANSACTION_ID")

    if (
        loan_id
        and normalize_key(record.get("loan_id")) == loan_id
    ):
        reasons.append("LOAN_ID")

    if (
        customer_id
        and normalize_key(record.get("customer_id")) == customer_id
    ):
        reasons.append("CUSTOMER_ID")

    return reasons


def has_required_fields(record, required_fields):
    return all(
        normalize_key(record.get(field))
        for field in required_fields
    )


def retrieve_evidence(transaction_id=None, loan_id=None, customer_id=None):
    """
    Retrieve candidate records using OR-based identifier matching.

    Complete records are provided for canonical normalization.
    All candidate records are preserved separately for investigation.
    """

    for file_path in (EXTERNAL_FILE, LMS_FILE, LOAN_FILE):
        if not file_path.exists():
            raise FileNotFoundError(
                f"Source file not found: {file_path}"
            )

    tx_key = normalize_key(transaction_id)
    loan_key = normalize_key(loan_id)
    customer_key = normalize_key(customer_id)

    if not any((tx_key, loan_key, customer_key)):
        raise ValueError(
            "At least one identifier is required for evidence retrieval."
        )

    external_df = pd.read_csv(EXTERNAL_FILE, dtype=object)
    lms_df = pd.read_csv(LMS_FILE, dtype=object)
    loan_df = pd.read_excel(LOAN_FILE, dtype=object)

    # --------------------------------------------------
    # 1. External payment candidates
    # --------------------------------------------------

    external_candidates = []

    for record in external_df.to_dict(orient="records"):
        reasons = record_match_reasons(
            record, tx_key, loan_key, customer_key
        )

        if reasons:
            external_candidates.append({
                "record": record,
                "matched_identifiers": reasons,
            })

    # --------------------------------------------------
    # 2. LMS posting candidates
    # --------------------------------------------------

    lms_candidates = []

    for record in lms_df.to_dict(orient="records"):
        reasons = record_match_reasons(
            record, tx_key, loan_key, customer_key
        )

        if reasons:
            lms_candidates.append({
                "record": record,
                "matched_identifiers": reasons,
            })

    # --------------------------------------------------
    # 3. Loan candidates
    # --------------------------------------------------

    loan_candidates = []

    for record in loan_df.to_dict(orient="records"):
        record_loan_id = normalize_key(record.get("Loan Id"))
        record_customer_id = normalize_key(
            record.get("Customer Id")
        )

        reasons = []

        if loan_key and record_loan_id == loan_key:
            reasons.append("LOAN_ID")

        if customer_key and record_customer_id == customer_key:
            reasons.append("CUSTOMER_ID")

        if reasons:
            loan_candidates.append({
                "record": record,
                "matched_identifiers": reasons,
            })

    # --------------------------------------------------
    # 4. Separate complete records from incomplete ones
    # --------------------------------------------------

    external_required = [
        "transaction_id",
        "loan_id",
        "customer_id",
        "amount",
        "currency",
        "payment_status",
    ]

    lms_required = [
        "lms_posting_id",
        "transaction_id",
        "loan_id",
        "customer_id",
        "amount",
        "currency",
        "posting_status",
    ]

    complete_external = [
        item["record"]
        for item in external_candidates
        if has_required_fields(item["record"], external_required)
    ]

    complete_lms = [
        item["record"]
        for item in lms_candidates
        if has_required_fields(item["record"], lms_required)
    ]

    # --------------------------------------------------
    # 5. Select loan only when unambiguous
    # --------------------------------------------------

    loan_raw = None

    if len(loan_candidates) == 1:
        loan_raw = clean_records([
            loan_candidates[0]["record"]
        ])[0]

    # --------------------------------------------------
    # 6. Return canonical inputs and raw candidate evidence
    # --------------------------------------------------

    return {
        "ext_raw": {
            "records": clean_records(complete_external),
            "record_count": len(complete_external),
        },

        "lms_raw": clean_records(complete_lms),

        "loan_raw": loan_raw,

        "loan_record_count": len(loan_candidates),

        "candidate_evidence": {
            "external_payments": [
                {
                    "record": clean_records([item["record"]])[0],
                    "matched_identifiers": item["matched_identifiers"],
                }
                for item in external_candidates
            ],

            "lms_postings": [
                {
                    "record": clean_records([item["record"]])[0],
                    "matched_identifiers": item["matched_identifiers"],
                }
                for item in lms_candidates
            ],

            "loan_records": [
                {
                    "record": clean_records([item["record"]])[0],
                    "matched_identifiers": item["matched_identifiers"],
                }
                for item in loan_candidates
            ],
        },

        "evidence_metadata": {
            "retrieval_strategy": "OR_IDENTIFIER_MATCH",
            "requested_identifiers": {
                "transaction_id": tx_key or None,
                "loan_id": loan_key or None,
                "customer_id": customer_key or None,
            },
            "external_candidate_count": len(external_candidates),
            "external_complete_count": len(complete_external),
            "lms_candidate_count": len(lms_candidates),
            "lms_complete_count": len(complete_lms),
            "loan_candidate_count": len(loan_candidates),
            "loan_ambiguous": len(loan_candidates) > 1,
        },
    }
