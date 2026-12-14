from datetime import datetime, timezone
from app.schemas.run_state import RunState


def initialize_session_state(run_state: RunState, session_state: dict):
    """Initialize ADK session state from the validated Pydantic model."""

    state_data = run_state.model_dump(mode="json")

    for key, value in state_data.items():
        session_state[key] = value

    return session_state


def get_run_state(session_state: dict) -> RunState:
    """Read ADK shared state and validate it using Pydantic."""

    return RunState.model_validate(session_state)


def update_state(session_state: dict, updates: dict):
    """Update only the fields owned by the current workflow node."""

    protected_fields = {"run_id", "correlation_id", "created_at"}

    for key, value in updates.items():
        if key in protected_fields:
            raise ValueError(f"Cannot modify protected field: {key}")

        if key not in RunState.model_fields:
            raise ValueError(f"Unknown RunState field: {key}")

        session_state[key] = value

    session_state["updated_at"] = datetime.now(timezone.utc).isoformat()

    return get_run_state(session_state)