
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Annotated
import pandas as pd

from pydantic import BaseModel, ConfigDict, BeforeValidator


def parse_yes_no(value):
    if value is None:
        return None

    if isinstance(value, bool):
        return value

    normalized = str(value).strip().lower()

    if normalized in ("yes", "y", "true", "1"):
        return True

    if normalized in ("no", "n", "false", "0"):
        return False

    if normalized in ("", "nan", "none"):
        return None

    raise ValueError(f"Invalid Yes/No value: {value}")


def parse_money(value):
    if value is None:
        return None

    if isinstance(value, str):
        value = value.strip().replace(",", "")

        if value.lower() in ("", "nan", "none"):
            return None

    try:
        return Decimal(str(value))
    except InvalidOperation:
        raise ValueError(f"Invalid monetary value: {value}")


def is_empty(value):
    if value is None:
        return True

    try:
        return bool(pd.isna(value))
    except (TypeError, ValueError):
        return False


def parse_datetime(value):
    """Parse CSV timestamps and Excel datetime values."""

    if is_empty(value):
        return None

    if isinstance(value, datetime):
        return value

    if isinstance(value, date):
        return datetime.combine(value, datetime.min.time())

    try:
        return pd.to_datetime(value, errors="raise").to_pydatetime()
    except (ValueError, TypeError, OverflowError):
        raise ValueError(f"Unsupported datetime format: {value}")


def parse_date(value):
    """Parse date-only fields from Excel or CSV."""

    if is_empty(value):
        return None

    if isinstance(value, datetime):
        return value.date()

    if isinstance(value, date):
        return value

    try:
        return pd.to_datetime(value, errors="raise").date()
    except (ValueError, TypeError, OverflowError):
        raise ValueError(f"Unsupported date format: {value}")



def parse_count(value):
    if value is None or str(value).strip() == "":
        raise ValueError("Count cannot be empty")

    try:
        number = Decimal(str(value).strip())

        if number != number.to_integral_value() or number < 0:
            raise ValueError("Count must be a non-negative whole number")

        return int(number)

    except InvalidOperation:
        raise ValueError(f"Invalid count: {value}")

def parse_late_payment(value):
    if value is None or pd.isna(value):
        return None

    value = str(value).strip().lower()

    if value in ("10", "yes", "true"):
        return True

    if value in ("0", "no", "false"):
        return False

    raise ValueError(f"Invalid late-payment value: {value}")

YesNo = Annotated[bool | None, BeforeValidator(parse_yes_no)]


class ExcelBaseModel(BaseModel):
    model_config = ConfigDict(
        populate_by_name=True,
        extra="forbid",
    )
