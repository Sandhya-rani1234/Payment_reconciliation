from pydantic import BaseModel, Field


class VerifyCaseResolutionRequest(BaseModel):
    reviewer_name: str = Field(min_length=1)
    comments: str = Field(min_length=1)
    evidence_refs: list[str] = Field(min_length=1)
    source_action_completed: bool
