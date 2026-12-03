"""Build tickets.db (SQLite) from tickets.csv — Day 2's SQL tool uses this.

Run once from the day1 folder:
    python load_tickets.py
It creates (or replaces) tickets.db with one table, `tickets`.
No API key needed. Uses only Python's standard library.
"""

import csv
import sqlite3
from pathlib import Path

HERE = Path(__file__).parent
CSV_PATH = HERE / "tickets.csv"
DB_PATH = HERE / "tickets.db"

COLUMNS = ["ticket_id", "title", "category", "priority", "status",
           "description", "related_sop"]


def main() -> None:
    with open(CSV_PATH, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))

    if DB_PATH.exists():
        DB_PATH.unlink()
    conn = sqlite3.connect(DB_PATH)
    try:
        conn.execute(
            "CREATE TABLE tickets ("
            "ticket_id TEXT PRIMARY KEY, title TEXT, category TEXT, "
            "priority TEXT, status TEXT, description TEXT, related_sop TEXT)"
        )
        conn.executemany(
            "INSERT INTO tickets VALUES "
            "(:ticket_id, :title, :category, :priority, :status, "
            ":description, :related_sop)",
            [{c: r[c] for c in COLUMNS} for r in rows],
        )
        conn.commit()
        count = conn.execute("SELECT COUNT(*) FROM tickets").fetchone()[0]
        print(f"Created {DB_PATH.name} with {count} tickets.")
        print("Try: SELECT category, COUNT(*) FROM tickets GROUP BY category;")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
