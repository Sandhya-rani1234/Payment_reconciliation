import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from app.services import case_management_service, workflow_service


class FakeSessionService:
    def __init__(self):
        self.state = {
            "run_id": "RUN-1",
            "transaction_id": "TXN1",
            "status": "REVIEW_REQUIRED",
            "human_review_required": True,
            "decision": {
                "outcome": "MANUAL_REVIEW",
                "reason_codes": ["MISSING_EVIDENCE"],
            },
            "sop_decision": {
                "action_reason": "Required source evidence is missing.",
                "recommendation_reason": "Operations must verify the evidence.",
                "human_intervention_required": True,
            },
        }

    async def create_session(self, **_kwargs):
        return SimpleNamespace(id="SESSION-1")

    async def get_session(self, **_kwargs):
        return SimpleNamespace(state=self.state)


class FakeRunner:
    def __init__(self, **_kwargs):
        self.session_service = FakeSessionService()

    async def run_async(self, **_kwargs):
        if False:
            yield None

    async def close(self):
        return None


class WorkflowServiceTests(unittest.TestCase):
    def test_manual_review_creates_a_unique_human_action_case(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            data_directory = Path(temporary_directory)
            cases_file = data_directory / "cases.json"
            audit_file = data_directory / "audit_log.json"

            with (
                patch.object(case_management_service, "JSON_DIR", data_directory),
                patch.object(case_management_service, "CASES_FILE", cases_file),
                patch.object(case_management_service, "AUDIT_FILE", audit_file),
                patch.object(workflow_service, "App"),
                patch.object(workflow_service, "InMemoryRunner", FakeRunner),
            ):
                first = asyncio.run(
                    workflow_service.execute_reconciliation({
                        "transaction_id": "TXN1",
                    })
                )
                second = asyncio.run(
                    workflow_service.execute_reconciliation({
                        "transaction_id": "TXN1",
                    })
                )
                cases = json.loads(cases_file.read_text(encoding="utf-8"))

        self.assertEqual(first["case_id"], "CASE-TXN1")
        self.assertEqual(second["case_id"], "CASE-TXN1")
        self.assertEqual(len(cases), 1)
        self.assertEqual(cases[0]["case_status"], "OPEN")
        self.assertTrue(cases[0]["resolution_guidance"]["human_intervention_required"])
        self.assertTrue(cases[0]["resolution_guidance"]["next_steps"])


if __name__ == "__main__":
    unittest.main()
