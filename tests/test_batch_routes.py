import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.main import app
from app.services import batch_service


client = TestClient(app)


class BatchHistoryRouteTests(unittest.TestCase):
    def test_latest_transaction_result_returns_latest_saved_reconciliation(self):
        batches = [
            {
                "batch_id": "BATCH-2",
                "status": "COMPLETED",
                "results": [{
                    "transaction_id": "TXN1004",
                    "status": "COMPLETED",
                    "result": {"decision": {"outcome": "EXCEPTION"}},
                }],
            },
            {
                "batch_id": "BATCH-1",
                "status": "COMPLETED",
                "results": [{
                    "transaction_id": "TXN1004",
                    "status": "COMPLETED",
                    "result": {"decision": {"outcome": "MATCHED"}},
                }],
            },
        ]

        with patch.object(batch_service, "read_json_file", return_value=batches):
            result = batch_service.get_latest_transaction_result("txn1004")

        self.assertEqual(result["batch_id"], "BATCH-2")
        self.assertEqual(
            result["result"]["decision"]["outcome"],
            "EXCEPTION",
        )

    @patch(
        "app.api.batch_routes.get_batch_history",
        return_value=[{"batch_id": "BATCH-1", "status": "COMPLETED"}],
    )
    def test_history_returns_metadata_and_passes_limit(self, get_history):
        response = client.get("/api/batch/history?limit=2")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), [{
            "batch_id": "BATCH-1",
            "status": "COMPLETED",
        }])
        get_history.assert_called_once_with(2)

    def test_history_rejects_limits_outside_supported_range(self):
        response = client.get("/api/batch/history?limit=101")

        self.assertEqual(response.status_code, 422)

    def test_saving_batch_updates_snapshot_instead_of_duplicating_history(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            data_directory = Path(temporary_directory)
            batch_file = data_directory / "batch_runs.json"
            with (
                patch.object(batch_service, "JSON_DIR", data_directory),
                patch.object(batch_service, "BATCH_FILE", batch_file),
            ):
                batch_service.save_batch({
                    "batch_id": "BATCH-1",
                    "status": "RUNNING",
                    "processed": 1,
                })
                batch_service.save_batch({
                    "batch_id": "BATCH-1",
                    "status": "COMPLETED",
                    "processed": 2,
                })

                saved_batches = json.loads(batch_file.read_text(encoding="utf-8"))

        self.assertEqual(len(saved_batches), 1)
        self.assertEqual(saved_batches[0]["status"], "COMPLETED")

    def test_history_deduplicates_progress_snapshots_and_counts_decisions(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            data_directory = Path(temporary_directory)
            batch_file = data_directory / "batch_runs.json"
            batch_file.write_text(json.dumps([
                {
                    "batch_id": "BATCH-1",
                    "status": "COMPLETED",
                    "results": [
                        {"status": "COMPLETED", "result": {"decision": {"outcome": "MATCHED"}}},
                        {"status": "COMPLETED", "result": {"decision": {"outcome": "EXCEPTION"}}},
                        {"status": "COMPLETED", "result": {"decision": {"outcome": "MANUAL_REVIEW"}}},
                    ],
                },
                {
                    "batch_id": "BATCH-1",
                    "status": "RUNNING",
                    "results": [],
                },
            ]), encoding="utf-8")
            with (
                patch.object(batch_service, "JSON_DIR", data_directory),
                patch.object(batch_service, "BATCH_FILE", batch_file),
            ):
                history = batch_service.get_batch_history()

        self.assertEqual(len(history), 1)
        self.assertEqual(history[0]["status"], "COMPLETED")
        self.assertEqual(history[0]["matched"], 1)
        self.assertEqual(history[0]["exceptions"], 1)
        self.assertEqual(history[0]["manual_review"], 1)

    def test_batch_summary_keeps_manual_review_separate_from_exceptions(self):
        async def fake_execute(request):
            outcomes = {
                "TXN1": "MATCHED",
                "TXN2": "EXCEPTION",
                "TXN3": "MANUAL_REVIEW",
            }
            return {
                "decision": {"outcome": outcomes[request["transaction_id"]]},
                "human_review_required": True,
            }

        records = [
            {
                "transaction_id": f"TXN{index}",
                "loan_id": f"LOAN{index}",
                "customer_id": f"CUSTOMER{index}",
                "loan_found": True,
            }
            for index in range(1, 4)
        ]

        with tempfile.TemporaryDirectory() as temporary_directory:
            data_directory = Path(temporary_directory)
            with (
                patch.object(batch_service, "JSON_DIR", data_directory),
                patch.object(
                    batch_service,
                    "BATCH_FILE",
                    data_directory / "batch_runs.json",
                ),
                patch.object(batch_service, "load_batch_records", return_value=records),
                patch.object(
                    batch_service,
                    "execute_reconciliation",
                    side_effect=fake_execute,
                ),
            ):
                batch = asyncio.run(batch_service.run_batch_reconciliation())

        self.assertEqual(batch["matched"], 1)
        self.assertEqual(batch["exceptions"], 1)
        self.assertEqual(batch["manual_review"], 1)
        self.assertEqual(batch["human_review"], 3)


if __name__ == "__main__":
    unittest.main()
