
from pathlib import Path
import pandas as pd

from app.schemas.lms_schema import LMSPosting
from app.schemas.payment_schema import ExternalPayment
from app.schemas.loan_schema import LoanDetails


EXCEL_DIR = Path(__file__).resolve().parents[1] / "excel"


REQUIRED_COLUMNS = {
    "lms_postings": [
        "lms_posting_id",
        "transaction_id",
        "loan_id",
        "customer_id",
        "amount",
        "currency",
        "posting_status",
        "posting_date",
        "penalty",
    ],

    "external_payments": [
        "transaction_id",
        "loan_id",
        "customer_id",
        "amount",
        "currency",
        "payment_status",
        "penalty",
        "payment_date",
        "payment_method",
    ],

    "loan_details": [
        "Loan Id",
        "Customer Id",
        "Loan_date",
        "Loan_Closing_Date",
        "Due_Date",
        "Loan Status",
        "EMI_Amount",
        "Outstanding Amount",
        "Total_amount",
        "if_Penalty",
        "Loan_currency",
        "EMI_pending",
        "Tenure(in month)",
    ],
}


MODEL_MAPPING = {
    "lms_postings": LMSPosting,
    "external_payments": ExternalPayment,
    "loan_details": LoanDetails,
}


def load_workbook(file_name: str) -> pd.DataFrame:
    path = EXCEL_DIR / file_name

    if not path.exists():
        raise FileNotFoundError(f"Source file not found: {path}")

    extension = path.suffix.lower()

    if extension == ".csv":
        return pd.read_csv(path, dtype=object)

    elif extension in [".xlsx", ".xls"]:
        return pd.read_excel(path, dtype=object)

    else:
        raise ValueError(
            f"Unsupported file format: {extension}"
        )


def validate_workbook(
    source_name: str,
    file_name: str,
) -> dict:
    """
    Validate a source file:
    1. Check whether the file exists.
    2. Load CSV or Excel data.
    3. Validate required columns.
    4. Validate every row using the mapped Pydantic model.
    5. Return a detailed validation report.
    """

    # Step 1: Load the file
    try:
        df = load_workbook(file_name)

    except FileNotFoundError as exc:
        return {
            "source": source_name,
            "file": file_name,
            "status": "FAILED",
            "total_records": 0,
            "valid_records": 0,
            "invalid_records": 0,
            "missing_columns": [],
            "unexpected_columns": [],
            "errors": [str(exc)],
        }

    except Exception as exc:
        return {
            "source": source_name,
            "file": file_name,
            "status": "FAILED",
            "total_records": 0,
            "valid_records": 0,
            "invalid_records": 0,
            "missing_columns": [],
            "unexpected_columns": [],
            "errors": [f"File loading failed: {str(exc)}"],
        }

    total_records = len(df)

    # Step 2: Normalize column names
    df.columns = df.columns.astype(str).str.strip()

    # Step 3: Check source configuration
    if source_name not in REQUIRED_COLUMNS:
        return {
            "source": source_name,
            "file": file_name,
            "status": "FAILED",
            "total_records": total_records,
            "valid_records": 0,
            "invalid_records": total_records,
            "missing_columns": [],
            "unexpected_columns": [],
            "errors": [
                f"No required-column configuration for: {source_name}"
            ],
        }

    if source_name not in MODEL_MAPPING:
        return {
            "source": source_name,
            "file": file_name,
            "status": "FAILED",
            "total_records": total_records,
            "valid_records": 0,
            "invalid_records": total_records,
            "missing_columns": [],
            "unexpected_columns": [],
            "errors": [
                f"No Pydantic model configured for: {source_name}"
            ],
        }

    # Step 4: Validate column names
    expected = set(REQUIRED_COLUMNS[source_name])
    actual = set(df.columns)

    missing_columns = sorted(expected - actual)
    unexpected_columns = sorted(actual - expected)

    # Stop row validation if required columns are missing
    if missing_columns:
        return {
            "source": source_name,
            "file": file_name,
            "status": "FAILED",
            "total_records": total_records,
            "valid_records": 0,
            "invalid_records": total_records,
            "missing_columns": missing_columns,
            "unexpected_columns": unexpected_columns,
            "errors": [
                "Required columns are missing. Row validation skipped."
            ],
        }

    # Step 5: Get the Pydantic model
    model = MODEL_MAPPING[source_name]

    valid_records = 0
    invalid_records = 0
    row_errors = []

    # Step 6: Validate individual rows
    for index, row in df.iterrows():

        row_number = int(index) + 2

        # Convert Pandas row to dictionary
        record = row.to_dict()

        # Convert NaN values to None
        record = {
            key: (
                None if pd.isna(value) else value
            )
            for key, value in record.items()
        }

        try:
            model.model_validate(record)
            valid_records += 1

        except Exception as exc:
            invalid_records += 1

            row_errors.append({
                "row_number": row_number,
                "errors": str(exc),
                "data": record,
            })

    # Step 7: Determine final status
    if invalid_records == 0 and not unexpected_columns:
        status = "PASSED"
    elif valid_records > 0:
        status = "PARTIALLY_PASSED"
    else:
        status = "FAILED"

    # Step 8: Build final report
    return {
        "source": source_name,
        "file": file_name,
        "status": status,
        "total_records": total_records,
        "valid_records": valid_records,
        "invalid_records": invalid_records,
        "missing_columns": missing_columns,
        "unexpected_columns": unexpected_columns,
        "errors": row_errors,
    }



def validate_all_files(file_names: dict):
    reports = {}

    for source_name, file_name in file_names.items():
        reports[source_name] = validate_workbook(
            source_name,
            file_name,
        )

    return reports
