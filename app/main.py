
from fastapi import FastAPI

from app.api.case_routes import router as case_router
from app.api.chat_routes import router as chat_router
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from app.api.batch_routes import router as batch_router
from pathlib import Path


app = FastAPI(
    title="Payment Reconciliation API",
    description="Payment reconciliation and case management services",
    version="1.0.0",
)

app.include_router(case_router)
app.include_router(chat_router)
app.include_router(batch_router)

# -------------------------------------------------
# Frontend configuration
# -------------------------------------------------

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"

app.mount(
    "/static",
    StaticFiles(directory=FRONTEND_DIR),
    name="static",
)


@app.get("/")
async def serve_frontend():
    return FileResponse(FRONTEND_DIR / "index.html")


@app.get("/health")
def health_check():
    return {
        "message": "Payment Reconciliation API is running"
    }
