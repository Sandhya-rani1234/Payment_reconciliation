import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.main import app
from app.services import case_management_service


client = TestClient(app)


class CaseSyncTests(unittest.TestCase):
    @patch(
        "app.api.case_routes.sync_cases_from_batch",
        return_value={
            "batch_id": "BATCH-1",
            "created": 0,
            "deduplicated": 1,
            "auto_resolved": 0,
            "current_exceptions": 10,
            "manual_review": 1,
            "technical_errors": 0,
            "historical_open": 5,
        },
    )
    @patch(
        "app.api.case_routes.get_latest_batch",
        return_value={"batch_id": "BATCH-1"},
    )
    def test_latest_batch_sync_route_returns_case_counts(
        self,
        get_latest_batch,
        sync_cases,
    ):
        response = client.post("/api/cases/sync-latest-batch")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["current_exceptions"], 10)
        self.assertEqual(response.json()["manual_review"], 1)
        self.assertEqual(response.json()["historical_open"], 5)
        get_latest_batch.assert_called_once_with()
        sync_cases.assert_called_once_with({"batch_id": "BATCH-1"})

    def test_batch_sync_deduplicates_cases_and_keeps_stale_cases_historical(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            data_directory = Path(temporary_directory)
            cases_file = data_directory / "cases.json"
            audit_file = data_directory / "audit_log.json"
            cases_file.write_text(json.dumps([
                {
                    "case_id": "CASE-TXN1",
                    "transaction_id": "TXN1",
                    "exception_type": "OLD_EXCEPTION",
                    "case_status": "OPEN",
                    "created_at": "2026-01-01",
                },
                {
                    "case_id": "LEGACY-TXN1",
                    "transaction_id": "txn1",
                    "exception_type": "ANOTHER_OLD_EXCEPTION",
                    "case_status": "OPEN",
                    "created_at": "2026-01-02",
                },
                {
                    "case_id": "CASE-TXN_OLD",
                    "transaction_id": "TXN_OLD",
                    "exception_type": "PRIOR_EXCEPTION",
                    "case_status": "OPEN",
                },
                {
                    "case_id": "CASE-TXN_HISTORIC",
                    "transaction_id": "TXN_HISTORIC",
                    "exception_type": "PRIOR_EXCEPTION",
                    "case_status": "OPEN",
                    "latest_batch_outcome": "EXCEPTION",
                    "source_batch_id": "BATCH-0",
                    "latest_reconciliation_result": {
                        "decision": {
                            "outcome": "EXCEPTION",
                            "reason_codes": ["PRIOR_EXCEPTION"],
                        },
                    },
                },
            ]), encoding="utf-8")
            audit_file.write_text(json.dumps([
                {"case_id": "LEGACY-TXN1", "action": "CASE_CREATED"},
            ]), encoding="utf-8")
            batch = {
                "batch_id": "BATCH-1",
                "results": [
                    {
                        "transaction_id": "TXN1",
                        "status": "COMPLETED",
                        "result": {
                            "decision": {
                                "outcome": "EXCEPTION",
                                "reason_codes": ["DUPLICATE_POSTING"],
                            },
                            "sop_decision": {
                                "proposed_action": "AUTO_INVESTIGATE",
                                "human_intervention_required": True,
                                "required_actions": ["Verify posting records"],
                            },
                            "investigation_status": "COMPLETED",
                            "investigation_result": {
                                "human_intervention_required": True,
                                "findings": [{
                                    "conclusion": "Two candidate postings need review."
                                }],
                            },
                            "human_review_required": True,
                        },
                    },
                    {
                        "transaction_id": "TXN1",
                        "status": "COMPLETED",
                        "result": {
                            "decision": {
                                "outcome": "EXCEPTION",
                                "reason_codes": ["AMOUNT_MISMATCH"],
                            },
                            "sop_decision": {
                                "human_intervention_required": True,
                            },
                            "human_review_required": True,
                        },
                    },
                    {
                        "transaction_id": "TXN2",
                        "loan_id": "LOAN2",
                        "customer_id": "CUSTOMER2",
                        "status": "COMPLETED",
                        "result": {
                            "decision": {
                                "outcome": "MANUAL_REVIEW",
                                "reason_codes": ["MISSING_EVIDENCE"],
                                "next_action": "Verify source evidence.",
                            },
                            "sop_decision": {
                                "human_intervention_required": True,
                            },
                            "human_review_required": True,
                        },
                    },
                    {
                        "transaction_id": "TXN_OLD",
                        "status": "COMPLETED",
                        "result": {
                            "decision": {"outcome": "MATCHED"},
                            "sop_decision": {
                                "human_intervention_required": False,
                            },
                        },
                    },
                ],
            }

            with (
                patch.object(case_management_service, "JSON_DIR", data_directory),
                patch.object(case_management_service, "CASES_FILE", cases_file),
                patch.object(case_management_service, "AUDIT_FILE", audit_file),
            ):
                summary = case_management_service.sync_cases_from_batch(batch)
                cases = json.loads(cases_file.read_text(encoding="utf-8"))
                audit = json.loads(audit_file.read_text(encoding="utf-8"))

        self.assertEqual(len(cases), 4)
        self.assertEqual(summary["deduplicated"], 1)
        self.assertEqual(summary["current_exceptions"], 1)
        self.assertEqual(summary["manual_review"], 1)
        self.assertEqual(summary["historical_open"], 2)

        current_exception = next(case for case in cases if case["transaction_id"] == "TXN1")
        self.assertEqual(current_exception["case_id"], "CASE-TXN1")
        self.assertEqual(
            current_exception["exception_types"],
            ["AMOUNT_MISMATCH"],
        )
        self.assertTrue(current_exception["is_latest_batch_exception"])
        self.assertEqual(
            current_exception["latest_reconciliation_result"]["decision"]["reason_codes"],
            ["AMOUNT_MISMATCH"],
        )
        self.assertFalse(current_exception["resolution_guidance"]["agent_resolved"])
        self.assertTrue(current_exception["resolution_guidance"]["next_steps"])
        self.assertEqual(audit[0]["case_id"], "CASE-TXN1")

        prior_case = next(case for case in cases if case["transaction_id"] == "TXN_OLD")
        self.assertEqual(prior_case["case_status"], "OPEN")
        self.assertFalse(prior_case["is_latest_batch_exception"])
        self.assertEqual(
            prior_case["latest_reconciliation_result"]["decision"]["outcome"],
            "MATCHED",
        )
        self.assertEqual(
            prior_case["latest_reconciliation_result"]["batch_id"],
            "BATCH-1",
        )

        historical_case = next(
            case for case in cases if case["transaction_id"] == "TXN_HISTORIC"
        )
        self.assertIsNone(historical_case["latest_batch_outcome"])
        self.assertEqual(historical_case["historical_batch_outcome"], "EXCEPTION")
        self.assertEqual(historical_case["historical_batch_id"], "BATCH-0")

    def test_classified_import_creates_one_case_per_transaction(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            data_directory = Path(temporary_directory)
            classified_file = data_directory / "exception_cases.json"
            cases_file = data_directory / "cases.json"
            audit_file = data_directory / "audit_log.json"
            classified_file.write_text(json.dumps([
                {
                    "case_id": "OLD-TXN1",
                    "transaction_id": "TXN1",
                    "exception_type": "DUPLICATE_POSTING",
                    "category": "DUPLICATE",
                    "priority": "HIGH",
                    "description": "Duplicate posting found.",
                    "recommended_action": "Verify posting records.",
                },
                {
                    "case_id": "OTHER-TXN1",
                    "transaction_id": "TXN1",
                    "exception_type": "AMOUNT_MISMATCH",
                    "category": "AMOUNT",
                    "priority": "HIGH",
                    "description": "Amounts differ.",
                    "recommended_action": "Compare amounts.",
                },
            ]), encoding="utf-8")
            with (
                patch.object(case_management_service, "JSON_DIR", data_directory),
                patch.object(case_management_service, "CASES_FILE", cases_file),
                patch.object(case_management_service, "AUDIT_FILE", audit_file),
                patch.object(
                    case_management_service,
                    "CLASSIFIED_CASES_FILE",
                    classified_file,
                ),
            ):
                first_import = case_management_service.create_cases_from_classified_file()
                second_import = case_management_service.create_cases_from_classified_file()
                cases = json.loads(cases_file.read_text(encoding="utf-8"))

        self.assertEqual(first_import["created"], 1)
        self.assertEqual(second_import["created"], 0)
        self.assertEqual(len(cases), 1)
        self.assertEqual(cases[0]["case_id"], "CASE-TXN1")
        self.assertEqual(
            cases[0]["exception_types"],
            ["DUPLICATE_POSTING", "AMOUNT_MISMATCH"],
        )


if __name__ == "__main__":
    unittest.main()
