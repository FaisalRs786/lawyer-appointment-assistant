import os
from pathlib import Path

from dotenv import load_dotenv

# Project root (the folder that contains streamlit_app.py and .env)
BASE_DIR = Path(__file__).resolve().parent.parent.parent

# Load .env here so every entry point (CLI, Streamlit, import script) sees it
load_dotenv(BASE_DIR / ".env")

# ---------------------------------------------------------------- LLM
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
MODEL_NAME = os.getenv("MODEL_NAME", "gpt-4o-mini")
TEMPERATURE = float(os.getenv("TEMPERATURE", "0.7"))

# ---------------------------------------------------------------- Database
_DEFAULT_DB_URL = "postgresql+psycopg2://postgres:postgres@localhost:5432/lawyer_db"


def _normalize_db_url(url: str) -> str:
    """Hosted providers (Heroku, Neon, Supabase...) often give 'postgres://' or
    'postgresql://'. SQLAlchemy needs the driver name for psycopg2."""
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    if url.startswith("postgresql://"):
        url = "postgresql+psycopg2://" + url[len("postgresql://"):]
    return url


DATABASE_URL = _normalize_db_url(os.getenv("DATABASE_URL", _DEFAULT_DB_URL))

# ---------------------------------------------------------------- CSV (only used by scripts/import_csv.py)
CSV_PATH = os.getenv("CSV_PATH", str(BASE_DIR / "22.csv"))

DATE_FORMAT = "%m/%d/%Y %H:%M"

# ---------------------------------------------------------------- Email (SMTP)
# For Gmail: SMTP_HOST=smtp.gmail.com, SMTP_PORT=587 and an "App Password" (not your normal password).
SMTP_HOST = os.getenv("SMTP_HOST", "smtp.gmail.com")
SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
SMTP_USER = os.getenv("SMTP_USER", "")
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "")
SMTP_FROM = os.getenv("SMTP_FROM", "") or SMTP_USER
SMTP_USE_SSL = os.getenv("SMTP_USE_SSL", "false").lower() == "true"  # true for port 465
APP_NAME = os.getenv("APP_NAME", "Legal Assistant")

# ---------------------------------------------------------------- Default Admin Seed
ADMIN_USERNAME = os.getenv("ADMIN_USERNAME", "admin").strip().lower()
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "Admin1234")
ADMIN_EMAIL = os.getenv("ADMIN_EMAIL", "admin@legalassistant.local").strip().lower()
ADMIN_FIRST_NAME = os.getenv("ADMIN_FIRST_NAME", "System").strip()
ADMIN_LAST_NAME = os.getenv("ADMIN_LAST_NAME", "Admin").strip()
