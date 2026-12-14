
from fastapi import APIRouter, HTTPException, Query

from app.services.batch_service import (
    run_batch_reconciliation,
    get_batch_history,
    get_latest_batch,
    get_batch_by_id,
)
from app.services.case_management_service import sync_cases_from_batch

router = APIRouter(
    prefix="/api/batch",
    tags=["Batch Reconciliation"],
)


@router.post("/run")
async def run_batch():
    try:
        batch = await run_batch_reconciliation()

    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc))

    except (FileNotFoundError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail=f"Batch reconciliation failed: {str(exc)}",
        )

    try:
        batch["case_sync"] = sync_cases_from_batch(batch)
    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail=(
                f"Batch {batch['batch_id']} completed, but its cases "
                f"could not be synchronized: {exc}"
            ),
        ) from exc

    return batch


@router.get("/latest")
def latest_batch():
    batch = get_latest_batch()

    if not batch:
        return {"message": "No batch has been run yet."}

    return batch


@router.get("/history")
def batch_history(limit: int = Query(default=20, ge=1, le=100)):
    return get_batch_history(limit)


@router.get("/{batch_id}")
def batch_details(batch_id: str):
    batch = get_batch_by_id(batch_id)

    if not batch:
        raise HTTPException(status_code=404, detail="Batch not found")

    return batch
