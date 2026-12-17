"""Framework-level tests: runtime, dependency order, persistence/resume, idempotency, package
validation, core genericity, audit integrity, API contract and the unknown-never-passes rule."""
import re
import shutil
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from framework.api import create_app
from framework.agents.base import REGISTRY
from framework.engine import Engine
from framework.package import PackageError, load_package
from framework.rules import RuleEngine
from framework.runtime.executors import ADK_AVAILABLE
from tests.conftest import ROOT, run

UC = "closed_loan_payment"


async def _to_completion(engine, txn="TX-9001"):
    r = await engine.start(UC, {"txn_id": txn})
    await engine.submit_decision(r.correlation_id, "ops_review", "ops.reviewer@o2a", "RECOMMEND_REFUND")
    await engine.submit_decision(r.correlation_id, "finance_approval", "fin.approver@o2a", "APPROVE")
    for _ in range(3):
        await engine.tick()
    return engine.result(r.correlation_id)


def test_runs_on_google_adk_with_dependency_levels(env):
    assert ADK_AVAILABLE
    r = run(env["engine"].start(UC, {"txn_id": "TX-9001"}))
    steps = env["engine"].repo.get_run(r.correlation_id)["context"]["steps"]
    assert {s["runtime"] for s in steps.values()} == {"google-adk"}
    lv = {k: v["level"] for k, v in steps.items()}
    assert lv["payment"] == lv["settlement"] == lv["lms"] == lv["refunds"] == 0   # independent: concurrent
    assert lv["loan"] > lv["payment"] and lv["closure_doc"] > lv["loan"]         # dependent: ordered
    assert lv["classify"] > lv["match"] and lv["explain"] > lv["classify"]


def test_asyncio_fallback_runtime_same_outcome(tmp_path):
    from mocks.seed import build_settings
    s = build_settings(tmp_path, runtime="asyncio")
    eng = Engine(s, ROOT / "usecases")
    res = run(_to_completion(eng))
    assert res.status == "COMPLETED" and res.reason_code == "REFUND_SETTLED_AND_ACCOUNTED"


def test_resume_after_restart_from_persisted_checkpoint(env):
    r = run(env["engine"].start(UC, {"txn_id": "TX-9001"}))
    assert r.status == "REVIEW_REQUIRED"
    restarted = Engine(env["settings"], ROOT / "usecases")          # new process, same state DB
    run(restarted.submit_decision(r.correlation_id, "ops_review", "ops.reviewer@o2a", "RECOMMEND_REFUND"))
    run(restarted.submit_decision(r.correlation_id, "finance_approval", "fin.approver@o2a", "APPROVE"))
    for _ in range(3):
        run(restarted.tick())
    assert restarted.result(r.correlation_id).status == "COMPLETED"
    assert len(restarted.repo.checkpoints(r.correlation_id)) >= 5


def test_completed_side_effects_are_not_replayed(env):
    eng = env["engine"]
    res = run(_to_completion(eng))
    run_row = eng.repo.get_run(res.correlation_id)
    pkg = eng.packages[UC]
    from framework.states import RunStatus
    # replay the refund phase on purpose: ledger must return the original refund, no new POST
    run(eng._run_phase(run_row, pkg, run_row["context"], RunStatus.RESUMING, "execute_refund",
                       pkg.workflow.nodes["execute_refund"]))
    posts = [c for c in env["calls"]() if c[:2] == ("POST", "/refunds")]
    assert len(posts) == 1


def test_package_validation_rejects_cycles_and_unknown_agents(tmp_path):
    bad = tmp_path / "bad_pkg"
    shutil.copytree(ROOT / "usecases" / UC, bad)
    wf = yaml.safe_load((bad / "workflow.yaml").read_text(encoding="utf-8"))
    steps = wf["nodes"]["assess"]["steps"]
    steps[0]["depends_on"] = ["explain"]            # payment -> ... -> explain -> payment
    steps[1]["agent"] = "does_not_exist"
    (bad / "workflow.yaml").write_text(yaml.safe_dump(wf), encoding="utf-8")
    with pytest.raises(PackageError) as e:
        load_package(bad, set(REGISTRY))
    assert "dependency cycle" in str(e.value) and "does_not_exist" in str(e.value)


def test_core_has_no_use_case_vocabulary():
    words = re.compile(r"loan|refund|txn|closure|settle|lms", re.I)
    hits = [f"{p.name}:{i}" for p in (ROOT / "framework").rglob("*.py")
            for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1) if words.search(line)]
    assert hits == []


def test_audit_chain_detects_tampering(env):
    eng = env["engine"]
    r = run(eng.start(UC, {"txn_id": "TX-9002"}))
    assert eng.repo.verify_audit(r.correlation_id)
    with eng.repo.engine.begin() as c:
        c.exec_driver_sql("UPDATE audit SET actor='someone-else' WHERE seq = (SELECT MIN(seq) FROM audit)")
    assert not eng.repo.verify_audit(r.correlation_id)


def test_unknown_values_never_auto_pass():
    eng = RuleEngine({"version": "t", "rulesets": {"rs": {
        "unknown_outcome": {"outcome": "HOLD", "reason_code": "UNKNOWN"},
        "rules": [{"id": "X", "description": "amount over 0", "check": {"path": "canonical.amount", "op": "gt", "value": 0},
                   "on_fail": {"outcome": "REJECT"}}],
        "default": {"outcome": "PASS_ALL"}}}})
    out = eng.evaluate("rs", {"canonical": {}})
    assert out["outcome"] == "HOLD" and out["trace"][0]["outcome"] == "UNKNOWN"


def test_http_api_end_to_end(env):
    client = TestClient(create_app(env["engine"]))
    assert {u["id"] for u in client.get("/usecases").json()} == {UC, "uc_recon_basic"}
    r = client.post(f"/usecases/{UC}/runs", json={"input": {"txn_id": "TX-9001"}}).json()
    cid = r["correlation_id"]
    assert r["status"] == "REVIEW_REQUIRED" and r["next_action"]["type"] == "OPS_REVIEW"
    queue = client.get("/runs", params={"status": "REVIEW_REQUIRED"}).json()
    assert [q["correlation_id"] for q in queue] == [cid]
    recommended = client.post(f"/runs/{cid}/gates/ops_review/decision",
                              json={"actor": "ops.reviewer@o2a", "decision": "RECOMMEND_REFUND"})
    assert recommended.status_code == 200
    assert recommended.json()["pending_gate"]["gate"] == "finance_approval"
    finance_queue = client.get("/runs", params={"status": "REVIEW_REQUIRED"}).json()
    assert [(row["correlation_id"], row["current_node"]) for row in finance_queue] == [
        (cid, "finance_approval")
    ]
    bad = client.post(f"/runs/{cid}/gates/finance_approval/decision",
                      json={"actor": "ops.reviewer@o2a", "decision": "APPROVE"})
    assert bad.status_code == 403
    assert client.post(f"/runs/{cid}/gates/finance_approval/decision",
                       json={"actor": "fin.approver@o2a", "decision": "APPROVE"}).json()["status"] == "WAITING_FOR_EVENT"
    for _ in range(3):
        client.post("/scheduler/tick")
    final = client.get(f"/runs/{cid}").json()
    assert final["status"] == "COMPLETED" and final["business_outcome"] == "REFUNDED_AND_RESOLVED"
    assert len(final["evidence_refs"]) >= 8 and final["explanation"]["decides"] is False
    audit = client.get(f"/runs/{cid}/audit").json()
    assert audit["chain_valid"] and len(audit["decisions"]) == 2
    assert client.post(f"/usecases/{UC}/runs", json={"input": {"txn_id": "bad"}}).status_code == 422


def test_operations_reinvestigate_and_reject_decisions(env):
    client = TestClient(create_app(env["engine"]))
    started = client.post(f"/usecases/{UC}/runs", json={"input": {"txn_id": "TX-9001"}}).json()
    cid = started["correlation_id"]

    rechecked = client.post(
        f"/runs/{cid}/gates/ops_review/decision",
        json={"actor": "ops.reviewer@o2a", "decision": "RECHECK"},
    )
    assert rechecked.status_code == 200
    assert rechecked.json()["status"] == "REVIEW_REQUIRED"
    assert rechecked.json()["pending_gate"]["gate"] == "ops_review"

    rejected = client.post(
        f"/runs/{cid}/gates/ops_review/decision",
        json={"actor": "ops.reviewer@o2a", "decision": "REJECT", "comment": "Evidence does not support a refund."},
    )
    assert rejected.status_code == 200
    assert rejected.json()["status"] == "COMPLETED"
    assert rejected.json()["reason_code"] == "OPS_REJECTED_STANDARD_RECONCILIATION"


def test_ops_gate_marks_refund_decision_unavailable_when_policy_blocks_it(env):
    client = TestClient(create_app(env["engine"]))
    eligible = client.post(
        f"/usecases/{UC}/runs",
        json={"input": {"txn_id": "TX-9001"}},
    ).json()
    blocked = client.post(
        f"/usecases/{UC}/runs",
        json={"input": {"txn_id": "TX-9004"}},
    ).json()

    assert eligible["pending_gate"]["decisions"]["RECOMMEND_REFUND"]["enabled"] is True
    assert blocked["pending_gate"]["decisions"]["RECOMMEND_REFUND"]["enabled"] is False
    assert blocked["pending_gate"]["decisions"]["RECOMMEND_REFUND"]["blocked_message"]
    response = client.post(
        f"/runs/{blocked['correlation_id']}/gates/ops_review/decision",
        json={"actor": "ops.reviewer@o2a", "decision": "RECOMMEND_REFUND"},
    )
    assert response.status_code == 409


def test_closed_loan_payments_listed_as_open_exceptions(env):
    """Regression: payments on closed loans must appear under Exceptions as
    PAYMENT_AFTER_LOAN_CLOSURE, from either use case, and drop out of 'open' once resolved."""
    client = TestClient(create_app(env["engine"]))
    recon = client.post("/usecases/uc_recon_basic/runs", json={"input": {"txn_id": "TX-9001"}}).json()
    assert recon["reason_code"] == "PAYMENT_AFTER_LOAN_CLOSURE" and recon["exception"]["state"] == "HANDED_OFF"
    child = recon["links"][0]["correlation_id"]
    client.post("/usecases/closed_loan_payment/runs", json={"input": {"txn_id": "TX-9001"}})   # duplicate trigger
    client.post("/usecases/closed_loan_payment/runs", json={"input": {"txn_id": "TX-9002"}})   # paid before closure
    open_exc = client.get("/exceptions", params={"open": True}).json()
    assert [(e["case_key"], e["exception_type"]) for e in open_exc] == [("CLP:TX-9001", "PAYMENT_AFTER_LOAN_CLOSURE")]
    assert open_exc[0]["links"][0]["case_key"] == "RECON:TX-9001"
    allx = {e["case_key"]: e["exception_state"] for e in client.get("/exceptions").json()}
    assert allx == {"RECON:TX-9001": "HANDED_OFF", "CLP:TX-9001": "OPEN"}
    client.post(f"/runs/{child}/gates/ops_review/decision", json={"actor": "ops.reviewer@o2a", "decision": "RECOMMEND_REFUND"})
    client.post(f"/runs/{child}/gates/finance_approval/decision", json={"actor": "fin.approver@o2a", "decision": "APPROVE"})
    for _ in range(3):
        client.post("/scheduler/tick")
    assert client.get("/exceptions", params={"open": True}).json() == []
    assert client.get(f"/runs/{child}").json()["exception"]["state"] == "CLOSED"


def test_batch_processes_whole_feed_and_is_rerunnable(env):
    client = TestClient(create_app(env["engine"]))
    b = client.post("/usecases/uc_recon_basic/batch", json={}).json()
    assert b["total"] == 12 and b["new_runs"] == 12 and b["handoffs"] == 9
    assert b["by_status"] == {"COMPLETED": 1, "EXCEPTION": 9, "REVIEW_REQUIRED": 2}
    opn = {e["case_key"] for e in client.get("/exceptions", params={"open": True}).json()}
    assert {"CLP:TX-9001", "CLP:TX-9005", "CLP:TX-9007"} <= opn          # handed-off cases are open exceptions
    again = client.post("/usecases/uc_recon_basic/batch", json={}).json()
    assert again["new_runs"] == 0 and again["duplicates"] == 12             # safe to re-run
    clp = client.post("/usecases/closed_loan_payment/batch", json={"limit": 5}).json()
    assert clp["total"] == 5 and clp["new_runs"] == 1                       # TX-9002 only; others came from recon
    assert len(env["engine"].repo.list_runs()) == 12 + 9 + 1
    assert client.post("/usecases/nope/batch", json={}).status_code == 422
