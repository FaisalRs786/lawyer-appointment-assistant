"""
Appointment business logic for a LOGGED-IN user.

Used by both the chatbot tools and the Streamlit forms, so behaviour is identical.
Every change is one atomic SQL statement / transaction (no double booking), and a
confirmation email is sent after the change is committed.
"""
from datetime import date, datetime, timedelta
from typing import List

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from lawyer_agent.auth import get_user, mask_email
from lawyer_agent.db import fetch_all, get_engine, normalize_lawyer, resolve_lawyer_name
from lawyer_agent.notifications import send_appointment_email

_BOOK_SQL = """
UPDATE appointments
   SET is_available = FALSE, client_to_attend = :user
 WHERE lawyer_name = :lawyer AND date_slot = :slot AND is_available = TRUE AND date_slot > :now
RETURNING id, specialization
"""

_CANCEL_BY_ID_SQL = """
UPDATE appointments
   SET is_available = TRUE, client_to_attend = NULL
 WHERE id = :id AND client_to_attend = :user AND is_available = FALSE
RETURNING id, lawyer_name, specialization
"""

_FIND_BOOKINGS_SQL = """
SELECT id, lawyer_name, specialization FROM appointments
 WHERE client_to_attend = :user AND date_slot = :slot AND is_available = FALSE
 ORDER BY lawyer_name
"""

_FIND_BOOKING_BY_LAWYER_SQL = """
SELECT id, lawyer_name, specialization FROM appointments
 WHERE client_to_attend = :user AND date_slot = :slot AND lawyer_name = :lawyer AND is_available = FALSE
"""

_SLOT_STATE_SQL = """
SELECT is_available, date_slot FROM appointments WHERE lawyer_name = :lawyer AND date_slot = :slot
"""

_RELEASE_BY_ID_SQL = """
UPDATE appointments
   SET is_available = TRUE, client_to_attend = NULL
 WHERE id = :id AND client_to_attend = :user AND is_available = FALSE
"""


# ---------------------------------------------------------------- formatting helpers
def pretty_spec(spec: str) -> str:
    return spec.replace("_", " ").title()


def pretty_dt(dt: datetime) -> str:
    return dt.strftime("%A, %d %B %Y at %H:%M")


def _fail(message: str) -> dict:
    return {"success": False, "message": message, "email": ""}


def _why_unavailable(conn, lawyer: str, slot: datetime, now: datetime) -> str:
    row = conn.execute(text(_SLOT_STATE_SQL), {"lawyer": lawyer, "slot": slot}).fetchone()
    if row is None:
        return "Slot not found for this lawyer."
    if row[1] <= now:
        return "This slot is in the past and cannot be booked."
    return "Slot is already booked."


def _notify(username: str, action: str, rows: list) -> str:
    """Send the confirmation email; return a short human-readable status."""
    user = get_user(username)
    if not user or not user.get("email"):
        return "No email address on file, so no confirmation email was sent."
    ok, err = send_appointment_email(user, action, rows)
    if ok:
        return f"A confirmation email was sent to {mask_email(user['email'])}."
    if "not configured" in err:
        return "Email notifications are not configured yet, so no email was sent."
    return "The appointment was saved, but the confirmation email could not be sent."


# ---------------------------------------------------------------- actions
def book_slot(username: str, lawyer_name: str, slot: datetime) -> dict:
    lawyer = resolve_lawyer_name(lawyer_name) or normalize_lawyer(lawyer_name)
    now = datetime.now()
    if slot <= now:
        return _fail("Cannot book a slot in the past. Please choose an upcoming date and time.")
    try:
        with get_engine().begin() as conn:
            row = conn.execute(
                text(_BOOK_SQL), {"user": username, "lawyer": lawyer, "slot": slot, "now": now}
            ).fetchone()
            if row is None:
                return _fail(_why_unavailable(conn, lawyer, slot, now))
            spec = row[1]
    except SQLAlchemyError as exc:
        return _fail(f"Database error: {exc.__class__.__name__}")

    email = _notify(username, "booked", [
        ("Lawyer", lawyer.title()), ("Specialization", pretty_spec(spec)),
        ("Date & time", pretty_dt(slot)),
    ])
    return {
        "success": True,
        "message": f"Appointment booked with {lawyer.title()} on {pretty_dt(slot)}.",
        "email": email,
    }


def _find_user_booking(conn, username: str, slot: datetime, lawyer_name: str = "", action: str = "modify"):
    """Locate a single booked slot for `username`, disambiguating if multiple lawyers share `slot`."""
    if lawyer_name and lawyer_name.strip():
        lawyer = resolve_lawyer_name(lawyer_name) or normalize_lawyer(lawyer_name)
        rows = conn.execute(
            text(_FIND_BOOKING_BY_LAWYER_SQL),
            {"user": username, "slot": slot, "lawyer": lawyer},
        ).fetchall()
        if not rows:
            return None, f"You have no booked appointment with {lawyer.title()} at {pretty_dt(slot)}."
        return rows[0], None

    rows = conn.execute(text(_FIND_BOOKINGS_SQL), {"user": username, "slot": slot}).fetchall()
    if not rows:
        return None, f"You have no booked appointment at {pretty_dt(slot)}."
    if len(rows) > 1:
        names = ", ".join(r[1].title() for r in rows)
        return None, (
            f"You have multiple appointments at {pretty_dt(slot)} ({names}). "
            f"Please specify which lawyer's appointment you want to {action}."
        )
    return rows[0], None


def cancel_slot(username: str, slot: datetime, lawyer_name: str = "") -> dict:
    try:
        with get_engine().begin() as conn:
            found, err = _find_user_booking(conn, username, slot, lawyer_name, action="cancel")
            if err:
                return _fail(err)
            row = conn.execute(
                text(_CANCEL_BY_ID_SQL), {"id": found[0], "user": username}
            ).fetchone()
    except SQLAlchemyError as exc:
        return _fail(f"Database error: {exc.__class__.__name__}")

    if row is None:
        return _fail(f"You have no booked appointment at {pretty_dt(slot)}.")

    _id, lawyer, spec = row[0], row[1], row[2]
    email = _notify(username, "cancelled", [
        ("Lawyer", lawyer.title()), ("Specialization", pretty_spec(spec)),
        ("Cancelled slot", pretty_dt(slot)),
    ])
    return {
        "success": True,
        "message": f"Your appointment with {lawyer.title()} on {pretty_dt(slot)} was cancelled.",
        "email": email,
    }


def reschedule_slot(
    username: str,
    current_slot: datetime,
    new_slot: datetime,
    lawyer_name: str,
    current_lawyer_name: str = "",
) -> dict:
    new_lawyer = resolve_lawyer_name(lawyer_name) or normalize_lawyer(lawyer_name)
    now = datetime.now()
    if new_slot <= now:
        return _fail("Cannot reschedule to a past date and time.")
    try:
        # one transaction: either both changes happen or neither does
        with get_engine().begin() as conn:
            old, err = _find_user_booking(
                conn, username, current_slot, current_lawyer_name, action="reschedule"
            )
            if err:
                return _fail(err)
            old_id, old_lawyer = old[0], old[1]

            taken = conn.execute(
                text(_BOOK_SQL), {"user": username, "lawyer": new_lawyer, "slot": new_slot, "now": now}
            ).fetchone()
            if taken is None:
                return _fail(_why_unavailable(conn, new_lawyer, new_slot, now))
            new_spec = taken[1]

            conn.execute(
                text(_RELEASE_BY_ID_SQL),
                {"id": old_id, "user": username},
            )
    except SQLAlchemyError as exc:
        return _fail(f"Database error: {exc.__class__.__name__}")

    email = _notify(username, "rescheduled", [
        ("Previous appointment", f"{old_lawyer.title()}, {pretty_dt(current_slot)}"),
        ("New appointment", f"{new_lawyer.title()}, {pretty_dt(new_slot)}"),
        ("Specialization", pretty_spec(new_spec)),
    ])
    return {
        "success": True,
        "message": (
            f"Appointment moved from {pretty_dt(current_slot)} to {pretty_dt(new_slot)} "
            f"with {new_lawyer.title()}."
        ),
        "email": email,
    }


# ---------------------------------------------------------------- queries used by the UI
def my_appointments(username: str) -> List[dict]:
    return fetch_all(
        "SELECT date_slot, specialization, lawyer_name FROM appointments "
        "WHERE client_to_attend = :u ORDER BY date_slot",
        {"u": username},
    )


def list_specializations() -> List[str]:
    rows = fetch_all("SELECT DISTINCT specialization FROM appointments ORDER BY specialization")
    return [r["specialization"] for r in rows]


def list_lawyers(specialization: str = "") -> List[str]:
    if specialization:
        rows = fetch_all(
            "SELECT DISTINCT lawyer_name FROM appointments WHERE specialization = :s ORDER BY lawyer_name",
            {"s": specialization},
        )
    else:
        rows = fetch_all("SELECT DISTINCT lawyer_name FROM appointments ORDER BY lawyer_name")
    return [r["lawyer_name"] for r in rows]


def lawyer_specialization(lawyer_name: str) -> str:
    rows = fetch_all(
        "SELECT specialization FROM appointments WHERE lawyer_name = :l LIMIT 1",
        {"l": normalize_lawyer(lawyer_name)},
    )
    return rows[0]["specialization"] if rows else ""


def available_days(lawyer_name: str) -> List[date]:
    rows = fetch_all(
        "SELECT date_slot FROM appointments "
        "WHERE lawyer_name = :l AND is_available = TRUE AND date_slot > :now "
        "ORDER BY date_slot",
        {"l": normalize_lawyer(lawyer_name), "now": datetime.now()},
    )
    days: List[date] = []
    for r in rows:
        d = r["date_slot"].date()
        if d not in days:
            days.append(d)
    return days


def free_times(lawyer_name: str, day: date) -> List[datetime]:
    start = datetime(day.year, day.month, day.day)
    rows = fetch_all(
        "SELECT date_slot FROM appointments WHERE lawyer_name = :l AND is_available = TRUE "
        "AND date_slot >= :s AND date_slot > :now AND date_slot < :e ORDER BY date_slot",
        {"l": normalize_lawyer(lawyer_name), "s": start, "now": datetime.now(), "e": start + timedelta(days=1)},
    )
    return [r["date_slot"] for r in rows]
