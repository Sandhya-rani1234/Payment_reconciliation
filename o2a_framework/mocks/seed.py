"""Synthetic systems of record (all IDs and values are synthetic).

Creates, in a working folder:
  sor.db        SQLite: loan_master, lms_postings, lms_entries, refund_ledger (LMS-side truth) and
                ext_payments / ext_settlements (Teradata-style payment-provider fixture)
  documents/    closure statement PDFs (one deliberately missing, one deliberately conflicting)
and returns the framework settings that bind adapters to these mocks.
"""
from __future__ import annotations

import csv
from datetime import date, datetime
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas
from sqlalchemy import create_engine, text

PAYMENTS = [
    # txn,     loan,     amount,    ccy,  paid_at,                       channel, provider_ref
    ("TX-9001", "LN-9001", "500.00", "USD", "2026-12-08T10:15:00+05:30", "ACH", "PRV-77001"),
    ("TX-9002", "LN-9002", "750.00", "USD", "2026-12-03T09:00:00+05:30", "ACH", "PRV-77002"),
    ("TX-9003", "LN-9003", "300.00", "USD", "2026-12-09T14:20:00+05:30", "CARD", "PRV-77003"),
    ("TX-9004", "LN-9004", "1200.00", "USD", "2026-12-10T11:00:00+05:30", "ACH", "PRV-77004"),
    ("TX-9005", "LN-9005", "450.00", "USD", "2026-12-11T16:45:00+05:30", "ACH", "PRV-77005"),
    ("TX-9006", "LN-9006", "820.00", "USD", "2026-12-11T12:10:00+05:30", "ACH", "PRV-77006"),
    ("TX-9007", "LN-9007", "15000.00", "USD", "2026-12-12T10:30:00+05:30", "WIRE", "PRV-77007"),
    ("TX-9008", "LN-9008", "610.00", "USD", "2026-12-12T15:00:00+05:30", "ACH", "PRV-77008"),
    ("TX-9009", "LN-9009", "380.00", "USD", "2026-12-13T09:40:00+05:30", "ACH", "PRV-77009"),
    ("TX-9010", "LN-9010", "275.00", "USD", "2026-12-13T12:00:00+05:30", "ACH", "PRV-77010"),
    ("TX-9011", "LN-9011", "640.00", "EUR", "2026-12-13T13:00:00+05:30", "WIRE", "PRV-77011"),
    ("TX-9012", "LN-9012", "90.00", "USD", "2026-12-13T14:00:00+05:30", "CARD", "PRV-77012"),
]
# loan, status, effective closure, closed_at, doc on file?, doc closure date (if different)
LOANS = [
    ("LN-9001", "CLOSED", "2026-12-05", "2026-12-05T18:00:00+05:30", True, None),
    ("LN-9002", "CLOSED", "2026-12-05", "2026-12-05T18:00:00+05:30", True, None),
    ("LN-9003", "CLOSED", "2026-12-01", "2026-12-01T18:00:00+05:30", True, None),
    ("LN-9004", "CLOSED", "2026-12-06", "2026-12-06T18:00:00+05:30", True, None),
    ("LN-9005", "CLOSED", "2026-12-02", "2026-12-02T18:00:00+05:30", True, None),
    ("LN-9006", "CLOSED", "2026-12-04", "2026-12-04T18:00:00+05:30", True, None),
    ("LN-9007", "CLOSED", "2026-12-07", "2026-12-07T18:00:00+05:30", True, None),
    ("LN-9008", "CLOSED", "2026-12-06", "2026-12-06T18:00:00+05:30", True, None),
    ("LN-9009", "CLOSED", "2026-12-08", "2026-12-08T18:00:00+05:30", False, None),       # statement not yet filed
    ("LN-9010", "CLOSED", "2026-12-05", "2026-12-05T18:00:00+05:30", True, "2026-12-12"),  # document conflicts
    ("LN-9011", "ACTIVE", None, None, False, None),
    ("LN-9012", "ACTIVE", None, None, False, None),
]
# txn, posting status, unapplied, posted currency
POSTINGS = [
    ("TX-9001", "SUSPENSE", "500.00", "USD"), ("TX-9002", "APPLIED", "0.00", "USD"),
    ("TX-9003", "SUSPENSE_CLEARED", "0.00", "USD"), ("TX-9004", "SUSPENSE", "1200.00", "USD"),
    ("TX-9005", "SUSPENSE", "450.00", "USD"), ("TX-9006", "SUSPENSE", "820.00", "USD"),
    ("TX-9007", "SUSPENSE", "15000.00", "USD"), ("TX-9008", "SUSPENSE", "610.00", "USD"),
    ("TX-9009", "SUSPENSE", "380.00", "USD"), ("TX-9010", "SUSPENSE", "275.00", "USD"),
    ("TX-9011", "APPLIED", "0.00", "USD"),     # wrong currency vs provider (EUR)
    # TX-9012 intentionally has no LMS posting
]
SETTLEMENTS = {"TX-9004": ("PENDING", "0.00", None)}   # everything else settled for full amount

ACTORS = {
    "ops.reviewer@o2a": {"roles": ["ops_reviewer"], "name": "Operations Reviewer"},
    "ops.lead@o2a": {"roles": ["ops_reviewer"], "name": "Operations Lead"},
    "fin.approver@o2a": {"roles": ["finance_approver"], "level": "L1", "name": "Finance Approver"},
    "fin.manager@o2a": {"roles": ["finance_approver", "ops_reviewer"], "level": "L2", "name": "Finance Manager"},
    "fin.controller@o2a": {"roles": ["finance_approver"], "level": "L3", "name": "Financial Controller"},
}


def write_closure_statement(folder: Path, loan_id: str, borrower: str, closure_date: str, closed_at: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"closure_statement_{loan_id}.pdf"
    c = canvas.Canvas(str(path), pagesize=A4)
    lines = ["O2A Synthetic Bank - LOAN CLOSURE STATEMENT", "", f"Loan ID: {loan_id}", f"Borrower ID: {borrower}",
             f"Effective closure date: {closure_date}", f"Closure timestamp: {closed_at}",
             "Outstanding balance: 0.00", "", "SYNTHETIC DOCUMENT - FOR PROTOTYPE TESTING ONLY"]
    y = 800
    for line in lines:
        c.drawString(60, y, line)
        y -= 18
    c.save()
    return path


def _iso(value) -> str | None:
    if value in (None, ""):
        return None
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value).strip()


def load_app_data(c, data_dir: Path) -> None:
    """Append the real app Excel/CSV fixtures to the mock SOR used by the UI."""
    payment_file = data_dir / "External_Payments_latest.csv"
    if payment_file.exists():
        with payment_file.open("r", encoding="utf-8-sig", newline="") as handle:
            for row in csv.DictReader(handle):
                txn = (row.get("transaction_id") or "").strip()
                if not txn:
                    continue
                paid_at = (row.get("payment_date") or "").strip()
                c.execute(text("INSERT OR IGNORE INTO ext_payments "
                               "(txn_id, loan_ref, amount, currency, paid_at, channel, provider_ref, payment_status) "
                               "VALUES (:txn,:loan,:amount,:currency,:paid,:channel,:ref,:status)"),
                          {"txn": txn, "loan": (row.get("loan_id") or "").strip(),
                           "amount": (row.get("amount") or "").strip(),
                           "currency": (row.get("currency") or "").strip(), "paid": paid_at,
                           "channel": (row.get("payment_method") or "").strip(),
                           "ref": f"FILE-{txn}", "status": (row.get("payment_status") or "").strip()})
                c.execute(text("INSERT OR IGNORE INTO ext_settlements "
                               "(txn_id, status, settled_amount, settled_at) VALUES (:txn,:status,:amount,:at)"),
                          {"txn": txn, "status": "SETTLED" if (row.get("payment_status") or "").strip() == "SUCCESS" else "NOT_SETTLED",
                           "amount": (row.get("amount") or "").strip(), "at": paid_at})

    posting_file = data_dir / "LMS_Postings.csv"
    if posting_file.exists():
        with posting_file.open("r", encoding="utf-8-sig", newline="") as handle:
            for row in csv.DictReader(handle):
                txn = (row.get("transaction_id") or "").strip()
                if not txn:
                    continue
                amount = (row.get("amount") or "").strip()
                status = (row.get("posting_status") or "").strip().upper()
                c.execute(text("INSERT INTO lms_postings "
                               "(txn_ref, loan_id, amount, currency, posting_status, suspense_account, unapplied_amount, posted_at) "
                               "VALUES (:txn,:loan,:amount,:currency,:status,'SUSP-2100-FILE',:unapplied,:posted)"),
                          {"txn": txn, "loan": (row.get("loan_id") or "").strip(), "amount": amount,
                           "currency": (row.get("currency") or "").strip(), "status": status,
                           "unapplied": amount if status in {"POSTED", "SUSPENSE"} else "0.00",
                           "posted": (row.get("posting_date") or "").strip()})

    workbook = data_dir / "Loan_data.xlsx"
    if workbook.exists():
        from openpyxl import load_workbook

        book = load_workbook(workbook, read_only=True, data_only=True)
        if "Loan_Master" in book.sheetnames:
            sheet = book["Loan_Master"]
            headers = [str(cell.value or "").strip() for cell in sheet[1]]
            for values in sheet.iter_rows(min_row=2, values_only=True):
                row = dict(zip(headers, values))
                loan = str(row.get("Loan Id") or "").strip()
                if not loan:
                    continue
                closing = _iso(row.get("Loan_Closing_Date"))
                closed_at = f"{closing}T18:00:00" if closing and "T" not in closing else closing
                c.execute(text("INSERT OR IGNORE INTO loan_master "
                               "(loan_id, status, effective_closure_date, closed_at, borrower_id, record_version) "
                               "VALUES (:loan,:status,:closure,:closed,:borrower,1)"),
                          {"loan": loan, "status": str(row.get("Loan Status") or "").strip().upper(),
                           "closure": closing, "closed": closed_at,
                           "borrower": str(row.get("Customer Id") or "").strip()})
        book.close()


def build_sources(workdir: Path) -> dict:
    workdir.mkdir(parents=True, exist_ok=True)
    db_path = workdir / "sor.db"
    if db_path.exists():
        db_path.unlink()
    eng = create_engine(f"sqlite:///{db_path}")
    with eng.begin() as c:
        c.execute(text("CREATE TABLE loan_master (loan_id TEXT PRIMARY KEY, status TEXT, effective_closure_date TEXT, "
                       "closed_at TEXT, borrower_id TEXT, record_version INTEGER)"))
        c.execute(text("CREATE TABLE lms_postings (txn_ref TEXT, loan_id TEXT, amount TEXT, currency TEXT, "
                       "posting_status TEXT, suspense_account TEXT, unapplied_amount TEXT, posted_at TEXT)"))
        c.execute(text("CREATE TABLE lms_entries (entry_id TEXT PRIMARY KEY, txn_ref TEXT, entry_type TEXT, amount TEXT, "
                       "refund_id TEXT, debit TEXT, credit TEXT, idempotency_key TEXT UNIQUE, posted_at TEXT)"))
        c.execute(text("CREATE TABLE refund_ledger (refund_id TEXT PRIMARY KEY, txn_ref TEXT, amount TEXT, currency TEXT, "
                       "destination TEXT, approval_ref TEXT, status TEXT, polls INTEGER, idempotency_key TEXT UNIQUE, "
                       "failure_reason TEXT, created_at TEXT, settled_at TEXT)"))
        c.execute(text("CREATE TABLE ext_payments (txn_id TEXT PRIMARY KEY, loan_ref TEXT, amount TEXT, currency TEXT, "
                       "paid_at TEXT, channel TEXT, provider_ref TEXT, payment_status TEXT)"))
        c.execute(text("CREATE TABLE ext_settlements (txn_id TEXT PRIMARY KEY, status TEXT, settled_amount TEXT, settled_at TEXT)"))
        for t, l, a, ccy, p, ch, ref in PAYMENTS:
            c.execute(text("INSERT INTO ext_payments VALUES (:t,:l,:a,:c,:p,:ch,:r,'SUCCESS')"),
                      dict(t=t, l=l, a=a, c=ccy, p=p, ch=ch, r=ref))
            st = SETTLEMENTS.get(t, ("SETTLED", a, p[:10]))
            c.execute(text("INSERT INTO ext_settlements VALUES (:t,:s,:a,:d)"), dict(t=t, s=st[0], a=st[1], d=st[2]))
        for loan, status, eff, closed, _, _ in LOANS:
            c.execute(text("INSERT INTO loan_master VALUES (:l,:s,:e,:c,:b,3)"),
                      dict(l=loan, s=status, e=eff, c=closed, b="BR-" + loan[-4:]))
        pay = {p[0]: p for p in PAYMENTS}
        for t, st, un, ccy in POSTINGS:
            p = pay[t]
            c.execute(text("INSERT INTO lms_postings VALUES (:t,:l,:a,:c,:s,'SUSP-2100-CLOSEDLOAN',:u,:p)"),
                      dict(t=t, l=p[1], a=p[2], c=ccy, s=st, u=un, p=p[4]))
        c.execute(text("INSERT INTO refund_ledger VALUES ('RF-00090','TX-9003','300.00','USD','PRV-77003','APR-LEGACY-17',"
                       "'SETTLED',0,'LEGACY-17',NULL,'2026-12-10T10:00:00Z','2026-12-11T10:00:00Z')"))
        load_app_data(c, workdir.parent.parent / "app" / "data" / "excel")
    docs = workdir / "documents"
    for f in docs.glob("*.pdf") if docs.exists() else []:
        f.unlink()
    for loan, status, eff, closed, has_doc, doc_date in LOANS:
        if has_doc:
            write_closure_statement(docs, loan, "BR-" + loan[-4:], doc_date or eff, closed)
    return {"sor_db_url": f"sqlite:///{db_path}", "document_root": str(docs)}


def build_settings(workdir: Path, runtime: str = "adk") -> dict:
    from .provider_api import create_mock_app
    src = build_sources(workdir)
    mock = create_mock_app(src["sor_db_url"])
    state_db = workdir / "state.db"
    if state_db.exists():
        state_db.unlink()
    return {
        **src,
        "state_db_url": f"sqlite:///{state_db}",
        "runtime": runtime,
        "source_mode": "mock",
        "retry_backoff_s": 0.01,
        "services": {"payment_provider": {"asgi_app": mock}, "lms_api": {"asgi_app": mock}},
        "mock_app": mock,
        "actors": ACTORS,
    }


def controls_for(settings: dict) -> dict:
    """Environment hooks the labeled test pack / demo may call (mock-only)."""
    app = settings["mock_app"]
    loans = {l[0]: l for l in LOANS}

    def clear_outage(txn_id):
        app.state.controls["outages"].discard(txn_id)

    def add_document(loan_id):
        l = loans[loan_id]
        write_closure_statement(Path(settings["document_root"]), loan_id, "BR-" + loan_id[-4:], l[5] or l[2], l[3])

    return {"clear_outage": clear_outage, "add_document": add_document}


def mock_calls(settings: dict):
    return lambda: list(settings["mock_app"].state.calls)
