"""
Lawyer Appointment System - command-line version (log in first).
New accounts are created in the Streamlit web app (register page).
"""
from getpass import getpass

from lawyer_agent.auth import authenticate, seed_default_admin
from lawyer_agent.chat_history import load_history
from lawyer_agent.chat_service import chat_turn
from lawyer_agent.db import init_db

BANNER = """
==========================================================
        Lawyer Appointment Management System
                 Powered by LangGraph
==========================================================
Examples:
  - Show available slots for criminal law
  - Book an appointment with faisal rehman on 8/13/2026 9:00
  - What appointments do I have?
  - Cancel my appointment on 8/13/2026 9:00
  - Reschedule my 8/13/2026 9:00 appointment to 8/20/2026 9:00

Type 'quit' to exit.
"""


def login() -> dict:
    for _ in range(3):
        username = input("Username: ").strip()
        password = getpass("Password: ")
        user = authenticate(username, password)
        if user:
            return user
        print("Invalid username or password.\n")
    raise SystemExit("Too many failed attempts.")


def run():
    init_db()
    seed_default_admin()
    print("Please log in (create an account in the web app: streamlit run streamlit_app.py)\n")
    user = login()
    print(BANNER)
    print(f"Welcome back, {user['first_name']}!")

    past = load_history(user["username"], limit=6)
    if past:
        print("\n--- recent conversation ---")
        for m in past:
            who = "You" if m["role"] == "user" else "Agent"
            print(f"{who}: {m['content']}")
        print("---------------------------")

    while True:
        try:
            user_input = input("\nYou: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nGoodbye!")
            break
        if not user_input:
            continue
        if user_input.lower() in {"quit", "exit", "bye"}:
            print("Goodbye!")
            break
        try:
            print("\nAgent:", chat_turn(user, user_input))
        except Exception as exc:
            print(f"\nError: {exc}")


if __name__ == "__main__":
    run()
