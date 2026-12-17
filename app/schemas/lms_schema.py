
from datetime import date, datetime
from decimal import Decimal
from pydantic import Field, field_validator
from app.schemas.base import parse_late_payment

from app.schemas.base import (
    ExcelBaseModel,
    YesNo,
    parse_money,
    parse_date,
)


class LMSPosting(ExcelBaseModel):
    lms_posting_id: str
    transaction_id: str
    loan_id: str
    customer_id: str
    amount: Decimal
    currency: str
    posting_status: str
    posting_date: datetime
    penalty: YesNo = None

    @field_validator("amount", mode="before")
    @classmethod
    def validate_amount(cls, value):
        result = parse_money(value)
        if result is None:
            raise ValueError("Amount is required")
        return result

    @field_validator("posting_date", mode="before")
    @classmethod
    def validate_posting_date(cls, value):
        result = parse_date(value)
        if result is None:
            raise ValueError("Posting date is required")
        return result

    @field_validator("penalty", mode="before")
    @classmethod
    def validate_penalty(cls, value):
        return parse_late_payment(value)        
