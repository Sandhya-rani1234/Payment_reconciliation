import csv
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.schemas.manager_review import ManagerReviewRequest
from app.schemas.finance_approval import FinanceApprovalRequest, FinanceDecision
from app.schemas.operations_review import (
    OperationsChecks,
    OperationsDecision,
    OperationsReviewRequest,
)
from app.schemas.posting_correction import (
    FinancePostingCorrectionRequest,
    OperationsPostingCorrectionRequest,
    PostingCorrectionDecision,
    VerifyPostingCorrectionRequest,
)
from app.schemas.refund_verification import RefundVerificationRequest
from app.schemas.verify_case_resolution import VerifyCaseResolutionRequest
from app.services import case_management_service
from app.services.sop_service import load_sop


class ExceptionWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.directory = Path(self.temporary_directory.name)
        self.cases_file = self.directory / "cases.json"
        self.audit_file = self.directory / "audit_log.json"
        self.lms_file = self.directory / "LMS_Postings.csv"
        self.external_file = self.directory / "External_Payments.csv"
        self.cases_file.write_text(json.dumps([{
            "case_id": "CASE-TXN1",
            "transaction_id": "TXN1",
            "exception_type": "DUPLICATE_LMS_POSTINGS_FOUND",
            "exception_types": ["DUPLICATE_LMS_POSTINGS_FOUND"],
            "case_status": "OPEN",
            "latest_reconciliation_result": {
                "decision": {
                    "reason_codes": ["DUPLICATE_LMS_POSTINGS_FOUND"],
                },
            },
        }]), encoding="utf-8")
        self.audit_file.write_text("[]", encoding="utf-8")
        self.write_csv(self.lms_file, [
            self.posting("LMS1"),
            self.posting("LMS2"),
        ])
        self.write_csv(self.external_file, [{
            "transaction_id": "TXN1",
            "loan_id": "LOAN1",
            "customer_id": "CUSTOMER1",
            "amount": "600",
            "currency": "USD",
            "payment_status": "SUCCESS",
        }])
        self.patches = patch.multiple(
            case_management_service,
            JSON_DIR=self.directory,
            CASES_FILE=self.cases_file,
            AUDIT_FILE=self.audit_file,
            LMS_FILE=self.lms_file,
            EXTERNAL_FILE=self.external_file,
        )
        self.patches.start()

    def tearDown(self):
        self.patches.stop()
        self.temporary_directory.cleanup()

    @staticmethod
    def posting(posting_id, **overrides):
        return {
            "lms_posting_id": posting_id,
            "transaction_id": "TXN1",
            "loan_id": "LOAN1",
            "customer_id": "CUSTOMER1",
            "amount": "600",
            "currency": "USD",
            "posting_status": "POSTED",
            "posting_date": "2026-12-01T10:00:00",
            **overrides,
        }

    @staticmethod
    def write_csv(path, rows):
        fieldnames = list(rows[0])
        with path.open("w", encoding="utf-8", newline="") as file:
            writer = csv.DictWriter(file, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(rows)

    def operations_request(self, posting_ids=("LMS2",)):
        return OperationsPostingCorrectionRequest(
            reviewer_name="operations-1",
            posting_ids=list(posting_ids),
            duplicate_verified=True,
            comments="Verified the identical duplicate rows.",
            evidence_refs=["LMS_EXPORT_1"],
        )

    def test_duplicate_correction_requires_finance_and_independent_verification(self):
        reviewed = case_management_service.submit_lms_posting_correction_review(
            "CASE-TXN1",
            self.operations_request(),
        )
        self.assertEqual(reviewed["case_status"], "PENDING_FINANCE_APPROVAL")
        self.assertEqual(
            len(case_management_service.read_csv_records(self.lms_file)[1]),
            2,
        )

        with self.assertRaisesRegex(ValueError, "different"):
            case_management_service.submit_lms_posting_correction_approval(
                "CASE-TXN1",
                FinancePostingCorrectionRequest(
                    approver_name="operations-1",
                    decision=PostingCorrectionDecision.APPROVE,
                    comments="Approved",
                ),
            )

        approved = case_management_service.submit_lms_posting_correction_approval(
            "CASE-TXN1",
            FinancePostingCorrectionRequest(
                approver_name="finance-1",
                decision=PostingCorrectionDecision.APPROVE,
                comments="Approved after source review.",
            ),
        )
        self.assertEqual(approved["case_status"], "PENDING_VERIFICATION")
        self.assertEqual(
            [row["lms_posting_id"] for row in case_management_service.read_csv_records(
                self.lms_file
            )[1]],
            ["LMS1"],
        )

        with self.assertRaisesRegex(ValueError, "different"):
            case_management_service.verify_lms_posting_correction(
                "CASE-TXN1",
                VerifyPostingCorrectionRequest(
                    reviewer_name="finance-1",
                    comments="Verified",
                    evidence_refs=["RECON_RUN_1"],
                ),
            )

        resolved = case_management_service.verify_lms_posting_correction(
            "CASE-TXN1",
            VerifyPostingCorrectionRequest(
                reviewer_name="operations-2",
                comments="One settled payment matches the remaining posting.",
                evidence_refs=["RECON_RUN_1"],
            ),
        )
        self.assertEqual(resolved["case_status"], "RESOLVED")
        audit = json.loads(self.audit_file.read_text(encoding="utf-8"))
        self.assertEqual(
            [event["action"] for event in audit],
            [
                "LMS_POSTING_CORRECTION_RECOMMENDED",
                "LMS_POSTING_CORRECTION_APPROVED",
                "LMS_POSTING_ROWS_REMOVED",
                "LMS_POSTING_CORRECTION_VERIFIED",
            ],
        )

    def test_correction_rejects_unsettled_or_nonmatching_payment(self):
        self.write_csv(self.external_file, [{
            "transaction_id": "TXN1",
            "loan_id": "LOAN1",
            "customer_id": "CUSTOMER1",
            "amount": "500",
            "currency": "USD",
            "payment_status": "SUCCESS",
        }])
        with self.assertRaisesRegex(ValueError, "does not match"):
            case_management_service.submit_lms_posting_correction_review(
                "CASE-TXN1",
                self.operations_request(),
            )
        self.assertEqual(
            len(case_management_service.read_csv_records(self.lms_file)[1]),
            2,
        )

    def test_correction_rejects_ambiguous_rows_and_cannot_remove_all_rows(self):
        candidates = case_management_service.get_duplicate_posting_candidates(
            "CASE-TXN1"
        )
        self.assertTrue(candidates["can_correct"])
        with self.assertRaisesRegex(ValueError, "leave at least one"):
            case_management_service.submit_lms_posting_correction_review(
                "CASE-TXN1",
                self.operations_request(("LMS1", "LMS2")),
            )

        self.write_csv(self.lms_file, [
            self.posting("LMS1"),
            self.posting("LMS2", amount="601"),
        ])
        candidates = case_management_service.get_duplicate_posting_candidates(
            "CASE-TXN1"
        )
        self.assertFalse(candidates["can_correct"])
        with self.assertRaisesRegex(ValueError, "not an identical group"):
            case_management_service.submit_lms_posting_correction_review(
                "CASE-TXN1",
                self.operations_request(),
            )

    def test_every_sop_procedure_has_actions_routing_and_closure_criteria(self):
        sop = load_sop()
        workflows = sop["exception_workflows"]
        for reason_code in sop["procedures"]:
            with self.subTest(reason_code=reason_code):
                workflow = workflows[reason_code]
                self.assertTrue(workflow["operations_actions"])
                self.assertTrue(workflow["next_role"])
                self.assertTrue(workflow["escalate_when"])
                self.assertTrue(workflow["closure_criteria"])

    def test_finance_rejects_rows_changed_after_operations_review(self):
        case_management_service.submit_lms_posting_correction_review(
            "CASE-TXN1",
            self.operations_request(),
        )
        self.write_csv(self.lms_file, [
            self.posting("LMS1"),
            self.posting("LMS2", amount="601"),
        ])
        with self.assertRaisesRegex(ValueError, "changed since Operations review"):
            case_management_service.submit_lms_posting_correction_approval(
                "CASE-TXN1",
                FinancePostingCorrectionRequest(
                    approver_name="finance-1",
                    decision=PostingCorrectionDecision.APPROVE,
                    comments="Approved",
                ),
            )
        self.assertEqual(
            len(case_management_service.read_csv_records(self.lms_file)[1]),
            2,
        )

    def test_interrupted_correction_recovers_to_verification_when_rows_are_gone(self):
        case = json.loads(self.cases_file.read_text(encoding="utf-8"))[0]
        case.update({
            "case_status": "CORRECTION_IN_PROGRESS",
            "posting_correction_review": {"posting_ids": ["LMS2"]},
        })
        self.cases_file.write_text(json.dumps([case]), encoding="utf-8")
        self.write_csv(self.lms_file, [self.posting("LMS1")])

        recovered = case_management_service.recover_interrupted_posting_corrections()

        self.assertEqual(recovered[0]["case_status"], "PENDING_VERIFICATION")
        self.assertEqual(recovered[0]["correction_execution_status"], "APPLIED")
        audit = json.loads(self.audit_file.read_text(encoding="utf-8"))
        self.assertEqual(
            audit[-1]["action"],
            "LMS_POSTING_CORRECTION_RECOVERED_APPLIED",
        )

    def test_manager_can_return_escalated_case_to_operations(self):
        case = json.loads(self.cases_file.read_text(encoding="utf-8"))[0]
        case.update({
            "exception_type": "AMOUNT_MISMATCH",
            "exception_types": ["AMOUNT_MISMATCH"],
            "case_status": "ESCALATED",
            "operations_reviewer": "operations-1",
            "latest_reconciliation_result": {
                "decision": {"reason_codes": ["AMOUNT_MISMATCH"]},
            },
        })
        self.cases_file.write_text(json.dumps([case]), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "different person"):
            case_management_service.submit_manager_review(
                "CASE-TXN1",
                ManagerReviewRequest(
                    manager_name="operations-1",
                    decision="RETURN_TO_OPERATIONS",
                    comments="Review the source evidence again.",
                ),
            )
        reviewed = case_management_service.submit_manager_review(
            "CASE-TXN1",
            ManagerReviewRequest(
                manager_name="manager-1",
                decision="RETURN_TO_OPERATIONS",
                comments="Review the source evidence again.",
            ),
        )
        self.assertEqual(reviewed["case_status"], "UNDER_REVIEW")
        self.assertEqual(reviewed["assigned_role"], "OPERATIONS_REVIEWER")

    def test_manager_finance_verification_closes_only_after_source_confirmation(self):
        case = json.loads(self.cases_file.read_text(encoding="utf-8"))[0]
        case.update({
            "exception_type": "AMOUNT_MISMATCH",
            "exception_types": ["AMOUNT_MISMATCH"],
            "case_status": "ESCALATED",
            "operations_reviewer": "operations-1",
            "latest_reconciliation_result": {
                "decision": {"reason_codes": ["AMOUNT_MISMATCH"]},
            },
        })
        self.cases_file.write_text(json.dumps([case]), encoding="utf-8")
        referred = case_management_service.submit_manager_review(
            "CASE-TXN1",
            ManagerReviewRequest(
                manager_name="manager-1",
                decision="REFER_TO_FINANCE",
                comments="Financial amount discrepancy requires Finance review.",
            ),
        )
        self.assertEqual(referred["case_status"], "PENDING_FINANCE_APPROVAL")

        approved = case_management_service.submit_finance_approval(
            "CASE-TXN1",
            FinanceApprovalRequest(
                approver_name="finance-1",
                decision=FinanceDecision.APPROVE,
                comments="Approved for manual source correction.",
            ),
        )
        self.assertEqual(approved["case_status"], "PENDING_VERIFICATION")

        with self.assertRaisesRegex(ValueError, "source-owner action"):
            case_management_service.verify_case_resolution(
                "CASE-TXN1",
                VerifyCaseResolutionRequest(
                    reviewer_name="operations-2",
                    comments="Not completed.",
                    evidence_refs=["SOURCE_CHECK_1"],
                    source_action_completed=False,
                ),
            )
        resolved = case_management_service.verify_case_resolution(
            "CASE-TXN1",
            VerifyCaseResolutionRequest(
                reviewer_name="operations-2",
                comments="The external source correction was verified.",
                evidence_refs=["SOURCE_CHECK_1", "RECON_RUN_2"],
                source_action_completed=True,
            ),
        )
        self.assertEqual(resolved["case_status"], "RESOLVED")

    def test_refund_approval_waits_for_manual_execution_and_both_verifications(self):
        case = json.loads(self.cases_file.read_text(encoding="utf-8"))[0]
        case.update({
            "exception_type": "PAYMENT_AFTER_LOAN_CLOSURE",
            "exception_types": ["PAYMENT_AFTER_LOAN_CLOSURE"],
            "latest_reconciliation_result": {
                "decision": {"reason_codes": ["PAYMENT_AFTER_LOAN_CLOSURE"]},
            },
        })
        self.cases_file.write_text(json.dumps([case]), encoding="utf-8")
        checks = OperationsChecks(
            closure_timing_verified=True,
            closure_statement_verified=True,
            settlement_verified=True,
            suspense_verified=True,
            previous_refund_checked=True,
            refund_destination_verified=True,
            sop_reviewed=True,
        )
        reviewed = case_management_service.submit_operations_review(
            "CASE-TXN1",
            OperationsReviewRequest(
                reviewer_name="operations-1",
                decision=OperationsDecision.RECOMMEND_REFUND,
                checks=checks,
                comments="All required refund checks passed.",
                recommended_amount="600",
                currency="USD",
            ),
        )
        self.assertEqual(reviewed["case_status"], "PENDING_FINANCE_APPROVAL")
        self.assertEqual(reviewed["assigned_role"], "FINANCE_APPROVER")

        approved = case_management_service.submit_finance_approval(
            "CASE-TXN1",
            FinanceApprovalRequest(
                approver_name="finance-1",
                decision=FinanceDecision.APPROVE,
                comments="Approved; refund must be executed manually.",
                approved_amount="600",
                currency="USD",
            ),
        )
        self.assertEqual(approved["case_status"], "PENDING_VERIFICATION")
        self.assertEqual(approved["refund_execution_status"], "APPROVED_NOT_EXECUTED")

        with self.assertRaisesRegex(ValueError, "both be confirmed"):
            case_management_service.verify_refund_resolution(
                "CASE-TXN1",
                RefundVerificationRequest(
                    reviewer_name="operations-2",
                    refund_reference="REF-1",
                    settlement_verified=True,
                    accounting_verified=False,
                    comments="Accounting confirmation missing.",
                    evidence_refs=["BANK_TXN_1"],
                ),
            )
        resolved = case_management_service.verify_refund_resolution(
            "CASE-TXN1",
            RefundVerificationRequest(
                reviewer_name="operations-2",
                refund_reference="REF-1",
                settlement_verified=True,
                accounting_verified=True,
                comments="Refund settlement and accounting verified.",
                evidence_refs=["BANK_TXN_1", "LMS_LEDGER_1"],
            ),
        )
        self.assertEqual(resolved["case_status"], "RESOLVED")
        self.assertEqual(resolved["refund_verification_status"], "VERIFIED")

    def test_refund_recommendation_is_rejected_for_non_post_closure_case(self):
        with self.assertRaisesRegex(ValueError, "only for a post-closure"):
            case_management_service.submit_operations_review(
                "CASE-TXN1",
                OperationsReviewRequest(
                    reviewer_name="operations-1",
                    decision=OperationsDecision.RECOMMEND_REFUND,
                    checks=OperationsChecks(
                        closure_timing_verified=True,
                        closure_statement_verified=True,
                        settlement_verified=True,
                        suspense_verified=True,
                        previous_refund_checked=True,
                        refund_destination_verified=True,
                        sop_reviewed=True,
                    ),
                    comments="All checks passed.",
                    recommended_amount="600",
                    currency="USD",
                ),
            )


if __name__ == "__main__":
    unittest.main()
