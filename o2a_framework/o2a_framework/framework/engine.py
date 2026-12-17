"""Core orchestration engine (plan section 3, layer 4).

Generic: loads use-case packages, runs phases through the runtime (Google ADK), routes outcomes
with the DecisionRouter, pauses at ApprovalGates and waits, resumes on decisions/events,
checkpoints every node and audits every action. No use-case field names appear here.
"""
from __future__ import annotations

import asyncio
import uuid
from pathlib import Path
from typing import Any, Optional

from pydantic import ValidationError, create_model

from .adapters import api, db, document, event  # noqa: F401  (register adapters)
from .adapters.base import ADAPTERS, content_hash
from .agents import builtin  # noqa: F401  (register agents)
from .agents.base import REGISTRY, AgentContext
from .contracts import (AgentRequest, AgentResult, ApprovalRecord, DecisionResult, ErrorEnvelope,
                        EventEnvelope, EvidenceRef, FailureCode, NextAction, RuleTraceEntry, SourceSpec, utcnow)
from .expr import evaluate_condition, get_path, render
from .package import NodeSpec, PackageError, StepSpec, Transition, UseCasePackage, load_package
from .repository import StateRepository
from .rules import RuleEngine
from .runtime.executors import make_runtime
from .states import PAUSED, TERMINAL, IllegalTransition, RunStatus as S, check_transition


class InputError(Exception):
    pass


class GateError(Exception):
    def __init__(self, http_status: int, message: str):
        super().__init__(message)
        self.http_status = http_status


_PY = {"str": str, "int": int, "decimal": str, "date": str}


class Engine:
    def __init__(self, settings: dict, packages_dir: str | Path):
        self.settings = settings
        self.repo = StateRepository(settings["state_db_url"])
        settings["repo"] = self.repo
        self.adapters = {k: cls(settings) for k, cls in ADAPTERS.items()}
        self.runtime = make_runtime(settings.get("runtime", "adk"))
        self.directory: dict[str, dict] = settings.get("actors", {})
        self.packages: dict[str, UseCasePackage] = {}
        self.rules: dict[str, RuleEngine] = {}
        for d in sorted(Path(packages_dir).iterdir()):
            if (d / "usecase.yaml").exists():
                self.register(d)
        for pkg in self.packages.values():
            for nid, node in pkg.workflow.nodes.items():
                ts = list(node.route.outcomes.values()) if node.route else []
                ts += [node.then] if node.then else []
                ts += list(node.decisions.values())
                for t in ts:
                    if t.handoff and t.handoff.use_case not in self.packages:
                        raise PackageError(f"{pkg.id}.{nid}: handoff to unknown use case {t.handoff.use_case}")

    def register(self, path: Path) -> UseCasePackage:
        pkg = load_package(path, set(REGISTRY))
        self.packages[pkg.id] = pkg
        self.rules[pkg.id] = RuleEngine(pkg.rules)
        return pkg

    # ================================================================ public API
    async def start(self, use_case: str, payload: dict, trigger: str = "manual_form",
                    origin: Optional[dict] = None) -> DecisionResult:
        pkg = self._pkg(use_case)
        self._validate_input(pkg, payload)
        ctx: dict[str, Any] = {"input": payload, "steps": {}, "canonical": {}, "approvals": [],
                               "events": {}, "history": [], "trigger": trigger,
                               "links": [origin] if origin else []}
        case_key = render(pkg.manifest.case_key, ctx)
        existing = self.repo.find_run(use_case, case_key)
        if existing and origin:
            ectx = existing["context"]
            if not any(l.get("correlation_id") == origin["correlation_id"] for l in ectx.get("links", [])):
                ectx.setdefault("links", []).append(origin)
                self.repo.save_run(existing["correlation_id"], existing["status"], existing["current_node"], ectx)
        if existing:   # duplicate trigger/event must not duplicate a decision
            self.repo.audit(existing["correlation_id"], case_key, "Engine", "SYSTEM", "trigger.duplicate_ignored",
                            {"trigger": trigger})
            return self.result(existing["correlation_id"])
        cid = "COR-" + uuid.uuid4().hex[:12].upper()
        ctx.update(case_key=case_key, correlation_id=cid)
        ctx["history"].append({"at": utcnow(), "status": S.RECEIVED.value, "node": None, "by": trigger})
        self.repo.create_run(dict(correlation_id=cid, use_case=use_case, use_case_version=pkg.manifest.version,
                                  case_key=case_key, status=S.RECEIVED.value, current_node=pkg.workflow.start,
                                  context=ctx))
        self.repo.audit(cid, case_key, "Engine", "SYSTEM", "run.received",
                        {"trigger": trigger, "input": payload, "use_case_version": pkg.manifest.version,
                         "rule_version": pkg.rule_version, "runtime": self.runtime.name})
        await self._advance(cid)
        return self.result(cid)

    async def run_batch(self, use_case: str, trigger: str = "scheduler", limit: Optional[int] = None) -> dict:
        """Process a whole feed at a time: read the package's batch source and start one run per row.

        Runs execute concurrently up to `max_concurrency`. Rows already processed return their
        existing run (duplicate protection), so a batch can be re-run safely.
        """
        pkg = self._pkg(use_case)
        spec = pkg.manifest.batch
        if not spec:
            raise InputError(f"{use_case} has no batch source configured in usecase.yaml")
        src: SourceSpec = pkg.sources[spec["source"]]
        batch_id = "BAT-" + uuid.uuid4().hex[:10].upper()
        started_at = utcnow()
        resp = await self.adapters[src.adapter].fetch(src, render(src.params, {}), batch_id)
        if resp.status != "OK":
            raise GateError(503, f"batch source {src.alias} unavailable: {resp.error.message if resp.error else resp.status}")
        rows = resp.data if isinstance(resp.data, list) else [resp.data]
        if limit:
            rows = rows[:limit]
        sem = asyncio.Semaphore(int(spec.get("max_concurrency", 4)))
        known = {r["case_key"] for r in self.repo.list_runs() if r["use_case"] == use_case}

        async def one(row: dict) -> dict:
            payload = render(spec["input"], {"row": row})
            async with sem:
                try:
                    r = await self.start(use_case, payload, trigger=f"{trigger}:{batch_id}")
                    return {"input": payload, "correlation_id": r.correlation_id, "case_key": r.case_key,
                            "status": r.status, "reason_code": r.reason_code,
                            "duplicate": r.case_key in known,
                            "exception": (r.exception or {}).get("type"),
                            "handed_to": [l["case_key"] for l in r.links if l.get("relation") == "handoff"]}
                except InputError as e:
                    return {"input": payload, "status": "INPUT_REJECTED", "error": str(e)}

        results = await asyncio.gather(*(one(r) for r in rows))
        by_status: dict[str, int] = {}
        for r in results:
            by_status[r["status"]] = by_status.get(r["status"], 0) + 1
        return {"batch_id": batch_id, "use_case": use_case, "trigger": trigger, "source": src.alias,
                "started_at": started_at, "finished_at": utcnow(), "total": len(results),
                "new_runs": sum(1 for r in results if r.get("correlation_id") and not r["duplicate"]),
                "duplicates": sum(1 for r in results if r.get("duplicate")),
                "handoffs": sum(len(r.get("handed_to", [])) for r in results),
                "by_status": by_status, "results": results}

    async def submit_decision(self, cid: str, gate_id: str, actor: str, decision: str, comment: str = "",
                              checklist: Optional[dict] = None, simulated: bool = False) -> DecisionResult:
        run = self._run(cid)
        pkg, ctx = self._pkg(run["use_case"]), run["context"]
        if run["status"] != S.REVIEW_REQUIRED.value or run["current_node"] != gate_id:
            raise GateError(409, f"run is {run['status']} at {run['current_node']}, not waiting on {gate_id}")
        gate: NodeSpec = pkg.workflow.nodes[gate_id]
        profile = self.directory.get(actor)
        if not profile or gate.role not in profile.get("roles", []):
            self._guard(run, actor, f"actor lacks role {gate.role}")
            raise GateError(403, f"{actor} does not hold role {gate.role}")
        level = profile.get("level")
        if gate.level_from:
            required = get_path(ctx, gate.level_from)
            eng = self.rules[pkg.id]
            if required is None or eng.level_rank(gate.level_table, level or "") < eng.level_rank(gate.level_table, required):
                self._guard(run, actor, f"approval level {level} below required {required}")
                raise GateError(403, f"{actor} level {level} is below required {required}")
        for g in gate.segregation_from:
            if any(a["gate"] == g and a["actor"] == actor for a in ctx["approvals"]):
                self._guard(run, actor, f"segregation of duties: {actor} already acted at {g}")
                raise GateError(403, f"segregation of duties: {actor} already decided {g}")
        spec = gate.decisions.get(decision)
        if spec is None:
            raise GateError(422, f"{decision} not one of {list(gate.decisions)}")
        if spec.comment_required and not comment.strip():
            raise GateError(422, f"a comment is required for {decision}")
        if spec.requires and evaluate_condition(spec.requires, ctx) is not True:
            self._guard(run, actor, spec.requires_message)
            raise GateError(409, spec.requires_message)
        rec = ApprovalRecord(gate=gate_id, decision=decision, actor=actor, role=gate.role, level=level,
                             comment=comment, checklist=checklist or {}, simulated=simulated)
        ctx["approvals"].append(rec.model_dump(mode="json"))
        self.repo.audit(cid, run["case_key"], actor, "HUMAN(simulated)" if simulated else "HUMAN",
                        f"gate.{gate_id}.{decision.lower()}", rec.model_dump(mode="json"))
        status = S(run["status"])
        status, nxt = self._apply(run, ctx, status, spec, by=actor)
        if nxt:
            await self._advance(cid, status=status, node_id=nxt, ctx=ctx)
        else:
            await self._do_handoffs(cid)
        return self.result(cid)

    async def handle_event(self, env: EventEnvelope) -> dict:
        data = env.model_dump(mode="json")
        if not self.repo.record_event(data):
            return {"accepted": False, "reason": "duplicate event_id"}
        run = self.repo.get_run(env.correlation_id) if env.correlation_id else None
        if run is None:
            cands = [r for r in self.repo.list_runs([S.WAITING_FOR_DOCUMENT.value, S.WAITING_FOR_EVENT.value])
                     if r["case_key"] == env.case_key and (env.use_case in (None, r["use_case"]))]
            run = cands[0] if cands else None
        wait = (run or {}).get("context", {}).get("wait") if run else None
        if not run or run["status"] not in (S.WAITING_FOR_DOCUMENT.value, S.WAITING_FOR_EVENT.value) \
                or not wait or wait["event_type"] != env.event_type:
            return {"accepted": False, "reason": "no run waiting for this event"}
        ctx = run["context"]
        ctx["events"][env.event_type] = data
        self.repo.audit(run["correlation_id"], run["case_key"], "EventAdapter", "SYSTEM", f"event.{env.event_type}",
                        {"event_id": env.event_id, "payload": env.payload})
        self.repo.mark_event(env.event_id)
        ctx.pop("wait", None)
        status = self._set(run, ctx, S(run["status"]), S.RESUMING, run["current_node"], by=f"event:{env.event_type}")
        await self._advance(run["correlation_id"], status=status, node_id=run["current_node"], ctx=ctx)
        return {"accepted": True, "correlation_id": run["correlation_id"], "result": self.result(run["correlation_id"])}

    async def tick(self) -> int:
        """Scheduler job: poll sources for runs waiting on an event that declares a poll."""
        fired = 0
        for run in self.repo.list_runs([S.WAITING_FOR_EVENT.value]):
            wait = run["context"].get("wait") or {}
            poll = wait.get("poll")
            if not poll:
                continue
            pkg = self._pkg(run["use_case"])
            spec: SourceSpec = pkg.sources[poll["source"]]
            params = render(spec.params, run["context"])
            resp = await self.adapters[spec.adapter].fetch(spec, params, run["correlation_id"])
            if resp.status == "OK" and evaluate_condition(poll["until"], {"data": resp.data}) is True:
                env = EventEnvelope(event_id=f"poll:{run['correlation_id']}:{wait['event_type']}:{content_hash(resp.data)}",
                                    event_type=wait["event_type"], case_key=run["case_key"], use_case=run["use_case"],
                                    correlation_id=run["correlation_id"], payload=resp.data,
                                    payload_ref=resp.evidence.locator if resp.evidence else None)
                out = await self.handle_event(env)
                fired += 1 if out.get("accepted") else 0
        return fired

    async def retry(self, cid: str) -> DecisionResult:
        run = self._run(cid)
        if run["status"] != S.TECHNICAL_ERROR.value:
            raise GateError(409, "only TECHNICAL_ERROR runs can be retried")
        ctx = run["context"]
        ctx.pop("technical_error", None)
        status = self._set(run, ctx, S.TECHNICAL_ERROR, S.RESUMING, run["current_node"], by="retry")
        await self._advance(cid, status=status, node_id=run["current_node"], ctx=ctx)
        return self.result(cid)

    # ================================================================ internals
    async def _advance(self, cid: str, status: Optional[S] = None, node_id: Optional[str] = None,
                       ctx: Optional[dict] = None) -> None:
        await self._advance_inner(cid, status, node_id, ctx)
        await self._do_handoffs(cid)

    async def _do_handoffs(self, cid: str) -> None:
        """Start the receiving use case for any transition that declared a handoff, and link both runs."""
        run = self._run(cid)
        ctx = run["context"]
        pending = ctx.pop("_pending_handoffs", [])
        if not pending:
            return
        for h in pending:
            child = await self.start(h["use_case"], render(h["input"], ctx), trigger=f"handoff:{cid}",
                                     origin={"relation": "origin", "correlation_id": cid,
                                             "use_case": run["use_case"], "case_key": run["case_key"]})
            ctx.setdefault("links", []).append({"relation": "handoff", "correlation_id": child.correlation_id,
                                                "use_case": child.use_case, "case_key": child.case_key})
            self.repo.audit(cid, run["case_key"], "Engine", "SYSTEM", "handoff.started",
                            {"to_use_case": child.use_case, "to_case": child.case_key,
                             "to_correlation_id": child.correlation_id, "to_status": child.status})
        self.repo.save_run(cid, run["status"], run["current_node"], ctx)

    async def _advance_inner(self, cid: str, status: Optional[S] = None, node_id: Optional[str] = None,
                             ctx: Optional[dict] = None) -> None:
        run = self._run(cid)
        pkg = self._pkg(run["use_case"])
        ctx = ctx if ctx is not None else run["context"]
        status = status or S(run["status"])
        node_id = node_id or run["current_node"]
        while node_id:
            node = pkg.workflow.nodes[node_id]
            if node.type == "gate":
                self._set(run, ctx, status, S.REVIEW_REQUIRED, node_id, by="ApprovalGate")
                return
            status, ok = await self._run_phase(run, pkg, ctx, status, node_id, node)
            if not ok:
                return
            if node.route:
                decision = get_path(ctx, node.route.decision_from)
                t = node.route.outcomes.get(str(decision))
                if t is None:
                    t = Transition(status=S.EXCEPTION, reason_code="UNROUTED_OUTCOME")
                self.repo.audit(cid, run["case_key"], "DecisionRouter", "SYSTEM", "route.selected",
                                {"node": node_id, "decision": decision, "to_status": t.status.value, "next": t.next,
                                 "reason_code": t.reason_code})
            else:
                t = node.then
            status, node_id = self._apply(run, ctx, status, t, by="DecisionRouter")

    async def _run_phase(self, run, pkg, ctx, status, node_id, node) -> tuple[S, bool]:
        cid = run["correlation_id"]
        state = {"status": status}

        async def execute(step: StepSpec, level: int) -> dict:
            if step.when and evaluate_condition(step.when, ctx) is not True:
                res = AgentResult(step_id=step.id, agent=step.agent, status="SKIPPED")
            else:
                try:
                    check_transition(state["status"], step.stage)
                    if state["status"] != step.stage:
                        state["status"] = self._set(run, ctx, state["status"], step.stage, node_id, by=step.id)
                except IllegalTransition:
                    pass
                req = AgentRequest(correlation_id=cid, case_key=run["case_key"], use_case=pkg.id,
                                   step_id=step.id, agent=step.agent, params=step.params)
                actx = AgentContext(run_ctx=ctx, package=pkg, adapters=self.adapters, repo=self.repo,
                                    rules=self.rules[pkg.id], settings=self.settings, correlation_id=cid,
                                    case_key=run["case_key"])
                try:
                    res = await REGISTRY[step.agent](req, actx)
                except Exception as e:   # agent bug or unexpected failure -> technical, never business
                    res = AgentResult(step_id=step.id, agent=step.agent, status="ERROR",
                                      error=ErrorEnvelope(code=FailureCode.DEPENDENCY_UNAVAILABLE,
                                                          message=f"{type(e).__name__}: {e}"))
            out = res.model_dump(mode="json")
            out.update(node=node_id, level=level, runtime=self.runtime.name)
            ctx["steps"][step.id] = out
            for ev in res.evidence_refs:
                self.repo.store_evidence(cid, ev.model_dump(mode="json"), res.data)
            self.repo.audit(cid, run["case_key"], f"{step.agent}:{step.id}", "AGENT", f"step.{res.status.lower()}",
                            {"node": node_id, "level": level, "source_mode": res.source_mode,
                             "error": res.error.model_dump(mode="json") if res.error else None,
                             "evidence": [e.ref_id for e in res.evidence_refs], "duration_ms": res.duration_ms})
            return out

        results = await self.runtime.run_phase(node_id, node.steps, execute)
        status = state["status"]
        tech = [r for r in results.values() if r["status"] == "ERROR" and r.get("error")
                and r["error"]["code"] in (FailureCode.DEPENDENCY_UNAVAILABLE.value, FailureCode.SCHEMA_VALIDATION_FAILED.value)]
        if tech:
            ctx["technical_error"] = tech[0]["error"] | {"step": tech[0]["step_id"]}
            self._set(run, ctx, status, S.TECHNICAL_ERROR, node_id, by=tech[0]["step_id"])
            return S.TECHNICAL_ERROR, False
        self.repo.checkpoint(cid, node_id, status.value, ctx)
        return status, True

    def _apply(self, run, ctx, status: S, t: Transition, by: str) -> tuple[S, Optional[str]]:
        if t.reason_code:
            ctx["reason_code"] = render(t.reason_code, ctx)
        if t.handoff:
            ctx.setdefault("_pending_handoffs", []).append(t.handoff.model_dump(mode="json"))
        new = t.status
        if new in PAUSED:
            if new != S.REVIEW_REQUIRED:
                ctx["wait"] = t.wait.model_dump(mode="json") if t.wait else None
            self._set(run, ctx, status, new, t.next, by=by)
            if new == S.REVIEW_REQUIRED and t.next:
                return new, t.next          # enter gate node (pauses there)
            return new, None
        if new in TERMINAL:
            self._set(run, ctx, status, new, None, by=by)
            return new, None
        status = self._set(run, ctx, status, new, t.next, by=by)
        return status, t.next

    def _set(self, run, ctx, old: S, new: S, node: Optional[str], by: str) -> S:
        check_transition(old, new)
        if old != new or run.get("current_node") != node:
            ctx["history"].append({"at": utcnow(), "status": new.value, "node": node, "by": by})
            self.repo.audit(run["correlation_id"], run["case_key"], "Engine", "SYSTEM", "status.changed",
                            {"from": old.value, "to": new.value, "node": node, "by": by})
        run["status"], run["current_node"] = new.value, node
        self.repo.save_run(run["correlation_id"], new.value, node, ctx)
        if new in PAUSED or new in TERMINAL or new == S.TECHNICAL_ERROR:
            self.repo.checkpoint(run["correlation_id"], node, new.value, ctx)
        return new

    def _guard(self, run, actor, message):
        self.repo.audit(run["correlation_id"], run["case_key"], actor, "HUMAN", "guardrail.blocked", {"reason": message})

    def _validate_input(self, pkg: UseCasePackage, payload: dict) -> None:
        fields = pkg.manifest.trigger.get("input_schema", {})
        model = create_model("TriggerInput", **{
            n: (_PY.get(f.get("type", "str"), str), ... if f.get("required") else None) for n, f in fields.items()})
        try:
            model(**payload)
        except ValidationError as e:
            raise InputError(f"{FailureCode.SCHEMA_VALIDATION_FAILED.value}: {e}")
        import re
        for n, f in fields.items():
            if f.get("pattern") and payload.get(n) is not None and not re.fullmatch(f["pattern"], str(payload[n])):
                raise InputError(f"{FailureCode.SCHEMA_VALIDATION_FAILED.value}: {n} does not match {f['pattern']}")

    def _pkg(self, use_case: str) -> UseCasePackage:
        if use_case not in self.packages:
            raise InputError(f"unknown use case {use_case}")
        return self.packages[use_case]

    def _run(self, cid: str) -> dict:
        run = self.repo.get_run(cid)
        if not run:
            raise GateError(404, f"run {cid} not found")
        return run

    # ================================================================ exception cases
    def exception_info(self, run: dict) -> Optional[dict]:
        """Classify a run as an exception case using the package's outputs.yaml `exception` block.

        OPEN       the exception needs someone to act (any status except the closed statuses)
        HANDED_OFF the exception was passed to another use case's run (that run owns it)
        CLOSED     the run reached a closed status (e.g. resolved and verified)
        """
        pkg, ctx = self._pkg(run["use_case"]), run["context"]
        spec = pkg.outputs.get("exception")
        if not spec or evaluate_condition(spec["opened_when"], ctx) is not True:
            return None
        handed = [l for l in ctx.get("links", []) if l.get("relation") == "handoff"]
        if handed:
            state = "HANDED_OFF"
        elif run["status"] in spec.get("closed_statuses", [S.COMPLETED.value]):
            state = "CLOSED"
        else:
            state = "OPEN"
        opened = next((h["at"] for h in ctx["history"] if h["status"] in
                       (S.REVIEW_REQUIRED.value, S.EXCEPTION.value, S.WAITING_FOR_DOCUMENT.value)), run["created_at"])
        etype = next((t["type"] for t in spec.get("types", [])
                      if evaluate_condition(t["when"], ctx) is True), spec.get("type", "{reason_code}"))
        return {"type": render(etype, ctx), "state": state, "opened_at": opened,
                "handed_to": handed[0] if handed else None}

    # ================================================================ output contract
    def result(self, cid: str) -> DecisionResult:
        run = self._run(cid)
        pkg, ctx = self._pkg(run["use_case"]), run["context"]
        out = pkg.outputs
        status, reason = run["status"], ctx.get("reason_code")
        biz = None
        for m in out.get("business_outcomes", []):
            w = m["when"]
            if w.get("status") in (None, status) and w.get("reason_code") in (None, reason) \
                    and w.get("node") in (None, run["current_node"]):
                biz = m["outcome"]
                break
        na = None
        acts = out.get("next_actions", {})
        key_candidates = []
        if status not in {s.value for s in TERMINAL}:
            if reason:
                key_candidates.append(f"{status}:{run['current_node']}:{reason}")
            key_candidates.append(f"{status}:{run['current_node']}")
        if reason:
            key_candidates.extend((f"{status}:{reason}", reason))
        key_candidates.append(status)
        for k in key_candidates:
            if k in acts:
                na = NextAction(**acts[k])
                break
        trace, rule_version = [], pkg.rule_version
        for sid in reversed(out.get("decision_steps", [])):
            st = ctx["steps"].get(sid)
            if st and st["status"] == "OK":
                trace = [RuleTraceEntry(**t) for t in st["data"]["trace"]]
                rule_version = st["data"]["rule_version"]
                break
        expl = None
        for sid in reversed(out.get("explanation_steps", [])):
            es = ctx["steps"].get(sid)
            if es and es["status"] == "OK":
                expl = es["data"]
                break
        evid = [EvidenceRef(**{k: e[k] for k in ("ref_id", "source", "locator", "version", "content_hash", "fetched_at")})
                for e in self.repo.evidence_for(cid)]
        pending = None
        node = pkg.workflow.nodes.get(run["current_node"] or "")
        if status == S.REVIEW_REQUIRED.value and node and node.type == "gate":
            decisions = {}
            for decision, spec in node.decisions.items():
                enabled = not spec.requires or evaluate_condition(spec.requires, ctx) is True
                decisions[decision] = {
                    "comment_required": spec.comment_required,
                    "enabled": enabled,
                    "blocked_message": spec.requires_message if not enabled else None,
                }
            pending = {"gate": run["current_node"], "description": node.description, "role": node.role,
                       "required_level": get_path(ctx, node.level_from) if node.level_from else None,
                       "checklist": node.checklist, "segregation_from": node.segregation_from,
                       "decisions": decisions}
        return DecisionResult(
            pending_gate=pending,
            exception=self.exception_info(run),
            links=[l for l in ctx.get("links", []) if l],
            correlation_id=cid, case_key=run["case_key"], use_case=pkg.id, use_case_version=run["use_case_version"],
            rule_version=rule_version, status=status, business_outcome=biz, reason_code=reason, next_action=na,
            canonical=ctx.get("canonical", {}), field_comparisons=ctx.get("comparison_detail", []),
            rule_trace=trace, approvals=[ApprovalRecord(**a) for a in ctx["approvals"]], evidence_refs=evid,
            explanation=expl, execution_history=ctx["history"],
            technical_error=ErrorEnvelope(**{k: v for k, v in ctx["technical_error"].items() if k != "step"})
            if ctx.get("technical_error") else None)
