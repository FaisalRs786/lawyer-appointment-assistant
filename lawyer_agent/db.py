"""
Database layer (PostgreSQL via SQLAlchemy).

Every part of the project (agent tools, Streamlit UI, import script) talks to
the database through this module, so connection details live in one place.
"""
import difflib
import re
from datetime import datetime
from typing import Any, Dict, List, Optional

import pandas as pd
from sqlalchemy import create_engine, text

from lawyer_agent.config.settings import DATABASE_URL

_engine = None


def get_engine():
    """Create the engine once and reuse it (it manages a connection pool)."""
    global _engine
    if _engine is None:
        _engine = create_engine(DATABASE_URL, pool_pre_ping=True)
    return _engine


# ---------------------------------------------------------------- schema
SCHEMA_STATEMENTS = [
    # Lawyer time slots. `client_to_attend` holds the USERNAME of the person who booked it
    # (old rows imported from the CSV still hold their legacy numeric client ids).
    """
    CREATE TABLE IF NOT EXISTS appointments (
        id               SERIAL PRIMARY KEY,
        date_slot        TIMESTAMP NOT NULL,
        specialization   TEXT      NOT NULL,
        lawyer_name      TEXT      NOT NULL,
        is_available     BOOLEAN   NOT NULL DEFAULT TRUE,
        client_to_attend TEXT,
        CONSTRAINT uq_lawyer_slot UNIQUE (lawyer_name, date_slot),
        CONSTRAINT chk_booked_has_client CHECK (is_available OR client_to_attend IS NOT NULL)
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_appt_spec_avail ON appointments (specialization, is_available)",
    "CREATE INDEX IF NOT EXISTS idx_appt_client ON appointments (client_to_attend)",
    # Registered users
    """
    CREATE TABLE IF NOT EXISTS users (
        id            SERIAL PRIMARY KEY,
        username      TEXT NOT NULL UNIQUE,
        password_hash TEXT NOT NULL,
        first_name    TEXT NOT NULL,
        last_name     TEXT NOT NULL,
        cnic          TEXT NOT NULL UNIQUE,
        mobile        TEXT NOT NULL,
        email         TEXT NOT NULL UNIQUE,
        role          TEXT NOT NULL DEFAULT 'user' CHECK (role IN ('user', 'admin')),
        is_active     BOOLEAN NOT NULL DEFAULT TRUE,
        created_at    TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
    )
    """,
    "ALTER TABLE users ADD COLUMN IF NOT EXISTS role TEXT NOT NULL DEFAULT 'user'",
    "ALTER TABLE users ADD COLUMN IF NOT EXISTS is_active BOOLEAN NOT NULL DEFAULT TRUE",
    # Every user's chat with the assistant
    """
    CREATE TABLE IF NOT EXISTS chat_messages (
        id         SERIAL PRIMARY KEY,
        username   TEXT NOT NULL REFERENCES users(username) ON DELETE CASCADE,
        role       TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
        content    TEXT NOT NULL,
        created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_chat_user ON chat_messages (username, id)",
    # Admin activity audit log
    """
    CREATE TABLE IF NOT EXISTS admin_audit_logs (
        id             SERIAL PRIMARY KEY,
        admin_username TEXT NOT NULL,
        action         TEXT NOT NULL,
        target         TEXT NOT NULL,
        details        TEXT NOT NULL DEFAULT '',
        created_at     TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_audit_created ON admin_audit_logs (id DESC)",
]


def init_db() -> None:
    """Create all tables and indexes if they do not exist yet (safe to call repeatedly)."""
    with get_engine().begin() as conn:
        for stmt in SCHEMA_STATEMENTS:
            conn.execute(text(stmt))


# ---------------------------------------------------------------- query helpers
def fetch_all(sql: str, params: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    """Run a SELECT and return a list of dicts."""
    with get_engine().connect() as conn:
        rows = conn.execute(text(sql), params or {}).mappings().all()
    return [dict(r) for r in rows]


def fetch_df(sql: str, params: Optional[Dict[str, Any]] = None) -> pd.DataFrame:
    """Run a SELECT and return a pandas DataFrame (used by the Streamlit UI)."""
    with get_engine().connect() as conn:
        return pd.read_sql(text(sql), conn, params=params or {})


# ---------------------------------------------------------------- normalisation helpers
def normalize_lawyer(name: str) -> str:
    """'Adv. Faisal Rehman ' -> 'faisal rehman'"""
    cleaned = str(name).lower().strip()
    cleaned = re.sub(
        r"^(?:adv\.?|advocate|barrister|barester|mr\.?|ms\.?|mrs\.?|dr\.?)\s+",
        "",
        cleaned,
    )
    return re.sub(r"\s+", " ", cleaned).strip()


def resolve_lawyer_name(name: str) -> Optional[str]:
    """
    Resolve a user-typed lawyer name (exact, unique token match, or close typo)
    to the canonical `lawyer_name` in `appointments`, or None if no confident match.
    """
    cleaned = normalize_lawyer(name)
    if not cleaned:
        return None
    lawyers = [
        r["lawyer_name"]
        for r in fetch_all("SELECT DISTINCT lawyer_name FROM appointments ORDER BY lawyer_name")
    ]
    if not lawyers:
        return None

    if cleaned in lawyers:
        return cleaned

    tokens = cleaned.split()
    if len(tokens) == 1:
        token_matches = [l for l in lawyers if tokens[0] in l.split()]
    else:
        token_matches = [l for l in lawyers if all(t in l.split() for t in tokens)]
    if len(token_matches) == 1:
        return token_matches[0]

    close = difflib.get_close_matches(cleaned, lawyers, n=2, cutoff=0.75)
    if len(close) == 1:
        return close[0]
    if len(close) == 2:
        r0 = difflib.SequenceMatcher(None, cleaned, close[0]).ratio()
        r1 = difflib.SequenceMatcher(None, cleaned, close[1]).ratio()
        if r0 - r1 >= 0.1:
            return close[0]
    return None


def normalize_specialization(spec: str) -> str:
    """'Criminal Law' -> 'criminal_law'"""
    return str(spec).lower().strip().replace(" ", "_")


def normalize_client_id(client_id: Any) -> str:
    """1000082.0 -> '1000082'"""
    import re
    return re.sub(r"\.0$", "", str(client_id).strip())


def parse_date_slot(value: str) -> Optional[datetime]:
    """Parse 'M/D/YYYY H:MM' (month first, like the agent prompts use)."""
    try:
        ts = pd.to_datetime(str(value).strip(), format="mixed", dayfirst=False)
    except Exception:
        return None
    if pd.isna(ts):
        return None
    return ts.to_pydatetime()
