
from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class CanonicalBase(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CanonicalPayment(CanonicalBase):
    transaction_id: str
    loan_id: str
    customer_id: str
    amount: Decimal
    currency: str
    payment_status: str
    payment_date: datetime | None = None
    payment_method: str | None = None
    late_payment: bool | None = None


class CanonicalLMSPosting(CanonicalBase):
    lms_posting_id: str
    transaction_id: str
    loan_id: str
    customer_id: str
    amount: Decimal
    currency: str
    posting_status: str
    posting_date: datetime | None = None
    late_payment: bool | None = None


class CanonicalLoan(CanonicalBase):
    loan_id: str
    customer_id: str
    loan_status: str
    loan_date: datetime | None = None
    loan_closing_date: datetime | None = None
    due_date: datetime | None = None
    emi_amount: Decimal | None = None
    outstanding_amount: Decimal | None = None
    total_amount: Decimal | None = None
    penalty_amount: Decimal | None = None
    loan_currency: str | None = None
    emi_pending: int | None = None
    tenure_months: int | None = None


class CanonicalEvidence(CanonicalBase):
    external_payments: list[CanonicalPayment] = Field(default_factory=list)
    lms_postings: list[CanonicalLMSPosting] = Field(default_factory=list)
    loan: CanonicalLoan | None = None
