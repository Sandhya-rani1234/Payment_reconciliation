from typing import Literal
from pydantic import BaseModel, Field


class ChatIntakeRequest(BaseModel):
    intent: Literal[
        "RECONCILE_TRANSACTION",
        "RECONCILE_LOAN",
        "RECONCILE_CUSTOMER",
        "RECONCILE_BATCH",
        "CHECK_STATUS",
        "EXPLAIN_EXCEPTION",
        "LIST_EXCEPTIONS",
        "UNKNOWN"
    ]

    transaction_id: str | None = None
    loan_id: str | None = None
    customer_id: str | None = None
    case_id: str | None = None

    date_from: str | None = None
    date_to: str | None = None

    missing_information: list[str] = Field(
        default_factory=list
    )

    clarification_required: bool = False