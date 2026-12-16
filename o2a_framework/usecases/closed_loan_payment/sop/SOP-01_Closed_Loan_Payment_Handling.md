# SOP-01: Closed-Loan Payment Handling

| Field | Value |
|---|---|
| SOP ID / version | SOP-01 v1.0 (synthetic prototype, DRAFT pending owner approval) |
| Exception owner | Loan Operations: Closed-Loan Exceptions |
| Machine rules | `rules.yaml`, ruleset `eligibility`, version CLP-RULES-1.0.0 (R0-R9) |
| Workflow | `workflow.yaml` nodes `assess` → `ops_review` |

## 1. Purpose
This SOP decides, with evidence, whether a payment received against a closed loan should be refunded. It also routes the case to human review before any money moves.

## 2. Scope
It covers any provider payment received by the scheduler batch, the manual form or an event. It does not cover payments on active loans, which follow standard reconciliation (UC-RECON).

## 3. Definitions
- **Closure timestamp / effective closure date**: when the Loan Master balance reached zero. Status `CLOSED` alone is never enough.
- **Closure statement**: the PDF filed by loan servicing. Its date must agree with the Loan Master.
- **Suspense / unapplied**: funds received but not applied, held in `SUSP-2100-CLOSEDLOAN`.
- **Settlement**: provider confirmation that the funds were received.

## 4. Roles
| Role | Type | Responsibility |
|---|---|---|
| Fetcher agents | Software | Parallel lookups: provider payment, settlement, LMS posting, refund ledger. Then Loan Master, then the closure statement |
| Extractor agent | Software | Reads loan ID and effective closure date from the statement (page, confidence, document version) |
| Normalizer / Completeness / Matcher | Software | Canonical fields, missing-evidence check, field-by-field comparisons |
| Classifier (Policy) agent | Software | Applies §5 and produces a rule trace and outcome |
| Explanation agent | Software (LLM optional) | Explains the outcome. **It never decides.** |
| Operations Reviewer | Human | Ops review gate (§7) |
| Finance Approver | Human | Approval gate (SOP-02) |

## 5. Eligibility rules (evaluated in order; the first rule that does not pass decides)
| Rule | Check | If it fails | If unknown |
|---|---|---|---|
| R0 §5.1 | Mandatory sources returned (payment, settlement, Loan Master, LMS posting, refund ledger) | HOLD `MISSING_EVIDENCE` | HOLD |
| R1 §5.2 | Loan status is CLOSED | STANDARD_RECONCILIATION `LOAN_NOT_CLOSED` | HOLD |
| R2 §5.3 | Closure statement is on file | **WAITING_FOR_DOCUMENT** `CLOSURE_STATEMENT_NOT_ON_FILE` | same |
| R3 §5.3 | Statement loan ID and closure date match the Loan Master | HOLD `CLOSURE_DATE_CONFLICT` | HOLD |
| R4 §5.4 | Payment timestamp is after the closure timestamp | STANDARD_RECONCILIATION `PAID_BEFORE_CLOSURE` | HOLD |
| R5 §5.5 | Provider settlement is SETTLED | HOLD `SETTLEMENT_UNCONFIRMED` | HOLD |
| R6 §5.5 | Settled amount equals paid amount (tolerance 0.00; any tolerance needs owner approval) | HOLD `SETTLEMENT_AMOUNT_MISMATCH` | HOLD |
| R7 SOP-02 §5.1 | No previous or in-flight refund | STANDARD_RECONCILIATION `DUPLICATE_REFUND_PREVENTED` | HOLD |
| R8 §5.6 | LMS posting matches the payment on transaction, loan, amount and currency | HOLD `LMS_POSTING_MISMATCH` | HOLD |
| R9 §5.6 | Full amount is held unapplied in suspense | HOLD `FUNDS_NOT_IN_SUSPENSE` | HOLD |
| All pass | | **ELIGIBLE_FOR_REFUND**; approval level is derived from the amount (SOP-02 §4) | |

**Gate:** CLOSED alone is not enough. Unknown values never pass automatically. Missing evidence means HOLD and human review.

## 6. Routing
| Outcome | Run status | Next |
|---|---|---|
| ELIGIBLE_FOR_REFUND | REVIEW_REQUIRED | Ops review gate |
| HOLD | REVIEW_REQUIRED | Ops review gate (a refund cannot be recommended) |
| STANDARD_RECONCILIATION | COMPLETED | Standard reconciliation queue |
| WAIT_DOCUMENT | WAITING_FOR_DOCUMENT | Resumes on `document.received` and re-runs the assessment |

## 7. Ops review gate (role `ops_reviewer`, SLA 24h)
The reviewer checks the attached evidence, not the summary:
1. Timeline: the payment is after the closure timestamp.
2. The closure statement agrees with the Loan Master.
3. Settlement is confirmed for the full amount.
4. The full amount sits unapplied in suspense.
5. There is no previous, in-flight or chargeback refund.
6. The destination is the original instrument.

| Decision | Allowed when | Result |
|---|---|---|
| RECOMMEND_REFUND | Policy outcome is ELIGIBLE_FOR_REFUND (otherwise blocked and audited) | Goes to the Finance approval gate |
| RECHECK | Any time | Resumes and re-runs the assessment (for example, after settlement arrives) |
| HOLD (comment required) | Any time | EXCEPTION `OPS_HOLD_RECHECK` |
| REJECT (comment required) | Any time | COMPLETED `OPS_REJECTED_STANDARD_RECONCILIATION` |

## 8. Failure policy
`SOURCE_NOT_FOUND`, `EXTRACTION_FAILED`, `REQUIRED_FIELD_MISSING` and `DUPLICATE_RECORDS` are business findings. They are recorded as evidence and decided by the rules. `DEPENDENCY_UNAVAILABLE` is retried at most twice and then recorded as TECHNICAL_ERROR, which is kept separate from business outcomes and resumed with retry. A business mismatch is never disguised as an outage.
