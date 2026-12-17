
import asyncio
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

from app.schemas.agent_contracts import IntakeRequest
from app.services.workflow_service import execute_reconciliation


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = PROJECT_ROOT / "app" / "data" / "excel"
JSON_DIR = PROJECT_ROOT / "app" / "data" / "json"

EXTERNAL_FILE = DATA_DIR / "External_Payments_latest.csv"
LMS_FILE = DATA_DIR / "LMS_Postings.csv"
LOAN_FILE = DATA_DIR / "Loan_data.xlsx"
BATCH_FILE = JSON_DIR / "batch_runs.json"

# Prevent two batch runs from starting simultaneously in this server process.
_batch_lock = asyncio.Lock()


def normalize(value: Any) -> str:
    if value is None or pd.isna(value):
        return ""
    return str(value).strip().upper()


def read_json_file() -> list:
    JSON_DIR.mkdir(parents=True, exist_ok=True)

    if not BATCH_FILE.exists():
        return []

    with BATCH_FILE.open("r", encoding="utf-8") as file:
        data = json.load(file)

    return data if isinstance(data, list) else []


def save_batch(batch: dict) -> None:
    batches = read_json_file()
    batches = [
        saved_batch
        for saved_batch in batches
        if saved_batch.get("batch_id") != batch["batch_id"]
    ]
    batches.insert(0, batch)

    temporary_file = BATCH_FILE.with_suffix(".tmp")

    with temporary_file.open("w", encoding="utf-8") as file:
        json.dump(batches, file, indent=2, ensure_ascii=False, default=str)

    temporary_file.replace(BATCH_FILE)


def load_batch_records() -> list[dict]:
    for path in [EXTERNAL_FILE, LMS_FILE, LOAN_FILE]:
        if not path.exists():
            raise FileNotFoundError(f"Required local file not found: {path}")

    external = pd.read_csv(EXTERNAL_FILE, dtype=object)
    lms = pd.read_csv(LMS_FILE, dtype=object)
    loans = pd.read_excel(
        LOAN_FILE,
        sheet_name="Loan_Master",
        dtype=object,
    )

    required_external = {
        "transaction_id",
        "loan_id",
        "customer_id",
    }
    required_loan = {"Loan Id", "Customer Id"}

    if not required_external.issubset(external.columns):
        raise ValueError(
            "External payments CSV is missing required columns: "
            + ", ".join(sorted(required_external - set(external.columns)))
        )

    if not required_loan.issubset(loans.columns):
        raise ValueError(
            "Loan_Master sheet is missing required columns: "
            + ", ".join(sorted(required_loan - set(loans.columns)))
        )

    # Use the loan master as the local reference for loan/customer pairs.
    valid_loan_pairs = {
        (normalize(row["Loan Id"]), normalize(row["Customer Id"]))
        for _, row in loans.iterrows()
    }

    # Keep the source LMS data local and verify it is readable.
    required_lms = {"transaction_id", "loan_id", "customer_id"}
    if not required_lms.issubset(lms.columns):
        raise ValueError(
            "LMS CSV is missing required columns: "
            + ", ".join(sorted(required_lms - set(lms.columns)))
        )

    records = []
    seen = set()

    for _, row in external.iterrows():
        transaction_id = normalize(row["transaction_id"])
        loan_id = normalize(row["loan_id"])
        customer_id = normalize(row["customer_id"])

        if not transaction_id or not loan_id or not customer_id:
            continue

        key = (transaction_id, loan_id, customer_id)

        if key in seen:
            continue

        seen.add(key)

        records.append({
            "transaction_id": transaction_id,
            "loan_id": loan_id,
            "customer_id": customer_id,
            "loan_found": (loan_id, customer_id) in valid_loan_pairs,
        })

    return records


def get_decision_outcome(result: dict) -> str:
    decision = result.get("decision")

    if isinstance(decision, dict):
        return str(
            decision.get("outcome")
            or decision.get("decision")
            or decision.get("status")
            or "UNKNOWN"
        ).upper()

    return "UNKNOWN"


async def run_batch_reconciliation() -> dict:
    if _batch_lock.locked():
        raise RuntimeError("A batch reconciliation is already running.")

    async with _batch_lock:
        batch_id = f"BATCH-{uuid.uuid4().hex[:10].upper()}"
        started_at = datetime.now(timezone.utc).isoformat()

        records = load_batch_records()

        batch = {
            "batch_id": batch_id,
            "status": "RUNNING",
            "started_at": started_at,
            "completed_at": None,
            "total_records": len(records),
            "processed": 0,
            "matched": 0,
            "exceptions": 0,
            "manual_review": 0,
            "human_review": 0,
            "failed": 0,
            "results": [],
        }

        # Save the initial batch record before processing.
        save_batch(batch)

        for record in records:
            item = {
                **record,
                "status": "PROCESSING",
                "result": None,
                "error": None,
            }

            try:
                if not record["loan_found"]:
                    raise ValueError(
                        "Loan ID and customer ID combination was not "
                        "found in the local Loan_Master sheet."
                    )

                intake = IntakeRequest(
                    transaction_id=record["transaction_id"],
                    loan_id=record["loan_id"],
                    customer_id=record["customer_id"],
                    source_mode="MOCK",
                )

                result = await execute_reconciliation(
                    intake.model_dump()
                )

                item["result"] = result
                item["status"] = "COMPLETED"

                outcome = get_decision_outcome(result)

                if outcome == "MATCHED":
                    batch["matched"] += 1
                elif outcome == "MANUAL_REVIEW":
                    batch["manual_review"] += 1
                else:
                    batch["exceptions"] += 1

                if result.get("human_review_required"):
                    batch["human_review"] += 1

            except Exception as exc:
                item["status"] = "FAILED"
                item["error"] = str(exc)
                batch["failed"] += 1

            batch["processed"] += 1
            batch["results"].append(item)

            # Persist after each transaction so partial progress survives.
            save_batch(batch)

        batch["completed_at"] = datetime.now(timezone.utc).isoformat()
        batch["status"] = (
            "COMPLETED_WITH_ERRORS"
            if batch["failed"]
            else "COMPLETED"
        )

        save_batch(batch)
        return batch


def get_latest_batch() -> dict | None:
    batches = read_json_file()
    return batches[0] if batches else None


def get_batch_history(limit: int = 20) -> list[dict]:
    fields = (
        "batch_id",
        "status",
        "started_at",
        "completed_at",
        "total_records",
        "processed",
        "matched",
        "exceptions",
        "human_review",
        "failed",
    )
    history = []
    seen_batch_ids = set()

    for batch in read_json_file():
        batch_id = batch.get("batch_id")
        if not batch_id or batch_id in seen_batch_ids:
            continue
        seen_batch_ids.add(batch_id)

        summary = {field: batch.get(field) for field in fields}
        summary["manual_review"] = batch.get("manual_review", 0)
        results = batch.get("results")
        if isinstance(results, list) and results:
            summary["matched"] = sum(
                get_decision_outcome(item.get("result") or {}) == "MATCHED"
                for item in results
                if item.get("status") != "FAILED"
            )
            summary["exceptions"] = sum(
                get_decision_outcome(item.get("result") or {}) == "EXCEPTION"
                for item in results
                if item.get("status") != "FAILED"
            )
            summary["manual_review"] = sum(
                get_decision_outcome(item.get("result") or {}) == "MANUAL_REVIEW"
                for item in results
                if item.get("status") != "FAILED"
            )

        history.append(summary)
        if len(history) >= limit:
            break

    return history


def get_batch_by_id(batch_id: str) -> dict | None:
    for batch in read_json_file():
        if batch.get("batch_id") == batch_id:
            return batch
    return None


def get_latest_transaction_result(
    transaction_id: str,
) -> dict | None:
    target_id = normalize(transaction_id)
    if not target_id:
        return None

    for batch in read_json_file():
        for item in batch.get("results") or []:
            if normalize(item.get("transaction_id")) != target_id:
                continue
            if item.get("result") is None and item.get("status") != "FAILED":
                continue

            return {
                **item,
                "batch_id": batch.get("batch_id"),
                "batch_status": batch.get("status"),
            }

    return None
