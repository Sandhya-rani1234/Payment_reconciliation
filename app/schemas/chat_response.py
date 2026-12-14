
from pydantic import BaseModel
from typing import Any


class ChatResponse(BaseModel):
    session_id: str
    message: str
    intent: str
    clarification_required: bool = False
    missing_information: list[str] = []
    workflow_triggered: bool = False
    run_id: str | None = None
    workflow_result: dict[str, Any] | None = None
