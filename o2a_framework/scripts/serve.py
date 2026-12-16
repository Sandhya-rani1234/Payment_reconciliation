"""Start the framework API on synthetic sources:  uvicorn scripts.serve:app
Swagger UI at http://127.0.0.1:8000/docs   (every server start resets the synthetic data)

Demo-only endpoints (mock environment controls, not part of the framework):
  POST /demo/restore-provider/{txn_id}   end the simulated settlement-API outage (TX-9008)
  POST /demo/file-closure-statement/{loan_id}   file the missing closure PDF (LN-9009)
"""
import sys
import warnings
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
warnings.filterwarnings("ignore", category=DeprecationWarning)

from framework.api import create_app  # noqa: E402
from framework.engine import Engine  # noqa: E402
from mocks.seed import build_settings, controls_for  # noqa: E402

settings = build_settings(ROOT / ".local")
engine = Engine(settings, ROOT / "usecases")
app = create_app(engine)
_controls = controls_for(settings)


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


from fastapi.responses import FileResponse, RedirectResponse  # noqa: E402


@app.get("/console", include_in_schema=False)
def console():
    return FileResponse(ROOT / "ui" / "console.html")


@app.get("/", include_in_schema=False)
def root():
    return RedirectResponse("/console")
