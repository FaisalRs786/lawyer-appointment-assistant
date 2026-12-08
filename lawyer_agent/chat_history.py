"""Persistent chat history, stored per user in PostgreSQL."""
from typing import List

from sqlalchemy import text

from lawyer_agent.db import fetch_all, get_engine


def save_message(username: str, role: str, content: str) -> None:
    """role is 'user' or 'assistant'."""
    if not content or not content.strip():
        return
    with get_engine().begin() as conn:
        conn.execute(
            text("INSERT INTO chat_messages (username, role, content) VALUES (:u, :r, :c)"),
            {"u": username, "r": role, "c": content},
        )


def load_history(username: str, limit: int = 50) -> List[dict]:
    """Return the last `limit` messages, oldest first: [{'role', 'content', 'created_at'}]."""
    rows = fetch_all(
        "SELECT role, content, created_at FROM chat_messages "
        "WHERE username = :u ORDER BY id DESC LIMIT :n",
        {"u": username, "n": int(limit)},
    )
    return list(reversed(rows))


def clear_history(username: str) -> None:
    with get_engine().begin() as conn:
        conn.execute(text("DELETE FROM chat_messages WHERE username = :u"), {"u": username})
