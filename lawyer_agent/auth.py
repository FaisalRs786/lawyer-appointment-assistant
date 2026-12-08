"""
User accounts: registration, validation, password hashing and login.

Passwords are never stored. Only a salted PBKDF2-SHA256 hash is saved.
"""
import hashlib
import hmac
import re
import secrets
from typing import Dict, List, Optional, Tuple

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from lawyer_agent.config.settings import (
    ADMIN_EMAIL,
    ADMIN_FIRST_NAME,
    ADMIN_LAST_NAME,
    ADMIN_PASSWORD,
    ADMIN_USERNAME,
)
from lawyer_agent.db import fetch_all, get_engine

_ITERATIONS = 260_000
_PUBLIC_COLUMNS = "id, username, first_name, last_name, cnic, mobile, email, role, is_active"

_USERNAME_RE = re.compile(r"^[a-z][a-z0-9_]{2,29}$")
_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z '\-]{0,48}$")
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_MOBILE_RE = re.compile(r"^(?:\+92|0092|92|0)?(3\d{9})$")


# ---------------------------------------------------------------- passwords
def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _ITERATIONS)
    return f"pbkdf2_sha256${_ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _algo, iterations, salt_hex, hash_hex = stored.split("$")
        digest = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), int(iterations)
        )
        return hmac.compare_digest(digest.hex(), hash_hex)
    except Exception:
        return False


_DUMMY_HASH = hash_password("dummy-password-for-timing")


# ---------------------------------------------------------------- validation / normalisation
def normalize_cnic(value: str) -> Optional[str]:
    """Pakistani CNIC: 13 digits -> 12345-1234567-1"""
    digits = re.sub(r"\D", "", value or "")
    if len(digits) != 13:
        return None
    return f"{digits[:5]}-{digits[5:12]}-{digits[12]}"


def normalize_mobile(value: str) -> Optional[str]:
    """Pakistani mobile: 03XXXXXXXXX, +923XXXXXXXXX or 923XXXXXXXXX -> 03XXXXXXXXX"""
    cleaned = re.sub(r"[\s\-()]", "", value or "")
    m = _MOBILE_RE.match(cleaned)
    return "0" + m.group(1) if m else None


def mask_email(email: str) -> str:
    """faisal@gmail.com -> f*****@gmail.com"""
    name, _, domain = (email or "").partition("@")
    if not domain:
        return email or ""
    return f"{name[:1]}{'*' * max(len(name) - 1, 3)}@{domain}"


def is_admin(user: Optional[dict]) -> bool:
    return bool(user and user.get("role") == "admin")


def validate_profile_fields(
    first_name: str, last_name: str, email: str, mobile: str, cnic: str
) -> Tuple[Dict[str, str], List[str]]:
    """Validate and normalize profile fields shared by registration and admin user editing."""
    errors: List[str] = []
    clean = {
        "first_name": (first_name or "").strip(),
        "last_name": (last_name or "").strip(),
        "email": (email or "").strip().lower(),
    }

    if not _NAME_RE.match(clean["first_name"]):
        errors.append("First name must contain letters only.")
    if not _NAME_RE.match(clean["last_name"]):
        errors.append("Last name must contain letters only.")
    if not _EMAIL_RE.match(clean["email"]):
        errors.append("Please enter a valid email address.")

    clean["mobile"] = normalize_mobile(mobile)
    if clean["mobile"] is None:
        errors.append("Mobile number must be a valid Pakistani number, e.g. 03001234567.")

    clean["cnic"] = normalize_cnic(cnic)
    if clean["cnic"] is None:
        errors.append("CNIC must have 13 digits, e.g. 35202-1234567-1.")

    return clean, errors


def validate_password(password: str, confirm_password: Optional[str] = None) -> List[str]:
    errors: List[str] = []
    if len(password or "") < 8 or not re.search(r"[A-Za-z]", password or "") \
            or not re.search(r"\d", password or ""):
        errors.append("Password must be at least 8 characters and contain letters and numbers.")
    elif confirm_password is not None and password != confirm_password:
        errors.append("Passwords do not match.")
    return errors


def validate_registration(
    first_name: str, last_name: str, username: str, email: str,
    mobile: str, cnic: str, password: str, confirm_password: str,
) -> Tuple[Dict[str, str], List[str]]:
    """Return (clean_values, list_of_error_messages)."""
    clean, errors = validate_profile_fields(first_name, last_name, email, mobile, cnic)
    clean["username"] = (username or "").strip().lower()

    if not _USERNAME_RE.match(clean["username"]):
        errors.append(
            "Username must be 3-30 characters, start with a letter and use only "
            "letters, numbers and underscores."
        )
    errors.extend(validate_password(password, confirm_password))
    return clean, errors


# ---------------------------------------------------------------- database operations
def get_user(username: str) -> Optional[dict]:
    rows = fetch_all(
        f"SELECT {_PUBLIC_COLUMNS} FROM users WHERE username = :u",
        {"u": (username or "").strip().lower()},
    )
    return rows[0] if rows else None


def seed_default_admin() -> None:
    """Ensure at least one admin account exists on first startup (idempotent)."""
    if fetch_all("SELECT 1 AS x FROM users WHERE role = 'admin' LIMIT 1"):
        return
    if fetch_all("SELECT 1 AS x FROM users WHERE username = :u", {"u": ADMIN_USERNAME}):
        return
    if not ADMIN_USERNAME or not ADMIN_PASSWORD:
        return

    with get_engine().begin() as conn:
        conn.execute(
            text(
                "INSERT INTO users (username, password_hash, first_name, last_name, cnic, mobile, email, role, is_active) "
                "VALUES (:username, :password_hash, :first_name, :last_name, :cnic, :mobile, :email, 'admin', TRUE) "
                "ON CONFLICT DO NOTHING"
            ),
            {
                "username": ADMIN_USERNAME,
                "password_hash": hash_password(ADMIN_PASSWORD),
                "first_name": ADMIN_FIRST_NAME or "System",
                "last_name": ADMIN_LAST_NAME or "Admin",
                "cnic": "00000-0000000-0",
                "mobile": "03000000000",
                "email": ADMIN_EMAIL,
            },
        )


def register_user(
    first_name: str, last_name: str, username: str, email: str,
    mobile: str, cnic: str, password: str, confirm_password: str,
    role: str = "user",
) -> Tuple[Optional[dict], List[str]]:
    """Create an account. Returns (user_dict, []) on success or (None, errors)."""
    clean, errors = validate_registration(
        first_name, last_name, username, email, mobile, cnic, password, confirm_password
    )
    if role not in ("user", "admin"):
        errors.append("Invalid role.")
    if errors:
        return None, errors

    # Friendly, specific "already used" messages
    for column, label in (("username", "username"), ("email", "email"), ("cnic", "CNIC")):
        if fetch_all(f"SELECT 1 AS x FROM users WHERE {column} = :v", {"v": clean[column]}):
            errors.append(f"This {label} is already registered.")
    if errors:
        return None, errors

    try:
        with get_engine().begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO users (username, password_hash, first_name, last_name, cnic, mobile, email, role, is_active) "
                    "VALUES (:username, :password_hash, :first_name, :last_name, :cnic, :mobile, :email, :role, TRUE)"
                ),
                {**clean, "password_hash": hash_password(password), "role": role},
            )
    except IntegrityError:  # two people registering the same value at the same moment
        return None, ["Username, email or CNIC is already registered."]
    except SQLAlchemyError as exc:
        return None, [f"Database error: {exc.__class__.__name__}"]

    return get_user(clean["username"]), []


def authenticate_with_reason(username: str, password: str) -> Tuple[Optional[dict], str]:
    """Return (user_dict, '') if valid, else (None, reason)."""
    rows = fetch_all(
        f"SELECT {_PUBLIC_COLUMNS}, password_hash FROM users WHERE username = :u",
        {"u": (username or "").strip().lower()},
    )
    if not rows:
        verify_password(password or "", _DUMMY_HASH)  # same work as a real check
        return None, "Invalid username or password."
    row = rows[0]
    if not verify_password(password or "", row.pop("password_hash")):
        return None, "Invalid username or password."
    if not row.get("is_active", True):
        return None, "This account has been deactivated by an administrator."
    return row, ""


def authenticate(username: str, password: str) -> Optional[dict]:
    """Return the user dict if the credentials are correct and active, otherwise None."""
    user, _reason = authenticate_with_reason(username, password)
    return user
