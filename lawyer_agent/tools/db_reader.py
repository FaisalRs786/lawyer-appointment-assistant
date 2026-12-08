from datetime import datetime, timedelta

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool

from lawyer_agent.config.settings import DATE_FORMAT
from lawyer_agent.db import (
    fetch_all,
    normalize_specialization,
    parse_date_slot,
    resolve_lawyer_name,
)
from lawyer_agent.services.appointment_service import my_appointments
from lawyer_agent.utils import get_username


def _fmt(value) -> str:
    return value.strftime(DATE_FORMAT) if hasattr(value, "strftime") else str(value)


@tool
def get_available_slots(
    specialization: str = "",
    lawyer_name: str = "",
    date_filter: str = "",
) -> list:
    """
    Return available (is_available=TRUE) appointment slots.

    Args:
        specialization: Filter by specialization, e.g. 'Criminal_Law'. Leave empty to skip.
        lawyer_name: Filter by lawyer name (case-insensitive), e.g. 'faisal rehman'. Leave empty to skip.
        date_filter: Filter by date string M/D/YYYY, e.g. '5/10/2026'. Leave empty to skip.

    Returns:
        List of dicts with keys: date_slot, specialization, lawyer_name.
        Returns at most 20 rows to keep response concise.
    """
    sql = (
        "SELECT date_slot, specialization, lawyer_name "
        "FROM appointments WHERE is_available = TRUE AND date_slot > :now"
    )
    params = {"now": datetime.now()}

    if specialization:
        sql += " AND specialization = :spec"
        params["spec"] = normalize_specialization(specialization)
    if lawyer_name:
        resolved = resolve_lawyer_name(lawyer_name)
        if resolved is None:
            return []
        sql += " AND lawyer_name = :lawyer"
        params["lawyer"] = resolved
    if date_filter:
        day = parse_date_slot(date_filter)
        if day is not None:  # an unparsable date is ignored, like before
            start = day.replace(hour=0, minute=0, second=0, microsecond=0)
            sql += " AND date_slot >= :day_start AND date_slot < :day_end"
            params["day_start"] = start
            params["day_end"] = start + timedelta(days=1)

    sql += " ORDER BY date_slot, lawyer_name LIMIT 20"

    return [
        {
            "date_slot": _fmt(r["date_slot"]),
            "specialization": r["specialization"],
            "lawyer_name": r["lawyer_name"],
        }
        for r in fetch_all(sql, params)
    ]


@tool
def get_my_appointments(config: RunnableConfig) -> list:
    """
    Return all appointments booked by the logged-in user (no arguments needed).

    Returns:
        List of dicts with keys: date_slot, specialization, lawyer_name.
    """
    username = get_username(config)
    if not username:
        return []
    return [
        {
            "date_slot": _fmt(r["date_slot"]),
            "specialization": r["specialization"],
            "lawyer_name": r["lawyer_name"],
        }
        for r in my_appointments(username)
    ]


@tool
def check_slot_availability(lawyer_name: str, date_slot: str) -> dict:
    """
    Check if a specific lawyer slot is available.

    Args:
        lawyer_name: Lawyer name, e.g. 'faisal rehman'.
        date_slot: Slot string in M/D/YYYY H:MM format, e.g. '5/10/2026 9:00'.

    Returns:
        Dict with keys: found (bool), is_available (bool), lawyer_name (str, if matched),
        and optional error (str) if the lawyer or slot does not exist.
    """
    resolved = resolve_lawyer_name(lawyer_name)
    if resolved is None:
        return {
            "found": False,
            "is_available": False,
            "error": f"No lawyer matching '{lawyer_name}' exists in the system.",
        }

    target = parse_date_slot(date_slot)
    if target is None:
        return {
            "found": False,
            "is_available": False,
            "lawyer_name": resolved,
            "error": f"Invalid date_slot format: {date_slot}",
        }

    rows = fetch_all(
        "SELECT is_available, date_slot FROM appointments "
        "WHERE lawyer_name = :lawyer AND date_slot = :slot",
        {"lawyer": resolved, "slot": target},
    )
    if not rows:
        return {
            "found": False,
            "is_available": False,
            "lawyer_name": resolved,
            "error": f"No slot exists for {resolved.title()} at {date_slot}.",
        }

    row = rows[0]
    if row["date_slot"] <= datetime.now():
        return {
            "found": True,
            "is_available": False,
            "lawyer_name": resolved,
            "error": "This slot is in the past and cannot be booked.",
        }
    return {
        "found": True,
        "is_available": bool(row["is_available"]),
        "lawyer_name": resolved,
    }


@tool
def list_all_lawyers() -> list:
    """
    Return every lawyer in the system with their specialization and count of upcoming open slots.
    Use this to verify whether a lawyer exists or to browse lawyers across specializations.

    Returns:
        List of dicts with keys: lawyer_name, specialization, available_slots.
    """
    rows = fetch_all(
        "SELECT lawyer_name, specialization, "
        "SUM(CASE WHEN is_available AND date_slot > :now THEN 1 ELSE 0 END) AS available_slots "
        "FROM appointments "
        "GROUP BY lawyer_name, specialization "
        "ORDER BY specialization, lawyer_name",
        {"now": datetime.now()},
    )
    return [
        {
            "lawyer_name": r["lawyer_name"],
            "specialization": r["specialization"],
            "available_slots": int(r["available_slots"] or 0),
        }
        for r in rows
    ]


@tool
def list_lawyers_by_specialization(specialization: str) -> list:
    """
    Return distinct lawyer names for a given specialization.

    Args:
        specialization: e.g. 'Criminal_Law'.

    Returns:
        Sorted list of lawyer name strings.
    """
    rows = fetch_all(
        "SELECT DISTINCT lawyer_name FROM appointments "
        "WHERE specialization = :spec ORDER BY lawyer_name",
        {"spec": normalize_specialization(specialization)},
    )
    return [r["lawyer_name"] for r in rows]
