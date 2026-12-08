"""
Write tools for the agents. The user is NEVER taken from the model: it comes from the
logged-in session (RunnableConfig), so the bot cannot book or cancel for someone else.
"""
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool

from lawyer_agent.db import parse_date_slot
from lawyer_agent.services import appointment_service as svc
from lawyer_agent.utils import get_username

_NOT_LOGGED_IN = {"success": False, "message": "User is not logged in.", "email": ""}


def _with_email(result: dict) -> dict:
    """Put the email status into the message so the model repeats it to the user."""
    if result.get("success") and result.get("email"):
        result = {**result, "message": f"{result['message']} {result['email']}"}
    return result


@tool
def book_appointment(lawyer_name: str, date_slot: str, config: RunnableConfig) -> dict:
    """
    Book an appointment for the logged-in user with a lawyer at a free slot.

    Args:
        lawyer_name: Lawyer name (case-insensitive), e.g. 'faisal rehman'.
        date_slot: Slot in M/D/YYYY H:MM format, e.g. '8/13/2026 9:00'.

    Returns:
        Dict with keys: success (bool), message (str), email (str).
    """
    username = get_username(config)
    if not username:
        return _NOT_LOGGED_IN
    target = parse_date_slot(date_slot)
    if target is None:
        return {"success": False, "message": f"Invalid date_slot format: {date_slot}", "email": ""}
    return _with_email(svc.book_slot(username, lawyer_name, target))


@tool
def cancel_appointment(
    date_slot: str,
    config: RunnableConfig,
    lawyer_name: str = "",
) -> dict:
    """
    Cancel the logged-in user's appointment at the given slot.

    Args:
        date_slot: The booked slot to cancel, in M/D/YYYY H:MM format.
        lawyer_name: Optional lawyer name to disambiguate if the user has multiple bookings at the same time.

    Returns:
        Dict with keys: success (bool), message (str), email (str).
    """
    username = get_username(config)
    if not username:
        return _NOT_LOGGED_IN
    target = parse_date_slot(date_slot)
    if target is None:
        return {"success": False, "message": f"Invalid date_slot format: {date_slot}", "email": ""}
    return _with_email(svc.cancel_slot(username, target, lawyer_name))


@tool
def reschedule_appointment(
    current_date_slot: str,
    new_date_slot: str,
    lawyer_name: str,
    config: RunnableConfig,
    current_lawyer_name: str = "",
) -> dict:
    """
    Move the logged-in user's existing appointment to a new free slot (atomic).

    Args:
        current_date_slot: Existing booked slot to vacate (M/D/YYYY H:MM).
        new_date_slot: Desired new slot (M/D/YYYY H:MM).
        lawyer_name: Lawyer for the NEW slot (the same lawyer unless the user asks otherwise).
        current_lawyer_name: Optional current lawyer name to disambiguate if multiple bookings share current_date_slot.

    Returns:
        Dict with keys: success (bool), message (str), email (str).
    """
    username = get_username(config)
    if not username:
        return _NOT_LOGGED_IN
    current = parse_date_slot(current_date_slot)
    new = parse_date_slot(new_date_slot)
    if current is None or new is None:
        return {
            "success": False,
            "message": f"Date parse error: {current_date_slot!r} / {new_date_slot!r}",
            "email": "",
        }
    return _with_email(svc.reschedule_slot(username, current, new, lawyer_name, current_lawyer_name))
