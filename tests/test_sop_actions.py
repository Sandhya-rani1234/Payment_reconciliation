import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.agents.action_executor_agent import ActionExecutorAgent
from app.agents.investigation_agent import InvestigationAgent
from app.agents.resolution_verification_agent import (
    ResolutionVerificationAgent,
)
from app.agents.sop_decision_agent import SOPDecisionAgent
from app.services import action_executor_service, case_management_service
from app.services.sop_service import retrieve_sop_guidance


class FakeSession:
    def __init__(self, state):
        self.state = state


class FakeContext:
    def __init__(self, state):
        self.session = FakeSession(state)


class SOPActionTests(unittest.TestCase):
    def run_payment_investigation(self, payment_status):
        agent = InvestigationAgent(name="test_investigation")
        context = FakeContext({
            "sop_decision": {
                "proposed_action": "AUTO_INVESTIGATE",
                "execution_allowed": True,
            },
            "sop_guidance": {
                "procedures": [{
                    "reason_code": "PAYMENT_NOT_SUCCESSFUL",
                    "investigation_reason_code": (
                        "FAILED_PAYMENT_WITH_LMS_POSTING"
                    ),
                }],
            },
            "decision": {
                "outcome": "EXCEPTION",
                "reason_codes": ["PAYMENT_NOT_SUCCESSFUL"],
            },
            "transaction_id": "TXN1",
            "canonical": {
                "external_payments": [{
                    "transaction_id": "TXN1",
                    "loan_id": "LOAN1",
                    "customer_id": "CUSTOMER1",
                    "payment_status": payment_status,
                }],
                "lms_postings": [],
                "loan": {"loan_id": "LOAN1"},
            },
        })

        async def collect_events():
            return [
                event
                async for event in agent._run_async_impl(context)
            ]

        events = asyncio.run(collect_events())
        return events[-1].actions.state_delta["investigation_result"]

    def test_current_reason_codes_retrieve_matching_sop_procedures(self):
        guidance = retrieve_sop_guidance([
            "PAYMENT_AND_POSTING_AMOUNTS_DIFFER",
            "PAYMENT_NOT_SUCCESSFUL",
            "LMS_POSTING_NOT_POSTED",
        ])

        self.assertTrue(guidance["found"])
        self.assertEqual(
            [procedure["reason_code"] for procedure in guidance["procedures"]],
            [
                "PAYMENT_AND_POSTING_AMOUNTS_DIFFER",
                "PAYMENT_NOT_SUCCESSFUL",
                "LMS_POSTING_NOT_POSTED",
            ],
        )
        self.assertEqual(
            guidance["procedures"][0]["investigation_reason_code"],
            "AMOUNT_MISMATCH",
        )

    def test_failed_payment_without_posting_is_evidence_complete(self):
        investigation = self.run_payment_investigation("FAILED")

        self.assertTrue(investigation["evidence_sufficient"])
        self.assertFalse(investigation["human_intervention_required"])
        self.assertEqual(
            investigation["findings"][0]["finding_status"],
            "NOT_FOUND",
        )
        self.assertEqual(
            investigation["findings"][0]["payment_statuses"],
            ["FAILED"],
        )

    def test_pending_payment_requires_more_review(self):
        investigation = self.run_payment_investigation("PENDING")

        self.assertFalse(investigation["evidence_sufficient"])
        self.assertTrue(investigation["human_intervention_required"])
        self.assertEqual(
            investigation["findings"][0]["finding_status"],
            "INCONCLUSIVE",
        )

    def test_safe_actions_are_performed_idempotently_and_financial_actions_blocked(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            data_directory = Path(temporary_directory)
            reports_directory = data_directory / "automated_reports"
            cases_file = data_directory / "cases.json"
            audit_file = data_directory / "audit_log.json"
            result = {
                "run_id": "RUN-1",
                "transaction_id": "TXN1",
                "loan_id": "LOAN1",
                "customer_id": "CUSTOMER1",
                "decision": {
                    "outcome": "EXCEPTION",
                    "reason_codes": ["PAYMENT_NOT_SUCCESSFUL"],
                },
                "sop_decision": {
                    "proposed_action": "AUTO_INVESTIGATE",
                    "action_reason": "Verify the failed payment.",
                    "recommendation_reason": "Do not post or reverse.",
                    "human_intervention_required": False,
                },
                "investigation_result": {
                    "investigation_status": "COMPLETED",
                    "evidence_sufficient": True,
                    "human_intervention_required": False,
                    "findings": [],
                },
            }
            procedure = {
                "reason_code": "PAYMENT_NOT_SUCCESSFUL",
                "required_evidence": ["Payment status"],
                "recommended_action": "Verify the final payment status.",
                "automated_actions": [
                    "GENERATE_INVESTIGATION_REPORT",
                    "CREATE_OR_REUSE_EXCEPTION_CASE",
                    "RECORD_AUDIT_EVENT",
                    "PREPARE_INFORMATION_REQUEST",
                    "REVERSE_LMS_POSTING",
                    "APPROVE_REFUND",
                    "RELEASE_REFUND",
                ],
            }

            with (
                patch.object(case_management_service, "JSON_DIR", data_directory),
                patch.object(case_management_service, "CASES_FILE", cases_file),
                patch.object(case_management_service, "AUDIT_FILE", audit_file),
                patch.object(
                    action_executor_service,
                    "AUTOMATED_REPORTS_DIR",
                    reports_directory,
                ),
            ):
                first = action_executor_service.execute_sop_actions(
                    result,
                    [procedure],
                    "RUN-1",
                )
                second = action_executor_service.execute_sop_actions(
                    result,
                    [procedure],
                    "RUN-1",
                )
                cases = json.loads(cases_file.read_text(encoding="utf-8"))
                audit = json.loads(audit_file.read_text(encoding="utf-8"))
                reports = list(reports_directory.glob("*.json"))

        self.assertEqual(len(first[0]), 4)
        self.assertEqual(len(first[1]), 3)
        self.assertEqual(first[2], [])
        self.assertEqual(len(second[0]), 4)
        self.assertEqual(len(cases), 1)
        self.assertEqual(len(audit), 1)
        self.assertEqual(len(reports), 1)
        self.assertFalse(cases[0]["information_request_draft"]["sent"])
        self.assertEqual(
            {action["action"] for action in first[1]},
            {
                "REVERSE_LMS_POSTING",
                "APPROVE_REFUND",
                "RELEASE_REFUND",
            },
        )

    def test_manual_review_outcome_cannot_run_sop_actions(self):
        agent = ActionExecutorAgent(name="test_executor")
        context = FakeContext({
            "decision": {
                "outcome": "MANUAL_REVIEW",
                "reason_codes": ["MISSING_EVIDENCE"],
            },
            "sop_guidance": {
                "procedures": [{
                    "reason_code": "MISSING_EVIDENCE",
                    "automated_actions": [
                        "CREATE_OR_REUSE_EXCEPTION_CASE",
                    ],
                }],
            },
            "sop_decision": {
                "proposed_action": "AUTO_INVESTIGATE",
                "execution_allowed": True,
            },
        })

        async def collect_events():
            return [
                event
                async for event in agent._run_async_impl(context)
            ]

        events = asyncio.run(collect_events())
        delta = events[-1].actions.state_delta

        self.assertEqual(delta["action_execution_status"], "BLOCKED")
        self.assertTrue(delta["human_review_required"])
        self.assertEqual(delta["automated_actions"], [])

    def test_sop_agent_keeps_manual_review_outcomes_blocked(self):
        agent = SOPDecisionAgent(name="test_sop_decision")
        context = FakeContext({
            "decision": {
                "outcome": "MANUAL_REVIEW",
                "reason_codes": ["LMS_POSTING_NOT_FOUND"],
            },
            "sop_guidance": {
                "sop_id": "UC-RECON-SOP",
                "sop_version": "1.0",
                "sop_status": "SAMPLE_FOR_DEVELOPMENT",
                "found": True,
                "procedures": [{
                    "reason_code": "LMS_POSTING_NOT_FOUND",
                    "investigation_steps": ["Verify settlement evidence."],
                }],
            },
        })

        async def collect_events():
            return [
                event
                async for event in agent._run_async_impl(context)
            ]

        events = asyncio.run(collect_events())
        delta = events[-1].actions.state_delta

        self.assertEqual(
            delta["sop_decision"]["proposed_action"],
            "ESCALATE",
        )
        self.assertFalse(delta["sop_decision"]["execution_allowed"])
        self.assertTrue(delta["human_review_required"])

    def test_resolution_agent_closes_only_verified_no_issue_cases(self):
        agent = ResolutionVerificationAgent(name="test_resolution")
        context = FakeContext({
            "case_id": "CASE-TXN1",
            "decision": {
                "outcome": "EXCEPTION",
                "reason_codes": ["PAYMENT_NOT_SUCCESSFUL"],
            },
            "sop_decision": {
                "approval_required": False,
                "human_intervention_required": False,
            },
            "sop_guidance": {
                "automatic_case_closure": {
                    "enabled": True,
                    "required_conditions": [
                        "INVESTIGATION_COMPLETE",
                        "EVIDENCE_SUFFICIENT",
                        "NO_UNRESOLVED_FINDINGS",
                        "SAFE_ACTIONS_COMPLETED",
                        "NO_FINANCIAL_ACTION",
                        "NO_HUMAN_APPROVAL_REQUIRED",
                    ],
                },
                "procedures": [{
                    "auto_resolve_when": [
                        "PAYMENT_FAILED",
                        "NO_LMS_POSTING",
                    ],
                }],
            },
            "investigation_result": {
                "investigation_status": "COMPLETED",
                "evidence_sufficient": True,
                "human_intervention_required": False,
                "lms_posting_count": 0,
                "findings": [{
                    "reason_code": "FAILED_PAYMENT_WITH_LMS_POSTING",
                    "finding_status": "NOT_FOUND",
                    "failed_payment_count": 1,
                    "payment_statuses": ["FAILED"],
                }],
            },
            "action_execution_status": "COMPLETED",
            "human_review_required": False,
            "financial_action_performed": False,
        })

        async def collect_events():
            return [
                event
                async for event in agent._run_async_impl(context)
            ]

        events = asyncio.run(collect_events())
        delta = events[-1].actions.state_delta

        self.assertTrue(delta["case_closure_allowed"])
        self.assertFalse(delta["human_review_required"])
        self.assertEqual(delta["resolution_status"], "VERIFIED")

    def test_resolution_agent_never_closes_manual_review_cases(self):
        agent = ResolutionVerificationAgent(name="test_resolution")
        context = FakeContext({
            "case_id": "CASE-TXN2",
            "decision": {
                "outcome": "MANUAL_REVIEW",
                "reason_codes": ["MISSING_EVIDENCE"],
            },
            "sop_decision": {
                "approval_required": False,
                "human_intervention_required": True,
            },
            "sop_guidance": {
                "automatic_case_closure": {
                    "enabled": True,
                    "required_conditions": [
                        "INVESTIGATION_COMPLETE",
                        "EVIDENCE_SUFFICIENT",
                        "NO_UNRESOLVED_FINDINGS",
                        "SAFE_ACTIONS_COMPLETED",
                        "NO_FINANCIAL_ACTION",
                        "NO_HUMAN_APPROVAL_REQUIRED",
                    ],
                },
                "procedures": [],
            },
            "action_execution_status": "BLOCKED",
            "human_review_required": True,
        })

        async def collect_events():
            return [
                event
                async for event in agent._run_async_impl(context)
            ]

        events = asyncio.run(collect_events())
        delta = events[-1].actions.state_delta

        self.assertFalse(delta["case_closure_allowed"])
        self.assertTrue(delta["human_review_required"])

    def test_resolution_agent_never_closes_cases_requiring_finance_approval(self):
        agent = ResolutionVerificationAgent(name="test_resolution")
        context = FakeContext({
            "decision": {"outcome": "EXCEPTION"},
            "sop_decision": {
                "approval_required": True,
                "human_intervention_required": False,
            },
            "sop_guidance": {
                "automatic_case_closure": {
                    "enabled": True,
                    "required_conditions": [
                        "INVESTIGATION_COMPLETE",
                        "EVIDENCE_SUFFICIENT",
                        "NO_UNRESOLVED_FINDINGS",
                        "SAFE_ACTIONS_COMPLETED",
                        "NO_FINANCIAL_ACTION",
                        "NO_HUMAN_APPROVAL_REQUIRED",
                    ],
                },
                "procedures": [],
            },
            "investigation_result": {
                "investigation_status": "COMPLETED",
                "evidence_sufficient": True,
                "lms_posting_count": 0,
                "findings": [{
                    "reason_code": "PAYMENT_NOT_SUCCESSFUL",
                    "finding_status": "NOT_FOUND",
                }],
            },
            "action_execution_status": "COMPLETED",
            "human_review_required": False,
        })

        async def collect_events():
            return [
                event
                async for event in agent._run_async_impl(context)
            ]

        events = asyncio.run(collect_events())
        delta = events[-1].actions.state_delta

        self.assertFalse(delta["case_closure_allowed"])
        self.assertTrue(delta["human_review_required"])


if __name__ == "__main__":
    unittest.main()
