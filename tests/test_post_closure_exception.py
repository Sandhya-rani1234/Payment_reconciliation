import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.services import case_management_service
from app.services.chat_response_service import (
    ACTIVE_CASE_STATUSES,
    case_status_filter,
)
from app.services.decision_router_service import route_decision
from app.services.rule_engine_service import evaluate_reconciliation_rules
from app.schemas.case import CaseStatus


class PostClosureExceptionTests(unittest.TestCase):
    def canonical(self, *, loan_status="CLOSED", payment_date="2026-12-10T10:00:00", closing_date="2026-12-05T10:00:00"):
        return {
            "external_payments": [{
                "transaction_id": "TXN-CLOSED-1",
                "loan_id": "LOAN-CLOSED-1",
                "customer_id": "CUSTOMER-CLOSED-1",
                "amount": "500.00",
                "currency": "USD",
                "payment_status": "SUCCESS",
                "payment_date": payment_date,
            }],
            "lms_postings": [{
                "lms_posting_id": "LMS-CLOSED-1",
                "transaction_id": "TXN-CLOSED-1",
                "loan_id": "LOAN-CLOSED-1",
                "customer_id": "CUSTOMER-CLOSED-1",
                "amount": "500.00",
                "currency": "USD",
                "posting_status": "POSTED",
            }],
            "loan": {
                "loan_id": "LOAN-CLOSED-1",
                "customer_id": "CUSTOMER-CLOSED-1",
                "loan_status": loan_status,
                "loan_closing_date": closing_date,
            },
        }

    def test_closed_loan_payment_is_routed_as_named_exception_and_open_case(self):
        canonical = self.canonical()
        comparison = {
            "match_status": "MATCHED",
            "reason_codes": [],
        }
        evaluations = [
            item.model_dump(mode="json")
            for item in evaluate_reconciliation_rules(canonical, comparison)
        ]
        closure_rule = next(item for item in evaluations if item["rule_id"] == "RECON-009")
        self.assertEqual(closure_rule["result"], "FAIL")
        self.assertEqual(closure_rule["rule_version"], "1.1")
        self.assertEqual(closure_rule["rationale_code"], "PAYMENT_AFTER_LOAN_CLOSURE")

        decision = route_decision(comparison, evaluations)
        self.assertEqual(decision["outcome"], "EXCEPTION")
        self.assertIn("PAYMENT_AFTER_LOAN_CLOSURE", decision["reason_codes"])

        batch = {
            "batch_id": "BATCH-POST-CLOSURE",
            "started_at": "2026-12-16T10:00:00+00:00",
            "completed_at": "2026-12-16T10:01:00+00:00",
            "results": [{
                "transaction_id": "TXN-CLOSED-1",
                "loan_id": "LOAN-CLOSED-1",
                "customer_id": "CUSTOMER-CLOSED-1",
                "status": "COMPLETED",
                "result": {
                    "transaction_id": "TXN-CLOSED-1",
                    "loan_id": "LOAN-CLOSED-1",
                    "customer_id": "CUSTOMER-CLOSED-1",
                    "decision": decision,
                    "sop_decision": {
                        "proposed_action": "ESCALATE",
                        "human_intervention_required": True,
                        "required_actions": [
                            "Verify closure timing, settlement, suspense, prior refund and the applicable SOP."
                        ],
                    },
                    "investigation_status": "COMPLETED",
                    "investigation_result": {
                        "investigation_status": "COMPLETED",
                        "human_intervention_required": True,
                        "findings": [{
                            "reason_code": "PAYMENT_AFTER_LOAN_CLOSURE",
                            "conclusion": "Payment date is after the confirmed loan closure date.",
                        }],
                    },
                    "human_review_required": True,
                },
            }],
        }

        with tempfile.TemporaryDirectory() as temp_dir:
            data_dir = Path(temp_dir)
            cases_file = data_dir / "cases.json"
            audit_file = data_dir / "audit_log.json"
            with (
                patch.object(case_management_service, "JSON_DIR", data_dir),
                patch.object(case_management_service, "CASES_FILE", cases_file),
                patch.object(case_management_service, "AUDIT_FILE", audit_file),
            ):
                sync_result = case_management_service.sync_cases_from_batch(batch)
                cases = json.loads(cases_file.read_text(encoding="utf-8"))

        self.assertEqual(sync_result["current_exceptions"], 1)
        self.assertEqual(len(cases), 1)
        case = cases[0]
        self.assertEqual(case["exception_type"], "PAYMENT_AFTER_LOAN_CLOSURE")
        self.assertEqual(case["exception_types"], ["PAYMENT_AFTER_LOAN_CLOSURE"])
        self.assertEqual(case["case_status"], CaseStatus.OPEN.value)
        self.assertTrue(case["is_latest_batch_exception"])

    def test_closed_status_with_missing_dates_is_manual_review_not_false_exception(self):
        canonical = self.canonical(payment_date=None)
        comparison = {"match_status": "MATCHED", "reason_codes": []}
        evaluations = [
            item.model_dump(mode="json")
            for item in evaluate_reconciliation_rules(canonical, comparison)
        ]
        closure_rule = next(item for item in evaluations if item["rule_id"] == "RECON-009")
        self.assertEqual(closure_rule["result"], "UNKNOWN")
        self.assertEqual(closure_rule["rationale_code"], "POST_CLOSURE_DATE_EVIDENCE_INCOMPLETE")
        decision = route_decision(comparison, evaluations)
        self.assertEqual(decision["outcome"], "MANUAL_REVIEW")
        self.assertNotIn("PAYMENT_AFTER_LOAN_CLOSURE", decision["reason_codes"])

    def test_active_exception_listing_includes_refund_verification_state(self):
        self.assertIn(CaseStatus.PENDING_VERIFICATION.value, ACTIVE_CASE_STATUSES)
        self.assertIn(CaseStatus.CORRECTION_IN_PROGRESS.value, ACTIVE_CASE_STATUSES)
        statuses, label = case_status_filter("Show open exceptions")
        self.assertEqual(statuses, ACTIVE_CASE_STATUSES)
        self.assertEqual(label, "active")


if __name__ == "__main__":
    unittest.main()
