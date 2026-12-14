
import json

from app.services.exception_classifier import create_exception_cases


INPUT_FILE = "reconciliation_report.json"
OUTPUT_FILE = "exception_cases.json"


def main():
    with open(INPUT_FILE, "r", encoding="utf-8") as file:
        reconciliation_results = json.load(file)

    cases = create_exception_cases(reconciliation_results)

    summary = {}

    for case in cases:
        priority = case["priority"]
        summary[priority] = summary.get(priority, 0) + 1

    print("\n========== EXCEPTION CLASSIFICATION ==========\n")

    print(f"Total reconciliation results: {len(reconciliation_results)}")
    print(f"Matched records: {sum(1 for r in reconciliation_results if r.get('status') == 'MATCHED')}")
    print(f"Exception cases created: {len(cases)}")

    print("\nPriority breakdown:")

    for priority, count in summary.items():
        print(f"{priority}: {count}")

    with open(OUTPUT_FILE, "w", encoding="utf-8") as file:
        json.dump(cases, file, indent=4)

    print(f"\nCase report generated: {OUTPUT_FILE}")


if __name__ == "__main__":
    main()
