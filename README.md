# ⚖️ Legal Assistant – Lawyer Appointment Management System

Streamlit + LangGraph multi-agent system with **user accounts**, **per-user chat history**
and **email confirmations**. All data lives in **PostgreSQL**.

## Features

- **Register / Login**: first name, last name, unique username, email, mobile, CNIC, password
  (passwords stored only as salted PBKDF2 hashes).
- **The chatbot knows who you are**: it never asks for a client ID; bookings are saved under your username.
- **Chat history saved per user** and used as context for the next replies (even after logout / restart).
- **Email confirmation** when you book, cancel or reschedule (chat *or* forms).
- Safe booking: one atomic SQL update, so a slot can never be double-booked.
- Forms (Book / Cancel / Reschedule) only offer your own appointments and really free dates and times.

## Architecture

```
Streamlit UI / CLI
   │  login → user identity
   ▼
chat_service.py ── loads last 20 messages from DB ── LangGraph (supervisor → info/booking/cancel/reschedule agents)
   │                                                        │ tools get the user from the session, not from the model
   ▼                                                        ▼
chat_history.py                              services/appointment_service.py ──► notifications.py (SMTP email)
   └────────────────────── PostgreSQL ◄───────────────────┘   tables: appointments, users, chat_messages
```

## Project structure

```
ANLP_PROJECT/
├── streamlit_app.py              # web UI (login/register, chat, forms, dashboard)
├── main.py                       # CLI (login required)
├── 22.csv                        # original slots (imported once)
├── scripts/import_csv.py         # one-time CSV -> PostgreSQL import
├── .env.example                  # copy to .env
└── lawyer_agent/
    ├── db.py                     # engine + schema (appointments, users, chat_messages)
    ├── auth.py                   # registration, validation, password hashing, login
    ├── chat_history.py           # save / load / clear chat messages
    ├── chat_service.py           # one chat turn: context + agents + saving
    ├── notifications.py          # email sending (SMTP)
    ├── services/appointment_service.py   # book / cancel / reschedule + emails
    ├── agents/                   # supervisor + 4 specialist agents
    ├── tools/db_reader.py, db_writer.py  # agent tools
    ├── config/settings.py, models/state.py, workflows/graph.py, utils.py
```

## Run it

1. Activate your venv, then `pip install -r requirements.txt`
2. PostgreSQL running, database `lawyer_db` created
3. Copy `.env.example` to `.env` and fill in `OPENAI_API_KEY`, `DATABASE_URL`, and the SMTP settings
4. First time only: `python scripts/import_csv.py` (loads the slots)
5. `streamlit run streamlit_app.py`, then **Register** an account and start chatting.
   (The new tables `users` and `chat_messages` are created automatically on startup.)

## Setting up confirmation emails (Gmail)

1. Google Account → Security → turn on **2-Step Verification**.
2. Open https://myaccount.google.com/apppasswords and create an app password.
3. In `.env` set `SMTP_USER` (your Gmail) and `SMTP_PASSWORD` (the 16-character app password, **not** your normal password).
4. Restart the app. Register with a real email: you get a welcome email, then a confirmation for every booking / cancel / reschedule.

Without SMTP settings everything still works; the app just says that email is not configured.

## Database tables

| table | purpose |
|---|---|
| `appointments` | lawyer slots. `client_to_attend` = **username** of the person who booked it |
| `users` | id, username (unique), password_hash, first_name, last_name, cnic (unique), mobile, email (unique) |
| `chat_messages` | username, role (`user` / `assistant`), content, created_at |

Bookings that came from the original CSV keep their old numeric client IDs; they show as "Booked" to everyone.

## Troubleshooting

- **`connection refused` / `password authentication failed`**: PostgreSQL not running, or wrong `DATABASE_URL`
  (URL-encode special characters, e.g. `@` → `%40`).
- **`relation "appointments" does not exist`**: run `python scripts/import_csv.py`.
- **No confirmation email**: check the SMTP lines in `.env`, use a Gmail *App Password*, and look at the
  sidebar warning in the app. A "could not be sent" message means the booking is saved but SMTP login failed.
- **Logged out after browser refresh**: Streamlit keeps the login in memory only; log in again (history is kept).
