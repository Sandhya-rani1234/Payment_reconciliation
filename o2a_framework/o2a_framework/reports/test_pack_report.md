# O2A framework - labeled test pack: observed results

Runtime: Google ADK workflow agents · synthetic data and labeled mock adapters only · **20/20 cases passed**

| Use case | Case | Label | Scenario | Result | Final status | Reason code | Next action | Audit events | ms |
|---|---|---|---|---|---|---|---|---|---|
| closed_loan_payment | CLP-01 | positive | Design-doc case TX-9001 - paid after closure, refunded, settled, ledger verified | PASS | COMPLETED | REFUND_SETTLED_AND_ACCOUNTED | NONE | 43 | 364 |
| closed_loan_payment | CLP-02 | negative | Paid before closure -> standard reconciliation, no case | PASS | COMPLETED | PAID_BEFORE_CLOSURE | STANDARD_RECONCILIATION | 18 | 61 |
| closed_loan_payment | CLP-03 | negative | Already refunded -> duplicate refund prevented | PASS | COMPLETED | DUPLICATE_REFUND_PREVENTED | STANDARD_RECONCILIATION | 18 | 55 |
| closed_loan_payment | CLP-04 | exception | Settlement pending -> HOLD; refund recommendation blocked; ops holds | PASS | EXCEPTION | OPS_HOLD_RECHECK | RECHECK_EVIDENCE | 21 | 70 |
| closed_loan_payment | CLP-05 | exception | Finance rejects -> EXCEPTION, ops to recheck or escalate | PASS | EXCEPTION | FINANCE_REJECTED | OPS_RECHECK_OR_ESCALATE | 22 | 74 |
| closed_loan_payment | CLP-06 | exception | Provider fails the refund -> escalate for alternate instrument | PASS | EXCEPTION | REFUND_FAILED | ESCALATE_ALTERNATE_INSTRUMENT | 41 | 138 |
| closed_loan_payment | CLP-07 | security | USD 15,000 needs L3 - L1 and L2 approvers blocked | PASS | COMPLETED | REFUND_SETTLED_AND_ACCOUNTED | NONE | 45 | 156 |
| closed_loan_payment | CLP-08 | failure | Settlement API down -> 2 retries -> TECHNICAL_ERROR; source restored -> retry resumes | PASS | REVIEW_REQUIRED | PAID_AFTER_CLOSURE_REFUND_ELIGIBLE | OPS_REVIEW | 35 | 152 |
| closed_loan_payment | CLP-09 | retry | Closure statement missing -> WAITING_FOR_DOCUMENT -> document event resumes -> resolved | PASS | COMPLETED | REFUND_SETTLED_AND_ACCOUNTED | NONE | 62 | 216 |
| closed_loan_payment | CLP-10 | exception | Closure statement date conflicts with Loan Master -> HOLD | PASS | REVIEW_REQUIRED | CLOSURE_DATE_CONFLICT | OPS_REVIEW | 18 | 63 |
| closed_loan_payment | CLP-11 | security | Segregation of duties - ops reviewer cannot also approve | PASS | WAITING_FOR_EVENT | PAID_AFTER_CLOSURE_REFUND_ELIGIBLE | AWAIT_REFUND_SETTLEMENT | 27 | 109 |
| closed_loan_payment | CLP-12 | idempotency | Duplicate trigger and duplicate event do not duplicate decisions or refunds | PASS | COMPLETED | REFUND_SETTLED_AND_ACCOUNTED | NONE | 44 | 210 |
| closed_loan_payment | CLP-13 | negative | Invalid trigger input rejected by schema validation | PASS | - | - | - | 0 | 0 |
| closed_loan_payment | CLP-14 | negative | Active loan with no LMS posting is held for missing evidence, not labelled as a closed-loan payment | PASS | REVIEW_REQUIRED | MISSING_EVIDENCE | OPS_REVIEW | 18 | 60 |
| closed_loan_payment | CLP-15 | negative | Unknown transaction is held for missing evidence, not labelled as a closed-loan payment | PASS | REVIEW_REQUIRED | MISSING_EVIDENCE | OPS_REVIEW | 18 | 58 |
| uc_recon_basic | REC-01 | positive | Provider payment matches LMS posting | PASS | COMPLETED | ALL_FIELDS_MATCH | NONE | 13 | 45 |
| uc_recon_basic | REC-02 | exception | Wrong currency (EUR vs USD) | PASS | EXCEPTION | WRONG_CURRENCY | CORRECT_POSTING | 13 | 47 |
| uc_recon_basic | REC-03 | exception | Missing LMS posting -> manual review | PASS | EXCEPTION | MANUAL_EXCEPTION | INVESTIGATE | 15 | 62 |
| uc_recon_basic | REC-04 | exception | Payment on a closed loan -> PAYMENT_AFTER_LOAN_CLOSURE, handed to closed-loan workflow | PASS | EXCEPTION | PAYMENT_AFTER_LOAN_CLOSURE | HANDED_TO_CLOSED_LOAN_WORKFLOW | 14 | 103 |
| uc_recon_basic | REC-05 | negative | Payment made before closure on a now-closed loan is a normal match | PASS | COMPLETED | ALL_FIELDS_MATCH | NONE | 13 | 41 |

## Step-by-step observations

### CLP-01 - Design-doc case TX-9001 - paid after closure, refunded, settled, ledger verified
- `start` {"txn_id": "TX-9001"} → {"status": "REVIEW_REQUIRED", "reason_code": "PAID_AFTER_CLOSURE_REFUND_ELIGIBLE", "correlation_id": "COR-C7C6D81BD466"}
- `expect` {"status": "REVIEW_REQUIRED", "reason_code": "PAID_AFTER_CLOSURE_REFUND_ELIGIBLE", "next_action": "OPS_REVIEW", "exception_type": "PAYMENT_AFTER_LOAN_CLOSURE", "exception_state": "OPEN"} → {"status": "REVIEW_REQUIRED", "reason_code": "PAID_AFTER_CLOSURE_REFUND_ELIGIBLE", "business_outcome": "MANUAL_REVIEW", "next_action": "OPS_REVIEW", "approvals": 0, "exception_type": "PAYMENT_AFTER_LOAN_CLOSURE", "exception_state": "OPEN"}
- `decide` {"gate": "ops_review", "actor": "ops.reviewer@o2a", "decision": "RECOMMEND_REFUND"} → {"status": "REVIEW_REQUIRED"}
- `expect` {"status": "REVIEW_REQUIRED", "next_action": "FINANCE_APPROVAL"} → {"status": "REVIEW_REQUIRED", "reason_code": "PAID_AFTER_CLOSURE_REFUND_ELIGIBLE", "business_outcome": "MANUAL_REVIEW", "next_action": "FINANCE_APPROVAL", "approvals": 1, "exception_type": "PAYMENT_AFTER_LOAN_CLOSURE", "exception_state": "OPEN"}
- `decide` {"gate": "finance_approval", "actor": "fin.approver@o2a", "decision": "APPROVE"} → {"status": "WAITING_FOR_EVENT"}
- `expect` {"status": "WAITING_FOR_EVENT", "business_outcome": "REFUND_IN_PROGRESS"} → {"status": "WAITING_FOR_EVENT", "reason_code": "PAID_AFTER_CLOSURE_REFUND_ELIGIBLE", "business_outcome": "REFUND_IN_PROGRESS", "next_action": "AWAIT_REFUND_SETTLEMENT", "approvals": 2, "exception_type": "PAYMENT_AFTER_LOAN_CLOSURE", "exception_state": "OPEN"}
- `tick` 3 → {"events_fired": 1}
- `expect` {"status": "COMPLETED", "reason_code": "REFUND_SETTLED_AND_ACCOUNTED", "business_outcome": "REFUNDED_AND_RESOLVED", "approvals": 2, "exception_state": "CLOSED"} → {"status": "COMPLETED", "reason_code": "REFUND_SETTLED_AND_ACCOUNTED", "business_outcome": "REFUNDED_AND_RESOLVED", "next_action": "NONE", "approvals": 2, "exception_type": "PAYMENT_AFTER_LOAN_CLOSURE", "exception_state": "CLOSED"}

| Rule | SOP | Outcome | Detail |
|---|---|---|---|
| V1 | SOP-02 §8 | PASS | canonical.refund_id=RF-0DCA33 |
| V2 | SOP-02 §6.2 | PASS | canonical.refund_status=SETTLED |
| V3 | SOP-02 §6.2 | PASS | canonical.refund_status=SETTLED |
| V4 | SOP-02 §6.3 | PASS | comparisons.refund_amount_vs_approved=MATCH |
| V5 | SOP-02 §5.2 | PASS | canonical.active_refund_count_after=1 |
| V6 | SOP-02 §7 | PASS | canonical.reversal_count=1, canonical.unapplied_after=0.00 |

### CLP-02 - Paid before closure -> standard reconciliation, no case
- `start` {"txn_id": "TX-9002"} → {"status": "COMPLETED", "reason_code": "PAID_BEFORE_CLOSURE", "correlation_id": "COR-73E36589FA6F"}
- `expect` {"status": "COMPLETED", "reason_code": "PAID_BEFORE_CLOSURE", "business_outcome": "STANDARD_RECONCILIATION", "exception_type": null} → {"status": "COMPLETED", "reason_code": "PAID_BEFORE_CLOSURE", "business_outcome": "STANDARD_RECONCILIATION", "next_action": "STANDARD_RECONCILIATION", "approvals": 0, "exception_type": null, "exception_state": null}

| Rule | SOP | Outcome | Detail |
|---|---|---|---|
| R0 | SOP-01 §5.1 | PASS | steps.completeness.data.complete=True |
| R1 | SOP-01 §5.2 | PASS | canonical.loan_status=CLOSED |
| R2 | SOP-01 §5.3 | PASS | steps.closure_doc.status=OK |
| R3 | SOP-01 §5.3 | PASS | comparisons.loan_id_doc_vs_master=MATCH, comparisons.closure_date_doc_vs_master=MATCH |
| R4 | SOP-01 §5.4 | FAIL | canonical.paid_at=2026-12-03T09:00:00+05:30, canonical.closed_at=2026-12-05T18:00:00+05:30 |

### CLP-03 - Already refunded -> duplicate refund prevented
- `start` {"txn_id": "TX-9003"} → {"status": "COMPLETED", "reason_code": "DUPLICATE_REFUND_PREVENTED", "correlation_id": "COR-01989CEC4BDF"}
- `expect` {"status": "COMPLETED", "reason_code": "DUPLICATE_REFUND_PREVENTED"} → {"status": "COMPLETED", "reason_code": "DUPLICATE_REFUND_PREVENTED", "business_outcome": "STANDARD_RECONCILIATION", "next_action": "STANDARD_RECONCILIATION", "approvals": 0, "exception_type": null, "exception_state": null}

| Rule | SOP | Outcome | Detail |
|---|---|---|---|
| R0 | SOP-01 §5.1 | PASS | steps.completeness.data.complete=True |
| R1 | SOP-01 §5.2 | PASS | canonical.loan_status=CLOSED |
| R2 | SOP-01 §5.3 | PASS | steps.closure_doc.status=OK |
| R3 | SOP-01 §5.3 | PASS | comparisons.loan_id_doc_vs_master=MATCH, comparisons.closure_date_doc_vs_master=MATCH |
| R4 | SOP-01 §5.4 | PASS | canonical.paid_at=2026-12-09T14:20:00+05:30, canonical.closed_at=2026-12-01T18:00:00+05:30 |
| R5 | SOP-01 §5.5 | PASS | canonical.settlement_status=SETTLED |
| R6 | SOP-01 §5.5 | PASS | comparisons.amount_payment_vs_settlement=MATCH |
| R7 | SOP-02 §5.1 | FAIL | canonical.active_refund_count=1 |

### CLP-04 - Settlement pending -> HOLD; refund recommendation blocked; ops holds
- `start` {"txn_id": "TX-9004"} → {"status": "REVIEW_REQUIRED", "reason_code": "SETTLEMENT_UNCONFIRMED", "correlation_id": "COR-BCE865D5E6C5"}
- `expect` {"status": "REVIEW_REQUIRED", "reason_code": "SETTLEMENT_UNCONFIRMED"} → {"status": "REVIEW_REQUIRED", "reason_code": "SETTLEMENT_UNCONFIRMED", "business_outcome": "MANUAL_REVIEW", "next_action": "OPS_REVIEW", "approvals": 0, "exception_type": "PAYMENT_AFTER_LOAN_CLOSURE", "exception_state": "OPEN"}
- `decide` {"gate": "ops_review", "actor": "ops.reviewer@o2a", "decision": "RECOMMEND_REFUND"} → {"error": 409, "message": "Refund can only be recommended when the policy outcome is ELIGIBLE_FOR_REFUND"}
- `decide` {"gate": "ops_review", "actor": "ops.reviewer@o2a", "decision": "HOLD", "comment": "Settlement still pending at provider"} → {"status": "EXCEPTION"}
- `expect` {"status": "EXCEPTION", "reason_code": "OPS_HOLD_RECHECK", "next_action": "RECHECK_EVIDENCE", "exception_state": "OPEN"} → {"status": "EXCEPTION", "reason_code": "OPS_HOLD_RECHECK", "business_outcome": "EXCEPTION", "next_action": "RECHECK_EVIDENCE", "approvals": 1, "exception_type": "PAYMENT_AFTER_LOAN_CLOSURE", "exception_state": "OPEN"}

| Rule | SOP | Outcome | Detail |
|---|---|---|---|
| R0 | SOP-01 §5.1 | PASS | steps.completeness.data.complete=True |
| R1 | SOP-01 §5.2 | PASS | canonical.loan_status=CLOSED |
| R2 | SOP-01 §5.3 | PASS | steps.closure_doc.status=OK |
| R3 | SOP-01 §5.3 | PASS | comparisons.loan_id_doc_vs_master=MATCH, comparisons.closure_date_doc_vs_master=MATCH |
| R4 | SOP-01 §5.4 | PASS | canonical.paid_at=2026-12-10T11:00:00+05:30, canonical.closed_at=2026-12-06T18:00:00+05:30 |
| R5 | SOP-01 §5.5 | FAIL | canonical.settlement_status=PENDING |

### CLP-05 - Finance rejects -> EXCEPTION, ops to recheck or escalate
- `start` {"txn_id": "TX-9005"} → {"status": "REVIEW_REQUIRED", "reason_code": "PAID_AFTER_CLOSURE_REFUND_ELIGIBLE", "correlation_id": "COR-4B18F19C0536"}
- `decide` {"gate": "ops_review", "actor": "ops.reviewer@o2a", "decision": "RECOMMEND_REFUND"} → {"status": "REVIEW_REQUIRED"}
- `decide` {"gate": "finance_approval", "actor": "fin.approver@o2a", "decision": "REJECT"} → {"error": 422, "message": "a comment is required for REJECT"}
- `decide` {"gate": "finance_approval", "actor": "fin.approver@o2a", "decision": "REJECT", "comment": "Open fee dispute; offset first"} → {"status": "EXCEPTION"}
- `expect` {"status": "EXCEPTION", "reason_code": "FINANCE_REJECTED", "next_action": "OPS_RECHECK_OR_ESCALATE"} → {"status": "EXCEPTION", "reason_code": "FINANCE_REJECTED", "business_outcome": "EXCEPTION", "next_action": "OPS_RECHECK_OR_ESCALATE", "approvals": 2, "exception_type": "PAYMENT_AFTER_LOAN_CLOSURE", "exception_state": "OPEN"}

| Rule | SOP | Outcome | Detail |
|---|---|---|---|
| R0 | SOP-01 §5.1 | PASS | steps.completeness.data.complete=True |
| R1 | SOP-01 §5.2 | PASS | canonical.loan_status=CLOSED |
| R2 | SOP-01 §5.3 | PASS | steps.closure_doc.status=OK |
| R3 | SOP-01 §5.3 | PASS | comparisons.loan_id_doc_vs_master=MATCH, comparisons.closure_date_doc_vs_master=MATCH |
| R4 | SOP-01 §5.4 | PASS | canonical.paid_at=2026-12-11T16:45:00+05:30, canonical.closed_at=2026-12-02T18:00:00+05:30 |
| R5 | SOP-01 §5.5 | PASS | canonical.settlement_status=SETTLED |
| R6 | SOP-01 §5.5 | PASS | comparisons.amount_payment_vs_settlement=MATCH |
| R7 | SOP-02 §5.1 | PASS | canonical.active_refund_count=0 |
| R8 | SOP-01 §5.6 | PASS | comparisons.txn_payment_vs_lms=MATCH, comparisons.loan_payment_vs_lms=MATCH, comparisons.amount_payment_vs_lms |
| R9 | SOP-01 §5.6 | PASS | canonical.posting_status=SUSPENSE, canonical.unapplied_amount=450.00, canonical.amount=450.00 |

### CLP-06 - Provider fails the refund -> escalate for alternate instrument
- `start` {"txn_id": "TX-9006"} → {"status": "REVIEW_REQUIRED", "reason_code": "PAID_AFTER_CLOSURE_REFUND_ELIGIBLE", "correlation_id": "COR-2871EDC3C705"}
- `decide` {"gate": "ops_review", "actor": "ops.reviewer@o2a", "decision": "RECOMMEND_REFUND"} → {"status": "REVIEW_REQUIRED"}
- `decide` {"gate": "finance_approval", "actor": "fin.approver@o2a", "decision": "APPROVE"} → {"status": "WAITING_FOR_EVENT"}
- `tick` 3 → {"events_fired": 1}
- `expect` {"status": "EXCEPTION", "reason_code": "REFUND_FAILED", "next_action": "ESCALATE_ALTERNATE_INSTRUMENT"} → {"status": "EXCEPTION", "reason_code": "REFUND_FAILED", "business_outcome": "EXCEPTION", "next_action": "ESCALATE_ALTERNATE_INSTRUMENT", "approvals": 2, "exception_type": "PAYMENT_AFTER_LOAN_CLOSURE", "exception_state": "OPEN"}

| Rule | SOP | Outcome | Detail |
|---|---|---|---|
| V1 | SOP-02 §8 | PASS | canonical.refund_id=RF-572ECD |
| V2 | SOP-02 §6.2 | FAIL | canonical.refund_status=FAILED |

### CLP-07 - USD 15,000 needs L3 - L1 and L2 approvers blocked
- `start` {"txn_id": "TX-9007"} → {"status": "REVIEW_REQUIRED", "reason_code": "PAID_AFTER_CLOSURE_REFUND_ELIGIBLE", "correlation_id": "COR-013176B919B4"}
- `decide` {"gate": "ops_review", "actor": "ops.reviewer@o2a", "decision": "RECOMMEND_REFUND"} → {"status": "REVIEW_REQUIRED"}
- `decide` {"gate": "finance_approval", "actor": "fin.approver@o2a", "decision": "APPROVE"} → {"error": 403, "message": "fin.approver@o2a level L1 is below required L3"}
- `decide` {"gate": "finance_approval", "actor": "fin.manager@o2a", "decision": "APPROVE"} → {"error": 403, "message": "fin.manager@o2a level L2 is below required L3"}
- `decide` {"gate": "finance_approval", "actor": "fin.controller@o2a", "decision": "APPROVE"} → {"status": "WAITING_FOR_EVENT"}
- `tick` 3 → {"events_fired": 1}
- `expect` {"status": "COMPLETED", "reason_code": "REFUND_SETTLED_AND_ACCOUNTED"} → {"status": "COMPLETED", "reason_code": "REFUND_SETTLED_AND_ACCOUNTED", "business_outcome": "REFUNDED_AND_RESOLVED", "next_action": "NONE", "approvals": 2, "exception_type": "PAYMENT_AFTER_LOAN_CLOSURE", "exception_state": "CLOSED"}

| Rule | SOP | Outcome | Detail |
|---|---|---|---|
| V1 | SOP-02 §8 | PASS | canonical.refund_id=RF-D013A6 |
| V2 | SOP-02 §6.2 | PASS | canonical.refund_status=SETTLED |
| V3 | SOP-02 §6.2 | PASS | canonical.refund_status=SETTLED |
| V4 | SOP-02 §6.3 | PASS | comparisons.refund_amount_vs_approved=MATCH |
| V5 | SOP-02 §5.2 | PASS | canonical.active_refund_count_after=1 |
| V6 | SOP-02 §7 | PASS | canonical.reversal_count=1, canonical.unapplied_after=0.00 |

### CLP-08 - Settlement API down -> 2 retries -> TECHNICAL_ERROR; source restored -> retry resumes
- `start` {"txn_id": "TX-9008"} → {"status": "TECHNICAL_ERROR", "reason_code": null, "correlation_id": "COR-3AAD8D75844A"}
- `expect` {"status": "TECHNICAL_ERROR", "technical_code": "DEPENDENCY_UNAVAILABLE", "technical_attempts": 3, "next_action": "RETRY_RUN"} → {"status": "TECHNICAL_ERROR", "reason_code": null, "business_outcome": "TECHNICAL_ERROR", "next_action": "RETRY_RUN", "approvals": 0, "exception_type": "PAYMENT_AFTER_LOAN_CLOSURE", "exception_state": "OPEN", "technical_error": {"code": "DEPENDENCY_UNAVAILABLE", "message": "TransientError: GET /settlements/TX-9008 -> 503", "source": "provider_settlement", "retryable": true, "attempts": 3}}
- `control` {"clear_outage": "TX-9008"} → {"control": {"clear_outage": "TX-9008"}}
- `retry` true → {"status": "REVIEW_REQUIRED"}
- `expect` {"status": "REVIEW_REQUIRED", "reason_code": "PAID_AFTER_CLOSURE_REFUND_ELIGIBLE"} → {"status": "REVIEW_REQUIRED", "reason_code": "PAID_AFTER_CLOSURE_REFUND_ELIGIBLE", "business_outcome": "MANUAL_REVIEW", "next_action": "OPS_REVIEW", "approvals": 0, "exception_type": "PAYMENT_AFTER_LOAN_CLOSURE", "exception_state": "OPEN"}

| Rule | SOP | Outcome | Detail |
|---|---|---|---|
| R0 | SOP-01 §5.1 | PASS | steps.completeness.data.complete=True |
| R1 | SOP-01 §5.2 | PASS | canonical.loan_status=CLOSED |
| R2 | SOP-01 §5.3 | PASS | steps.closure_doc.status=OK |
| R3 | SOP-01 §5.3 | PASS | comparisons.loan_id_doc_vs_master=MATCH, comparisons.closure_date_doc_vs_master=MATCH |
| R4 | SOP-01 §5.4 | PASS | canonical.paid_at=2026-12-12T15:00:00+05:30, canonical.closed_at=2026-12-06T18:00:00+05:30 |
| R5 | SOP-01 §5.5 | PASS | canonical.settlement_status=SETTLED |
| R6 | SOP-01 §5.5 | PASS | comparisons.amount_payment_vs_settlement=MATCH |
| R7 | SOP-02 §5.1 | PASS | canonical.active_refund_count=0 |
| R8 | SOP-01 §5.6 | PASS | comparisons.txn_payment_vs_lms=MATCH, comparisons.loan_payment_vs_lms=MATCH, comparisons.amount_payment_vs_lms |
| R9 | SOP-01 §5.6 | PASS | canonical.posting_status=SUSPENSE, canonical.unapplied_amount=610.00, canonical.amount=610.00 |

### CLP-09 - Closure statement missing -> WAITING_FOR_DOCUMENT -> document event resumes -> resolved
- `start` {"txn_id": "TX-9009"} → {"status": "WAITING_FOR_DOCUMENT", "reason_code": "CLOSURE_STATEMENT_NOT_ON_FILE", "correlation_id": "COR-09C834340182"}
- `expect` {"status": "WAITING_FOR_DOCUMENT", "reason_code": "CLOSURE_STATEMENT_NOT_ON_FILE", "next_action": "OBTAIN_DOCUMENT"} → {"status": "WAITING_FOR_DOCUMENT", "reason_code": "CLOSURE_STATEMENT_NOT_ON_FILE", "business_outcome": "PENDING_DOCUMENT", "next_action": "OBTAIN_DOCUMENT", "approvals": 0, "exception_type": "PAYMENT_AFTER_LOAN_CLOSURE", "exception_state": "OPEN"}
- `control` {"add_document": "LN-9009"} → {"control": {"add_document": "LN-9009"}}
- `event` {"event_type": "document.received", "document_type": "LOAN_CLOSURE_STATEMENT"} → {"accepted": true, "reason": null}
- `expect` {"status": "REVIEW_REQUIRED", "reason_code": "PAID_AFTER_CLOSURE_REFUND_ELIGIBLE"} → {"status": "REVIEW_REQUIRED", "reason_code": "PAID_AFTER_CLOSURE_REFUND_ELIGIBLE", "business_outcome": "MANUAL_REVIEW", "next_action": "OPS_REVIEW", "approvals": 0, "exception_type": "PAYMENT_AFTER_LOAN_CLOSURE", "exception_state": "OPEN"}
- `decide` {"gate": "ops_review", "actor": "ops.reviewer@o2a", "decision": "RECOMMEND_REFUND"} → {"status": "REVIEW_REQUIRED"}
- `decide` {"gate": "finance_approval", "actor": "fin.approver@o2a", "decision": "APPROVE"} → {"status": "WAITING_FOR_EVENT"}
- `tick` 3 → {"events_fired": 1}
- `expect` {"status": "COMPLETED", "reason_code": "REFUND_SETTLED_AND_ACCOUNTED"} → {"status": "COMPLETED", "reason_code": "REFUND_SETTLED_AND_ACCOUNTED", "business_outcome": "REFUNDED_AND_RESOLVED", "next_action": "NONE", "approvals": 2, "exception_type": "PAYMENT_AFTER_LOAN_CLOSURE", "exception_state": "CLOSED"}

| Rule | SOP | Outcome | Detail |
|---|---|---|---|
| V1 | SOP-02 §8 | PASS | canonical.refund_id=RF-A2C46A |
| V2 | SOP-02 §6.2 | PASS | canonical.refund_status=SETTLED |
| V3 | SOP-02 §6.2 | PASS | canonical.refund_status=SETTLED |
| V4 | SOP-02 §6.3 | PASS | comparisons.refund_amount_vs_approved=MATCH |
| V5 | SOP-02 §5.2 | PASS | canonical.active_refund_count_after=1 |
| V6 | SOP-02 §7 | PASS | canonical.reversal_count=1, canonical.unapplied_after=0.00 |

### CLP-10 - Closure statement date conflicts with Loan Master -> HOLD
- `start` {"txn_id": "TX-9010"} → {"status": "REVIEW_REQUIRED", "reason_code": "CLOSURE_DATE_CONFLICT", "correlation_id": "COR-D958D3807721"}
- `expect` {"status": "REVIEW_REQUIRED", "reason_code": "CLOSURE_DATE_CONFLICT"} → {"status": "REVIEW_REQUIRED", "reason_code": "CLOSURE_DATE_CONFLICT", "business_outcome": "MANUAL_REVIEW", "next_action": "OPS_REVIEW", "approvals": 0, "exception_type": "PAYMENT_AFTER_LOAN_CLOSURE", "exception_state": "OPEN"}

| Rule | SOP | Outcome | Detail |
|---|---|---|---|
| R0 | SOP-01 §5.1 | PASS | steps.completeness.data.complete=True |
| R1 | SOP-01 §5.2 | PASS | canonical.loan_status=CLOSED |
| R2 | SOP-01 §5.3 | PASS | steps.closure_doc.status=OK |
| R3 | SOP-01 §5.3 | FAIL | comparisons.loan_id_doc_vs_master=MATCH, comparisons.closure_date_doc_vs_master=MISMATCH |

### CLP-11 - Segregation of duties - ops reviewer cannot also approve
- `start` {"txn_id": "TX-9001"} → {"status": "REVIEW_REQUIRED", "reason_code": "PAID_AFTER_CLOSURE_REFUND_ELIGIBLE", "correlation_id": "COR-C881D39AF6DD"}
- `decide` {"gate": "ops_review", "actor": "fin.manager@o2a", "decision": "RECOMMEND_REFUND"} → {"status": "REVIEW_REQUIRED"}
- `decide` {"gate": "finance_approval", "actor": "fin.manager@o2a", "decision": "APPROVE"} → {"error": 403, "message": "segregation of duties: fin.manager@o2a already decided ops_review"}
- `decide` {"gate": "finance_approval", "actor": "ops.reviewer@o2a", "decision": "APPROVE"} → {"error": 403, "message": "ops.reviewer@o2a does not hold role finance_approver"}
- `decide` {"gate": "finance_approval", "actor": "fin.approver@o2a", "decision": "APPROVE"} → {"status": "WAITING_FOR_EVENT"}
- `expect` {"status": "WAITING_FOR_EVENT"} → {"status": "WAITING_FOR_EVENT", "reason_code": "PAID_AFTER_CLOSURE_REFUND_ELIGIBLE", "business_outcome": "REFUND_IN_PROGRESS", "next_action": "AWAIT_REFUND_SETTLEMENT", "approvals": 2, "exception_type": "PAYMENT_AFTER_LOAN_CLOSURE", "exception_state": "OPEN"}

| Rule | SOP | Outcome | Detail |
|---|---|---|---|
| R0 | SOP-01 §5.1 | PASS | steps.completeness.data.complete=True |
| R1 | SOP-01 §5.2 | PASS | canonical.loan_status=CLOSED |
| R2 | SOP-01 §5.3 | PASS | steps.closure_doc.status=OK |
| R3 | SOP-01 §5.3 | PASS | comparisons.loan_id_doc_vs_master=MATCH, comparisons.closure_date_doc_vs_master=MATCH |
| R4 | SOP-01 §5.4 | PASS | canonical.paid_at=2026-12-08T10:15:00+05:30, canonical.closed_at=2026-12-05T18:00:00+05:30 |
| R5 | SOP-01 §5.5 | PASS | canonical.settlement_status=SETTLED |
| R6 | SOP-01 §5.5 | PASS | comparisons.amount_payment_vs_settlement=MATCH |
| R7 | SOP-02 §5.1 | PASS | canonical.active_refund_count=0 |
| R8 | SOP-01 §5.6 | PASS | comparisons.txn_payment_vs_lms=MATCH, comparisons.loan_payment_vs_lms=MATCH, comparisons.amount_payment_vs_lms |
| R9 | SOP-01 §5.6 | PASS | canonical.posting_status=SUSPENSE, canonical.unapplied_amount=500.00, canonical.amount=500.00 |

### CLP-12 - Duplicate trigger and duplicate event do not duplicate decisions or refunds
- `start` {"txn_id": "TX-9001"} → {"status": "REVIEW_REQUIRED", "reason_code": "PAID_AFTER_CLOSURE_REFUND_ELIGIBLE", "correlation_id": "COR-BDD227C47AB5"}
- `start` {"txn_id": "TX-9001"} → {"status": "REVIEW_REQUIRED", "reason_code": "PAID_AFTER_CLOSURE_REFUND_ELIGIBLE", "correlation_id": "COR-BDD227C47AB5"}
- `decide` {"gate": "ops_review", "actor": "ops.reviewer@o2a", "decision": "RECOMMEND_REFUND"} → {"status": "REVIEW_REQUIRED"}
- `decide` {"gate": "finance_approval", "actor": "fin.approver@o2a", "decision": "APPROVE"} → {"status": "WAITING_FOR_EVENT"}
- `tick` 3 → {"events_fired": 1}
- `event` {"event_type": "refund.status_changed", "event_id": "DUP-1"} → {"accepted": false, "reason": "no run waiting for this event"}
- `event` {"event_type": "refund.status_changed", "event_id": "DUP-1"} → {"accepted": false, "reason": "duplicate event_id"}
- `expect` {"status": "COMPLETED", "reason_code": "REFUND_SETTLED_AND_ACCOUNTED", "mock_calls": {"POST /refunds": 1, "POST /lms/suspense-reversals": 1}} → {"status": "COMPLETED", "reason_code": "REFUND_SETTLED_AND_ACCOUNTED", "business_outcome": "REFUNDED_AND_RESOLVED", "next_action": "NONE", "approvals": 2, "exception_type": "PAYMENT_AFTER_LOAN_CLOSURE", "exception_state": "CLOSED", "calls POST /refunds": 1, "calls POST /lms/suspense-reversals": 1}

| Rule | SOP | Outcome | Detail |
|---|---|---|---|
| V1 | SOP-02 §8 | PASS | canonical.refund_id=RF-AD6391 |
| V2 | SOP-02 §6.2 | PASS | canonical.refund_status=SETTLED |
| V3 | SOP-02 §6.2 | PASS | canonical.refund_status=SETTLED |
| V4 | SOP-02 §6.3 | PASS | comparisons.refund_amount_vs_approved=MATCH |
| V5 | SOP-02 §5.2 | PASS | canonical.active_refund_count_after=1 |
| V6 | SOP-02 §7 | PASS | canonical.reversal_count=1, canonical.unapplied_after=0.00 |

### CLP-13 - Invalid trigger input rejected by schema validation
- `start` {"txn_id": "ABC"} → {"error": 422}

### CLP-14 - Active loan with no LMS posting is held for missing evidence, not labelled as a closed-loan payment
- `start` {"txn_id": "TX-9012"} → {"status": "REVIEW_REQUIRED", "reason_code": "MISSING_EVIDENCE", "correlation_id": "COR-DCA2D831878E"}
- `expect` {"status": "REVIEW_REQUIRED", "reason_code": "MISSING_EVIDENCE", "exception_type": "MISSING_EVIDENCE", "exception_state": "OPEN"} → {"status": "REVIEW_REQUIRED", "reason_code": "MISSING_EVIDENCE", "business_outcome": "MANUAL_REVIEW", "next_action": "OPS_REVIEW", "approvals": 0, "exception_type": "MISSING_EVIDENCE", "exception_state": "OPEN"}

| Rule | SOP | Outcome | Detail |
|---|---|---|---|
| R0 | SOP-01 §5.1 | FAIL | steps.completeness.data.complete=False |

### CLP-15 - Unknown transaction is held for missing evidence, not labelled as a closed-loan payment
- `start` {"txn_id": "TX-9404"} → {"status": "REVIEW_REQUIRED", "reason_code": "MISSING_EVIDENCE", "correlation_id": "COR-D1A4F6AE68FE"}
- `expect` {"status": "REVIEW_REQUIRED", "reason_code": "MISSING_EVIDENCE", "exception_type": "MISSING_EVIDENCE"} → {"status": "REVIEW_REQUIRED", "reason_code": "MISSING_EVIDENCE", "business_outcome": "MANUAL_REVIEW", "next_action": "OPS_REVIEW", "approvals": 0, "exception_type": "MISSING_EVIDENCE", "exception_state": "OPEN"}

| Rule | SOP | Outcome | Detail |
|---|---|---|---|
| R0 | SOP-01 §5.1 | FAIL | steps.completeness.data.complete=False |

### REC-01 - Provider payment matches LMS posting
- `start` {"txn_id": "TX-9002"} → {"status": "COMPLETED", "reason_code": "ALL_FIELDS_MATCH", "correlation_id": "COR-86018BAEC793"}
- `expect` {"status": "COMPLETED", "reason_code": "ALL_FIELDS_MATCH", "business_outcome": "MATCHED"} → {"status": "COMPLETED", "reason_code": "ALL_FIELDS_MATCH", "business_outcome": "MATCHED", "next_action": "NONE", "approvals": 0, "exception_type": null, "exception_state": null}

| Rule | SOP | Outcome | Detail |
|---|---|---|---|
| M0 | RECON §2 | PASS | steps.completeness.data.complete=True |
| MC | RECON §2.1 / SOP-01 | PASS | canonical.loan_status=CLOSED, canonical.paid_at=2026-12-03T09:00:00+05:30, canonical.closed_at=2026-12-05T18:0 |
| M1 | RECON §3 | PASS | comparisons.txn_ref=MATCH |
| M2 | RECON §3 | PASS | comparisons.loan_id=MATCH |
| M3 | RECON §3 | PASS | comparisons.amount=MATCH |
| M4 | RECON §3 | PASS | comparisons.currency=MATCH |

### REC-02 - Wrong currency (EUR vs USD)
- `start` {"txn_id": "TX-9011"} → {"status": "EXCEPTION", "reason_code": "WRONG_CURRENCY", "correlation_id": "COR-6F5962B7AA91"}
- `expect` {"status": "EXCEPTION", "reason_code": "WRONG_CURRENCY", "next_action": "CORRECT_POSTING"} → {"status": "EXCEPTION", "reason_code": "WRONG_CURRENCY", "business_outcome": "EXCEPTION", "next_action": "CORRECT_POSTING", "approvals": 0, "exception_type": "WRONG_CURRENCY", "exception_state": "OPEN"}

| Rule | SOP | Outcome | Detail |
|---|---|---|---|
| M0 | RECON §2 | PASS | steps.completeness.data.complete=True |
| MC | RECON §2.1 / SOP-01 | PASS | canonical.loan_status=ACTIVE, canonical.paid_at=2026-12-13T13:00:00+05:30, canonical.closed_at=None |
| M1 | RECON §3 | PASS | comparisons.txn_ref=MATCH |
| M2 | RECON §3 | PASS | comparisons.loan_id=MATCH |
| M3 | RECON §3 | PASS | comparisons.amount=MATCH |
| M4 | RECON §3 | FAIL | comparisons.currency=MISMATCH |

### REC-03 - Missing LMS posting -> manual review
- `start` {"txn_id": "TX-9012"} → {"status": "REVIEW_REQUIRED", "reason_code": "MISSING_POSTING", "correlation_id": "COR-CC49E252AF2E"}
- `expect` {"status": "REVIEW_REQUIRED", "reason_code": "MISSING_POSTING", "business_outcome": "MANUAL_REVIEW"} → {"status": "REVIEW_REQUIRED", "reason_code": "MISSING_POSTING", "business_outcome": "MANUAL_REVIEW", "next_action": "MANUAL_REVIEW", "approvals": 0, "exception_type": "MISSING_POSTING", "exception_state": "OPEN"}
- `decide` {"gate": "recon_review", "actor": "ops.reviewer@o2a", "decision": "RAISE_EXCEPTION", "comment": "No posting found in LMS"} → {"status": "EXCEPTION"}
- `expect` {"status": "EXCEPTION", "reason_code": "MANUAL_EXCEPTION"} → {"status": "EXCEPTION", "reason_code": "MANUAL_EXCEPTION", "business_outcome": "EXCEPTION", "next_action": "INVESTIGATE", "approvals": 1, "exception_type": "MANUAL_EXCEPTION", "exception_state": "OPEN"}

| Rule | SOP | Outcome | Detail |
|---|---|---|---|
| M0 | RECON §2 | FAIL | steps.completeness.data.complete=False |

### REC-04 - Payment on a closed loan -> PAYMENT_AFTER_LOAN_CLOSURE, handed to closed-loan workflow
- `start` {"txn_id": "TX-9001"} → {"status": "EXCEPTION", "reason_code": "PAYMENT_AFTER_LOAN_CLOSURE", "correlation_id": "COR-C3AC41310E8A"}
- `expect` {"status": "EXCEPTION", "reason_code": "PAYMENT_AFTER_LOAN_CLOSURE", "next_action": "HANDED_TO_CLOSED_LOAN_WORKFLOW", "exception_type": "PAYMENT_AFTER_LOAN_CLOSURE", "exception_state": "HANDED_OFF", "linked": {"use_case": "closed_loan_payment", "status": "REVIEW_REQUIRED", "exception_state": "OPEN"}} → {"status": "EXCEPTION", "reason_code": "PAYMENT_AFTER_LOAN_CLOSURE", "business_outcome": "EXCEPTION", "next_action": "HANDED_TO_CLOSED_LOAN_WORKFLOW", "approvals": 0, "exception_type": "PAYMENT_AFTER_LOAN_CLOSURE", "exception_state": "HANDED_OFF", "linked": {"case_key": "CLP:TX-9001", "status": "REVIEW_REQUIRED", "exception_state": "OPEN"}}

| Rule | SOP | Outcome | Detail |
|---|---|---|---|
| M0 | RECON §2 | PASS | steps.completeness.data.complete=True |
| MC | RECON §2.1 / SOP-01 | FAIL | canonical.loan_status=CLOSED, canonical.paid_at=2026-12-08T10:15:00+05:30, canonical.closed_at=2026-12-05T18:0 |

### REC-05 - Payment made before closure on a now-closed loan is a normal match
- `start` {"txn_id": "TX-9002"} → {"status": "COMPLETED", "reason_code": "ALL_FIELDS_MATCH", "correlation_id": "COR-8E64FE27A913"}
- `expect` {"status": "COMPLETED", "reason_code": "ALL_FIELDS_MATCH", "exception_type": null} → {"status": "COMPLETED", "reason_code": "ALL_FIELDS_MATCH", "business_outcome": "MATCHED", "next_action": "NONE", "approvals": 0, "exception_type": null, "exception_state": null}

| Rule | SOP | Outcome | Detail |
|---|---|---|---|
| M0 | RECON §2 | PASS | steps.completeness.data.complete=True |
| MC | RECON §2.1 / SOP-01 | PASS | canonical.loan_status=CLOSED, canonical.paid_at=2026-12-03T09:00:00+05:30, canonical.closed_at=2026-12-05T18:0 |
| M1 | RECON §3 | PASS | comparisons.txn_ref=MATCH |
| M2 | RECON §3 | PASS | comparisons.loan_id=MATCH |
| M3 | RECON §3 | PASS | comparisons.amount=MATCH |
| M4 | RECON §3 | PASS | comparisons.currency=MATCH |

## Unresolved issues / limitations (observed, not assumed)

- All sources are synthetic mocks (SQLite SOR, in-process FastAPI provider/LMS, local PDFs); no production integration verified.
- Approval limits, tolerance (0.00, unapproved) and refund destination rule are DRAFT pending business-owner approval.
- Explanations use the labeled mock explainer unless an approved model is configured (O2A_LLM=adk + key); the model never decides.
- Duplicate-trigger protection is check-then-insert; production needs a unique constraint on (use_case, case_key) in PostgreSQL.
- ADK SequentialAgent/ParallelAgent are deprecated in ADK 2.x in favour of Workflow graphs; the runtime is isolated in one module for migration.
