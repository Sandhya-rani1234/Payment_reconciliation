"""Run every package's labeled test pack in fresh synthetic environments and write an
observed-results report (plan: "report observed results and unresolved issues rather than
assume target accuracy").

  python scripts/run_test_pack.py            -> reports/test_pack_report.md + reports/runs/*.json
"""
import asyncio
import json
import sys
import tempfile
import time
import warnings
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
warnings.filterwarnings("ignore", category=DeprecationWarning)

from framework.engine import Engine  # noqa: E402
from framework.scenarios import ScenarioFailure, run_case  # noqa: E402
from mocks.seed import build_settings, controls_for, mock_calls  # noqa: E402


async def main():
    out_dir = ROOT / "reports"
    (out_dir / "runs").mkdir(parents=True, exist_ok=True)
    rows, details = [], []
    for pkg in sorted((ROOT / "usecases").iterdir()):
        f = pkg / "tests" / "cases.yaml"
        if not f.exists():
            continue
        for case in yaml.safe_load(f.read_text(encoding="utf-8"))["cases"]:
            with tempfile.TemporaryDirectory() as tmp:
                settings = build_settings(Path(tmp))
                eng = Engine(settings, ROOT / "usecases")
                t0 = time.perf_counter()
                try:
                    res = await run_case(eng, pkg.name, case, controls_for(settings), mock_calls(settings))
                    res["error"] = None
                except ScenarioFailure as e:
                    res = {"id": case["id"], "label": case["label"], "title": case["title"], "passed": False,
                           "error": str(e), "log": [], "final": None, "correlation_id": None}
                res["duration_ms"] = int((time.perf_counter() - t0) * 1000)
                if res.get("correlation_id"):
                    res["audit"] = eng.repo.audit_trail(res["correlation_id"])
                    res["audit_chain_valid"] = eng.repo.verify_audit(res["correlation_id"])
                    res["checkpoints"] = eng.repo.checkpoints(res["correlation_id"])
            (out_dir / "runs" / f"{case['id']}.json").write_text(json.dumps(res, indent=1, default=str), encoding="utf-8")
            fin = res.get("final") or {}
            rows.append((pkg.name, case["id"], case["label"], case["title"], res["passed"], fin.get("status", "-"),
                         fin.get("reason_code", "-"), (fin.get("next_action") or {}).get("type", "-"),
                         len(res.get("audit", [])), res["duration_ms"], res.get("error")))
            details.append(res)

    passed = sum(1 for r in rows if r[4])
    md = ["# O2A framework - labeled test pack: observed results", "",
          f"Runtime: Google ADK workflow agents · synthetic data and labeled mock adapters only · "
          f"**{passed}/{len(rows)} cases passed**", "",
          "| Use case | Case | Label | Scenario | Result | Final status | Reason code | Next action | Audit events | ms |",
          "|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        md.append(f"| {r[0]} | {r[1]} | {r[2]} | {r[3]} | {'PASS' if r[4] else 'FAIL: ' + str(r[10])} | {r[5]} | {r[6]} | {r[7]} | {r[8]} | {r[9]} |")
    md += ["", "## Step-by-step observations", ""]
    for d in details:
        md.append(f"### {d['id']} - {d['title']}")
        for e in d["log"]:
            k = next(iter(e["step"]))
            md.append(f"- `{k}` {json.dumps(e['step'][k], default=str)} → {json.dumps(e['observed'], default=str)}")
        fin = d.get("final") or {}
        if fin.get("rule_trace"):
            md.append("")
            md.append("| Rule | SOP | Outcome | Detail |")
            md.append("|---|---|---|---|")
            for t in fin["rule_trace"]:
                md.append(f"| {t['rule_id']} | {t['sop_ref']} | {t['outcome']} | {t['detail'][:110]} |")
        md.append("")
    md += ["## Unresolved issues / limitations (observed, not assumed)", "",
           "- All sources are synthetic mocks (SQLite SOR, in-process FastAPI provider/LMS, local PDFs); no production integration verified.",
           "- Approval limits, tolerance (0.00, unapproved) and refund destination rule are DRAFT pending business-owner approval.",
           "- Explanations use the labeled mock explainer unless an approved model is configured (O2A_LLM=adk + key); the model never decides.",
           "- Duplicate-trigger protection is check-then-insert; production needs a unique constraint on (use_case, case_key) in PostgreSQL.",
           "- ADK SequentialAgent/ParallelAgent are deprecated in ADK 2.x in favour of Workflow graphs; the runtime is isolated in one module for migration."]
    (out_dir / "test_pack_report.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print(f"{passed}/{len(rows)} passed -> {out_dir / 'test_pack_report.md'}")


if __name__ == "__main__":
    asyncio.run(main())
