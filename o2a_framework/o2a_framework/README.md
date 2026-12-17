# O2A Reusable Framework: Payment After Loan Closure (agentic prototype)

This is a configuration-driven framework that runs operational use cases **without changing the core orchestration engine**, built to the *O2A Implementation Plan*. The first package is the closed-loan payment exception (TX-9001 paid USD 500 on 08 Dec against LN-9001, closed 05 Dec). A second package (UC-RECON basic matching) was added with **YAML only, no core changes**, to prove the onboarding criterion. Internal prototype; synthetic data only.

```bash
pip install -r requirements.txt
python -m pytest tests -q                  # 31 tests: 20 labeled scenarios + 11 framework tests
python scripts/run_test_pack.py            # observed-results report -> reports/test_pack_report.md
uvicorn scripts.serve:app                  # console: http://127.0.0.1:8000/console · Swagger: /docs
                                           # (each server start resets the synthetic data)
```

## How a run flows (closed-loan payment)

```mermaid
flowchart TD
  T[Scheduler / manual form / event<br/>POST /usecases/closed_loan_payment/runs] --> R[RECEIVED<br/>correlationId + caseKey, duplicate trigger ignored]
  R --> A
  subgraph A[assess phase: Google ADK SequentialAgent of ParallelAgents]
    direction TB
    F0[payment · settlement · LMS posting · refund ledger<br/>parallel fetchers: API + DB adapters] --> F1[Loan Master DB] --> F2[closure statement PDF<br/>DocumentAdapter]
    F2 --> X[Extractor: page, value, confidence, doc version] --> N[Normalizer: canonical schema, Pydantic]
    N --> C[Completeness] & M[Matcher: per-field comparisons]
    C & M --> P[Classifier: SOP rules R0-R9, rule trace] --> E[Explanation: mock/LLM, never decides]
  end
  A -->|ELIGIBLE / HOLD| G1{{Ops Reviewer gate<br/>REVIEW_REQUIRED}}
  A -->|STANDARD_RECONCILIATION| Done1[COMPLETED]
  A -->|statement missing| W1[WAITING_FOR_DOCUMENT] -->|document.received| A
  A -->|dependency down after 2 retries| TE[TECHNICAL_ERROR] -->|retry| A
  G1 -->|RECOMMEND: only if ELIGIBLE| G2{{Finance Approver gate<br/>level by amount, SoD}}
  G1 -->|HOLD / REJECT / RECHECK| X1[EXCEPTION / COMPLETED / re-assess]
  G2 -->|APPROVE| EX[execute_refund: idempotent POST /refunds]
  G2 -->|REJECT| X2[EXCEPTION FINANCE_REJECTED]
  EX --> W2[WAITING_FOR_EVENT<br/>scheduler polls refund status] -->|refund.status_changed| V
  subgraph V[settle_and_verify phase]
    S1[refund status] --> S2[LMS suspense reversal, idempotent, only if SETTLED] --> S3[re-fetch ledgers] --> S4[verification rules V1-V6]
  end
  V -->|RESOLVED| Done2[COMPLETED REFUND_SETTLED_AND_ACCOUNTED]
  V -->|FAILED / UNCONFIRMED| X3[EXCEPTION + nextAction]
```

## Operations console (demo UI)
`ui/console.html`, served at `/console` by the same API, has these pages:
- **Start a run**: scenario cards loaded from the workbook plus a manual form.
- **Dashboard**: every run with its live status.
- **Manual review**, **Exceptions**, and **Finance approvals** are separate work views.
- **Case view**: status, next action, payment and Loan Master/LMS facts, agent findings (rule chips), a progress stepper, the explanation, and tabs for rule trace, field comparisons, evidence, human decisions, execution history, the hash-chained audit trail and the raw `DecisionResult`.
- **Gate panel**: checklist, "acting as" picker and decision buttons. Blocked actions show the real 403/409/422 from the guardrails.
- **Pause screens**: scheduler poll for settlement, file document + `document.received` event, restore provider + retry.

## Batch processing (whole feed at a time)
Each package's `usecase.yaml` declares a `batch` block: the feed source (`payment_feed`, all provider payments), how a row becomes run input, and the concurrency (4). `POST /usecases/{id}/batch` starts one run per row, concurrently. Rows already processed return their existing run, so a batch can safely be re-run.
- **Console:** Dashboard → **Run batch**. Pick `uc_recon_basic` to reconcile the whole feed; closed-loan payments are handed to `closed_loan_payment`.
- **Scheduler (Windows Task Scheduler / cron):** with the server running, run `python scripts\run_batch.py [--use-case closed_loan_payment] [--tick]`. `--tick` also polls the provider for refunds that are waiting.

## Exceptions and manual review
Each package's `outputs.yaml` has an `exception` block that says which runs count as exception cases, of which type, and when they are closed. `GET /exceptions?open=true` and the console page **Exceptions → Show open exceptions only** list them.
- **UC-RECON** checks loan status with rule MC. A payment on an already-closed loan becomes EXCEPTION `PAYMENT_AFTER_LOAN_CLOSURE`, and a workflow **handoff** starts `closed_loan_payment` for the same transaction. The recon run shows HANDED_OFF, and the two runs link to each other.
- **closed_loan_payment** marks the case as an open `PAYMENT_AFTER_LOAN_CLOSURE` exception (only when the Loan Master confirms the loan is closed; otherwise the exception takes its reason code, such as `MISSING_EVIDENCE`) while it waits on review, documents, settlement or follow-up. It closes when the refund is settled and verified, or when the run ends as standard reconciliation.
- Manual-review cases (including missing postings) stay in **Manual review** and do not also appear as exceptions unless the classifier raised a true exception. A duplicate LMS posting is an exception and can be routed to LMS Operations for a reversal request.

## Mapping to the implementation plan

| Plan section | Where it lives |
|---|---|
| **3.1 Data sources** | `mocks/seed.py`: SQLite SOR (Loan Master, LMS postings/entries, refund ledger, Teradata-style provider tables), synthetic closure-statement PDFs. `mocks/provider_api.py`: mock REST provider + LMS API |
| **3.2 Integration** | `framework/adapters/`: `DBAdapter` (read-only SQL), `APIAdapter` (HTTPX), `DocumentAdapter` (pypdf), `EventAdapter`. They share the `SourceSpec` / `fetch()` contract and the normalized `ErrorEnvelope`, with at most 2 retries for transient errors |
| **3.3 Agents** | `framework/agents/builtin.py`: Fetcher, Extractor, Normalizer, Completeness, Matcher, Classifier, ApiAction and an optional Explanation agent. Contract: `AgentRequest`/`AgentResult` with `evidence_refs` |
| **3.4 Decision / orchestration** | `framework/package.py` (UseCaseLoader, dependency DAG, cycle detection), `framework/rules.py` (RuleEngine), `framework/engine.py` (DecisionRouter, ApprovalGate, pause/resume) |
| **3.5 State and audit** | `framework/repository.py`: runs + checkpoints, hash-chained audit, evidence store, decision log, idempotency ledger, event inbox |
| **3.6 Business outputs** | `DecisionResult` with `nextAction` (`framework/contracts.py`), manual-review queue (`GET /runs?status=REVIEW_REQUIRED`), JSON report |
| **4 Technology** | Python 3.11+, FastAPI, Pydantic. **Google ADK** compiles each phase into `SequentialAgent`/`ParallelAgent` (`framework/runtime/executors.py`), and deterministic gates stay in Python. SQLAlchemy (SQLite locally, PostgreSQL via URL), HTTPX, YAML/JSON/Markdown config, pytest. The model may explain, never decide, and falls back to a labeled mock |
| **5 Onboarding (10 steps)** | Define `usecase.yaml` → Model `schema.yaml` → Connect `sources.yaml` → Configure `workflow.yaml` + `rules.yaml` → Execute/Decide/Persist (engine) → Deliver `outputs.yaml` → Validate `tests/cases.yaml` → Handover (this README + SOPs) |
| **6 State machine and failure policy** | `framework/states.py`: RECEIVED → FETCHING → NORMALIZING → EVALUATING → COMPLETED / REVIEW_REQUIRED / EXCEPTION. Also WAITING_FOR_DOCUMENT → RESUMING, plus the approval, execution and verification states. TECHNICAL_ERROR is kept separate. A business mismatch is never reported as an outage |
| **7.1 UC-RECON** | `usecases/uc_recon_basic/`: compares payment/LMS data, requests a repost for successful payments with no posting, routes mismatches to correction review, and rechecks on source-update events |

## Exit criteria: observed
| Criterion | Evidence |
|---|---|
| Framework: onboard a new use case with no core changes | `uc_recon_basic` is YAML only. `test_core_has_no_use_case_vocabulary` checks that the framework code contains no loan, refund, transaction or LMS terms |
| Functional: happy, exception and technical-failure paths | CLP-01 happy path. CLP-04/05/06/10 exceptions. CLP-08 dependency outage → TECHNICAL_ERROR → retry resumes |
| Traceability: correlationId, evidence, rule version, history, nextAction | Every `DecisionResult` carries them. The audit is hash-chained and tamper detection is tested |
| Quality: critical tests pass, report observed results | 25/25 pytest. `reports/test_pack_report.md` lists observed results and unresolved issues |

## Guardrails (tested)
- Unknown values never pass automatically. Missing evidence means HOLD and human review.
- A refund can only be recommended when the policy outcome is ELIGIBLE (CLP-04).
- The approver's level must cover the amount: L1 ≤ 1k, L2 ≤ 10k, L3 above that (CLP-07).
- Segregation of duties between the ops and finance gates (CLP-11).
- External side effects run exactly once: an idempotency ledger plus provider idempotency keys. Duplicate triggers and events are ignored (CLP-12). A replayed phase does not re-POST (framework test).
- Runs resume from a persisted checkpoint after a process restart (framework test).

## Adding a use case
1. Copy `usecases/uc_recon_basic` to a new folder.
2. Edit the six YAML files and `tests/cases.yaml`.
3. Restart. The package is validated at load: schema, agent and source references, dependency cycles and route targets.

## Day-1 checklist status
| Item | Status |
|---|---|
| Repository / package install | Done (`requirements.txt`) |
| Test database | SQLite fixtures; set `state_db_url` to PostgreSQL for shared state |
| Secrets | Not needed for mocks. Credentials go in environment variables (`GOOGLE_API_KEY` only if `O2A_LLM=adk`) |
| Approved LLM | Optional. Mock explainer by default |
| Sample files | Synthetic PDFs are generated by `mocks/seed.py` |
| Named owners for rule and source approvals | **Open.** Rules are marked DRAFT. Tolerance 0.00 is unapproved. Real SOR mappings are unconfirmed (see `explicit_unknowns` in `usecase.yaml`) |
