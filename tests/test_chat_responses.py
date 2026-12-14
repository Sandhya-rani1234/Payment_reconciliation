import unittest

from app.schemas.case import CaseStatus
from app.services.chat_response_service import (
    case_status_filter,
    find_cases,
    format_case_list,
    format_case_status,
    format_exception_explanation,
    format_reconciliation_result,
)


class ChatResponseTests(unittest.TestCase):
    def test_matched_result_uses_plain_language(self):
        message = format_reconciliation_result(
            "TXN1001",
            {"decision": {"outcome": "MATCHED"}},
        )

        self.assertIn("payment and loan-system records match", message)
        self.assertNotIn("MATCHED", message)

    def test_exception_result_explains_reason_and_next_step(self):
        message = format_reconciliation_result(
            "TXN1002",
            {
                "decision": {
                    "outcome": "EXCEPTION",
                    "reason_codes": ["AMOUNT_MISMATCH"],
                    "next_action": "Review the amount difference.",
                },
                "status": "EXCEPTION",
            },
        )

        self.assertIn("payment amount does not match", message)
        self.assertIn("Review the amount difference.", message)
        self.assertNotIn("AMOUNT_MISMATCH", message)

    def test_exception_list_is_readable_and_empty_results_are_clear(self):
        cases = [{
            "case_id": "CASE-1",
            "transaction_id": "TXN1002",
            "description": "External payment amount differs from LMS posting amount.",
            "case_status": CaseStatus.OPEN.value,
            "priority": "HIGH",
        }]

        message = format_case_list(cases, "open")

        self.assertIn("I found 1 open exception case:", message)
        self.assertIn("TXN1002", message)
        self.assertIn("high priority", message)
        self.assertEqual(
            format_case_list([], "open"),
            "There are no open exception cases right now.",
        )

    def test_status_query_matches_identifiers_case_insensitively(self):
        cases = [{
            "case_id": "CASE-1",
            "transaction_id": "TXN1002",
            "case_status": CaseStatus.OPEN.value,
            "description": "Amount difference.",
        }]

        found = find_cases(cases, {"transaction_id": "txn1002"})
        message = format_case_status(found)

        self.assertEqual(len(found), 1)
        self.assertIn("currently open", message)

    def test_exception_explanation_translates_reason_codes(self):
        message = format_exception_explanation({
            "found": True,
            "transaction_id": "TXN1002",
            "outcome": "EXCEPTION",
            "reason_codes": ["AMOUNT_MISMATCH"],
            "posting_comparisons": [{
                "payment_amount": "750",
                "posting_amount": "700",
            }],
            "sop_procedures": [],
        })

        self.assertIn("payment amount does not match", message)
        self.assertIn("external payment was 750", message)
        self.assertNotIn("AMOUNT_MISMATCH", message)

    def test_exception_list_filter_defaults_to_active(self):
        statuses, label = case_status_filter("Show my exceptions")

        self.assertIn(CaseStatus.OPEN.value, statuses)
        self.assertEqual(label, "active")

        statuses, label = case_status_filter("Show all open exceptions")

        self.assertEqual(statuses, {CaseStatus.OPEN.value})
        self.assertEqual(label, "open")


if __name__ == "__main__":
    unittest.main()
