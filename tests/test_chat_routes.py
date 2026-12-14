import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.main import app
from app.schemas.chat_intake import ChatIntakeRequest


client = TestClient(app)


class ChatRouteTests(unittest.TestCase):
    @patch("app.api.chat_routes.save_chat_turn")
    @patch("app.api.chat_routes.execute_reconciliation")
    @patch("app.api.chat_routes.get_latest_transaction_result")
    @patch("app.api.chat_routes.extract_chat_intent")
    @patch("app.api.chat_routes.get_session_context", return_value={})
    @patch(
        "app.api.chat_routes.create_or_get_session",
        return_value={"session_id": "CHAT-TEST"},
    )
    def test_explanation_uses_saved_result_for_explicit_transaction(
        self,
        _create_session,
        _get_context,
        extract_intent,
        get_saved_result,
        execute_reconciliation,
        save_turn,
    ):
        extract_intent.return_value = ChatIntakeRequest(
            intent="EXPLAIN_EXCEPTION"
        )
        get_saved_result.return_value = {
            "batch_id": "BATCH-1",
            "batch_status": "COMPLETED",
            "status": "COMPLETED",
            "transaction_id": "TXN1004",
            "loan_id": "LN1004",
            "customer_id": "CUS104",
            "result": {
                "status": "REVIEW_REQUIRED",
                "run_id": "RUN-1",
                "case_id": "CASE-TXN1004",
                "decision": {
                    "outcome": "EXCEPTION",
                    "reason_codes": ["PAYMENT_NOT_SUCCESSFUL"],
                    "rule_results": [{
                        "rule_id": "RECON-003",
                        "result": "FAIL",
                        "rationale_code": "PAYMENT_NOT_SUCCESSFUL",
                    }],
                },
                "comparison": {
                    "external_payment_count": 1,
                    "lms_posting_count": 0,
                    "posting_comparisons": [],
                },
                "sop_guidance": {
                    "sop_status": "SAMPLE_FOR_DEVELOPMENT",
                    "procedures": [{
                        "recommended_action": (
                            "Document the failed-payment check."
                        ),
                    }],
                },
                "investigation_result": {
                    "findings": [{
                        "finding_status": "INCONCLUSIVE",
                        "payment_statuses": ["PENDING"],
                    }],
                },
                "human_review_required": True,
                "financial_action_performed": False,
            },
        }

        response = client.post(
            "/api/chat/",
            json={"message": "why TXN1004 got failed"},
        )

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertFalse(payload["workflow_triggered"])
        self.assertEqual(
            payload["case_link"],
            {
                "url": "/?case_id=CASE-TXN1004",
                "label": "Open case review",
            },
        )
        self.assertIn("not a technical processing failure", payload["message"])
        self.assertIn("payment record shows status pending", payload["message"])
        self.assertIn("human review", payload["message"])
        self.assertIn(
            "operations reviewer verify the final payment status",
            payload["message"],
        )
        self.assertNotIn(
            "Document the failed-payment check",
            payload["message"],
        )
        get_saved_result.assert_called_once_with("TXN1004")
        execute_reconciliation.assert_not_called()
        saved_context = save_turn.call_args.args[3]
        self.assertEqual(saved_context["last_transaction_id"], "TXN1004")

    @patch("app.api.chat_routes.save_chat_turn")
    @patch("app.api.chat_routes.execute_reconciliation")
    @patch("app.api.chat_routes.resolve_identifiers")
    @patch("app.api.chat_routes.extract_chat_intent")
    @patch("app.api.chat_routes.get_session_context", return_value={})
    @patch(
        "app.api.chat_routes.create_or_get_session",
        return_value={"session_id": "CHAT-TEST"},
    )
    def test_human_review_reconciliation_returns_a_case_link(
        self,
        _create_session,
        _get_context,
        extract_intent,
        resolve_identifiers,
        execute_reconciliation,
        _save_turn,
    ):
        extract_intent.return_value = ChatIntakeRequest(
            intent="RECONCILE_TRANSACTION",
            transaction_id="TXN1004",
        )
        resolve_identifiers.return_value = {
            "found": True,
            "transaction_id": "TXN1004",
            "loan_id": "LN1004",
            "customer_id": "CUS104",
        }
        execute_reconciliation.return_value = {
            "case_id": "CASE-TXN1004",
            "human_review_required": True,
            "status": "REVIEW_REQUIRED",
            "decision": {
                "outcome": "MANUAL_REVIEW",
                "reason_codes": ["MISSING_EVIDENCE"],
            },
        }

        response = client.post(
            "/api/chat/",
            json={"message": "Reconcile TXN1004"},
        )

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(
            payload["case_link"]["url"],
            "/?case_id=CASE-TXN1004",
        )
        self.assertIn("case link below", payload["message"])

    @patch("app.api.chat_routes.save_chat_turn")
    @patch("app.api.chat_routes.get_all_cases")
    @patch("app.api.chat_routes.extract_chat_intent")
    @patch("app.api.chat_routes.get_session_context", return_value={})
    @patch(
        "app.api.chat_routes.create_or_get_session",
        return_value={"session_id": "CHAT-TEST"},
    )
    def test_list_exceptions_returns_a_human_readable_chat_message(
        self,
        _create_session,
        _get_context,
        extract_intent,
        get_cases,
        _save_turn,
    ):
        extract_intent.return_value = ChatIntakeRequest(
            intent="LIST_EXCEPTIONS"
        )
        get_cases.return_value = [{
            "case_id": "CASE-1",
            "transaction_id": "TXN1002",
            "description": "External payment amount differs from LMS posting amount.",
            "case_status": "OPEN",
            "priority": "HIGH",
        }]

        response = client.post(
            "/api/chat/",
            json={"message": "Show all open exceptions"},
        )

        self.assertEqual(response.status_code, 200)
        message = response.json()["message"]
        self.assertIn("I found 1 open exception case:", message)
        self.assertIn("TXN1002", message)
        self.assertNotIn('"case_status"', message)

    @patch("app.api.chat_routes.save_chat_turn")
    @patch("app.api.chat_routes.get_all_cases")
    @patch("app.api.chat_routes.extract_chat_intent")
    @patch("app.api.chat_routes.get_session_context", return_value={})
    @patch(
        "app.api.chat_routes.create_or_get_session",
        return_value={"session_id": "CHAT-TEST"},
    )
    def test_check_status_returns_case_status_in_plain_language(
        self,
        _create_session,
        _get_context,
        extract_intent,
        get_cases,
        _save_turn,
    ):
        extract_intent.return_value = ChatIntakeRequest(
            intent="CHECK_STATUS",
            transaction_id="TXN1002",
        )
        get_cases.return_value = [{
            "case_id": "CASE-1",
            "transaction_id": "TXN1002",
            "description": "External payment amount differs from LMS posting amount.",
            "case_status": "OPEN",
        }]

        response = client.post(
            "/api/chat/",
            json={"message": "What is the status of TXN1002?"},
        )

        self.assertEqual(response.status_code, 200)
        message = response.json()["message"]
        self.assertIn("Case CASE-1 for TXN1002 is currently open", message)
        self.assertNotIn('"case_status"', message)


if __name__ == "__main__":
    unittest.main()
