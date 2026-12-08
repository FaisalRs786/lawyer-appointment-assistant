"""
Lawyer Appointment Management System - Streamlit UI
Register / log in, then chat with the AI assistant or use the forms.
"""

import streamlit as st
import pandas as pd
from datetime import datetime, time, timedelta

from lawyer_agent.auth import (
    authenticate_with_reason,
    is_admin,
    mask_email,
    register_user,
    seed_default_admin,
)
from lawyer_agent.chat_history import clear_history, load_history
from lawyer_agent.chat_service import chat_turn
from lawyer_agent.db import fetch_df, init_db
from lawyer_agent.notifications import email_configured, send_welcome_email
from lawyer_agent.services import admin_service as admin_svc
from lawyer_agent.services import appointment_service as svc


# ==================== PAGE CONFIG & STYLING ====================
st.set_page_config(
    page_title="Legal Assistant | Appointment Manager",
    page_icon="⚖️",
    layout="wide",
    initial_sidebar_state="expanded",
)

# Custom CSS for beautiful UI
st.markdown("""
<style>
    /* Main Theme Colors */
    :root {
        --primary-color: #1f4788;
        --secondary-color: #2e5c9a;
        --accent-color: #ff6b35;
        --success-color: #06a77d;
        --danger-color: #d62828;
        --light-bg: #f5f7fa;
        --text-color: #2c3e50;
    }
    
    /* Header Styling */
    .main-header {
        background: linear-gradient(135deg, #1f4788 0%, #2e5c9a 100%);
        color: white;
        padding: 2rem;
        border-radius: 10px;
        margin-bottom: 2rem;
        box-shadow: 0 4px 6px rgba(0, 0, 0, 0.1);
    }
    
    .main-header h1 {
        margin: 0;
        font-size: 2.5rem;
        font-weight: 700;
        display: flex;
        align-items: center;
        gap: 1rem;
    }
    
    .main-header p {
        margin: 0.5rem 0 0 0;
        font-size: 1rem;
        opacity: 0.9;
    }
    
    /* Card Styling */
    .info-card {
        background: white;
        padding: 1.5rem;
        border-radius: 8px;
        border-left: 4px solid #1f4788;
        box-shadow: 0 2px 8px rgba(0, 0, 0, 0.08);
        margin: 1rem 0;
    }
    
    .success-card {
        background: #f0fdf4;
        border-left-color: #06a77d;
    }
    
    .error-card {
        background: #fef2f2;
        border-left-color: #d62828;
    }
    
    .warning-card {
        background: #fffbeb;
        border-left-color: #ff6b35;
    }
    
    /* Button Styling */
    .stButton > button {
        background-color: #1f4788;
        color: white;
        border: none;
        border-radius: 6px;
        padding: 0.6rem 1.5rem;
        font-weight: 600;
        transition: all 0.3s ease;
        width: 100%;
    }
    
    .stButton > button:hover {
        background-color: #2e5c9a;
        box-shadow: 0 4px 12px rgba(31, 71, 136, 0.3);
    }
    
    /* Tab Styling */
    .stTabs [data-baseweb="tab-list"] {
        gap: 8px;
    }
    
    .stTabs [data-baseweb="tab"] {
        padding: 10px 24px;
        background-color: #f5f7fa;
        border-radius: 4px 4px 0 0;
    }
    
    .stTabs [aria-selected="true"] {
        background-color: #1f4788;
        color: white;
    }
    
    /* Input Styling */
    .stTextInput > div > div > input,
    .stSelectbox > div > div > select,
    .stDateInput > div > div > input,
    .stTimeInput > div > div > input {
        border-color: #ddd !important;
        border-radius: 6px !important;
        padding: 0.5rem !important;
    }
    
    /* Sidebar Styling */
    .css-1d391kg {
        background: linear-gradient(180deg, #f5f7fa 0%, #ffffff 100%);
    }
    
    /* Chat Messages */
    .chat-message {
        padding: 1rem;
        border-radius: 8px;
        margin-bottom: 1rem;
        line-height: 1.6;
    }
    
    .user-message {
        background-color: #1f4788;
        color: white;
        margin-left: 2rem;
    }
    
    .assistant-message {
        background-color: #f5f7fa;
        color: #2c3e50;
        margin-right: 2rem;
        border-left: 4px solid #1f4788;
    }
    
    /* Table Styling */
    .dataframe {
        border-collapse: collapse;
        width: 100%;
    }
    
    .dataframe th {
        background-color: #1f4788;
        color: white;
        padding: 1rem;
        text-align: left;
        font-weight: 600;
    }
    
    .dataframe td {
        padding: 0.75rem 1rem;
        border-bottom: 1px solid #eee;
    }
    
    .dataframe tr:hover {
        background-color: #f5f7fa;
    }
    
    /* Metric Styling */
    .metric-card {
        background: white;
        padding: 1.5rem;
        border-radius: 8px;
        text-align: center;
        box-shadow: 0 2px 8px rgba(0, 0, 0, 0.08);
    }
    
    .metric-value {
        font-size: 2.5rem;
        font-weight: 700;
        color: #1f4788;
    }
    
    .metric-label {
        font-size: 0.9rem;
        color: #666;
        margin-top: 0.5rem;
    }
    
    /* Responsive */
    @media (max-width: 768px) {
        .main-header h1 {
            font-size: 1.8rem;
        }
    }
</style>
""", unsafe_allow_html=True)



# ==================== SESSION / DATA HELPERS ====================

def initialize_session_state():
    if "user" not in st.session_state:
        st.session_state.user = None
    if "messages" not in st.session_state:
        st.session_state.messages = []


@st.cache_resource
def _setup_database():
    """Create tables and ensure the default admin account exists once per server start."""
    init_db()
    seed_default_admin()
    return True


def current_username() -> str:
    return st.session_state.user["username"]


def load_chat_into_session():
    """Fill the chat window with this user's saved history."""
    rows = load_history(current_username(), limit=100)
    st.session_state.messages = [{"role": r["role"], "content": r["content"]} for r in rows]


def load_appointments_data():
    """All slots. Other people's usernames are hidden: 'You' for yours, 'Booked' for others."""
    try:
        df = fetch_df(
            "SELECT date_slot, specialization, lawyer_name, is_available, client_to_attend "
            "FROM appointments ORDER BY date_slot, lawyer_name"
        )
        me = current_username()
        if is_admin(st.session_state.user):
            df["client_to_attend"] = df["client_to_attend"].fillna("")
        else:
            df["client_to_attend"] = df["client_to_attend"].fillna("").map(
                lambda v: "" if v == "" else ("You" if v == me else "Booked")
            )
        return df
    except Exception as e:
        st.error(
            f"Could not load data from the database: {e}. "
            "Is PostgreSQL running and DATABASE_URL correct?"
        )
        return None


def get_available_lawyers():
    df = load_appointments_data()
    if df is not None:
        return [n.title() for n in sorted(df["lawyer_name"].unique()) if pd.notna(n)]
    return []


def get_specializations():
    df = load_appointments_data()
    if df is not None:
        return [s.replace("_", " ").title() for s in sorted(df["specialization"].unique()) if pd.notna(s)]
    return []


def show_result(result: dict):
    """Show the outcome of a book / cancel / reschedule action."""
    if result["success"]:
        st.success(f"✅ {result['message']}")
        if result.get("email"):
            st.info(f"📧 {result['email']}")
    else:
        st.error(f"❌ {result['message']}")


def _show_flash(page_key: str):
    """Display and clear a pending success banner saved across st.rerun()."""
    flash = st.session_state.pop(f"flash_{page_key}", None)
    if flash:
        show_result(flash)


def _handle_action_result(page_key: str, result: dict):
    """Refresh dropdowns immediately on success while preserving the confirmation banner."""
    if result["success"]:
        st.session_state[f"flash_{page_key}"] = result
        st.rerun()
    show_result(result)


def _slot_label(row: dict) -> str:
    return (f"{row['date_slot']:%a %d %b %Y, %H:%M}  -  {row['lawyer_name'].title()} "
            f"({svc.pretty_spec(row['specialization'])})")


# ==================== LOGIN / REGISTER ====================

def auth_page():
    _, centre, _ = st.columns([1, 2, 1])
    with centre:
        login_tab, register_tab = st.tabs(["🔑 Login", "📝 Register"])

        with login_tab:
            with st.form("login_form"):
                username = st.text_input("Username")
                password = st.text_input("Password", type="password")
                submitted = st.form_submit_button("Login", use_container_width=True)
            if submitted:
                user, err = authenticate_with_reason(username, password)
                if user:
                    st.session_state.user = user
                    load_chat_into_session()
                    st.rerun()
                else:
                    st.error(err)

        with register_tab:
            with st.form("register_form"):
                c1, c2 = st.columns(2)
                first_name = c1.text_input("First name")
                last_name = c2.text_input("Last name")
                username = st.text_input("Username", help="3-30 characters: letters, numbers, underscore")
                email = st.text_input("Email", help="Appointment confirmations are sent here")
                c3, c4 = st.columns(2)
                mobile = c3.text_input("Mobile number", placeholder="03001234567")
                cnic = c4.text_input("CNIC", placeholder="35202-1234567-1")
                password = st.text_input("Password", type="password", help="At least 8 characters, letters and numbers")
                confirm = st.text_input("Confirm password", type="password")
                submitted = st.form_submit_button("Create account", use_container_width=True)
            if submitted:
                user, errors = register_user(
                    first_name, last_name, username, email, mobile, cnic, password, confirm
                )
                if errors:
                    for err in errors:
                        st.error(err)
                else:
                    if email_configured():
                        send_welcome_email(user)
                    st.session_state.user = user
                    load_chat_into_session()
                    st.rerun()


# ==================== MAIN APP ====================

def main():
    initialize_session_state()

    try:
        _setup_database()
    except Exception as e:
        st.error(f"Cannot connect to the database: {e}")
        st.info("Check that PostgreSQL is running and DATABASE_URL in your .env file is correct.")
        st.stop()

    user = st.session_state.user
    if user is None:
        st.markdown("""
        <div class="main-header">
            <h1>⚖️ Legal Assistant - Appointment Manager</h1>
            <p>Manage your lawyer appointments efficiently with AI-powered assistance</p>
        </div>
        """, unsafe_allow_html=True)
        auth_page()
        return

    admin_user = is_admin(user)
    if admin_user:
        st.markdown("""
        <div class="main-header">
            <h1>⚖️ Legal Assistant - Admin Portal</h1>
            <p>Control lawyers, schedules, user accounts, and system-wide appointments</p>
        </div>
        """, unsafe_allow_html=True)
    else:
        st.markdown("""
        <div class="main-header">
            <h1>⚖️ Legal Assistant - Appointment Manager</h1>
            <p>Manage your lawyer appointments efficiently with AI-powered assistance</p>
        </div>
        """, unsafe_allow_html=True)

    with st.sidebar:
        role_badge = " · **Admin**" if admin_user else ""
        st.markdown(f"### 👤 {user['first_name']} {user['last_name']}")
        st.caption(f"@{user['username']}  ·  {mask_email(user['email'])}{role_badge}")
        if st.button("🚪 Logout", use_container_width=True):
            st.session_state.user = None
            st.session_state.messages = []
            st.rerun()
        st.divider()

        if admin_user:
            nav_options = [
                "📊 Dashboard",
                "🛠️ Admin: Lawyers & Slots",
                "👥 Admin: Users",
                "📋 Admin: All Bookings",
                "💬 Chat Assistant",
            ]
            st.markdown("### 🛡️ Admin Portal")
            app_mode = st.radio(
                "Select Mode:",
                nav_options,
                key="admin_nav",
                label_visibility="collapsed",
            )
        else:
            nav_options = [
                "💬 Chat Assistant",
                "🗓️ My Appointments",
                "📅 View Available Slots",
                "✍️ Book Appointment",
                "❌ Cancel Appointment",
                "🔄 Reschedule Appointment",
            ]
            st.markdown("### 🎯 Navigation")
            app_mode = st.radio(
                "Select Mode:",
                nav_options,
                key="user_nav",
                label_visibility="collapsed",
            )

        if not email_configured():
            st.warning("📧 Email is not configured, so confirmation emails won't be sent. "
                       "See the README (SMTP settings).")

    if app_mode == "💬 Chat Assistant":
        chat_interface()
    elif app_mode == "🗓️ My Appointments" and not admin_user:
        my_appointments_page()
    elif app_mode == "📅 View Available Slots" and not admin_user:
        view_appointments()
    elif app_mode == "✍️ Book Appointment" and not admin_user:
        book_appointment_page()
    elif app_mode == "❌ Cancel Appointment" and not admin_user:
        cancel_appointment_page()
    elif app_mode == "🔄 Reschedule Appointment" and not admin_user:
        reschedule_appointment_page()
    elif app_mode == "📊 Dashboard" and admin_user:
        dashboard()
    elif app_mode == "🛠️ Admin: Lawyers & Slots" and admin_user:
        admin_lawyers_page()
    elif app_mode == "👥 Admin: Users" and admin_user:
        admin_users_page()
    elif app_mode == "📋 Admin: All Bookings" and admin_user:
        admin_bookings_page()


# ==================== CHAT INTERFACE ====================

def chat_interface():
    user = st.session_state.user
    st.markdown("### 💬 Chat with your AI Assistant")
    if is_admin(user):
        st.info(
            f"🛡️ Hi **{user['first_name']}**! You're in the **Admin Portal** chat.\n"
            "- Ask about available lawyers, specializations, or open slots (e.g., `'Show available slots for criminal law'`)\n"
            "- Use the **Admin** pages in the sidebar to add/edit/remove lawyers, slots, users, or cancel bookings."
        )
    else:
        st.info(
            f"👋 Hi **{user['first_name']}**! I already know who you are, so just tell me what you need:\n"
            "- 'Show available slots for criminal law'\n"
            "- 'Book me with faisal rehman on 8/13/2026 9:00'\n"
            "- 'What appointments do I have?'\n"
            "- 'Cancel my appointment on 8/13/2026 9:00'\n"
            "- 'Move my 8/13/2026 9:00 appointment to 8/20/2026 9:00'"
        )

    chat_container = st.container(height=420, border=True)
    with chat_container:
        if not st.session_state.messages:
            st.caption("No messages yet. Say hello! Your conversations are saved to your account.")
        for msg in st.session_state.messages:
            avatar = "👤" if msg["role"] == "user" else "⚖️"
            with st.chat_message(msg["role"], avatar=avatar):
                st.markdown(msg["content"])

    col1, col2 = st.columns([5, 1])
    with col1:
        user_input = st.chat_input("Type your request here...", key="chat_input")
    with col2:
        clear_btn = st.button("🗑️ Clear history", use_container_width=True)

    if clear_btn:
        clear_history(user["username"])
        st.session_state.messages = []
        st.rerun()

    if user_input:
        st.session_state.messages.append({"role": "user", "content": user_input})
        try:
            with st.spinner("🤖 Assistant is thinking..."):
                reply = chat_turn(user, user_input)
        except Exception as e:
            st.session_state.messages.pop()
            st.error(f"❌ Error: {e}")
            return
        st.session_state.messages.append({"role": "assistant", "content": reply})
        st.rerun()


# ==================== MY APPOINTMENTS ====================

def my_appointments_page():
    st.markdown("### 🗓️ My Appointments")
    rows = svc.my_appointments(current_username())
    if not rows:
        st.info("You have no appointments yet. Use **Book Appointment** or ask the chat assistant.")
        return
    st.metric("Total appointments", len(rows))
    st.dataframe(
        pd.DataFrame([
            {
                "Date & Time": r["date_slot"].strftime("%a %d %b %Y, %H:%M"),
                "Lawyer": r["lawyer_name"].title(),
                "Specialization": svc.pretty_spec(r["specialization"]),
            }
            for r in rows
        ]),
        use_container_width=True, hide_index=True,
    )



# ==================== VIEW APPOINTMENTS ====================

def view_appointments():
    st.markdown("### 📅 View Available Appointments")

    try:
        available_df = fetch_df(
            "SELECT date_slot, specialization, lawyer_name "
            "FROM appointments WHERE is_available = TRUE AND date_slot > :now "
            "ORDER BY date_slot, lawyer_name",
            params={"now": datetime.now()},
        )
    except Exception as e:
        st.error(
            f"Could not load data from the database: {e}. "
            "Is PostgreSQL running and DATABASE_URL correct?"
        )
        return

    spec_options = [
        s.replace("_", " ").title()
        for s in sorted(available_df["specialization"].unique())
        if pd.notna(s)
    ]
    lawyer_options = [
        n.title() for n in sorted(available_df["lawyer_name"].unique()) if pd.notna(n)
    ]

    col1, col2, col3 = st.columns(3)

    with col1:
        specialization = st.selectbox(
            "Filter by Specialization",
            ["All"] + spec_options,
            key="view_spec"
        )

    with col2:
        lawyer = st.selectbox(
            "Filter by Lawyer",
            ["All"] + lawyer_options,
            key="view_lawyer"
        )

    with col3:
        date = st.date_input("Filter by Date (Optional)", value=None, key="view_date")

    available = available_df.copy()

    if specialization != "All":
        available = available[available["specialization"].str.lower() == specialization.lower().replace(" ", "_")]

    if lawyer != "All":
        available = available[available["lawyer_name"].str.lower().str.contains(lawyer.lower(), regex=False)]

    if date is not None:
        available["date_only"] = pd.to_datetime(available["date_slot"]).dt.date
        available = available[available["date_only"] == date]

    st.metric("Available Slots", len(available))

    st.markdown("#### ✅ Available Slots")
    if len(available) > 0:
        display_df = pd.DataFrame({
            "Date & Time": pd.to_datetime(available["date_slot"]).dt.strftime("%a %d %b %Y, %H:%M"),
            "Specialization": available["specialization"].map(svc.pretty_spec),
            "Lawyer Name": available["lawyer_name"].str.title(),
        })
        st.dataframe(display_df, use_container_width=True, hide_index=True)
    else:
        st.warning("No available slots match your criteria.")




# ==================== BOOK APPOINTMENT ====================

def _pick_slot(key: str, lawyer: str):
    """Date + time pickers that only offer upcoming days / times that are really free."""
    days = svc.available_days(lawyer)
    if not days:
        st.warning("This lawyer has no upcoming free slots right now.")
        return None
    day = st.selectbox("Date", days, format_func=lambda d: d.strftime("%a, %d %b %Y"),
                       key=f"{key}_day_{lawyer}")
    times = svc.free_times(lawyer, day)
    if not times:
        st.warning("No free times on this date.")
        return None
    return st.selectbox("Time", times, format_func=lambda t: t.strftime("%H:%M"),
                        key=f"{key}_time_{lawyer}_{day}")


def book_appointment_page():
    st.markdown("### ✍️ Book New Appointment")
    st.caption("Your account is used automatically. No client ID needed.")
    _show_flash("book")

    specs = svc.list_specializations()
    if not specs:
        st.warning("No appointment data found. Run `python scripts/import_csv.py` first.")
        return

    col1, col2 = st.columns(2)
    with col1:
        spec = st.selectbox("Specialization", specs, format_func=svc.pretty_spec, key="book_spec")
    with col2:
        lawyer = st.selectbox("Lawyer", svc.list_lawyers(spec), format_func=str.title,
                              key=f"book_lawyer_{spec}")

    slot = _pick_slot("book", lawyer)
    if slot is not None and st.button("📅 Book Appointment", use_container_width=True, type="primary"):
        with st.spinner("Booking..."):
            result = svc.book_slot(current_username(), lawyer, slot)
        _handle_action_result("book", result)


# ==================== CANCEL APPOINTMENT ====================

def cancel_appointment_page():
    st.markdown("### ❌ Cancel Appointment")
    _show_flash("cancel")
    rows = svc.my_appointments(current_username())
    if not rows:
        st.info("You have no appointments to cancel.")
        return

    chosen = st.selectbox("Choose the appointment to cancel", rows, format_func=_slot_label,
                          key="cancel_choice")
    st.warning("This will free the slot and send you a cancellation email.")
    if st.button("🗑️ Cancel this appointment", use_container_width=True):
        with st.spinner("Cancelling..."):
            result = svc.cancel_slot(current_username(), chosen["date_slot"], chosen["lawyer_name"])
        _handle_action_result("cancel", result)


# ==================== RESCHEDULE APPOINTMENT ====================

def reschedule_appointment_page():
    st.markdown("### 🔄 Reschedule Appointment")
    _show_flash("resched")
    rows = svc.my_appointments(current_username())
    if not rows:
        st.info("You have no appointments to reschedule.")
        return

    st.subheader("Current appointment")
    current = st.selectbox("Choose the appointment to move", rows, format_func=_slot_label,
                           key="resched_current")

    st.divider()
    st.subheader("New appointment")
    lawyers = svc.list_lawyers(current["specialization"])
    default = lawyers.index(current["lawyer_name"]) if current["lawyer_name"] in lawyers else 0
    lawyer = st.selectbox("Lawyer", lawyers, index=default, format_func=str.title,
                          key=f"resched_lawyer_{current['lawyer_name']}_{current['date_slot']}")

    new_slot = _pick_slot("resched", lawyer)
    if new_slot is not None and st.button("✅ Reschedule Appointment", use_container_width=True, type="primary"):
        with st.spinner("Rescheduling..."):
            result = svc.reschedule_slot(
                current_username(), current["date_slot"], new_slot, lawyer, current["lawyer_name"]
            )
        _handle_action_result("resched", result)


# ==================== DASHBOARD ====================

def dashboard():
    st.markdown("### 📊 Appointment Dashboard")
    
    df = load_appointments_data()
    
    if df is not None:
        col1, col2, col3, col4 = st.columns(4)
        
        total_slots = len(df)
        available_slots = len(df[df["is_available"] == True])
        booked_slots = len(df[df["is_available"] == False])
        occupancy_rate = (booked_slots / total_slots * 100) if total_slots > 0 else 0
        
        with col1:
            st.markdown(f"""
            <div class="metric-card">
                <div class="metric-value">{total_slots}</div>
                <div class="metric-label">Total Slots</div>
            </div>
            """, unsafe_allow_html=True)
        
        with col2:
            st.markdown(f"""
            <div class="metric-card">
                <div class="metric-value">{available_slots}</div>
                <div class="metric-label">Available</div>
            </div>
            """, unsafe_allow_html=True)
        
        with col3:
            st.markdown(f"""
            <div class="metric-card">
                <div class="metric-value">{booked_slots}</div>
                <div class="metric-label">Booked</div>
            </div>
            """, unsafe_allow_html=True)
        
        with col4:
            st.markdown(f"""
            <div class="metric-card">
                <div class="metric-value">{occupancy_rate:.1f}%</div>
                <div class="metric-label">Occupancy Rate</div>
            </div>
            """, unsafe_allow_html=True)
        
        st.divider()
        
        # Lawyer statistics
        st.markdown("#### 👨‍⚖️ Lawyer Statistics")
        lawyer_stats = df.groupby("lawyer_name").agg({
            "is_available": lambda x: (x == False).sum(),
            "date_slot": "count"
        }).rename(columns={"is_available": "Booked", "date_slot": "Total"})
        lawyer_stats["Available"] = lawyer_stats["Total"] - lawyer_stats["Booked"]
        lawyer_stats["Utilization %"] = (lawyer_stats["Booked"] / lawyer_stats["Total"] * 100).round(1)
        
        st.dataframe(lawyer_stats, use_container_width=True)
        
        st.divider()
        
        # Specialization statistics
        st.markdown("#### 📋 Specialization Statistics")
        spec_stats = df.groupby("specialization").agg({
            "is_available": lambda x: (x == False).sum(),
            "date_slot": "count"
        }).rename(columns={"is_available": "Booked", "date_slot": "Total"})
        spec_stats["Available"] = spec_stats["Total"] - spec_stats["Booked"]
        spec_stats["Utilization %"] = (spec_stats["Booked"] / spec_stats["Total"] * 100).round(1)
        
        st.dataframe(spec_stats, use_container_width=True)
        
        st.divider()
        
        # Recent appointments
        st.markdown("#### 📅 Recent Bookings")
        recent = df[df["is_available"] == False].sort_values("date_slot", ascending=False).head(10)
        
        if len(recent) > 0:
            st.dataframe(
                recent[["date_slot", "specialization", "lawyer_name", "client_to_attend"]].rename(columns={
                    "date_slot": "Date & Time",
                    "specialization": "Specialization",
                    "lawyer_name": "Lawyer",
                    "client_to_attend": "Booked By"
                }),
                use_container_width=True,
                hide_index=True
            )
        else:
            st.info("No bookings yet.")


# ==================== ADMIN HELPERS & PAGES ====================

def _format_booking_owner(row: dict) -> str:
    if row.get("is_available"):
        return "Available"
    client = row.get("client_to_attend") or ""
    if row.get("first_name"):
        return f"@{client} ({row['first_name']} {row['last_name']})"
    return f"Legacy ID: {client}"


def _parse_time_list(raw: str) -> list:
    times = []
    for part in (raw or "").split(","):
        token = part.strip()
        if not token:
            continue
        parsed = datetime.strptime(token, "%H:%M").time()
        if parsed not in times:
            times.append(parsed)
    return times


def admin_lawyers_page():
    st.markdown("### 🛠️ Admin: Manage Lawyers & Slots")
    _show_flash("admin_lawyers")

    lawyers_summary = admin_svc.list_lawyers_summary()
    if lawyers_summary:
        st.dataframe(
            pd.DataFrame([
                {
                    "Lawyer": r["lawyer_name"].title(),
                    "Specialization": svc.pretty_spec(r["specialization"]),
                    "Total Slots": r["total_slots"],
                    "Available": r["available_slots"],
                    "Booked": r["booked_slots"],
                    "Schedule Range": f"{r['first_slot']:%d %b %Y} - {r['last_slot']:%d %b %Y}",
                }
                for r in lawyers_summary
            ]),
            use_container_width=True,
            hide_index=True,
        )
    else:
        st.info("No lawyers or slots in the database yet.")

    tab_add, tab_edit_lawyer, tab_manage_slots, tab_remove_lawyer = st.tabs([
        "➕ Add Lawyer / Slots",
        "✏️ Edit Lawyer Details",
        "🕒 Edit / Remove Slots",
        "🗑️ Remove Lawyer",
    ])

    existing_lawyers = [r["lawyer_name"] for r in lawyers_summary]
    existing_specs = sorted({r["specialization"] for r in lawyers_summary})

    with tab_add:
        mode = st.radio(
            "Target",
            ["Existing Lawyer", "New Lawyer"],
            horizontal=True,
            key="admin_add_mode",
        )
        if mode == "Existing Lawyer" and existing_lawyers:
            chosen_lawyer = st.selectbox(
                "Select Lawyer", existing_lawyers, format_func=str.title, key="admin_add_existing_l"
            )
            chosen_spec = next(
                r["specialization"] for r in lawyers_summary if r["lawyer_name"] == chosen_lawyer
            )
            st.caption(f"Specialization: **{svc.pretty_spec(chosen_spec)}**")
        else:
            if mode == "Existing Lawyer":
                st.info("No existing lawyers yet; adding a new lawyer.")
            c1, c2 = st.columns(2)
            chosen_lawyer = c1.text_input("New Lawyer Name", placeholder="e.g. Ayesha Khan", key="admin_new_l_name")
            spec_choice = c2.selectbox(
                "Specialization",
                [svc.pretty_spec(s) for s in existing_specs] + ["+ Custom Specialization"],
                key="admin_new_l_spec_choice",
            )
            if spec_choice == "+ Custom Specialization":
                chosen_spec = st.text_input("Custom Specialization", placeholder="e.g. Corporate Law", key="admin_new_l_spec_custom")
            else:
                chosen_spec = spec_choice

        schedule_mode = st.radio(
            "Slot Input Mode",
            ["Single Slot", "Batch Generate Date Range"],
            horizontal=True,
            key="admin_sched_mode",
        )
        if schedule_mode == "Single Slot":
            c1, c2 = st.columns(2)
            d_val = c1.date_input("Date", key="admin_single_d")
            t_val = c2.time_input("Time", value=time(9, 0), step=1800, key="admin_single_t")
            if st.button("➕ Add Slot", type="primary", use_container_width=True, key="admin_btn_add_single"):
                res = admin_svc.add_lawyer_slots(
                    current_username(), chosen_lawyer, chosen_spec, [datetime.combine(d_val, t_val)]
                )
                _handle_action_result("admin_lawyers", res)
        else:
            c1, c2 = st.columns(2)
            start_d = c1.date_input("Start Date", key="admin_batch_start")
            end_d = c2.date_input("End Date", value=start_d + timedelta(days=6), key="admin_batch_end")
            times_raw = st.text_input(
                "Daily Times (24h HH:MM, comma-separated)",
                value="09:00, 11:00, 14:00",
                key="admin_batch_times",
            )
            skip_weekends = st.checkbox("Skip Saturdays & Sundays", value=False, key="admin_batch_skip_wknd")
            if st.button("➕ Generate & Add Slots", type="primary", use_container_width=True, key="admin_btn_add_batch"):
                if end_d < start_d:
                    st.error("❌ End Date must be on or after Start Date.")
                else:
                    try:
                        parsed_times = _parse_time_list(times_raw)
                    except ValueError:
                        st.error("❌ Invalid time format. Use comma-separated 24-hour HH:MM values, e.g. 09:00, 14:30.")
                        parsed_times = []
                    if parsed_times:
                        generated = []
                        cur = start_d
                        while cur <= end_d:
                            if not (skip_weekends and cur.weekday() >= 5):
                                for t in parsed_times:
                                    generated.append(datetime.combine(cur, t))
                            cur += timedelta(days=1)
                        res = admin_svc.add_lawyer_slots(
                            current_username(), chosen_lawyer, chosen_spec, generated
                        )
                        _handle_action_result("admin_lawyers", res)

    with tab_edit_lawyer:
        if not existing_lawyers:
            st.info("No lawyers to edit.")
        else:
            target_l = st.selectbox(
                "Choose Lawyer to Edit", existing_lawyers, format_func=str.title, key="admin_edit_l_sel"
            )
            cur_spec = next(
                r["specialization"] for r in lawyers_summary if r["lawyer_name"] == target_l
            )
            with st.form("admin_edit_lawyer_form"):
                new_l_name = st.text_input("Lawyer Name", value=target_l.title())
                new_l_spec = st.text_input("Specialization", value=svc.pretty_spec(cur_spec))
                submitted = st.form_submit_button("💾 Save Lawyer Details", use_container_width=True)
            if submitted:
                res = admin_svc.update_lawyer_info(
                    current_username(), target_l, new_l_name, new_l_spec
                )
                _handle_action_result("admin_lawyers", res)

    with tab_manage_slots:
        if not existing_lawyers:
            st.info("No lawyers available.")
        else:
            slot_lawyer = st.selectbox(
                "Lawyer", existing_lawyers, format_func=str.title, key="admin_slot_l_sel"
            )
            slots = admin_svc.list_lawyer_slots(slot_lawyer)
            if not slots:
                st.info("This lawyer has no slots.")
            else:
                st.dataframe(
                    pd.DataFrame([
                        {
                            "Date & Time": r["date_slot"].strftime("%a %d %b %Y, %H:%M"),
                            "Status": "Available" if r["is_available"] else "Booked",
                            "Booked By": _format_booking_owner(r),
                            "Email": r.get("email") or "-",
                        }
                        for r in slots
                    ]),
                    use_container_width=True,
                    hide_index=True,
                )

                chosen_slot_row = st.selectbox(
                    "Select Slot",
                    slots,
                    format_func=lambda r: (
                        f"{r['date_slot']:%a %d %b %Y, %H:%M} — "
                        f"{'Available' if r['is_available'] else _format_booking_owner(r)}"
                    ),
                    key=f"admin_chosen_slot_{slot_lawyer}",
                )

                c_edit, c_del = st.columns(2)
                with c_edit:
                    st.markdown("##### 🕒 Change Slot Date / Time")
                    new_d = st.date_input(
                        "New Date", value=chosen_slot_row["date_slot"].date(), key="admin_edit_slot_d"
                    )
                    new_t = st.time_input(
                        "New Time", value=chosen_slot_row["date_slot"].time(), step=1800, key="admin_edit_slot_t"
                    )
                    edit_reason = st.text_input(
                        "Notification Note (if booked)",
                        placeholder="e.g. Schedule adjusted by clinic",
                        key="admin_edit_slot_reason",
                    )
                    if st.button("💾 Update Slot Time", use_container_width=True, key="admin_btn_edit_slot"):
                        res = admin_svc.edit_slot_datetime(
                            current_username(),
                            slot_lawyer,
                            chosen_slot_row["date_slot"],
                            datetime.combine(new_d, new_t),
                            edit_reason,
                        )
                        _handle_action_result("admin_lawyers", res)

                with c_del:
                    st.markdown("##### 🚨 Remove Slot (Emergency Cancel)")
                    if not chosen_slot_row["is_available"]:
                        st.warning(
                            f"⚠️ This slot is booked by **{_format_booking_owner(chosen_slot_row)}**. "
                            "Removing it will cancel their appointment and email them."
                        )
                    del_reason = st.text_input(
                        "Cancellation Reason",
                        value="Lawyer is unavailable due to an emergency.",
                        key="admin_del_slot_reason",
                    )
                    if st.button("🗑️ Remove Selected Slot", use_container_width=True, key="admin_btn_del_slot"):
                        res = admin_svc.remove_slot(
                            current_username(),
                            slot_lawyer,
                            chosen_slot_row["date_slot"],
                            del_reason,
                        )
                        _handle_action_result("admin_lawyers", res)

    with tab_remove_lawyer:
        if not existing_lawyers:
            st.info("No lawyers to remove.")
        else:
            rem_l = st.selectbox(
                "Lawyer to Remove", existing_lawyers, format_func=str.title, key="admin_rem_l_sel"
            )
            summary = next(r for r in lawyers_summary if r["lawyer_name"] == rem_l)
            st.warning(
                f"This will delete all **{summary['total_slots']}** slot(s) for **{rem_l.title()}**, "
                f"including **{summary['booked_slots']}** booked appointment(s), and send emergency "
                "cancellation emails to affected registered users."
            )
            rem_reason = st.text_input(
                "Emergency / Removal Reason",
                value="Lawyer is unavailable due to an emergency.",
                key="admin_rem_l_reason",
            )
            confirm_rem = st.checkbox(
                f"I confirm deleting {rem_l.title()} and cancelling all their bookings.",
                key="admin_rem_l_confirm",
            )
            if st.button("🗑️ Delete Lawyer & Notify Users", use_container_width=True, key="admin_btn_rem_l"):
                if not confirm_rem:
                    st.error("Please tick the confirmation checkbox first.")
                else:
                    res = admin_svc.remove_lawyer(current_username(), rem_l, rem_reason)
                    _handle_action_result("admin_lawyers", res)


def admin_users_page():
    st.markdown("### 👥 Admin: Manage Users")
    _show_flash("admin_users")

    users = admin_svc.list_users()
    search = st.text_input("Search users (username, name, email)", key="admin_user_search").strip().lower()
    filtered = [
        u for u in users
        if not search or search in f"{u['username']} {u['first_name']} {u['last_name']} {u['email']}".lower()
    ]

    if filtered:
        st.dataframe(
            pd.DataFrame([
                {
                    "Username": u["username"],
                    "Name": f"{u['first_name']} {u['last_name']}",
                    "Email": u["email"],
                    "Mobile": u["mobile"],
                    "CNIC": u["cnic"],
                    "Role": u["role"],
                    "Active": "Yes" if u["is_active"] else "No",
                    "Booked Slots": u["booked_count"],
                }
                for u in filtered
            ]),
            use_container_width=True,
            hide_index=True,
        )
    else:
        st.info("No matching users found.")

    tab_edit, tab_create, tab_delete = st.tabs([
        "✏️ Edit User / Reset Password",
        "➕ Create User / Admin",
        "🗑️ Delete User",
    ])

    with tab_edit:
        if not users:
            st.info("No users found.")
        else:
            target_u = st.selectbox(
                "Select User",
                users,
                format_func=lambda u: f"@{u['username']} — {u['first_name']} {u['last_name']} ({u['role']})",
                key="admin_edit_u_sel",
            )
            with st.form(f"admin_edit_u_form_{target_u['username']}"):
                c1, c2 = st.columns(2)
                fn = c1.text_input("First Name", value=target_u["first_name"])
                ln = c2.text_input("Last Name", value=target_u["last_name"])
                em = st.text_input("Email", value=target_u["email"])
                c3, c4 = st.columns(2)
                mob = c3.text_input("Mobile", value=target_u["mobile"])
                cnic = c4.text_input("CNIC", value=target_u["cnic"])
                c5, c6 = st.columns(2)
                role = c5.selectbox("Role", ["user", "admin"], index=0 if target_u["role"] == "user" else 1)
                active = c6.checkbox("Account Active", value=bool(target_u["is_active"]))
                save_u = st.form_submit_button("💾 Save User Changes", use_container_width=True)
            if save_u:
                res = admin_svc.admin_update_user(
                    current_username(), target_u["username"], fn, ln, em, mob, cnic, role, active
                )
                _handle_action_result("admin_users", res)

            st.divider()
            with st.form(f"admin_reset_pw_form_{target_u['username']}"):
                st.markdown(f"**Reset Password for @{target_u['username']}**")
                c1, c2 = st.columns(2)
                pw1 = c1.text_input("New Password", type="password")
                pw2 = c2.text_input("Confirm Password", type="password")
                reset_btn = st.form_submit_button("🔑 Update Password", use_container_width=True)
            if reset_btn:
                res = admin_svc.admin_reset_password(current_username(), target_u["username"], pw1, pw2)
                _handle_action_result("admin_users", res)

    with tab_create:
        with st.form("admin_create_user_form"):
            c1, c2 = st.columns(2)
            fn = c1.text_input("First Name")
            ln = c2.text_input("Last Name")
            c3, c4 = st.columns(2)
            uname = c3.text_input("Username")
            role = c4.selectbox("Role", ["user", "admin"])
            em = st.text_input("Email")
            c5, c6 = st.columns(2)
            mob = c5.text_input("Mobile", placeholder="03001234567")
            cnic = c6.text_input("CNIC", placeholder="35202-1234567-1")
            c7, c8 = st.columns(2)
            pw1 = c7.text_input("Password", type="password")
            pw2 = c8.text_input("Confirm Password", type="password")
            create_btn = st.form_submit_button("➕ Create Account", use_container_width=True)
        if create_btn:
            created, errs = admin_svc.admin_create_user(
                current_username(), fn, ln, uname, em, mob, cnic, pw1, pw2, role=role
            )
            if errs:
                for err in errs:
                    st.error(err)
            else:
                _handle_action_result(
                    "admin_users",
                    {"success": True, "message": f"Created @{created['username']} ({created['role']}).", "email": ""},
                )

    with tab_delete:
        deletable = [u for u in users if u["username"] != current_username()]
        if not deletable:
            st.info("No other users available to delete.")
        else:
            del_u = st.selectbox(
                "User to Delete",
                deletable,
                format_func=lambda u: f"@{u['username']} — {u['first_name']} {u['last_name']} ({u['booked_count']} booking(s))",
                key="admin_del_u_sel",
            )
            st.warning(
                f"Deleting **@{del_u['username']}** will also delete their chat history and "
                f"release **{del_u['booked_count']}** booked appointment(s) back to available."
            )
            confirm_u = st.checkbox(f"I confirm deleting @{del_u['username']}.", key="admin_del_u_confirm")
            if st.button("🗑️ Delete User", use_container_width=True, key="admin_btn_del_u"):
                if not confirm_u:
                    st.error("Please tick the confirmation checkbox first.")
                else:
                    res = admin_svc.admin_delete_user(current_username(), del_u["username"])
                    _handle_action_result("admin_users", res)


def admin_bookings_page():
    st.markdown("### 📋 Admin: All Bookings & Emergencies")
    _show_flash("admin_bookings")

    all_rows = admin_svc.list_all_appointments()
    c1, c2, c3 = st.columns(3)
    status_filter = c1.selectbox("Status", ["All", "Booked", "Available"], key="admin_bk_status")
    lawyers = sorted({r["lawyer_name"] for r in all_rows})
    lawyer_filter = c2.selectbox("Lawyer", ["All"] + [l.title() for l in lawyers], key="admin_bk_lawyer")
    client_query = c3.text_input("Search Client / Username", key="admin_bk_client").strip().lower()

    shown = []
    for r in all_rows:
        if status_filter == "Booked" and r["is_available"]:
            continue
        if status_filter == "Available" and not r["is_available"]:
            continue
        if lawyer_filter != "All" and r["lawyer_name"] != lawyer_filter.lower():
            continue
        owner = _format_booking_owner(r)
        if client_query and client_query not in owner.lower() and client_query not in (r.get("email") or "").lower():
            continue
        shown.append(r)

    if shown:
        st.dataframe(
            pd.DataFrame([
                {
                    "Date & Time": r["date_slot"].strftime("%a %d %b %Y, %H:%M"),
                    "Lawyer": r["lawyer_name"].title(),
                    "Specialization": svc.pretty_spec(r["specialization"]),
                    "Status": "Available" if r["is_available"] else "Booked",
                    "Booked By": _format_booking_owner(r),
                    "Email": r.get("email") or "-",
                }
                for r in shown
            ]),
            use_container_width=True,
            hide_index=True,
        )
    else:
        st.info("No slots match the selected filters.")

    now = datetime.now()
    booked_rows = [r for r in all_rows if not r["is_available"]]
    avail_rows = [r for r in all_rows if r["is_available"] and r["date_slot"] > now]
    active_users = [u for u in admin_svc.list_users() if u["is_active"]]

    tab_cancel, tab_move, tab_book, tab_audit = st.tabs([
        "🚨 Emergency Cancel Booking",
        "🔄 Move / Reassign Booking",
        "➕ Book for User",
        "📜 Audit Log",
    ])

    with tab_cancel:
        if not booked_rows:
            st.info("There are no booked appointments right now.")
        else:
            chosen = st.selectbox(
                "Select Booked Appointment",
                booked_rows,
                format_func=lambda r: (
                    f"{r['date_slot']:%a %d %b %Y, %H:%M} — {r['lawyer_name'].title()} — {_format_booking_owner(r)}"
                ),
                key="admin_cancel_bk_sel",
            )
            reason = st.text_input(
                "Cancellation Reason (emailed to user)",
                value="Lawyer is unavailable due to an emergency.",
                key="admin_cancel_bk_reason",
            )
            if st.button("🚨 Cancel Booking & Notify User", type="primary", use_container_width=True, key="admin_btn_cancel_bk"):
                res = admin_svc.admin_cancel_booking(
                    current_username(), chosen["lawyer_name"], chosen["date_slot"], reason
                )
                _handle_action_result("admin_bookings", res)

    with tab_move:
        if not booked_rows or not avail_rows:
            st.info("Need at least one booked appointment and one available slot to reassign.")
        else:
            cur_bk = st.selectbox(
                "Existing Booking",
                booked_rows,
                format_func=lambda r: (
                    f"{r['date_slot']:%a %d %b %Y, %H:%M} — {r['lawyer_name'].title()} — {_format_booking_owner(r)}"
                ),
                key="admin_move_cur_sel",
            )
            target_avail = st.selectbox(
                "Target Available Slot",
                avail_rows,
                format_func=lambda r: (
                    f"{r['date_slot']:%a %d %b %Y, %H:%M} — {r['lawyer_name'].title()} ({svc.pretty_spec(r['specialization'])})"
                ),
                key="admin_move_new_sel",
            )
            move_reason = st.text_input(
                "Note to User (optional)",
                placeholder="e.g. Reassigned due to lawyer schedule change",
                key="admin_move_reason",
            )
            if st.button("🔄 Move Appointment & Notify User", type="primary", use_container_width=True, key="admin_btn_move_bk"):
                res = admin_svc.admin_reschedule_booking(
                    current_username(),
                    cur_bk["lawyer_name"],
                    cur_bk["date_slot"],
                    target_avail["lawyer_name"],
                    target_avail["date_slot"],
                    move_reason,
                )
                _handle_action_result("admin_bookings", res)

    with tab_book:
        if not active_users or not avail_rows:
            st.info("Need at least one active user and one available slot.")
        else:
            chosen_u = st.selectbox(
                "User",
                active_users,
                format_func=lambda u: f"@{u['username']} — {u['first_name']} {u['last_name']}",
                key="admin_book_u_sel",
            )
            chosen_avail = st.selectbox(
                "Available Slot",
                avail_rows,
                format_func=lambda r: (
                    f"{r['date_slot']:%a %d %b %Y, %H:%M} — {r['lawyer_name'].title()} ({svc.pretty_spec(r['specialization'])})"
                ),
                key="admin_book_slot_sel",
            )
            if st.button("📅 Book Appointment for User", type="primary", use_container_width=True, key="admin_btn_book_u"):
                res = admin_svc.admin_book_for_user(
                    current_username(),
                    chosen_u["username"],
                    chosen_avail["lawyer_name"],
                    chosen_avail["date_slot"],
                )
                _handle_action_result("admin_bookings", res)

    with tab_audit:
        logs = admin_svc.list_audit_logs(100)
        if logs:
            st.dataframe(
                pd.DataFrame([
                    {
                        "Time": l["created_at"].strftime("%Y-%m-%d %H:%M:%S"),
                        "Admin": f"@{l['admin_username']}",
                        "Action": l["action"],
                        "Target": l["target"],
                        "Details": l["details"],
                    }
                    for l in logs
                ]),
                use_container_width=True,
                hide_index=True,
            )
        else:
            st.info("No admin actions recorded yet.")


if __name__ == "__main__":
    main()
