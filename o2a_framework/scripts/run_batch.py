"""Run a batch against the running server (for Windows Task Scheduler or cron).

  python scripts\\run_batch.py                          # reconcile the whole payment feed
  python scripts\\run_batch.py --use-case closed_loan_payment
  python scripts\\run_batch.py --tick                   # also poll the provider for waiting refunds

The server must be running (python -m uvicorn scripts.serve:app).
"""
import argparse
import json
import sys
import urllib.error
import urllib.request


def post(base, path, body=None):
    req = urllib.request.Request(base + path, data=json.dumps(body or {}).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=300) as r:
        return json.load(r)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--use-case", default="uc_recon_basic")
    ap.add_argument("--server", default="http://127.0.0.1:8000")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--tick", action="store_true", help="also run the scheduler tick afterwards")
    a = ap.parse_args()
    try:
        b = post(a.server, f"/usecases/{a.use_case}/batch", {"trigger": "scheduler", "limit": a.limit})
    except urllib.error.URLError as e:
        sys.exit(f"Cannot reach {a.server} ({e}). Start the server first: python -m uvicorn scripts.serve:app")
    print(f"Batch {b['batch_id']} · {b['use_case']} · {b['total']} payments · new {b['new_runs']} · "
          f"already processed {b['duplicates']} · handed off {b['handoffs']}")
    print("By status: " + ", ".join(f"{k} {v}" for k, v in b["by_status"].items()))
    print(f"{'case':18} {'status':22} {'reason':38} handed to")
    for r in b["results"]:
        print(f"{(r.get('case_key') or r['input'].get('txn_id', '')):18} {r['status']:22} "
              f"{(r.get('reason_code') or r.get('error') or ''):38} {', '.join(r.get('handed_to', []))}")
    if a.tick:
        print("Scheduler tick:", post(a.server, "/scheduler/tick"))


if __name__ == "__main__":
    main()
