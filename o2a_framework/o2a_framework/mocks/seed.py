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
from sqlalchemy.pool import NullPool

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
    docs = workdir / "documents"
    for f in docs.glob("*.pdf") if docs.exists() else []:
        f.unlink()
    for loan, status, eff, closed, has_doc, doc_date in LOANS:
        if has_doc:
            write_closure_statement(docs, loan, "BR-" + loan[-4:], doc_date or eff, closed)
    return {"sor_db_url": f"sqlite:///{db_path}", "document_root": str(docs)}


def _iso_date(value) -> str | None:
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return str(value).strip() if value else None


def load_file_sources(sor_db_url: str, data_dir: Path) -> None:
    """Load the reconciliation source files into the mock read-only source tables."""
    payment_file = data_dir / "External_Payments_latest.csv"
    lms_file = data_dir / "LMS_Postings.csv"
    loan_file = data_dir / "Loan_data.xlsx"
    missing_files = [path.name for path in (payment_file, lms_file, loan_file) if not path.is_file()]
    if missing_files:
        raise FileNotFoundError(f"required reconciliation source file(s) missing: {', '.join(missing_files)}")

    eng = create_engine(sor_db_url, future=True, poolclass=NullPool)
    from openpyxl import load_workbook

    with eng.begin() as conn:
        seeded_transactions = {
            row[0] for row in conn.execute(text("SELECT txn_id FROM ext_payments"))
        }
        seeded_loans = {
            row[0] for row in conn.execute(text("SELECT loan_id FROM loan_master"))
        }
        seeded_postings = {
            row[0] for row in conn.execute(text("SELECT DISTINCT txn_ref FROM lms_postings"))
        }

        with payment_file.open("r", encoding="utf-8-sig", newline="") as handle:
            for line_number, row in enumerate(csv.DictReader(handle), start=2):
                required = ("transaction_id", "loan_id", "amount", "currency",
                            "payment_status", "payment_date", "payment_method")
                missing = [field for field in required if not str(row.get(field) or "").strip()]
                if missing:
                    raise ValueError(f"{payment_file.name} row {line_number} is missing: {', '.join(missing)}")
                txn_id = row["transaction_id"].strip()
                if txn_id in seeded_transactions:
                    continue
                loan_id = row["loan_id"].strip().upper()
                amount = row["amount"].strip()
                paid_at = row["payment_date"].strip()
                payment_status = row["payment_status"].strip().upper()
                settlement_status = {
                    "SUCCESS": "SETTLED",
                    "PENDING": "PENDING",
                    "FAILED": "FAILED",
                    "RETURNED": "RETURNED",
                }.get(payment_status)
                if settlement_status is None:
                    raise ValueError(f"{payment_file.name} row {line_number} has unsupported payment status: {payment_status}")
                conn.execute(
                    text("INSERT OR REPLACE INTO ext_payments "
                         "(txn_id, loan_ref, amount, currency, paid_at, channel, provider_ref, payment_status) "
                         "VALUES (:txn_id, :loan_ref, :amount, :currency, :paid_at, :channel, :provider_ref, :payment_status)"),
                    {"txn_id": txn_id, "loan_ref": loan_id, "amount": amount,
                     "currency": row["currency"].strip().upper(), "paid_at": paid_at,
                     "channel": row["payment_method"].strip(),
                     "provider_ref": f"FILE-{txn_id}",
                     "payment_status": payment_status},
                )
                conn.execute(
                    text("INSERT OR REPLACE INTO ext_settlements "
                         "(txn_id, status, settled_amount, settled_at) VALUES (:txn_id, :status, :amount, :settled_at)"),
                    {"txn_id": txn_id, "status": settlement_status,
                     "amount": amount if settlement_status == "SETTLED" else "0",
                     "settled_at": paid_at if settlement_status == "SETTLED" else None},
                )

        book = load_workbook(loan_file, read_only=True, data_only=True)
        try:
            if "Loan_Master" not in book.sheetnames:
                raise ValueError(f"{loan_file.name} does not contain a Loan_Master sheet")
            sheet = book["Loan_Master"]
            headers = [str(cell.value).strip() if cell.value is not None else "" for cell in sheet[1]]
            required = ("Loan Id", "Customer Id", "Loan_Closing_Date", "Loan Status")
            if any(field not in headers for field in required):
                raise ValueError(f"{loan_file.name} Loan_Master sheet is missing required columns")
            for line_number, values in enumerate(sheet.iter_rows(min_row=2, values_only=True), start=2):
                row = dict(zip(headers, values))
                loan_id = str(row.get("Loan Id") or "").strip().upper()
                if not loan_id:
                    raise ValueError(f"{loan_file.name} Loan_Master row {line_number} is missing Loan Id")
                if loan_id in seeded_loans:
                    continue
                status = str(row.get("Loan Status") or "").strip().upper()
                closed_date = _iso_date(row.get("Loan_Closing_Date"))
                conn.execute(
                    text("INSERT OR REPLACE INTO loan_master "
                         "(loan_id, status, effective_closure_date, closed_at, borrower_id, record_version) "
                         "VALUES (:loan_id, :status, :effective_closure_date, :closed_at, :borrower_id, 1)"),
                    {"loan_id": loan_id, "status": status,
                     "effective_closure_date": closed_date,
                     "closed_at": f"{closed_date}T00:00:00" if status == "CLOSED" and closed_date else None,
                     "borrower_id": str(row.get("Customer Id") or "").strip()},
                )
        finally:
            book.close()

        with lms_file.open("r", encoding="utf-8-sig", newline="") as handle:
            for line_number, row in enumerate(csv.DictReader(handle), start=2):
                required = ("transaction_id", "loan_id", "amount", "currency", "posting_status", "posting_date")
                missing = [field for field in required if not str(row.get(field) or "").strip()]
                if missing:
                    raise ValueError(f"{lms_file.name} row {line_number} is missing: {', '.join(missing)}")
                txn_id = row["transaction_id"].strip()
                if txn_id in seeded_postings:
                    continue
                loan_id = row["loan_id"].strip().upper()
                amount = row["amount"].strip()
                status = row["posting_status"].strip().upper()
                conn.execute(
                    text("INSERT INTO lms_postings "
                         "(txn_ref, loan_id, amount, currency, posting_status, suspense_account, unapplied_amount, posted_at) "
                         "VALUES (:txn_ref, :loan_id, :amount, :currency, :posting_status, :suspense_account, :unapplied_amount, :posted_at)"),
                    {"txn_ref": txn_id, "loan_id": loan_id, "amount": amount,
                     "currency": row["currency"].strip().upper(),
                     "posting_status": status, "suspense_account": "SUSP-2100-CLOSEDLOAN",
                     "unapplied_amount": amount if status in {"PENDING", "SUSPENSE"} else "0",
                     "posted_at": row["posting_date"].strip()},
                )
    eng.dispose()


def build_settings(workdir: Path, runtime: str = "adk",
                   source_data_dir: Path | None = None) -> dict:
    from .provider_api import create_mock_app
    src = build_sources(workdir)
    if source_data_dir:
        load_file_sources(src["sor_db_url"], source_data_dir)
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
