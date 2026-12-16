"""Generic runner for a package's labeled test pack (tests/cases.yaml).

Steps: start, expect, decide (+expect_error), tick, event, retry, control (environment hook).
Returns observed results per step so reports show what actually happened, not targets.
"""
from __future__ import annotations

import uuid
from typing import Any, Callable, Optional

from .contracts import EventEnvelope
from .engine import Engine, GateError, InputError


class ScenarioFailure(AssertionError):
    pass


async def run_case(engine: Engine, use_case: str, case: dict,
                   controls: Optional[dict[str, Callable[[Any], None]]] = None,
                   mock_calls: Optional[Callable[[], list]] = None, simulated_humans: bool = True) -> dict:
    controls = controls or {}
    cid: Optional[str] = None
    log: list[dict] = []

    def check(cond: bool, msg: str):
        if not cond:
            raise ScenarioFailure(f"{case['id']}: {msg}")

    for step in case["steps"]:
        entry: dict[str, Any] = {"step": {k: v for k, v in step.items()}}
        if "start" in step:
            try:
                r = await engine.start(use_case, step["start"], trigger="test_pack")
                if step.get("expect_same_run"):
                    check(r.correlation_id == cid, "duplicate trigger created a new run")
                cid = r.correlation_id
                entry["observed"] = {"status": r.status, "reason_code": r.reason_code, "correlation_id": cid}
                check("expect_error" not in step, f"expected error {step.get('expect_error')}")
            except InputError as e:
                check(step.get("expect_error") == 422, f"unexpected input error {e}")
                entry["observed"] = {"error": 422}
        elif "decide" in step:
            d = step["decide"]
            try:
                r = await engine.submit_decision(cid, d["gate"], d["actor"], d["decision"], d.get("comment", ""),
                                                 d.get("checklist"), simulated=simulated_humans)
                check("expect_error" not in step, f"expected error {step.get('expect_error')} for {d}")
                entry["observed"] = {"status": r.status}
            except GateError as e:
                check(step.get("expect_error") == e.http_status, f"gate error {e.http_status}: {e}")
                entry["observed"] = {"error": e.http_status, "message": str(e)}
        elif "tick" in step:
            fired = 0
            for _ in range(step["tick"]):
                fired += await engine.tick()
            entry["observed"] = {"events_fired": fired}
        elif "event" in step:
            ev = step["event"]
            run = engine.repo.get_run(cid)
            env = EventEnvelope(event_id=ev.get("event_id", "EVT-" + uuid.uuid4().hex[:8]), event_type=ev["event_type"],
                                case_key=run["case_key"], use_case=use_case, document_type=ev.get("document_type"),
                                payload=ev.get("payload", {}))
            out = await engine.handle_event(env)
            if "expect_accepted" in step:
                check(out["accepted"] == step["expect_accepted"], f"event accepted={out['accepted']}")
            entry["observed"] = {"accepted": out["accepted"], "reason": out.get("reason")}
        elif "retry" in step:
            r = await engine.retry(cid)
            entry["observed"] = {"status": r.status}
        elif "control" in step:
            for k, v in step["control"].items():
                controls[k](v)
            entry["observed"] = {"control": step["control"]}
        elif "expect" in step:
            exp, r = step["expect"], engine.result(cid)
            obs = {"status": r.status, "reason_code": r.reason_code, "business_outcome": r.business_outcome,
                   "next_action": r.next_action.type if r.next_action else None, "approvals": len(r.approvals)}
            for k in ("status", "reason_code", "business_outcome", "next_action", "approvals"):
                if k in exp:
                    check(obs[k] == exp[k], f"{k}: expected {exp[k]}, observed {obs[k]}")
            exc = r.exception or {}
            obs["exception_type"], obs["exception_state"] = exc.get("type"), exc.get("state")
            for k in ("exception_type", "exception_state"):
                if k in exp:
                    check(obs[k] == exp[k], f"{k}: expected {exp[k]}, observed {obs[k]}")
            if "linked" in exp:
                l = exp["linked"]
                link = next((x for x in r.links if x["use_case"] == l["use_case"]), None)
                check(link is not None, f"no linked {l['use_case']} run")
                lr = engine.result(link["correlation_id"])
                obs["linked"] = {"case_key": lr.case_key, "status": lr.status,
                                 "exception_state": (lr.exception or {}).get("state")}
                check(lr.status == l["status"], f"linked status {lr.status}")
                if "exception_state" in l:
                    check(obs["linked"]["exception_state"] == l["exception_state"], "linked exception state")
            if "technical_code" in exp:
                check(r.technical_error and r.technical_error.code.value == exp["technical_code"], "technical code")
                check(r.technical_error.attempts == exp["technical_attempts"], f"attempts {r.technical_error.attempts}")
                obs["technical_error"] = r.technical_error.model_dump(mode="json")
            if "mock_calls" in exp and mock_calls:
                calls = mock_calls()
                for k, n in exp["mock_calls"].items():
                    m, p = k.split(" ", 1)
                    seen = sum(1 for c in calls if c[0] == m and c[1] == p)
                    check(seen == n, f"{k} called {seen} times, expected {n}")
                    obs[f"calls {k}"] = seen
            check(engine.repo.verify_audit(cid), "audit chain broken")
            entry["observed"] = obs
        log.append(entry)
    return {"id": case["id"], "label": case["label"], "title": case["title"], "correlation_id": cid,
            "passed": True, "log": log, "final": engine.result(cid).model_dump(mode="json") if cid else None}
