"""FastAPI surface: typed request/response models over the engine (business logic stays in engine).

Endpoints
  GET  /usecases                                  registered packages
  POST /usecases/{use_case}/runs                  start one run (manual form / event)
  POST /usecases/{use_case}/batch                 batch: whole feed at a time (scheduler)
  GET  /runs/{cid}                                DecisionResult
  GET  /runs?status=REVIEW_REQUIRED               list / manual-review queue
  POST /runs/{cid}/gates/{gate}/decision          Ops Reviewer / Finance Approver decision
  POST /events                                    EventEnvelope (e.g. document.received)
  POST /runs/{cid}/retry                          resume a TECHNICAL_ERROR run
  POST /scheduler/tick                            poll waiting runs
  GET  /runs/{cid}/audit                          audit trail + chain check + checkpoints + decision log
"""
from __future__ import annotations

from typing import Any, Optional

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from .contracts import DecisionResult, EventEnvelope
from .engine import Engine, GateError, InputError


class StartRequest(BaseModel):
    input: dict[str, Any]
    trigger: str = "manual_form"


class BatchRequest(BaseModel):
    trigger: str = "scheduler"
    limit: Optional[int] = None


class GateDecisionRequest(BaseModel):
    actor: str
    decision: str
    comment: str = ""
    checklist: dict[str, bool] = Field(default_factory=dict)


def create_app(engine: Engine) -> FastAPI:
    app = FastAPI(title="O2A Reusable Framework", version="1.0",
                  description="Configuration-driven agentic workflows. Synthetic data only.")

    def _err(e: Exception):
        if isinstance(e, GateError):
            raise HTTPException(e.http_status, str(e))
        if isinstance(e, InputError):
            raise HTTPException(422, str(e))
        raise e

    @app.get("/usecases")
    def usecases():
        return [{"id": p.id, "name": p.manifest.name, "version": p.manifest.version,
                 "rule_version": p.rule_version, "owner": p.manifest.owner} for p in engine.packages.values()]

    @app.get("/usecases/{use_case}/workflow")
    def workflow(use_case: str):
        """Gate metadata for review UIs: role, checklist, allowed decisions."""
        try:
            pkg = engine._pkg(use_case)
        except Exception as e:
            _err(e)
        return {"start": pkg.workflow.start, "nodes": {
            nid: {"type": n.type, "description": n.description, "role": n.role, "checklist": n.checklist,
                  "level_from": n.level_from, "segregation_from": n.segregation_from,
                  "decisions": {d: {"comment_required": s.comment_required, "to": s.status.value}
                                for d, s in n.decisions.items()},
                  "steps": [s.id for s in n.steps]} for nid, n in pkg.workflow.nodes.items()}}

    @app.post("/usecases/{use_case}/runs", response_model=DecisionResult)
    async def start(use_case: str, body: StartRequest):
        try:
            return await engine.start(use_case, body.input, body.trigger)
        except Exception as e:
            _err(e)

    @app.post("/usecases/{use_case}/batch")
    async def batch(use_case: str, body: BatchRequest = BatchRequest()):
        """Batch: process the use case's whole feed at a time (one run per row, concurrent)."""
        try:
            return await engine.run_batch(use_case, body.trigger, body.limit)
        except Exception as e:
            _err(e)

    @app.get("/runs/{cid}", response_model=DecisionResult)
    def get_run(cid: str):
        try:
            return engine.result(cid)
        except Exception as e:
            _err(e)

    @app.get("/runs")
    def list_runs(status: Optional[str] = None):
        rows = engine.repo.list_runs(status.split(",") if status else None)
        out = []
        for r in rows:
            ctx = r["context"] or {}
            can = ctx.get("canonical", {})
            result = engine.result(r["correlation_id"]) if r["status"] == "REVIEW_REQUIRED" else None
            out.append({"correlation_id": r["correlation_id"], "use_case": r["use_case"], "case_key": r["case_key"],
                        "status": r["status"], "current_node": r["current_node"], "reason_code": ctx.get("reason_code"),
                        "amount": can.get("amount"), "currency": can.get("currency"),
                        "field_comparisons": ctx.get("comparison_detail", []),
                        "next_action": result.next_action.model_dump(mode="json") if result and result.next_action else None,
                        "created_at": r["created_at"], "updated_at": r["updated_at"]})
        return out

    @app.get("/exceptions")
    def exceptions(open: bool = False, use_case: Optional[str] = None):
        """Cases & exceptions. open=true -> only exceptions still needing action."""
        out = []
        for r in engine.repo.list_runs():
            if use_case and r["use_case"] != use_case:
                continue
            info = engine.exception_info(r)
            if not info or (open and info["state"] != "OPEN"):
                continue
            res = engine.result(r["correlation_id"])
            out.append({"correlation_id": r["correlation_id"], "use_case": r["use_case"], "case_key": r["case_key"],
                        "exception_type": info["type"], "exception_state": info["state"], "opened_at": info["opened_at"],
                        "status": r["status"], "reason_code": res.reason_code,
                        "amount": res.canonical.get("amount"), "currency": res.canonical.get("currency"),
                        "next_action": res.next_action.model_dump() if res.next_action else None,
                        "handed_to": info["handed_to"], "links": res.links})
        return out

    @app.post("/runs/{cid}/gates/{gate}/decision", response_model=DecisionResult)
    async def decide(cid: str, gate: str, body: GateDecisionRequest):
        try:
            return await engine.submit_decision(cid, gate, body.actor, body.decision, body.comment, body.checklist)
        except Exception as e:
            _err(e)

    @app.post("/events")
    async def events(env: EventEnvelope):
        out = await engine.handle_event(env)
        if "result" in out:
            out["result"] = out["result"].model_dump(mode="json")
        return out

    @app.post("/runs/{cid}/retry", response_model=DecisionResult)
    async def retry(cid: str):
        try:
            return await engine.retry(cid)
        except Exception as e:
            _err(e)

    @app.post("/scheduler/tick")
    async def tick():
        return {"events_fired": await engine.tick()}

    @app.get("/runs/{cid}/audit")
    def audit(cid: str):
        return {"chain_valid": engine.repo.verify_audit(cid), "entries": engine.repo.audit_trail(cid),
                "checkpoints": engine.repo.checkpoints(cid), "decisions": engine.repo.decision_log(cid)}

    return app
