"""Start the framework API on synthetic sources:  uvicorn scripts.serve:app
Swagger UI at http://127.0.0.1:8000/docs   (every server start resets the synthetic data)

Demo-only endpoints (mock environment controls, not part of the framework):
  POST /demo/restore-provider/{txn_id}   end the simulated settlement-API outage (TX-9008)
  POST /demo/file-closure-statement/{loan_id}   file the missing closure PDF (LN-9009)
"""
import asyncio
import os
import sys
import warnings
import csv
import re
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
warnings.filterwarnings("ignore", category=DeprecationWarning)

# The .env file belongs at the Payment_reconciliation project root.
load_dotenv(ROOT.parent / ".env")

GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")

from framework.api import create_app  # noqa: E402
from framework.engine import Engine  # noqa: E402
from mocks.seed import build_settings, controls_for  # noqa: E402

settings = build_settings(ROOT / ".local")
engine = Engine(settings, ROOT / "usecases")
app = create_app(engine)
_controls = controls_for(settings)


async def _gemini_chat_answer(message: str, factual_answer: str) -> str:
    """Polish a factual chat answer with Gemini without letting it make decisions."""
    api_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    if not api_key:
        return factual_answer

    def generate() -> str:
        from google import genai

        client = genai.Client(api_key=api_key)
        response = client.models.generate_content(
            model=GEMINI_MODEL,
            contents=(
                "You are a payment reconciliation operations agent. "
                "Answer the user's question using only the verified response below. "
                "Do not change transaction status, amounts, reason codes, or next actions. "
                "Do not invent transaction data or claim that you performed an action. "
                "Explain reconciliation results clearly and state the next action when present. "
                "Be concise and professional.\n\n"
                f"User question: {message}\n"
                f"Verified response: {factual_answer}"
            ),
        )
        return (response.text or "").strip()

    try:
        answer = await asyncio.to_thread(generate)
        return answer or factual_answer
    except Exception as exc:
        warnings.warn(f"Gemini chat response failed; using verified response: {exc}", RuntimeWarning)
        return factual_answer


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


@app.post("/runs/{cid}/review-actions/request-reposting", tags=["demo controls (mock only)"])
def request_reposting(cid: str, body: dict):
    """Record a review request for a missing LMS posting without writing to LMS."""
    from fastapi import HTTPException

    try:
        run = engine._run(cid)
        result = engine.result(cid)
        actor = str(body.get("actor") or "").strip()
        if result.status != "REVIEW_REQUIRED" or result.reason_code != "MISSING_POSTING":
            raise HTTPException(409, "reposting can only be requested for a missing LMS posting under review")
        if not actor:
            raise HTTPException(422, "actor is required")
        engine.repo.audit(cid, run["case_key"], actor, "HUMAN", "review.request_lms_reposting",
                          {"comment": str(body.get("comment") or "").strip(),
                           "reason_code": result.reason_code})
        return result
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(404, str(exc)) from exc


@app.get("/demo/scenarios", tags=["demo controls (mock only)"])
def scenarios():
    """Load scenario names and transaction IDs from the Excel scenario catalog and CSV feed."""
    data_dir = ROOT.parent / "app" / "data" / "excel"
    rows = []
    seen = set()
    workbook = data_dir / "Loan_data.xlsx"
    if workbook.exists():
        try:
            from openpyxl import load_workbook
            book = load_workbook(workbook, read_only=True, data_only=True)
            if "Scenarios" in book.sheetnames:
                sheet = book["Scenarios"]
                headers = [str(cell.value).strip() if cell.value is not None else "" for cell in sheet[1]]
                for values in sheet.iter_rows(min_row=2, values_only=True):
                    record = dict(zip(headers, values))
                    txn_id = str(record.get("Transaction ID") or "").strip()
                    if txn_id:
                        seen.add(txn_id)
                        rows.append({
                            "use_case": str(record.get("Use Case") or "").strip(),
                            "txn_id": txn_id,
                            "title": str(record.get("Scenario") or txn_id).strip(),
                            "description": str(record.get("Description") or "").strip(),
                            "tag": str(record.get("Category") or "Scenario").strip(),
                        })
        except Exception as exc:
            # Keep the CSV feed usable if Excel is unavailable/corrupt, but expose
            # the reason in server logs instead of silently rendering an empty UI.
            warnings.warn(f"Could not read {workbook.name}: {exc}", RuntimeWarning)

    payment_feed = data_dir / "External_Payments_latest.csv"
    if payment_feed.exists():
        with payment_feed.open("r", encoding="utf-8-sig", newline="") as handle:
            for record in csv.DictReader(handle):
                txn_id = str(record.get("transaction_id") or "").strip()
                if txn_id and txn_id not in seen:
                    seen.add(txn_id)
                    rows.append({
                        "use_case": "uc_recon_basic",
                        "txn_id": txn_id,
                        "title": txn_id,
                        "description": f"{record.get('currency', '')} {record.get('amount', '')} payment",
                        "tag": "CSV payment feed",
                    })
    return rows


def _transaction_id(message: str) -> str | None:
    """Extract a supported transaction ID from chat text."""
    match = re.search(r"\b(TX(?:-|N)?\d{4,})\b", message.upper())
    if not match:
        return None
    value = match.group(1)
    return f"TX-{value[2:]}" if value.startswith("TX") and not value.startswith("TX-") and not value.startswith("TXN") else value


def _run_for_transaction(txn_id: str) -> dict | None:
    """Find the latest run whose input or case key contains the transaction ID."""
    matches = []
    for run in engine.repo.list_runs():
        context = run.get("context") or {}
        input_txn = str((context.get("input") or {}).get("txn_id") or "").upper()
        case_key = str(run.get("case_key") or "").upper()
        if input_txn == txn_id.upper() or case_key.endswith(f":{txn_id.upper()}"):
            matches.append(run)
    return matches[-1] if matches else None


@app.post("/chat", tags=["chat"])
async def chat(body: dict):
    message = str(body.get("message") or "").strip()
    if not message:
        return {"answer": "Please enter a transaction ID or ask about the reconciliation batch."}

    async def finish(factual_answer: str) -> dict:
        return {"answer": await _gemini_chat_answer(message, factual_answer)}

    txn_id = _transaction_id(message)

    if txn_id:
        run = _run_for_transaction(txn_id)
        wants_reconcile = bool(re.search(r"\b(reconcile|reconciliation|run)\b", message, re.IGNORECASE))
        if not run and wants_reconcile:
            try:
                result = await engine.start("uc_recon_basic", {"txn_id": txn_id}, trigger="chat")
            except Exception as exc:
                return await finish(f"Unable to reconcile {txn_id}: {exc}")
        elif not run:
            return await finish(f"No reconciliation run exists for {txn_id}. Ask me to reconcile it.")
        else:
            result = engine.result(run["correlation_id"])

        amount = result.canonical.get("amount")
        currency = result.canonical.get("currency")
        amount_text = f"{currency} {amount}" if amount is not None and currency else "not available"
        next_action = result.next_action
        action_text = f"{next_action.type} owned by {next_action.owner}" if next_action else "No further action"
        verb = "Reconciliation result" if wants_reconcile else "Transaction status"
        return await finish(
            f"{verb} for {txn_id}: {result.status}. "
            f"Reason: {result.reason_code or 'not recorded'}; amount: {amount_text}. "
            f"Next action: {action_text}."
        )

    if "batch" in message.lower():
        runs = engine.repo.list_runs()
        counts = {}
        for run in runs:
            status = run["status"]
            counts[status] = counts.get(status, 0) + 1
        summary = ", ".join(f"{status}: {count}" for status, count in sorted(counts.items()))
        return await finish(
            f"The current reconciliation batch contains {len(runs)} run(s). {summary or 'No runs yet.'}"
        )

    if "exception" in message.lower():
        open_exceptions = []
        for run in engine.repo.list_runs():
            info = engine.exception_info(run)
            if info and info["state"] == "OPEN":
                open_exceptions.append(run)
        return await finish(
            f"There are {len(open_exceptions)} open exception case(s) in the current console state."
        )

    return await finish(
        (
            "I can answer about a transaction, a reconciliation batch, or exceptions. "
            "Enter a transaction ID such as TX-9001."
        )
    )


from fastapi.responses import FileResponse, RedirectResponse  # noqa: E402


@app.get("/console", include_in_schema=False)
def console():
    return FileResponse(ROOT / "ui" / "console.html")


@app.get("/", include_in_schema=False)
def root():
    return RedirectResponse("/console")
