"""
One-time import: 22.csv  ->  PostgreSQL `appointments` table.

Usage (from the project root):
    python scripts/import_csv.py                 # import 22.csv (aborts if table already has data)
    python scripts/import_csv.py --reset         # wipe the table first, then import
    python scripts/import_csv.py --csv other.csv # use a different file

Why not just load the dates directly?
The CSV mixes two date styles: early rows look like DD/MM/YYYY (05/08/2026 =
5 Aug) while later rows are MM/DD/YYYY (08/13/2026 = 13 Aug). Reading it all as
month-first would turn 5 Aug into 8 May. This script resolves every ambiguous
date to the interpretation closest to the dates that can only be read one way.
"""
import argparse
import re
import sys
from datetime import datetime
from pathlib import Path

# Allow `python scripts/import_csv.py` from the project root
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pandas as pd
from sqlalchemy import text

from lawyer_agent.config.settings import CSV_PATH
from lawyer_agent.db import (
    get_engine,
    init_db,
    normalize_client_id,
    normalize_lawyer,
    normalize_specialization,
)

_DATE_RE = re.compile(r"^\s*(\d{1,2})/(\d{1,2})/(\d{4})(?:\s+(\d{1,2}):(\d{2}))?")


def _candidates(raw: str) -> list:
    """All valid datetimes for a string like '05/08/2026 09:00' (month-first and day-first)."""
    m = _DATE_RE.match(str(raw))
    if not m:
        raise ValueError(f"Unrecognised date: {raw!r}")
    a, b, year = int(m.group(1)), int(m.group(2)), int(m.group(3))
    hour, minute = int(m.group(4) or 0), int(m.group(5) or 0)
    found = []
    for month, day in ((a, b), (b, a)):  # MM/DD first, then DD/MM
        try:
            dt = datetime(year, month, day, hour, minute)
        except ValueError:
            continue
        if dt not in found:
            found.append(dt)
    if not found:
        raise ValueError(f"Invalid date: {raw!r}")
    return found


def resolve_dates(raw_dates: pd.Series) -> tuple:
    """Return (list_of_datetimes, number_of_ambiguous_rows_resolved)."""
    cands = [_candidates(v) for v in raw_dates]
    unambiguous = [c[0] for c in cands if len(c) == 1]
    anchor = pd.Series(unambiguous).median() if unambiguous else None

    resolved, ambiguous = [], 0
    for c in cands:
        if len(c) == 1:
            resolved.append(c[0])
        else:
            ambiguous += 1
            # nearest to the bulk of the data; month-first if nothing to compare with
            resolved.append(c[0] if anchor is None else min(c, key=lambda d: abs(d - anchor)))
    return resolved, ambiguous


def load_and_clean(csv_path: str) -> pd.DataFrame:
    df = pd.read_csv(csv_path, dtype=str)
    df.columns = df.columns.str.strip()

    required = {"date_slot", "specialization", "lawyer_name", "is_available", "client_to_attend"}
    missing = required - set(df.columns)
    if missing:
        raise SystemExit(f"CSV is missing columns: {sorted(missing)}")

    out = pd.DataFrame()
    out["date_slot"], n_ambiguous = resolve_dates(df["date_slot"])
    out["specialization"] = df["specialization"].map(normalize_specialization)
    out["lawyer_name"] = df["lawyer_name"].map(normalize_lawyer)
    out["is_available"] = df["is_available"].astype(str).str.strip().str.upper() == "TRUE"
    out["client_to_attend"] = df["client_to_attend"].map(
        lambda v: None if pd.isna(v) or str(v).strip() == "" else normalize_client_id(v)
    )
    # A free slot never has a client
    out.loc[out["is_available"], "client_to_attend"] = None

    bad = out[(~out["is_available"]) & out["client_to_attend"].isna()]
    if not bad.empty:
        raise SystemExit(f"{len(bad)} booked rows have no client id (CSV rows {list(bad.index + 2)})")

    dupes = out.duplicated(["lawyer_name", "date_slot"], keep=False)
    if dupes.any():
        raise SystemExit(
            "Duplicate (lawyer, date_slot) rows after cleaning:\n"
            + out[dupes].sort_values(["lawyer_name", "date_slot"]).to_string()
        )

    print(f"Read {len(out)} rows; {n_ambiguous} ambiguous dates resolved "
          f"({out['date_slot'].min():%Y-%m-%d} -> {out['date_slot'].max():%Y-%m-%d}).")
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description="Import the appointments CSV into PostgreSQL")
    parser.add_argument("--csv", default=CSV_PATH, help="path to the CSV (default: CSV_PATH / 22.csv)")
    parser.add_argument("--reset", action="store_true", help="delete existing rows before importing")
    args = parser.parse_args()

    df = load_and_clean(args.csv)

    init_db()
    with get_engine().begin() as conn:
        existing = conn.execute(text("SELECT COUNT(*) FROM appointments")).scalar()
        if existing and not args.reset:
            raise SystemExit(
                f"Table already has {existing} rows. Re-run with --reset to replace them."
            )
        if args.reset:
            conn.execute(text("DELETE FROM appointments"))

        records = [
            {
                "date_slot": r.date_slot.to_pydatetime(),
                "specialization": r.specialization,
                "lawyer_name": r.lawyer_name,
                "is_available": bool(r.is_available),
                "client_to_attend": r.client_to_attend,
            }
            for r in df.itertuples(index=False)
        ]
        conn.execute(
            text(
                "INSERT INTO appointments "
                "(date_slot, specialization, lawyer_name, is_available, client_to_attend) "
                "VALUES (:date_slot, :specialization, :lawyer_name, :is_available, :client_to_attend)"
            ),
            records,
        )

    with get_engine().connect() as conn:
        total = conn.execute(text("SELECT COUNT(*) FROM appointments")).scalar()
        free = conn.execute(text("SELECT COUNT(*) FROM appointments WHERE is_available")).scalar()
    print(f"Done. appointments table now has {total} rows ({free} available, {total - free} booked).")


if __name__ == "__main__":
    main()
