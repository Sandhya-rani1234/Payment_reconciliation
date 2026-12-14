
import json
import threading
import uuid

from datetime import datetime, timezone
from pathlib import Path
from typing import Any


BASE_DIR = Path(__file__).resolve().parents[1]
JSON_DIR = BASE_DIR / "data" / "json"
SESSION_FILE = JSON_DIR / "chat_sessions.json"

_file_lock = threading.RLock()


def current_timestamp():
    return datetime.now(timezone.utc).isoformat()


def ensure_session_file():
    JSON_DIR.mkdir(parents=True, exist_ok=True)

    if not SESSION_FILE.exists():
        SESSION_FILE.write_text("{}", encoding="utf-8")


def read_sessions():
    ensure_session_file()

    with _file_lock:
        with SESSION_FILE.open("r", encoding="utf-8") as file:
            return json.load(file)


def write_sessions(sessions: dict):
    ensure_session_file()

    with _file_lock:
        temporary_file = SESSION_FILE.with_suffix(".tmp")

        temporary_file.write_text(
            json.dumps(sessions, indent=4, default=str),
            encoding="utf-8",
        )

        temporary_file.replace(SESSION_FILE)


def create_or_get_session(session_id: str | None = None):
    sessions = read_sessions()

    if session_id and session_id in sessions:
        return sessions[session_id]

    new_session_id = (
        session_id
        if session_id and session_id not in sessions
        else f"CHAT-{uuid.uuid4().hex[:12].upper()}"
    )

    session = {
        "session_id": new_session_id,
        "created_at": current_timestamp(),
        "updated_at": current_timestamp(),
        "context": {},
        "messages": [],
    }

    sessions[new_session_id] = session
    write_sessions(sessions)

    return session


def get_session_context(session_id: str) -> dict:
    sessions = read_sessions()
    session = sessions.get(session_id)

    if not session:
        return {}

    return session.get("context", {})


def save_chat_turn(
    session_id: str,
    user_message: str,
    assistant_message: str,
    context_updates: dict[str, Any] | None = None,
):
    sessions = read_sessions()

    if session_id not in sessions:
        raise ValueError("Chat session not found.")

    session = sessions[session_id]

    session["messages"].append({
        "role": "user",
        "content": user_message,
        "timestamp": current_timestamp(),
    })

    session["messages"].append({
        "role": "assistant",
        "content": assistant_message,
        "timestamp": current_timestamp(),
    })

    if context_updates:
        session["context"].update(context_updates)

    session["updated_at"] = current_timestamp()

    # Keep the most recent 30 messages in this prototype.
    session["messages"] = session["messages"][-30:]

    write_sessions(sessions)

    return session


def get_chat_history(session_id: str) -> list:
    sessions = read_sessions()
    session = sessions.get(session_id)

    if not session:
        return []

    return session.get("messages", [])
