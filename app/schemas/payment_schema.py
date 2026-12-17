
from datetime import date, datetime
from decimal import Decimal
from pydantic import field_validator
from app.schemas.base import parse_late_payment

from app.schemas.base import (
    ExcelBaseModel,
    YesNo,
    parse_money,
    parse_date,
)


class ExternalPayment(ExcelBaseModel):
    transaction_id: str
    loan_id: str
    customer_id: str
    amount: Decimal
    currency: str
    payment_status: str
    penalty: YesNo = None
    payment_date: datetime
    payment_method: str

    @field_validator("amount", mode="before")
    @classmethod
    def validate_amount(cls, value):
        result = parse_money(value)
        if result is None:
            raise ValueError("Amount is required")
        return result

    @field_validator("payment_date", mode="before")
    @classmethod
    def validate_payment_date(cls, value):
        result = parse_date(value)
        if result is None:
            raise ValueError("Payment date is required")
        return result

    @field_validator("penalty", mode="before")
    @classmethod
    def validate_penalty(cls, value):
        return parse_late_payment(value)  
