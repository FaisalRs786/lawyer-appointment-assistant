"""
Admin business logic: manage lawyers, slots, bookings, users, and emergency notifications.
"""
from datetime import datetime
from typing import List, Optional, Tuple

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from lawyer_agent.auth import (
    get_user,
    hash_password,
    mask_email,
    register_user,
    validate_password,
    validate_profile_fields,
)
from lawyer_agent.db import (
    fetch_all,
    get_engine,
    normalize_lawyer,
    normalize_specialization,
)
from lawyer_agent.notifications import send_appointment_email
from lawyer_agent.services.appointment_service import pretty_dt, pretty_spec


def _ok(message: str, email: str = "") -> dict:
    return {"success": True, "message": message, "email": email}


def _fail(message: str) -> dict:
    return {"success": False, "message": message, "email": ""}


def _log_action(conn, admin_username: str, action: str, target: str, details: str = "") -> None:
    conn.execute(
        text(
            "INSERT INTO admin_audit_logs (admin_username, action, target, details) "
            "VALUES (:admin, :action, :target, :details)"
        ),
        {"admin": admin_username, "action": action, "target": target, "details": details},
    )


def _notify_user(
    username: Optional[str],
    action: str,
    rows: list,
    intro: Optional[str] = None,
) -> Tuple[bool, str]:
    """Send an email if `username` is a registered user with an email address."""
    if not username:
        return False, ""
    user = get_user(username)
    if not user:
        return False, f"Legacy booking ({username}) has no registered email."
    if not user.get("email"):
        return False, f"User @{username} has no email address on file."
    ok, err = send_appointment_email(user, action, rows, intro=intro)
    if ok:
        return True, f"Notification email sent to {mask_email(user['email'])}."
    if "not configured" in err:
        return False, "Email notifications are not configured yet, so no email was sent."
    return False, f"Change saved, but email could not be sent to {mask_email(user['email'])}."


def _emergency_intro(reason: str) -> str:
    clean_reason = (reason or "").strip() or "The lawyer is unavailable due to an emergency."
    return (
        f"We apologize for the inconvenience. Your scheduled appointment has been cancelled. "
        f"Reason: {clean_reason} Please feel free to book another available slot."
    )


# ---------------------------------------------------------------- Audit Logs
def list_audit_logs(limit: int = 100) -> List[dict]:
    return fetch_all(
        "SELECT id, admin_username, action, target, details, created_at "
        "FROM admin_audit_logs ORDER BY id DESC LIMIT :n",
        {"n": int(limit)},
    )


# ---------------------------------------------------------------- Lawyers & Slots
def list_lawyers_summary() -> List[dict]:
    return fetch_all(
        "SELECT lawyer_name, specialization, "
        "COUNT(*) AS total_slots, "
        "SUM(CASE WHEN is_available AND date_slot > :now THEN 1 ELSE 0 END) AS available_slots, "
        "SUM(CASE WHEN NOT is_available THEN 1 ELSE 0 END) AS booked_slots, "
        "MIN(date_slot) AS first_slot, "
        "MAX(date_slot) AS last_slot "
        "FROM appointments "
        "GROUP BY lawyer_name, specialization "
        "ORDER BY lawyer_name",
        {"now": datetime.now()},
    )


def list_lawyer_slots(lawyer_name: str) -> List[dict]:
    return fetch_all(
        "SELECT a.id, a.date_slot, a.specialization, a.lawyer_name, a.is_available, a.client_to_attend, "
        "u.first_name, u.last_name, u.email, u.mobile "
        "FROM appointments a "
        "LEFT JOIN users u ON a.client_to_attend = u.username "
        "WHERE a.lawyer_name = :l "
        "ORDER BY a.date_slot",
        {"l": normalize_lawyer(lawyer_name)},
    )


def list_all_appointments() -> List[dict]:
    return fetch_all(
        "SELECT a.id, a.date_slot, a.specialization, a.lawyer_name, a.is_available, a.client_to_attend, "
        "u.first_name, u.last_name, u.email, u.mobile "
        "FROM appointments a "
        "LEFT JOIN users u ON a.client_to_attend = u.username "
        "ORDER BY a.date_slot, a.lawyer_name"
    )


def add_lawyer_slots(
    admin_username: str,
    lawyer_name: str,
    specialization: str,
    slots: List[datetime],
) -> dict:
    lawyer = normalize_lawyer(lawyer_name)
    spec = normalize_specialization(specialization)
    if not lawyer:
        return _fail("Lawyer name cannot be empty.")
    if not spec:
        return _fail("Specialization cannot be empty.")
    if not slots:
        return _fail("Please select at least one date and time slot.")

    # Keep a single specialization per lawyer unless updated via update_lawyer_info
    existing_specs = fetch_all(
        "SELECT DISTINCT specialization FROM appointments WHERE lawyer_name = :l",
        {"l": lawyer},
    )
    if existing_specs and existing_specs[0]["specialization"] != spec:
        current_spec = pretty_spec(existing_specs[0]["specialization"])
        return _fail(
            f"{lawyer.title()} already exists under {current_spec}. "
            "Use 'Edit Lawyer Details' to change their specialization, or choose the matching one."
        )

    inserted = 0
    skipped = 0
    try:
        with get_engine().begin() as conn:
            for slot in slots:
                row = conn.execute(
                    text(
                        "INSERT INTO appointments (date_slot, specialization, lawyer_name, is_available, client_to_attend) "
                        "VALUES (:slot, :spec, :lawyer, TRUE, NULL) "
                        "ON CONFLICT (lawyer_name, date_slot) DO NOTHING "
                        "RETURNING id"
                    ),
                    {"slot": slot, "spec": spec, "lawyer": lawyer},
                ).fetchone()
                if row is not None:
                    inserted += 1
                else:
                    skipped += 1
            _log_action(
                conn,
                admin_username,
                "add_slots",
                lawyer,
                f"spec={spec}, added={inserted}, skipped_duplicates={skipped}",
            )
    except SQLAlchemyError as exc:
        return _fail(f"Database error: {exc.__class__.__name__}")

    if inserted == 0:
        return _fail(f"All {skipped} slot(s) already exist for {lawyer.title()}.")
    msg = f"Added {inserted} slot(s) for {lawyer.title()} ({pretty_spec(spec)})."
    if skipped:
        msg += f" {skipped} duplicate slot(s) were skipped."
    return _ok(msg)


def update_lawyer_info(
    admin_username: str,
    current_lawyer_name: str,
    new_lawyer_name: str,
    new_specialization: str,
) -> dict:
    old_lawyer = normalize_lawyer(current_lawyer_name)
    new_lawyer = normalize_lawyer(new_lawyer_name)
    new_spec = normalize_specialization(new_specialization)
    if not new_lawyer:
        return _fail("New lawyer name cannot be empty.")
    if not new_spec:
        return _fail("Specialization cannot be empty.")

    try:
        with get_engine().begin() as conn:
            res = conn.execute(
                text(
                    "UPDATE appointments "
                    "SET lawyer_name = :new_l, specialization = :new_s "
                    "WHERE lawyer_name = :old_l"
                ),
                {"new_l": new_lawyer, "new_s": new_spec, "old_l": old_lawyer},
            )
            if res.rowcount == 0:
                return _fail(f"Lawyer '{old_lawyer.title()}' has no slots to update.")
            _log_action(
                conn,
                admin_username,
                "edit_lawyer",
                old_lawyer,
                f"-> {new_lawyer} ({new_spec}), rows={res.rowcount}",
            )
    except IntegrityError:
        return _fail(
            f"Cannot rename to {new_lawyer.title()} because one or more slot timestamps already exist for that lawyer."
        )
    except SQLAlchemyError as exc:
        return _fail(f"Database error: {exc.__class__.__name__}")

    return _ok(
        f"Updated {old_lawyer.title()} -> {new_lawyer.title()} ({pretty_spec(new_spec)}) across {res.rowcount} slot(s)."
    )


def edit_slot_datetime(
    admin_username: str,
    lawyer_name: str,
    old_slot: datetime,
    new_slot: datetime,
    reason: str = "",
) -> dict:
    lawyer = normalize_lawyer(lawyer_name)
    if old_slot == new_slot:
        return _fail("New date & time is the same as the current one.")

    booked_user: Optional[str] = None
    spec = ""
    try:
        with get_engine().begin() as conn:
            row = conn.execute(
                text(
                    "SELECT id, specialization, is_available, client_to_attend "
                    "FROM appointments WHERE lawyer_name = :l AND date_slot = :old_s"
                ),
                {"l": lawyer, "old_s": old_slot},
            ).fetchone()
            if row is None:
                return _fail(f"Slot not found for {lawyer.title()} at {pretty_dt(old_slot)}.")
            spec, is_avail, booked_user = row[1], bool(row[2]), row[3]

            conn.execute(
                text("UPDATE appointments SET date_slot = :new_s WHERE id = :id"),
                {"new_s": new_slot, "id": row[0]},
            )
            _log_action(
                conn,
                admin_username,
                "edit_slot",
                f"{lawyer} @ {old_slot:%Y-%m-%d %H:%M}",
                f"-> {new_slot:%Y-%m-%d %H:%M}" + (f" ({reason.strip()})" if reason.strip() else ""),
            )
    except IntegrityError:
        return _fail(f"{lawyer.title()} already has a slot at {pretty_dt(new_slot)}.")
    except SQLAlchemyError as exc:
        return _fail(f"Database error: {exc.__class__.__name__}")

    email_note = ""
    if not is_avail and booked_user:
        intro = (
            "Your appointment time has been updated by the administration."
            + (f" Note: {reason.strip()}" if reason.strip() else "")
        )
        _sent, email_note = _notify_user(
            booked_user,
            "admin_rescheduled",
            [
                ("Lawyer", lawyer.title()),
                ("Specialization", pretty_spec(spec)),
                ("Previous Date & Time", pretty_dt(old_slot)),
                ("New Date & Time", pretty_dt(new_slot)),
            ],
            intro=intro,
        )
    return _ok(
        f"Updated slot for {lawyer.title()} from {pretty_dt(old_slot)} to {pretty_dt(new_slot)}.",
        email=email_note,
    )


def remove_slot(
    admin_username: str,
    lawyer_name: str,
    slot: datetime,
    reason: str = "Lawyer is unavailable due to an emergency.",
) -> dict:
    lawyer = normalize_lawyer(lawyer_name)
    booked_user: Optional[str] = None
    spec = ""
    is_avail = True
    try:
        with get_engine().begin() as conn:
            row = conn.execute(
                text(
                    "SELECT id, specialization, is_available, client_to_attend "
                    "FROM appointments WHERE lawyer_name = :l AND date_slot = :s"
                ),
                {"l": lawyer, "s": slot},
            ).fetchone()
            if row is None:
                return _fail(f"Slot not found for {lawyer.title()} at {pretty_dt(slot)}.")
            slot_id, spec, is_avail, booked_user = row[0], row[1], bool(row[2]), row[3]
            conn.execute(text("DELETE FROM appointments WHERE id = :id"), {"id": slot_id})
            _log_action(
                conn,
                admin_username,
                "remove_slot",
                f"{lawyer} @ {slot:%Y-%m-%d %H:%M}",
                f"booked_by={booked_user or 'none'}; reason={reason.strip()}",
            )
    except SQLAlchemyError as exc:
        return _fail(f"Database error: {exc.__class__.__name__}")

    email_note = ""
    if not is_avail and booked_user:
        _sent, email_note = _notify_user(
            booked_user,
            "emergency_cancelled",
            [
                ("Lawyer", lawyer.title()),
                ("Specialization", pretty_spec(spec)),
                ("Cancelled Date & Time", pretty_dt(slot)),
                ("Reason", (reason or "").strip() or "Lawyer unavailable due to an emergency."),
            ],
            intro=_emergency_intro(reason),
        )
    return _ok(f"Removed slot for {lawyer.title()} on {pretty_dt(slot)}.", email=email_note)


def remove_lawyer(
    admin_username: str,
    lawyer_name: str,
    reason: str = "Lawyer is unavailable due to an emergency.",
) -> dict:
    lawyer = normalize_lawyer(lawyer_name)
    try:
        with get_engine().begin() as conn:
            rows = conn.execute(
                text(
                    "SELECT date_slot, specialization, is_available, client_to_attend "
                    "FROM appointments WHERE lawyer_name = :l ORDER BY date_slot"
                ),
                {"l": lawyer},
            ).fetchall()
            if not rows:
                return _fail(f"No slots found for {lawyer.title()}.")
            conn.execute(text("DELETE FROM appointments WHERE lawyer_name = :l"), {"l": lawyer})
            booked_rows = [r for r in rows if not r[2] and r[3]]
            _log_action(
                conn,
                admin_username,
                "remove_lawyer",
                lawyer,
                f"deleted_slots={len(rows)}, affected_bookings={len(booked_rows)}; reason={reason.strip()}",
            )
    except SQLAlchemyError as exc:
        return _fail(f"Database error: {exc.__class__.__name__}")

    emails_sent = 0
    legacy_count = 0
    for dt_slot, spec, _avail, booked_user in booked_rows:
        sent, msg = _notify_user(
            booked_user,
            "emergency_cancelled",
            [
                ("Lawyer", lawyer.title()),
                ("Specialization", pretty_spec(spec)),
                ("Cancelled Date & Time", pretty_dt(dt_slot)),
                ("Reason", (reason or "").strip() or "Lawyer unavailable due to an emergency."),
            ],
            intro=_emergency_intro(reason),
        )
        if sent:
            emails_sent += 1
        elif "Legacy booking" in msg:
            legacy_count += 1

    email_summary = ""
    if booked_rows:
        email_summary = (
            f"Cancelled {len(booked_rows)} booked appointment(s); "
            f"sent {emails_sent} emergency notification email(s)."
        )
        if legacy_count:
            email_summary += f" ({legacy_count} legacy CSV booking(s) had no email address.)"
    return _ok(f"Removed {lawyer.title()} ({len(rows)} slot(s) deleted).", email=email_summary)


# ---------------------------------------------------------------- Admin Bookings Control
def admin_cancel_booking(
    admin_username: str,
    lawyer_name: str,
    slot: datetime,
    reason: str = "Lawyer is unavailable due to an emergency.",
) -> dict:
    lawyer = normalize_lawyer(lawyer_name)
    try:
        with get_engine().begin() as conn:
            row = conn.execute(
                text(
                    "SELECT id, specialization, client_to_attend "
                    "FROM appointments "
                    "WHERE lawyer_name = :l AND date_slot = :s AND is_available = FALSE"
                ),
                {"l": lawyer, "s": slot},
            ).fetchone()
            if row is None:
                return _fail(f"No booked appointment found for {lawyer.title()} on {pretty_dt(slot)}.")
            slot_id, spec, booked_user = row[0], row[1], row[2]
            conn.execute(
                text("UPDATE appointments SET is_available = TRUE, client_to_attend = NULL WHERE id = :id"),
                {"id": slot_id},
            )
            _log_action(
                conn,
                admin_username,
                "admin_cancel_booking",
                f"{lawyer} @ {slot:%Y-%m-%d %H:%M}",
                f"client={booked_user}; reason={reason.strip()}",
            )
    except SQLAlchemyError as exc:
        return _fail(f"Database error: {exc.__class__.__name__}")

    _sent, email_note = _notify_user(
        booked_user,
        "emergency_cancelled",
        [
            ("Lawyer", lawyer.title()),
            ("Specialization", pretty_spec(spec)),
            ("Cancelled Date & Time", pretty_dt(slot)),
            ("Reason", (reason or "").strip() or "Lawyer unavailable due to an emergency."),
        ],
        intro=_emergency_intro(reason),
    )
    return _ok(
        f"Cancelled booking for @{booked_user} with {lawyer.title()} on {pretty_dt(slot)} (slot is now free).",
        email=email_note,
    )


def admin_book_for_user(
    admin_username: str,
    target_username: str,
    lawyer_name: str,
    slot: datetime,
) -> dict:
    username = (target_username or "").strip().lower()
    user = get_user(username)
    if not user:
        return _fail(f"User '@{username}' was not found.")
    if not user.get("is_active", True):
        return _fail(f"User '@{username}' is currently deactivated.")

    lawyer = normalize_lawyer(lawyer_name)
    now = datetime.now()
    if slot <= now:
        return _fail("Cannot book a past date/time slot.")
    try:
        with get_engine().begin() as conn:
            row = conn.execute(
                text(
                    "UPDATE appointments "
                    "SET is_available = FALSE, client_to_attend = :u "
                    "WHERE lawyer_name = :l AND date_slot = :s AND is_available = TRUE AND date_slot > :now "
                    "RETURNING specialization"
                ),
                {"u": username, "l": lawyer, "s": slot, "now": now},
            ).fetchone()
            if row is None:
                return _fail(f"Slot for {lawyer.title()} on {pretty_dt(slot)} is not available.")
            spec = row[0]
            _log_action(
                conn,
                admin_username,
                "admin_book",
                f"{lawyer} @ {slot:%Y-%m-%d %H:%M}",
                f"booked_for={username}",
            )
    except SQLAlchemyError as exc:
        return _fail(f"Database error: {exc.__class__.__name__}")

    _sent, email_note = _notify_user(
        username,
        "booked",
        [
            ("Lawyer", lawyer.title()),
            ("Specialization", pretty_spec(spec)),
            ("Date & time", pretty_dt(slot)),
        ],
        intro="An appointment has been scheduled for you by the administration.",
    )
    return _ok(
        f"Booked {lawyer.title()} on {pretty_dt(slot)} for @{username}.",
        email=email_note,
    )


def admin_reschedule_booking(
    admin_username: str,
    current_lawyer: str,
    current_slot: datetime,
    new_lawyer: str,
    new_slot: datetime,
    reason: str = "",
) -> dict:
    old_l = normalize_lawyer(current_lawyer)
    new_l = normalize_lawyer(new_lawyer)
    now = datetime.now()
    if new_slot <= now:
        return _fail("Cannot move an appointment to a past date/time slot.")
    if old_l == new_l and current_slot == new_slot:
        return _fail("New appointment matches the existing slot.")

    try:
        with get_engine().begin() as conn:
            old = conn.execute(
                text(
                    "SELECT id, client_to_attend FROM appointments "
                    "WHERE lawyer_name = :l AND date_slot = :s AND is_available = FALSE"
                ),
                {"l": old_l, "s": current_slot},
            ).fetchone()
            if old is None:
                return _fail(f"Existing booking not found for {old_l.title()} on {pretty_dt(current_slot)}.")
            old_id, client_id = old[0], old[1]

            taken = conn.execute(
                text(
                    "UPDATE appointments SET is_available = FALSE, client_to_attend = :c "
                    "WHERE lawyer_name = :l AND date_slot = :s AND is_available = TRUE AND date_slot > :now "
                    "RETURNING id, specialization"
                ),
                {"c": client_id, "l": new_l, "s": new_slot, "now": now},
            ).fetchone()
            if taken is None:
                return _fail(f"Target slot for {new_l.title()} on {pretty_dt(new_slot)} is not available.")
            new_spec = taken[1]

            conn.execute(
                text("UPDATE appointments SET is_available = TRUE, client_to_attend = NULL WHERE id = :id"),
                {"id": old_id},
            )
            _log_action(
                conn,
                admin_username,
                "admin_reschedule",
                f"{client_id}",
                f"{old_l} @ {current_slot:%Y-%m-%d %H:%M} -> {new_l} @ {new_slot:%Y-%m-%d %H:%M}",
            )
    except SQLAlchemyError as exc:
        return _fail(f"Database error: {exc.__class__.__name__}")

    intro = (
        "Your appointment has been updated by the administration."
        + (f" Reason: {reason.strip()}" if reason.strip() else "")
    )
    _sent, email_note = _notify_user(
        client_id,
        "admin_rescheduled",
        [
            ("Previous appointment", f"{old_l.title()}, {pretty_dt(current_slot)}"),
            ("New appointment", f"{new_l.title()}, {pretty_dt(new_slot)}"),
            ("Specialization", pretty_spec(new_spec)),
        ],
        intro=intro,
    )
    return _ok(
        f"Moved @{client_id} from {old_l.title()} ({pretty_dt(current_slot)}) "
        f"to {new_l.title()} ({pretty_dt(new_slot)}).",
        email=email_note,
    )


# ---------------------------------------------------------------- Users Management
def list_users() -> List[dict]:
    return fetch_all(
        "SELECT u.id, u.username, u.first_name, u.last_name, u.cnic, u.mobile, u.email, "
        "u.role, u.is_active, u.created_at, "
        "COUNT(a.id) AS booked_count "
        "FROM users u "
        "LEFT JOIN appointments a ON a.client_to_attend = u.username AND a.is_available = FALSE "
        "GROUP BY u.id "
        "ORDER BY u.role DESC, u.username"
    )


def admin_create_user(
    admin_username: str,
    first_name: str,
    last_name: str,
    username: str,
    email: str,
    mobile: str,
    cnic: str,
    password: str,
    confirm_password: str,
    role: str = "user",
) -> Tuple[Optional[dict], List[str]]:
    user, errors = register_user(
        first_name, last_name, username, email, mobile, cnic, password, confirm_password, role=role
    )
    if errors or not user:
        return None, errors
    with get_engine().begin() as conn:
        _log_action(conn, admin_username, "create_user", user["username"], f"role={role}")
    return user, []


def admin_update_user(
    admin_username: str,
    target_username: str,
    first_name: str,
    last_name: str,
    email: str,
    mobile: str,
    cnic: str,
    role: str,
    is_active: bool,
) -> dict:
    target = (target_username or "").strip().lower()
    actor = (admin_username or "").strip().lower()
    if role not in ("user", "admin"):
        return _fail("Invalid role selected.")
    if target == actor and (role != "admin" or not is_active):
        return _fail("You cannot demote or deactivate your own logged-in admin account.")

    clean, errors = validate_profile_fields(first_name, last_name, email, mobile, cnic)
    if errors:
        return _fail(" ".join(errors))

    for col, label in (("email", "email"), ("cnic", "CNIC")):
        conflict = fetch_all(
            f"SELECT 1 AS x FROM users WHERE {col} = :v AND username <> :u",
            {"v": clean[col], "u": target},
        )
        if conflict:
            return _fail(f"This {label} is already registered to another user.")

    try:
        with get_engine().begin() as conn:
            res = conn.execute(
                text(
                    "UPDATE users SET first_name = :first_name, last_name = :last_name, "
                    "email = :email, mobile = :mobile, cnic = :cnic, role = :role, is_active = :active "
                    "WHERE username = :u"
                ),
                {**clean, "role": role, "active": bool(is_active), "u": target},
            )
            if res.rowcount == 0:
                return _fail(f"User '@{target}' not found.")
            _log_action(
                conn,
                admin_username,
                "edit_user",
                target,
                f"role={role}, active={is_active}",
            )
    except SQLAlchemyError as exc:
        return _fail(f"Database error: {exc.__class__.__name__}")

    return _ok(f"Updated user @{target}.")


def admin_reset_password(admin_username: str, target_username: str, new_password: str, confirm_password: str) -> dict:
    target = (target_username or "").strip().lower()
    errors = validate_password(new_password, confirm_password)
    if errors:
        return _fail(" ".join(errors))
    try:
        with get_engine().begin() as conn:
            res = conn.execute(
                text("UPDATE users SET password_hash = :ph WHERE username = :u"),
                {"ph": hash_password(new_password), "u": target},
            )
            if res.rowcount == 0:
                return _fail(f"User '@{target}' not found.")
            _log_action(conn, admin_username, "reset_password", target, "")
    except SQLAlchemyError as exc:
        return _fail(f"Database error: {exc.__class__.__name__}")
    return _ok(f"Password updated for @{target}.")


def admin_delete_user(
    admin_username: str,
    target_username: str,
    reason: str = "Account removed by administrator.",
) -> dict:
    target = (target_username or "").strip().lower()
    actor = (admin_username or "").strip().lower()
    if target == actor:
        return _fail("You cannot delete your own logged-in admin account.")

    user = get_user(target)
    if not user:
        return _fail(f"User '@{target}' not found.")

    try:
        with get_engine().begin() as conn:
            released = conn.execute(
                text(
                    "UPDATE appointments SET is_available = TRUE, client_to_attend = NULL "
                    "WHERE client_to_attend = :u AND is_available = FALSE "
                    "RETURNING lawyer_name, date_slot"
                ),
                {"u": target},
            ).fetchall()
            res = conn.execute(text("DELETE FROM users WHERE username = :u"), {"u": target})
            if res.rowcount == 0:
                return _fail(f"User '@{target}' not found.")
            _log_action(
                conn,
                admin_username,
                "delete_user",
                target,
                f"released_slots={len(released)}; reason={reason.strip()}",
            )
    except SQLAlchemyError as exc:
        return _fail(f"Database error: {exc.__class__.__name__}")

    return _ok(
        f"Deleted user @{target} and released {len(released)} booked appointment slot(s)."
    )
