# Payment Reconciliation

## Run locally

Install [uv](https://docs.astral.sh/uv/), then run these commands from the
project directory in PowerShell:

```powershell
uv sync
uv run python -m uvicorn app.main:app --reload
```

Open `http://127.0.0.1:8000` for the web app, `/docs` for the API, or
`/health` to check the backend.

Chat requests use Gemini. Set `GEMINI_API_KEY` or `GOOGLE_API_KEY` in `.env`
before sending a chat message.

The chat can reconcile a transaction, explain the latest reconciliation,
check a case or transaction status, and list active or specifically requested
exception cases. For example: "Reconcile transaction TXN1005", "Why did it
fail?", or "Show all open exceptions".

## SOP agent actions

The local SOP is configured in `app/data/sop/uc_recon_sop.json`. The workflow
matches reconciliation reason codes to SOP procedures, investigates supported
exceptions, and can generate local reports, create or reuse a transaction case,
record an audit event, and prepare an information-request draft. Draft requests
are not sent. Agents do not edit payment, LMS, or loan source records and cannot
approve or release refunds. Manual outcomes, incomplete evidence, confirmed
discrepancies requiring source corrections, and refund approvals remain with a
human reviewer. Automatic case closure is limited to verified cases with no
unresolved finding and completed non-financial actions.

When a reconciliation needs human review, chat provides a direct case link.
Opening it shows the evidence, next steps, operations-review form, and (only
after an eligible operations recommendation) the finance-approval form.
Cases are unique per transaction. If a batch contains repeated results for a
transaction, the case view uses the last result from that batch as its latest
reconciliation snapshot; older case history remains separate. The Results
view likewise displays only the last result per transaction in the selected
batch.
Use **View SOP** on the case to inspect its applicable review workflow.
Submitting an eligible Operations refund recommendation moves the case to
Finance approval. Finance approval records a decision but does not execute a
refund.

## Exception review and correction routing

Each exception case displays SOP actions, the next role, escalation conditions,
and evidence required for closure. Operations can return escalated cases to
review or request information; unresolved cases route to the Operations
Manager. Financial actions route to the Finance Approver.

For duplicate LMS postings, Operations must identify the exact identical
`POSTED` rows and cite evidence. Finance approval is required before the app
removes the selected row(s) from the local `app/data/excel/LMS_Postings.csv`;
at least one row must remain, and the payment must be settled and match the
posting records. A different Operations reviewer must then verify that one
settled payment matches exactly one remaining posted row before the case
closes. Other source corrections remain requests to their source-owning team.
For post-closure payment cases, Finance approval likewise does not execute a
refund. An authorized person must execute it manually; a different reviewer
must record the refund reference and verify both settlement and LMS/accounting
updates before closure. Other Finance-referred cases require evidence that the
source-owner action or documented no-change decision is complete before an
independent Operations reviewer can close them.
This prototype has no connected remote LMS, authentication, user directory, or
notification service; names entered in review forms are audit labels, not
verified identities. Do not use the local CSV correction flow as a production
authorization control.

The bundled SOP is marked `SAMPLE_FOR_DEVELOPMENT`; it must be reviewed and
approved by the responsible business owner before production use.
