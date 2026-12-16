"""Mock REST services (FastAPI): payment provider (payments, settlements, refunds) and LMS
posting API. Labeled mocks; the framework reaches them through APIAdapter + HTTPX.

Controls (mock_app.state.controls):
  outages          txn ids whose settlement lookup returns 503 (technical failure path)
  refund_outcome   txn id -> SETTLED | FAILED (default SETTLED)
  settle_after     number of status polls before a refund leaves PENDING
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from decimal import Decimal

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel
from sqlalchemy import create_engine, text


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class RefundIn(BaseModel):
    txn_ref: str
    amount: str
    currency: str
    destination: str
    approval_ref: str


class ReversalIn(BaseModel):
    txn_ref: str
    amount: str
    refund_id: str


def create_mock_app(sor_url: str) -> FastAPI:
    app = FastAPI(title="Mock payment provider + LMS API (synthetic)")
    eng = create_engine(sor_url, future=True)
    app.state.controls = {"outages": {"TX-9008"}, "refund_outcome": {"TX-9006": "FAILED"}, "settle_after": 2}
    app.state.calls = []

    def one(sql, **p):
        with eng.connect() as c:
            r = c.execute(text(sql), p).first()
            return dict(r._mapping) if r else None

    # ---------------- payment provider
    @app.get("/payments/{txn_id}")
    def payment(txn_id: str):
        app.state.calls.append(("GET", f"/payments/{txn_id}"))
        row = one("SELECT * FROM ext_payments WHERE txn_id=:t", t=txn_id)
        if not row:
            raise HTTPException(404, "payment not found")
        return row

    @app.get("/settlements/{txn_id}")
    def settlement(txn_id: str):
        app.state.calls.append(("GET", f"/settlements/{txn_id}"))
        if txn_id in app.state.controls["outages"]:
            raise HTTPException(503, "settlement service unavailable")
        row = one("SELECT * FROM ext_settlements WHERE txn_id=:t", t=txn_id)
        if not row:
            raise HTTPException(404, "settlement not found")
        return row

    @app.post("/refunds")
    def create_refund(body: RefundIn, idempotency_key: str = Header(...)):
        app.state.calls.append(("POST", "/refunds", idempotency_key))
        existing = one("SELECT * FROM refund_ledger WHERE idempotency_key=:k", k=idempotency_key)
        if existing:
            return existing
        rid = "RF-" + uuid.uuid4().hex[:6].upper()
        with eng.begin() as c:
            c.execute(text("INSERT INTO refund_ledger VALUES (:r,:t,:a,:c,:d,:ap,'PENDING',0,:k,NULL,:n,NULL)"),
                      dict(r=rid, t=body.txn_ref, a=body.amount, c=body.currency, d=body.destination,
                           ap=body.approval_ref, k=idempotency_key, n=_now()))
        return one("SELECT * FROM refund_ledger WHERE refund_id=:r", r=rid)

    @app.get("/refunds/{refund_id}")
    def refund_status(refund_id: str):
        app.state.calls.append(("GET", f"/refunds/{refund_id}"))
        row = one("SELECT * FROM refund_ledger WHERE refund_id=:r", r=refund_id)
        if not row:
            raise HTTPException(404, "refund not found")
        if row["status"] == "PENDING":
            polls = row["polls"] + 1
            status, reason, settled = "PENDING", None, None
            if polls >= app.state.controls["settle_after"]:
                status = app.state.controls["refund_outcome"].get(row["txn_ref"], "SETTLED")
                reason = "BENEFICIARY_ACCOUNT_CLOSED" if status == "FAILED" else None
                settled = _now() if status == "SETTLED" else None
            with eng.begin() as c:
                c.execute(text("UPDATE refund_ledger SET polls=:p, status=:s, failure_reason=:f, settled_at=:d "
                               "WHERE refund_id=:r"), dict(p=polls, s=status, f=reason, d=settled, r=refund_id))
            row = one("SELECT * FROM refund_ledger WHERE refund_id=:r", r=refund_id)
        return row

    # ---------------- LMS posting API
    @app.post("/lms/suspense-reversals")
    def reversal(body: ReversalIn, idempotency_key: str = Header(...)):
        app.state.calls.append(("POST", "/lms/suspense-reversals", idempotency_key))
        existing = one("SELECT * FROM lms_entries WHERE idempotency_key=:k", k=idempotency_key)
        if existing:
            return existing
        post = one("SELECT * FROM lms_postings WHERE txn_ref=:t", t=body.txn_ref)
        if not post:
            raise HTTPException(404, "posting not found")
        remaining = Decimal(post["unapplied_amount"]) - Decimal(body.amount)
        if remaining < 0:
            raise HTTPException(409, "reversal exceeds unapplied balance")
        eid = "LE-" + uuid.uuid4().hex[:6].upper()
        with eng.begin() as c:
            c.execute(text("INSERT INTO lms_entries VALUES (:e,:t,'SUSPENSE_REVERSAL_REFUND',:a,:r,:d,'REFUND-CLEARING-2190',:k,:n)"),
                      dict(e=eid, t=body.txn_ref, a=body.amount, r=body.refund_id, d=post["suspense_account"],
                           k=idempotency_key, n=_now()))
            c.execute(text("UPDATE lms_postings SET unapplied_amount=:u, posting_status=:s WHERE txn_ref=:t"),
                      dict(u=f"{remaining:.2f}", s="SUSPENSE_CLEARED" if remaining == 0 else "SUSPENSE", t=body.txn_ref))
        return one("SELECT * FROM lms_entries WHERE entry_id=:e", e=eid)

    return app
