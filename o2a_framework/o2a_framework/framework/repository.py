"""StateRepository: persisted run state + checkpoints, hash-chained audit, evidence store,
decision log, idempotency ledger and event inbox (plan section 3, layer 5).

SQLAlchemy Core; PostgreSQL for shared state, SQLite file for local fixtures.
"""
from __future__ import annotations

import hashlib
import json
import threading
from typing import Any, Optional

from sqlalchemy import (JSON, Boolean, Column, Integer, MetaData, String, Table, Text, create_engine,
                        insert, select, update, and_)

from .contracts import utcnow

md = MetaData()
runs = Table("runs", md,
             Column("correlation_id", String(64), primary_key=True),
             Column("use_case", String(64), index=True), Column("use_case_version", String(32)),
             Column("case_key", String(128), index=True), Column("status", String(32), index=True),
             Column("current_node", String(64)), Column("context", JSON),
             Column("created_at", String(40)), Column("updated_at", String(40)))
checkpoints = Table("checkpoints", md, Column("id", Integer, primary_key=True, autoincrement=True),
                    Column("correlation_id", String(64), index=True), Column("node", String(64)),
                    Column("status", String(32)), Column("context", JSON), Column("at", String(40)))
audit = Table("audit", md, Column("seq", Integer, primary_key=True, autoincrement=True),
              Column("correlation_id", String(64), index=True), Column("case_key", String(128)),
              Column("actor", String(128)), Column("actor_type", String(32)), Column("action", String(128)),
              Column("details", JSON), Column("at", String(40)), Column("prev_hash", String(64)),
              Column("hash", String(64)))
evidence = Table("evidence", md, Column("ref_id", String(200), primary_key=True),
                 Column("correlation_id", String(64), index=True), Column("source", String(64)),
                 Column("locator", Text), Column("version", String(64)), Column("content_hash", String(64)),
                 Column("payload", JSON), Column("fetched_at", String(40)))
decisions = Table("decisions", md, Column("id", Integer, primary_key=True, autoincrement=True),
                  Column("correlation_id", String(64), index=True), Column("step_id", String(64)),
                  Column("rule_version", String(64)), Column("ruleset", String(64)),
                  Column("outcome", String(64)), Column("reason_code", String(64)),
                  Column("trace", JSON), Column("at", String(40)))
idempotency = Table("idempotency", md, Column("key", String(200), primary_key=True),
                    Column("correlation_id", String(64)), Column("result", JSON), Column("at", String(40)))
events = Table("events", md, Column("event_id", String(200), primary_key=True),
               Column("event_type", String(64)), Column("case_key", String(128), index=True),
               Column("correlation_id", String(64)), Column("envelope", JSON),
               Column("processed", Boolean, default=False), Column("at", String(40)))


class StateRepository:
    def __init__(self, url: str):
        self.engine = create_engine(url, future=True)
        md.create_all(self.engine)
        self._lock = threading.Lock()

    # ------------------------------------------------------------ runs
    def create_run(self, row: dict) -> None:
        with self.engine.begin() as c:
            c.execute(insert(runs).values(**row, created_at=utcnow(), updated_at=utcnow()))

    def save_run(self, cid: str, status: str, node: Optional[str], context: dict) -> None:
        with self.engine.begin() as c:
            c.execute(update(runs).where(runs.c.correlation_id == cid).values(
                status=status, current_node=node, context=json.loads(json.dumps(context, default=str)),
                updated_at=utcnow()))

    def get_run(self, cid: str) -> Optional[dict]:
        with self.engine.connect() as c:
            r = c.execute(select(runs).where(runs.c.correlation_id == cid)).first()
            return dict(r._mapping) if r else None

    def find_run(self, use_case: str, case_key: str) -> Optional[dict]:
        with self.engine.connect() as c:
            r = c.execute(select(runs).where(and_(runs.c.use_case == use_case, runs.c.case_key == case_key))
                          .order_by(runs.c.created_at.desc())).first()
            return dict(r._mapping) if r else None

    def list_runs(self, status: Optional[list[str]] = None) -> list[dict]:
        q = select(runs).order_by(runs.c.created_at)
        if status:
            q = q.where(runs.c.status.in_(status))
        with self.engine.connect() as c:
            return [dict(r._mapping) for r in c.execute(q)]

    def checkpoint(self, cid: str, node: Optional[str], status: str, context: dict) -> None:
        with self.engine.begin() as c:
            c.execute(insert(checkpoints).values(correlation_id=cid, node=node, status=status,
                                                 context=json.loads(json.dumps(context, default=str)), at=utcnow()))

    def checkpoints(self, cid: str) -> list[dict]:
        with self.engine.connect() as c:
            return [dict(r._mapping) for r in c.execute(
                select(checkpoints.c.id, checkpoints.c.node, checkpoints.c.status, checkpoints.c.at)
                .where(checkpoints.c.correlation_id == cid).order_by(checkpoints.c.id))]

    # ------------------------------------------------------------ audit (hash chained, per run)
    def audit(self, cid: str, case_key: str, actor: str, actor_type: str, action: str, details: dict) -> None:
        with self._lock, self.engine.begin() as c:
            prev = c.execute(select(audit.c.hash).where(audit.c.correlation_id == cid)
                             .order_by(audit.c.seq.desc())).scalar() or "GENESIS"
            body = {"correlation_id": cid, "case_key": case_key, "actor": actor, "actor_type": actor_type,
                    "action": action, "details": json.loads(json.dumps(details, default=str)), "at": utcnow()}
            h = hashlib.sha256((prev + json.dumps(body, sort_keys=True)).encode()).hexdigest()
            c.execute(insert(audit).values(**body, prev_hash=prev, hash=h))

    def audit_trail(self, cid: str) -> list[dict]:
        with self.engine.connect() as c:
            return [dict(r._mapping) for r in c.execute(
                select(audit).where(audit.c.correlation_id == cid).order_by(audit.c.seq))]

    def verify_audit(self, cid: str) -> bool:
        prev = "GENESIS"
        for e in self.audit_trail(cid):
            body = {k: e[k] for k in ("correlation_id", "case_key", "actor", "actor_type", "action", "details", "at")}
            if e["prev_hash"] != prev or hashlib.sha256((prev + json.dumps(body, sort_keys=True)).encode()).hexdigest() != e["hash"]:
                return False
            prev = e["hash"]
        return True

    # ------------------------------------------------------------ evidence / decisions
    def store_evidence(self, cid: str, ref: dict, payload: Any) -> None:
        with self.engine.begin() as c:
            if not c.execute(select(evidence.c.ref_id).where(evidence.c.ref_id == ref["ref_id"])).first():
                c.execute(insert(evidence).values(correlation_id=cid, payload=json.loads(json.dumps(payload, default=str)),
                                                  **{k: ref.get(k) for k in ("ref_id", "source", "locator", "version", "content_hash", "fetched_at")}))

    def evidence_for(self, cid: str) -> list[dict]:
        with self.engine.connect() as c:
            return [dict(r._mapping) for r in c.execute(select(evidence).where(evidence.c.correlation_id == cid))]

    def log_decision(self, cid: str, step_id: str, result: dict) -> None:
        with self.engine.begin() as c:
            c.execute(insert(decisions).values(correlation_id=cid, step_id=step_id, rule_version=result["rule_version"],
                                               ruleset=result["ruleset"], outcome=result["outcome"],
                                               reason_code=result.get("reason_code"), trace=result["trace"], at=utcnow()))

    def decision_log(self, cid: str) -> list[dict]:
        with self.engine.connect() as c:
            return [dict(r._mapping) for r in c.execute(select(decisions).where(decisions.c.correlation_id == cid).order_by(decisions.c.id))]

    # ------------------------------------------------------------ idempotency ledger
    def idem_get(self, key: str) -> Optional[dict]:
        with self.engine.connect() as c:
            r = c.execute(select(idempotency.c.result).where(idempotency.c.key == key)).first()
            return r[0] if r else None

    def idem_put(self, key: str, cid: str, result: dict) -> None:
        with self.engine.begin() as c:
            if not c.execute(select(idempotency.c.key).where(idempotency.c.key == key)).first():
                c.execute(insert(idempotency).values(key=key, correlation_id=cid, result=result, at=utcnow()))

    # ------------------------------------------------------------ events
    def record_event(self, env: dict) -> bool:
        """Returns False if the event id was already seen (duplicate)."""
        with self._lock, self.engine.begin() as c:
            if c.execute(select(events.c.event_id).where(events.c.event_id == env["event_id"])).first():
                return False
            c.execute(insert(events).values(event_id=env["event_id"], event_type=env["event_type"],
                                            case_key=env["case_key"], correlation_id=env.get("correlation_id"),
                                            envelope=env, processed=False, at=utcnow()))
            return True

    def mark_event(self, event_id: str) -> None:
        with self.engine.begin() as c:
            c.execute(update(events).where(events.c.event_id == event_id).values(processed=True))

    def latest_event(self, case_key: str, event_type: str) -> Optional[dict]:
        with self.engine.connect() as c:
            r = c.execute(select(events.c.envelope).where(and_(events.c.case_key == case_key, events.c.event_type == event_type))
                          .order_by(events.c.at.desc())).first()
            return r[0] if r else None
