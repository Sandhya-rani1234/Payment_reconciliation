
import json

from app.services.reconciliation_service import run_reconciliation


def main():
    results = run_reconciliation()

    summary = {}

    for result in results:
        status = result["status"]
        summary[status] = summary.get(status, 0) + 1

    print("\n========== RECONCILIATION SUMMARY ==========\n")

    for status, count in summary.items():
        print(f"{status}: {count}")

    print(f"\nTotal reconciliation records: {len(results)}")

    with open(
        "reconciliation_report.json",
        "w",
        encoding="utf-8"
    ) as file:
        json.dump(results, file, indent=4)

    print("\nReport generated: reconciliation_report.json")


if __name__ == "__main__":
    main()
