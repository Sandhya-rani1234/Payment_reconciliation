
import json
import sys
from decimal import Decimal
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.data.loaders.excel_loader import validate_all_files


FILES = {
    "lms_postings": "LMS_Postings.csv",
    "external_payments": "External_Payments_latest.csv",
    "loan_details": "Loan_data.xlsx",
}


def json_serializer(value):
    if isinstance(value, Decimal):
        return str(value)
    return str(value)


def main():
    reports = validate_all_files(FILES)

    summary = {}

    for source, report in reports.items():
        summary[source] = {
            key: value
            for key, value in report.items()
            if key not in ("valid_records", "invalid_records")
        }

        summary[source]["invalid_records"] = report.get(
            "invalid_records", []
        )

        print(
            f"{source}: {report['status']} | "
            f"Valid: {report.get('valid_records', 0)} | "
            f"Invalid: {report.get('invalid_records', 0)}"
        )

    with open("excel_validation_report.json", "w") as file:
        json.dump(
            summary,
            file,
            indent=4,
            default=json_serializer,
        )


if __name__ == "__main__":
    main()
