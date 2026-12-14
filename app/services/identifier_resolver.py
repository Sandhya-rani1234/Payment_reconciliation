
from pathlib import Path

import pandas as pd


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = PROJECT_ROOT / "app" / "data" / "excel"

EXTERNAL_FILE = DATA_DIR / "External_Payments_latest.csv"
LMS_FILE = DATA_DIR / "LMS_Postings.csv"
LOAN_FILE = DATA_DIR / "Loan_data.xlsx"


def normalize(value):
    if value is None or pd.isna(value):
        return ""
    return str(value).strip().upper()


def resolve_identifiers(
    transaction_id=None,
    loan_id=None,
    customer_id=None,
):
    """Resolve transaction, loan and customer identifiers locally."""

    if not any([transaction_id, loan_id, customer_id]):
        return {
            "found": False,
            "clarification_required": True,
            "message": "Please provide a transaction ID, loan ID or customer ID.",
        }

    for path in [EXTERNAL_FILE, LMS_FILE, LOAN_FILE]:
        if not path.exists():
            raise FileNotFoundError(f"Source file not found: {path}")

    external = pd.read_csv(EXTERNAL_FILE, dtype=object)
    lms = pd.read_csv(LMS_FILE, dtype=object)
    loans = pd.read_excel(LOAN_FILE, dtype=object)

    # Build candidate identifiers from all available local sources.
    candidates = []

    for df, tx_col, loan_col, customer_col in [
        (external, "transaction_id", "loan_id", "customer_id"),
        (lms, "transaction_id", "loan_id", "customer_id"),
    ]:
        for _, row in df.iterrows():
            candidates.append({
                "transaction_id": normalize(row[tx_col]),
                "loan_id": normalize(row[loan_col]),
                "customer_id": normalize(row[customer_col]),
            })

    for _, row in loans.iterrows():
        loan = normalize(row["Loan Id"])
        customer = normalize(row["Customer Id"])

        candidates.append({
            "transaction_id": "",
            "loan_id": loan,
            "customer_id": customer,
        })

    # Filter candidates using every identifier supplied by the user.
    filtered = [
        item for item in candidates
        if (not transaction_id or item["transaction_id"] == normalize(transaction_id))
        and (not loan_id or item["loan_id"] == normalize(loan_id))
        and (not customer_id or item["customer_id"] == normalize(customer_id))
    ]

    # Resolve unique transaction/loan/customer combinations.
    combinations = {
        (
            item["transaction_id"],
            item["loan_id"],
            item["customer_id"],
        )
        for item in filtered
        if item["loan_id"] and item["customer_id"]
    }

    # If a loan/customer was supplied, resolve transactions from payment
    # and LMS records belonging to that combination.
    if not transaction_id and (loan_id or customer_id):
        combinations = {
            item for item in combinations if item[0]
        }

    if len(combinations) == 0:
        return {
            "found": False,
            "clarification_required": True,
            "message": "No matching transaction was found in the local files.",
        }

    if len(combinations) > 1:
        return {
            "found": False,
            "clarification_required": True,
            "message": "Multiple matching transactions were found. Please provide a transaction ID.",
            "candidates": [
                {
                    "transaction_id": tx,
                    "loan_id": loan,
                    "customer_id": customer,
                }
                for tx, loan, customer in sorted(combinations)
            ],
        }

    tx, loan, customer = next(iter(combinations))

    return {
        "found": True,
        "clarification_required": False,
        "transaction_id": tx,
        "loan_id": loan,
        "customer_id": customer,
        "source_mode": "MOCK",
    }
