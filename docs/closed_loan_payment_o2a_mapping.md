# Closed-loan payment workflow integration

The repository remains the primary application and keeps its existing UC-RECON
ADK workflow, batch runner, case store, APIs, and frontend. The `closed_loan_payment`
package from the supplied `o2a_framework` ZIP is used as the business-process
reference for the post-closure exception; its synthetic DB/provider runtime is not
started inside this application because it uses separate mock sources and a
different transaction schema.

## Detection and case visibility

1. `app/services/rule_engine_service.py` rule `RECON-009` checks that Loan Master
   explicitly reports `CLOSED`, then compares the external payment timestamp with
   the loan closing timestamp. A later payment fails with the canonical reason
   code `PAYMENT_AFTER_LOAN_CLOSURE`. Missing dates produce `UNKNOWN` and route to
   manual review; they are not labelled as a confirmed closed-loan payment.
2. `app/services/decision_router_service.py` turns that failed business rule into
   an `EXCEPTION` decision. The existing SOP and investigation agents then use
   the same reason code.
3. `app/services/case_management_service.py::sync_cases_from_batch` creates or
   updates `CASE-{TRANSACTION_ID}` with the reason code and `OPEN` status. The
   existing Cases & Exceptions view reads this case.
4. `app/services/chat_response_service.py` includes `OPEN`, review, finance,
   correction, and verification states in the active/open-exception filter.

## Handling sequence mapped from O2A

| O2A closed-loan phase | Existing repository implementation |
|---|---|
| Assess closure, payment, and LMS evidence | Evidence Retrieval, Normalizer, Matcher, RECON-009, SOP and Investigation agents |
| Operations review gate | `POST /api/cases/{case_id}/operations-review`; requires closure timing, settlement, suspense, prior-refund and SOP checks for refund recommendation |
| Finance approval gate | `POST /api/cases/{case_id}/finance-approval`; enforces a different reviewer and matching approved amount/currency |
| Execute refund | Deliberately remains a manual external action in this repository; Finance approval is recorded as `APPROVED_NOT_EXECUTED` |
| Settle and verify | `POST /api/cases/{case_id}/verify-refund`; a different reviewer must confirm settlement and accounting/LMS evidence |
| Close exception | Case becomes `RESOLVED` only after successful independent refund verification |

The O2A ZIP's mock provider and mock LMS APIs are not real integrations with the
repository's CSV/Excel sources. Therefore this merge does not silently issue a
refund or post an LMS reversal. To automate those side effects, connect approved
provider and LMS APIs, add idempotency keys and authorization, and validate the
source-of-record mappings with the business owners first.
