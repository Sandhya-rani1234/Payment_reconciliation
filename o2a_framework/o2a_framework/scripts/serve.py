"""Start the framework API on synthetic sources:  uvicorn scripts.serve:app
Swagger UI at http://127.0.0.1:8000/docs   (every server start resets the synthetic data)

Demo-only endpoints (mock environment controls, not part of the framework):
  POST /demo/restore-provider/{txn_id}   end the simulated settlement-API outage (TX-9008)
  POST /demo/file-closure-statement/{loan_id}   file the missing closure PDF (LN-9009)
"""
import asyncio
import csv
import re
import sys
import uuid
import warnings
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT.parents[1] / "app" / "data" / "excel"
sys.path.insert(0, str(ROOT))
warnings.filterwarnings("ignore", category=DeprecationWarning)

from fastapi import HTTPException  # noqa: E402
from fastapi.responses import FileResponse, RedirectResponse  # noqa: E402
from framework.api import create_app  # noqa: E402
from framework.contracts import utcnow  # noqa: E402
from framework.engine import Engine, InputError  # noqa: E402
from mocks.seed import build_settings, controls_for  # noqa: E402
from scripts.chat import describe_status, describe_transaction  # noqa: E402

settings = build_settings(ROOT / ".local", source_data_dir=DATA_DIR)
engine = Engine(settings, ROOT / "usecases")
app = create_app(engine)
_controls = controls_for(settings)
_last_batch: dict | None = None


@app.post("/demo/restore-provider/{txn_id}", tags=["demo controls (mock only)"])
def restore_provider(txn_id: str):
    _controls["clear_outage"](txn_id)
    return {"ok": True, "note": f"settlement API for {txn_id} is back; now call POST /runs/{{id}}/retry"}


@app.post("/demo/file-closure-statement/{loan_id}", tags=["demo controls (mock only)"])
def file_statement(loan_id: str):
    _controls["add_document"](loan_id)
    return {"ok": True, "note": "document filed; now POST /events with event_type document.received"}


@app.get("/demo/actors", tags=["demo controls (mock only)"])
def actors():
    """Synthetic identity directory (roles and approval levels) for the console's 'acting as' picker."""
    return settings["actors"]


@app.get("/demo/scenarios", tags=["demo controls (mock only)"])
def scenarios():
    """Load scenario names and transaction IDs from the Excel scenario catalog."""
    workbook = DATA_DIR / "Loan_data.xlsx"
    if not workbook.is_file():
        raise HTTPException(503, f"scenario workbook not found: {workbook}")

    from openpyxl import load_workbook

    book = load_workbook(workbook, read_only=True, data_only=True)
    try:
        if "Scenarios" not in book.sheetnames:
            raise HTTPException(422, "Loan_data.xlsx does not contain a Scenarios sheet")
        sheet = book["Scenarios"]
        headers = [str(cell.value).strip() if cell.value is not None else "" for cell in sheet[1]]
        rows = []
        for values in sheet.iter_rows(min_row=2, values_only=True):
            record = dict(zip(headers, values))
            txn_id = str(record.get("Transaction ID") or "").strip()
            if txn_id:
                rows.append({
                    "use_case": str(record.get("Use Case") or "").strip(),
                    "txn_id": txn_id,
                    "title": str(record.get("Scenario") or txn_id).strip(),
                    "description": str(record.get("Description") or "").strip(),
                    "tag": str(record.get("Category") or "Scenario").strip(),
                })
        return rows
    finally:
        book.close()


@app.post("/demo/batch", tags=["demo controls (mock only)"])
async def file_batch(body: dict):
    """Run every transaction from the configured payment CSV through the selected agents."""
    global _last_batch

    use_case = str(body.get("use_case") or "").strip()
    if use_case not in engine.packages:
        raise HTTPException(422, f"unknown use case: {use_case or '(empty)'}")

    payment_feed = DATA_DIR / "External_Payments_latest.csv"
    if not payment_feed.is_file():
        raise HTTPException(503, f"payment feed not found: {payment_feed}")
    with payment_feed.open("r", encoding="utf-8-sig", newline="") as handle:
        rows = [row for row in csv.DictReader(handle) if str(row.get("transaction_id") or "").strip()]
    if not rows:
        raise HTTPException(422, "payment feed contains no transactions")

    batch_id = "BAT-" + uuid.uuid4().hex[:10].upper()
    started_at = utcnow()
    known = {run["case_key"] for run in engine.repo.list_runs() if run["use_case"] == use_case}
    semaphore = asyncio.Semaphore(4)

    async def process(row: dict) -> dict:
        txn_id = str(row["transaction_id"]).strip()
        payload = {"txn_id": txn_id}
        async with semaphore:
            try:
                result = await engine.start(use_case, payload, trigger=f"console:{batch_id}")
            except InputError as exc:
                return {"input": payload, "status": "INPUT_REJECTED", "error": str(exc)}
        duplicate = result.case_key in known
        known.add(result.case_key)
        return {
            "input": payload,
            "correlation_id": result.correlation_id,
            "case_key": result.case_key,
            "status": result.status,
            "reason_code": result.reason_code,
            "duplicate": duplicate,
            "handed_to": [link["case_key"] for link in result.links if link.get("relation") == "handoff"],
        }

    results = await asyncio.gather(*(process(row) for row in rows))
    by_status = {}
    for result in results:
        by_status[result["status"]] = by_status.get(result["status"], 0) + 1
    _last_batch = {
        "batch_id": batch_id,
        "use_case": use_case,
        "trigger": "console",
        "source": "External_Payments_latest.csv",
        "started_at": started_at,
        "finished_at": utcnow(),
        "total": len(results),
        "new_runs": sum(1 for result in results if result.get("correlation_id") and not result["duplicate"]),
        "duplicates": sum(1 for result in results if result.get("duplicate")),
        "handoffs": sum(len(result.get("handed_to", [])) for result in results),
        "by_status": by_status,
        "results": results,
    }
    return _last_batch


@app.post("/chat", tags=["chat"])
def chat(body: dict):
    """Answer reconciliation questions from current run, batch, and exception data."""
    message = str(body.get("message") or "").strip()
    if not message:
        return {"answer": "Ask about a transaction, batch results, exceptions, or the reconciliation workflow."}

    lower = message.casefold()
    runs = engine.repo.list_runs()
    txn_match = re.search(r"\b(?:TXN\d{4,}|TX-\d{4,})\b", message.upper())
    txn_id = txn_match.group(0) if txn_match else None
    history = body.get("history")
    if not txn_id and isinstance(history, list) and any(
        phrase in lower for phrase in ("this transaction", "that transaction", "it ", "why did it", "what next")
    ):
        for item in reversed(history):
            if isinstance(item, dict):
                previous = re.search(r"\b(?:TXN\d{4,}|TX-\d{4,})\b", str(item.get("text") or "").upper())
                if previous:
                    txn_id = previous.group(0)
                    break

    if txn_id:
        matching = []
        for run in runs:
            context = run.get("context") or {}
            input_data = context.get("input") or {}
            if input_data.get("txn_id") == txn_id:
                matching.append(engine.result(run["correlation_id"]))
        if not matching:
            with (DATA_DIR / "External_Payments_latest.csv").open("r", encoding="utf-8-sig", newline="") as handle:
                in_feed = any(row.get("transaction_id") == txn_id for row in csv.DictReader(handle))
            if in_feed:
                answer = f"{txn_id} is in the payment feed but has not been reconciled yet. Run the batch to process it."
            else:
                answer = f"I couldn't find {txn_id} in the current runs or payment feed."
            return {"answer": answer}

        summaries = [describe_transaction(result) for result in matching]
        return {"answer": f"Results for {txn_id}:\n" + "\n".join(summaries)}

    reason_explanations = {
        "AMOUNT_MISMATCH": "the payment amount differs from the LMS posting",
        "CURRENCY_MISMATCH": "the payment currency differs from the LMS posting",
        "LOAN_ID_MISMATCH": "the loan IDs differ between the payment and LMS records",
        "PAYMENT_NOT_SUCCESSFUL": "the provider payment is not marked successful",
        "PENDING_PAYMENT_STATUS": "the provider has not confirmed the payment as successful",
        "PAYMENT_AFTER_LOAN_CLOSURE": "the payment was received after the loan closure date",
        "MISSING_LMS_POSTING": "no matching LMS posting was found",
        "DUPLICATE_LMS_POSTINGS_FOUND": "multiple LMS postings were found for the transaction",
    }
    for code, description in reason_explanations.items():
        if code.casefold() in lower or code.replace("_", " ").casefold() in lower:
            return {"answer": f"{code}: {description}. Open the transaction in Results to see its recorded evidence and next action."}

    if "batch" in lower or "feed" in lower or "batch results" in lower:
        if _last_batch:
            counts = ", ".join(
                f"{status}: {count}" for status, count in sorted(_last_batch["by_status"].items())
            ) or "no results"
            if any(term in lower for term in ("which", "list", "show", "failed", "error", "exception")):
                selected = [
                    row for row in _last_batch["results"]
                    if row.get("status") != "COMPLETED"
                ]
                details = [
                    f"{row.get('case_key') or row.get('input', {}).get('txn_id')}: "
                    f"{row.get('status')} — {row.get('reason_code') or row.get('error') or 'no reason recorded'}"
                    for row in selected[:12]
                ]
                if details:
                    return {
                        "answer": (
                            f"The latest batch has {len(selected)} result(s) that are not COMPLETED:\n"
                            + "\n".join(details)
                        )
                    }
            technical_errors = [
                row.get("input", {}).get("txn_id", "")
                for row in _last_batch["results"]
                if row.get("status") == "TECHNICAL_ERROR"
            ]
            failure_note = (
                " Technical errors: " + ", ".join(technical_errors[:10]) + "."
                if technical_errors else ""
            )
            return {
                "answer": (
                    f"Latest batch {_last_batch['batch_id']} read {_last_batch['total']} transactions "
                    f"from {_last_batch['source']}: {_last_batch['new_runs']} new, "
                    f"{_last_batch['duplicates']} already processed, "
                    f"{_last_batch['handoffs']} handed off. Statuses: {counts}.{failure_note}"
                )
            }
        counts = {}
        for run in runs:
            counts[run["status"]] = counts.get(run["status"], 0) + 1
        summary = ", ".join(f"{status}: {count}" for status, count in sorted(counts.items()))
        return {"answer": f"There is no batch result in this server session. Current runs: {len(runs)}. {summary or 'No runs yet.'}"}

    if "exception" in lower or "mismatch" in lower:
        include_closed = "all" in lower or "closed" in lower or "history" in lower
        cases = []
        for run in runs:
            info = engine.exception_info(run)
            if info and (include_closed or info["state"] == "OPEN"):
                cases.append((run, info))
        if not cases:
            return {"answer": "No matching exception cases are recorded in the current runs."}
        label = "exception cases" if include_closed else "open exception cases"
        details = [
            f"{run['case_key']}: {info['type']} ({info['state']})"
            for run, info in cases[:10]
        ]
        return {"answer": f"I found {len(cases)} {label}:\n" + "\n".join(details)}

    status_queries = (
        (("technical error", "technical failure"), "TECHNICAL_ERROR"),
        (("needs review", "waiting for review", "manual review"), "REVIEW_REQUIRED"),
        (("completed", "matched", "resolved"), "COMPLETED"),
        (("failed",), "EXCEPTION"),
    )
    for phrases, requested_status in status_queries:
        if any(phrase in lower for phrase in phrases):
            selected = [run for run in runs if run["status"] == requested_status]
            details = [
                f"{run['case_key']}: {describe_status(run['status'])} "
                f"— {((run.get('context') or {}).get('reason_code') or 'No reason recorded').replace('_', ' ').lower()}"
                for run in selected[:10]
            ]
            return {
                "answer": (
                    f"I found {len(selected)} run(s) that are {describe_status(requested_status).lower()}."
                    + ("\n" + "\n".join(details) if details else "")
                )
            }

    if any(term in lower for term in ("agent", "workflow", "reconcil", "source", "excel", "csv", "rule")):
        return {
            "answer": (
                "UC-RECON fetches the provider payment, LMS posting, and Loan Master records, "
                "normalizes them, compares transaction/loan identifiers, amount, and currency, "
                "then classifies the result as matched, exception, manual review, or a closed-loan handoff. "
                "The closed-loan workflow checks payment settlement, loan closure evidence, and LMS suspense "
                "before routing any refund decision through Operations and Finance. Batch input comes from "
                "app/data/excel/External_Payments_latest.csv; scenario descriptions come from the Scenarios "
                "sheet in Loan_data.xlsx. Ask with a transaction ID for its live run details."
            )
        }

    statuses = {}
    for run in runs:
        statuses[run["status"]] = statuses.get(run["status"], 0) + 1
    status_text = ", ".join(f"{status}: {count}" for status, count in sorted(statuses.items()))
    return {
        "answer": (
            f"I can answer transaction status and findings, batch outcomes, exceptions, and workflow/source "
            f"questions. There are {len(runs)} current runs ({status_text or 'none yet'}). "
            "Try “Why did TXN1005 fail?”, “Summarize the last batch”, or “Which exceptions are open?”"
        )
    }


@app.get("/console", include_in_schema=False)
def console():
    return FileResponse(ROOT / "ui" / "console.html")


@app.get("/", include_in_schema=False)
def root():
    return RedirectResponse("/console")
