
from datetime import date
from decimal import Decimal
from pydantic import Field, field_validator

from app.schemas.base import (
    ExcelBaseModel,
    parse_money,
    parse_date,
    parse_count,
)


class LoanDetails(ExcelBaseModel):
    loan_id: str = Field(alias="Loan Id")
    customer_id: str = Field(alias="Customer Id")
    loan_date: date = Field(alias="Loan_date")
    loan_closing_date: date | None = Field(
        default=None, alias="Loan_Closing_Date"
    )
    due_date: date | None = Field(default=None, alias="Due_Date")
    loan_status: str = Field(alias="Loan Status")
    emi_amount: Decimal = Field(alias="EMI_Amount")
    outstanding_amount: Decimal = Field(alias="Outstanding Amount")
    total_amount: Decimal = Field(alias="Total_amount")
    if_penalty: Decimal | None = Field(
        default=None, alias="if_Penalty"
    )
    loan_currency: str = Field(alias="Loan_currency")
    emi_pending: int = Field(alias="EMI_pending")
    tenure_months: int = Field(alias="Tenure(in month)")

    @field_validator(
        "loan_date", "loan_closing_date", "due_date",
        mode="before",
    )
    @classmethod
    def validate_dates(cls, value):
        return parse_date(value)

    @field_validator(
        "emi_amount", "outstanding_amount",
        "total_amount", "if_penalty",
        mode="before",
    )
    @classmethod
    def validate_amounts(cls, value):
        return parse_money(value)

    @field_validator("emi_pending", "tenure_months", mode="before")
    @classmethod
    def validate_counts(cls, value):
        return parse_count(value)
