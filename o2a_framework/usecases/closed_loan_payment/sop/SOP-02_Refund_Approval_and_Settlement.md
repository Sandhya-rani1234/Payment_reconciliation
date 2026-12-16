# SOP-02: Refund Approval and Settlement

| Field | Value |
|---|---|
| SOP ID / version | SOP-02 v1.0 (synthetic prototype, DRAFT pending owner approval) |
| Owner | Financial Controller |
| Machine rules | `rules.yaml` table `approval_matrix`, ruleset `verification` (V1-V6) |
| Workflow | `workflow.yaml` nodes `finance_approval` → `execute_refund` → `settle_and_verify` |

## 4. Approval authority (gate `finance_approval`, role `finance_approver`, SLA 24h)
| Level | Role | Limit per refund |
|---|---|---|
| L1 | Finance Approver | ≤ USD 1,000 |
| L2 | Finance Manager | ≤ USD 10,000 |
| L3 | Financial Controller | > USD 10,000 |

- The required level is derived by the rules engine from the amount. An approver below that level is blocked and the attempt is audited.
- **Segregation of duties:** whoever decided the ops review gate cannot approve.
- A REJECT needs a comment and leads to EXCEPTION `FINANCE_REJECTED`. Ops then rechecks or escalates.

## 5. Duplicate-refund prevention
- **5.1** Rule R7 blocks eligibility if the ledger already has a PENDING or SETTLED refund.
- **5.2** The refund instruction uses idempotency key `REFUND:{case_key}`. The framework ledger and the provider both reject repeats. A retry or a duplicate event returns the original refund. V5 confirms exactly one active refund.

## 6. Execution and settlement
- **6.1** The refund is submitted only after APPROVE, to the original instrument.
- **6.2** The run waits in WAITING_FOR_EVENT. The scheduler polls the provider and emits `refund.status_changed` when the status is no longer PENDING.
- **6.3** The settled amount must equal the approved amount.

## 7. Ledger update
Once the refund is SETTLED, an LMS suspense reversal is posted once, with idempotency key `LMSREV:{case_key}`. It debits `SUSP-2100-CLOSEDLOAN` and credits `REFUND-CLEARING-2190`. The unapplied balance must reach 0.00.

## 8. Verification (Evidence + Policy agents)
| Check | Requirement | If it fails |
|---|---|---|
| V1 | Refund record exists | UNCONFIRMED |
| V2 | Not FAILED or RETURNED | **EXCEPTION `REFUND_FAILED`**: escalate for an alternate instrument |
| V3 | Status SETTLED | Back to WAITING_FOR_EVENT |
| V4 | Refund amount equals approved amount | EXCEPTION `REFUND_AMOUNT_MISMATCH` |
| V5 | Exactly one active refund | EXCEPTION `DUPLICATE_REFUND_DETECTED` |
| V6 | One LMS reversal posted and suspense at 0.00 | EXCEPTION `LEDGER_NOT_UPDATED` |
| All pass | | **COMPLETED `REFUND_SETTLED_AND_ACCOUNTED`** |

A case is resolved only after settlement **and** ledger verification.
