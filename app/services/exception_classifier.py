
from typing import Any


EXCEPTION_RULES = {
    "AMOUNT_MISMATCH": {
        "category": "PAYMENT_AMOUNT_DISCREPANCY",
        "priority": "HIGH",
        "action": "Investigate the difference between external payment and LMS posting amounts.",
    },
    "MISSING_LMS_POSTING": {
        "category": "MISSING_LMS_RECORD",
        "priority": "HIGH",
        "action": "Verify external payment settlement and investigate why no LMS posting exists.",
    },
    "DUPLICATE_LMS_POSTING": {
        "category": "DUPLICATE_POSTING",
        "priority": "HIGH",
        "action": "Investigate duplicate LMS postings. Do not automatically reverse a posting.",
    },
    "LMS_NOT_POSTED": {
        "category": "POSTING_PENDING",
        "priority": "MEDIUM",
        "action": "Review the LMS posting status and investigate why the payment is not posted.",
    },
    "CURRENCY_MISMATCH": {
        "category": "CURRENCY_DISCREPANCY",
        "priority": "HIGH",
        "action": "Verify the currencies in the external payment and LMS records.",
    },
    "PAYMENT_NOT_SUCCESSFUL": {
        "category": "PAYMENT_FAILURE",
        "priority": "MEDIUM",
        "action": "Investigate the external payment failure or return status.",
    },
    "MISSING_EXTERNAL_PAYMENT": {
        "category": "MISSING_EXTERNAL_RECORD",
        "priority": "HIGH",
        "action": "Investigate the LMS posting and locate the corresponding external payment evidence.",
    },
    "PAYMENT_AFTER_LOAN_CLOSURE": {
        "category": "CLOSED_LOAN_PAYMENT",
        "priority": "HIGH",
        "action": "Verify loan closure, payment date, settlement, and refund eligibility. Do not initiate an automatic refund.",
    },
    # Backward compatibility for older reconciliation result files.
    "PAYMENT_AFTER_LOAN_CLOSING_DATE": {
        "category": "CLOSED_LOAN_PAYMENT",
        "priority": "HIGH",
        "action": "Verify loan closure, payment date, settlement, and refund eligibility. Do not initiate an automatic refund.",
    },
    "LOAN_NOT_FOUND": {
        "category": "LOAN_DATA_DISCREPANCY",
        "priority": "HIGH",
        "action": "Verify the loan ID and customer ID against the loan source system.",
    },
    "DUPLICATE_EXTERNAL_PAYMENT": {
        "category": "DUPLICATE_EXTERNAL_RECORD",
        "priority": "HIGH",
        "action": "Investigate duplicate external payment records.",
    },
    "DUPLICATE_LOAN_RECORD": {
        "category": "DUPLICATE_LOAN_RECORD",
        "priority": "HIGH",
        "action": "Investigate duplicate loan records before proceeding.",
    },
    "INVALID_AMOUNT": {
        "category": "INVALID_FINANCIAL_DATA",
        "priority": "HIGH",
        "action": "Verify the missing or invalid payment amount in the source records.",
    },
}


def classify_exception(result: dict[str, Any]) -> dict[str, Any] | None:
    """
    Convert a reconciliation exception into a case record.

    Matched records do not create exception cases.
    """

    status = result.get("status")

    if status == "MATCHED":
        return None

    rule = EXCEPTION_RULES.get(status)

    if rule is None:
        rule = {
            "category": "UNCLASSIFIED_EXCEPTION",
            "priority": "REVIEW",
            "action": "Review this reconciliation result and define an appropriate business rule.",
        }

    case = {
        "case_id": f"CASE-{result.get('transaction_id', 'UNKNOWN')}",
        "transaction_id": result.get("transaction_id"),
        "loan_id": result.get("loan_id"),
        "customer_id": result.get("customer_id"),
        "exception_type": status,
        "category": rule["category"],
        "priority": rule["priority"],
        "description": result.get("reason", ""),
        "recommended_action": rule["action"],
        "case_status": "OPEN",
        "reviewer_decision": None,
        "original_reconciliation_result": result,
    }

    # Add extra investigation guidance for missing LMS postings.
    if status == "MISSING_LMS_POSTING":
        external_status = str(
            result.get("external_status", "")
        ).strip().upper()

        if external_status == "PENDING":
            case["recommended_action"] = (
                "Payment is pending. Verify settlement before investigating "
                "or requesting an LMS posting."
            )
        elif external_status == "FAILED":
            case["recommended_action"] = (
                "Payment is failed. Verify the payment failure and do not "
                "request an LMS posting."
            )
        elif external_status == "SUCCESS":
            case["recommended_action"] = (
                "Verify settlement evidence and investigate why a successful "
                "external payment has no LMS posting."
            )

    return case


def create_exception_cases(
    reconciliation_results: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Create cases for all non-matched reconciliation results."""

    cases = []

    for result in reconciliation_results:
        case = classify_exception(result)

        if case is not None:
            cases.append(case)

    return cases
