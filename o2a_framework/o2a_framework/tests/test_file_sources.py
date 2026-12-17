import asyncio
import csv
from collections import Counter
from datetime import date, datetime

from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook
from sqlalchemy import create_engine, text

from framework.api import create_app
from framework.engine import Engine
from mocks.seed import build_settings
from tests.conftest import ROOT


def _write_csv(path, headers, row):
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=headers)
        writer.writeheader()
        writer.writerow(row)


def test_file_feed_records_are_available_to_reconciliation_agents(tmp_path):
    data_dir = tmp_path / "excel"
    data_dir.mkdir()
    _write_csv(
        data_dir / "External_Payments_latest.csv",
        ["transaction_id", "loan_id", "customer_id", "amount", "currency",
         "payment_status", "payment_date", "payment_method"],
        {"transaction_id": "TXN1001", "loan_id": "LN1001", "customer_id": "CUS101",
         "amount": "500", "currency": "USD", "payment_status": "SUCCESS",
         "payment_date": "2026-12-01T10:30:00", "payment_method": "ACH"},
    )
    _write_csv(
        data_dir / "LMS_Postings.csv",
        ["transaction_id", "loan_id", "customer_id", "amount", "currency",
         "posting_status", "posting_date"],
        {"transaction_id": "TXN1001", "loan_id": "LN1001", "customer_id": "CUS101",
         "amount": "500", "currency": "USD", "posting_status": "POSTED",
         "posting_date": "2026-12-01T10:35:00"},
    )
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Loan_Master"
    sheet.append(["Loan Id", "Customer Id", "Loan_Closing_Date", "Loan Status"])
    sheet.append(["LN1001", "CUS101", "2028-01-01", "ACTIVE"])
    workbook.save(data_dir / "Loan_data.xlsx")

    settings = build_settings(tmp_path / "work", source_data_dir=data_dir)
    engine = Engine(settings, ROOT / "usecases")
    result = asyncio.run(engine.start("uc_recon_basic", {"txn_id": "TXN1001"}, trigger="test"))

    assert result.status == "COMPLETED"
    assert result.canonical["txn_id"] == "TXN1001"
    assert str(result.canonical["amount"]) == "500.00"
    assert str(result.canonical["lms_amount"]) == "500.00"


def test_real_feed_matches_and_closed_loan_approval_route(tmp_path):
    data_dir = ROOT.parents[1] / "app" / "data" / "excel"
    settings = build_settings(tmp_path / "work", source_data_dir=data_dir)
    engine = Engine(settings, ROOT / "usecases")
    client = TestClient(create_app(engine))

    for txn_id in ("TX-9002", "TXN1001", "TXN1002", "TXN1003", "TXN1004", "TXN1007"):
        matched = client.post(
            "/usecases/uc_recon_basic/runs",
            json={"input": {"txn_id": txn_id}},
        ).json()
        assert matched["status"] == "COMPLETED"
        assert matched["reason_code"] == "ALL_FIELDS_MATCH"
        status_comparison = next(
            item for item in matched["field_comparisons"]
            if item["id"] == "payment_lms_status"
        )
        assert status_comparison["result"] == "MATCH"
        assert status_comparison["op"] == "equivalent_values"

    pending_lms = client.post(
        "/usecases/uc_recon_basic/runs",
        json={"input": {"txn_id": "TXN1008"}},
    ).json()
    assert pending_lms["status"] == "REVIEW_REQUIRED"
    assert pending_lms["reason_code"] == "LMS_POSTING_NOT_FINAL"
    status_comparison = next(
        item for item in pending_lms["field_comparisons"]
        if item["id"] == "payment_lms_status"
    )
    assert (status_comparison["left"], status_comparison["right"], status_comparison["result"]) == (
        "SUCCESS", "PENDING", "MISMATCH"
    )
    queue_row = next(
        row for row in client.get("/runs").json()
        if row["correlation_id"] == pending_lms["correlation_id"]
    )
    amount_comparison = next(
        item for item in queue_row["field_comparisons"]
        if item["id"] == "amount"
    )
    status_comparison = next(
        item for item in queue_row["field_comparisons"]
        if item["id"] == "payment_lms_status"
    )
    assert (amount_comparison["left"], amount_comparison["right"]) == ("820.00", "820.00")
    assert (status_comparison["left"], status_comparison["right"]) == ("SUCCESS", "PENDING")
    assert queue_row["next_action"]["type"] == "CHECK_LMS_POSTING"
    assert queue_row["next_action"]["owner"] == "lms_operations"
    assert pending_lms["pending_gate"]["decisions"]["REQUEST_SOURCE_CORRECTION"]["enabled"] is True

    duplicate = client.post(
        "/usecases/uc_recon_basic/runs",
        json={"input": {"txn_id": "TXN1005"}},
    ).json()
    assert duplicate["status"] == "REVIEW_REQUIRED"
    assert duplicate["reason_code"] == "DUPLICATE_LMS_POSTING"
    assert duplicate["canonical"]["lms_posting_count"] == 2
    assert duplicate["next_action"]["type"] == "INVESTIGATE_DUPLICATE_POSTING"
    assert duplicate["pending_gate"]["decisions"]["REQUEST_DUPLICATE_REVERSAL"]["enabled"] is True

    missing = client.post(
        "/usecases/uc_recon_basic/runs",
        json={"input": {"txn_id": "TXN1006"}},
    ).json()
    exceptions = client.get("/exceptions").json()
    assert any(item["case_key"] == "RECON:TXN1005" for item in exceptions)
    assert not any(item["case_key"] == "RECON:TXN1006" for item in exceptions)
    assert any(
        row["correlation_id"] == missing["correlation_id"] and row["status"] == "REVIEW_REQUIRED"
        for row in client.get("/runs").json()
    )
    requested = client.post(
        f"/runs/{duplicate['correlation_id']}/gates/recon_review/decision",
        json={
            "actor": "ops.reviewer@o2a",
            "decision": "REQUEST_DUPLICATE_REVERSAL",
            "comment": "Confirmed two LMS entries for one provider payment; reverse the extra entry.",
        },
    ).json()
    assert requested["status"] == "WAITING_FOR_EVENT"
    assert requested["next_action"]["type"] == "AWAIT_DUPLICATE_REVERSAL"

    source_db = create_engine(settings["sor_db_url"])
    with source_db.begin() as connection:
        connection.execute(
            text(
                "DELETE FROM lms_postings WHERE rowid = "
                "(SELECT MAX(rowid) FROM lms_postings WHERE txn_ref = :txn_ref)"
            ),
            {"txn_ref": "TXN1005"},
        )
    source_db.dispose()
    rechecked = client.post(
        "/events",
        json={
            "event_id": "EVT-TXN1005-DUPLICATE-REVERSED",
            "event_type": "lms.duplicate_reversed",
            "case_key": duplicate["case_key"],
            "use_case": "uc_recon_basic",
            "payload": {"txn_id": "TXN1005"},
        },
    ).json()
    assert rechecked["accepted"] is True
    assert rechecked["result"]["status"] == "COMPLETED"

    started = client.post(
        "/usecases/closed_loan_payment/runs",
        json={"input": {"txn_id": "TX-9001"}},
    ).json()
    assert started["status"] == "REVIEW_REQUIRED"
    assert started["pending_gate"]["gate"] == "ops_review"

    recommended = client.post(
        f"/runs/{started['correlation_id']}/gates/ops_review/decision",
        json={"actor": "ops.reviewer@o2a", "decision": "RECOMMEND_REFUND"},
    ).json()
    assert recommended["pending_gate"]["gate"] == "finance_approval"
    review_queue = client.get("/runs", params={"status": "REVIEW_REQUIRED"}).json()
    assert any(
        row["correlation_id"] == started["correlation_id"]
        and row["current_node"] == "finance_approval"
        for row in review_queue
    )


def test_sample_feed_has_only_four_post_closure_cases_and_one_duplicate():
    data_dir = ROOT.parents[1] / "app" / "data" / "excel"
    with (data_dir / "External_Payments_latest.csv").open(encoding="utf-8-sig", newline="") as handle:
        payments = list(csv.DictReader(handle))
    with (data_dir / "LMS_Postings.csv").open(encoding="utf-8-sig", newline="") as handle:
        postings = list(csv.DictReader(handle))

    workbook = load_workbook(data_dir / "Loan_data.xlsx", data_only=True, read_only=True)
    try:
        loan_sheet = workbook["Loan_Master"]
        headers = [cell.value for cell in loan_sheet[1]]
        loans = {
            str(row[headers.index("Loan Id")]).strip(): {
                "status": str(row[headers.index("Loan Status")]).strip().upper(),
                "closed_at": row[headers.index("Loan_Closing_Date")],
            }
            for row in loan_sheet.iter_rows(min_row=2, values_only=True)
        }
        post_closure = {
            payment["transaction_id"]
            for payment in payments
            if loans[payment["loan_id"]]["status"] == "CLOSED"
            and datetime.fromisoformat(payment["payment_date"][:19]).date()
            > (
                loans[payment["loan_id"]]["closed_at"].date()
                if isinstance(loans[payment["loan_id"]]["closed_at"], datetime)
                else date.fromisoformat(str(loans[payment["loan_id"]]["closed_at"])[:10])
            )
        }
        scenario_sheet = workbook["Scenarios"]
        scenario_headers = [cell.value for cell in scenario_sheet[1]]
        document_cases = [
            row[scenario_headers.index("Transaction ID")]
            for row in scenario_sheet.iter_rows(min_row=2, values_only=True)
            if row[scenario_headers.index("Use Case")] == "closed_loan_payment"
            and "document" in str(row[scenario_headers.index("Description")]).casefold()
        ]
    finally:
        workbook.close()

    duplicates = {
        txn_id: count
        for txn_id, count in Counter(row["transaction_id"] for row in postings).items()
        if count > 1
    }
    assert post_closure == {"TX-9001", "TX-9004", "TX-9007", "TX-9009"}
    assert duplicates == {"TXN1005": 2}
    assert document_cases == ["TX-9009"]


def test_missing_lms_posting_can_be_requested_and_rechecked_after_event(tmp_path):
    data_dir = ROOT.parents[1] / "app" / "data" / "excel"
    settings = build_settings(tmp_path / "work", source_data_dir=data_dir)
    engine = Engine(settings, ROOT / "usecases")
    client = TestClient(create_app(engine))

    missing = client.post(
        "/usecases/uc_recon_basic/runs",
        json={"input": {"txn_id": "TXN1006"}},
    ).json()
    assert missing["status"] == "REVIEW_REQUIRED"
    assert missing["reason_code"] == "MISSING_POSTING"
    assert missing["canonical"]["payment_status"] == "SUCCESS"
    assert missing["pending_gate"]["decisions"]["REQUEST_LMS_REPOST"]["enabled"] is True

    failed = client.post(
        "/usecases/uc_recon_basic/runs",
        json={"input": {"txn_id": "TXN1010"}},
    ).json()
    assert failed["pending_gate"]["decisions"]["REQUEST_LMS_REPOST"]["enabled"] is False
    assert failed["pending_gate"]["decisions"]["VERIFY_PAYMENT_STATUS"]["enabled"] is True

    requested = client.post(
        f"/runs/{missing['correlation_id']}/gates/recon_review/decision",
        json={
            "actor": "ops.reviewer@o2a",
            "decision": "REQUEST_LMS_REPOST",
            "comment": "Payment succeeded; please replay the missing LMS entry.",
        },
    ).json()
    assert requested["status"] == "WAITING_FOR_EVENT"
    assert requested["reason_code"] == "LMS_REPOST_REQUESTED"
    assert requested["next_action"]["type"] == "AWAIT_LMS_REPOST"

    source_db = create_engine(settings["sor_db_url"])
    with source_db.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO lms_postings "
                "(txn_ref, loan_id, amount, currency, posting_status, suspense_account, unapplied_amount, posted_at) "
                "VALUES (:txn_ref, :loan_id, :amount, :currency, :posting_status, :suspense_account, "
                ":unapplied_amount, :posted_at)"
            ),
            {
                "txn_ref": "TXN1006",
                "loan_id": "LN1006",
                "amount": "450",
                "currency": "USD",
                "posting_status": "POSTED",
                "suspense_account": "SUSP-2100",
                "unapplied_amount": "0",
                "posted_at": "2026-12-01T15:05:00",
            },
        )
    source_db.dispose()

    rechecked = client.post(
        "/events",
        json={
            "event_id": "EVT-TXN1006-LMS-POSTED",
            "event_type": "lms.posting_received",
            "case_key": missing["case_key"],
            "use_case": "uc_recon_basic",
            "payload": {"txn_id": "TXN1006"},
        },
    ).json()
    assert rechecked["accepted"] is True
    assert rechecked["result"]["status"] == "COMPLETED"
    assert rechecked["result"]["reason_code"] == "ALL_FIELDS_MATCH"
