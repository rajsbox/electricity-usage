"""
Electricity Usage Viewer
-------------------------
Query and display data from the electricity.db time-series database.

Usage:
    python view_data.py                    # latest reading per user
    python view_data.py --hourly           # today's hourly totals per user
    python view_data.py --user alice_chen  # last 12 readings for one user
    python view_data.py --summary          # database-wide statistics
    python view_data.py --live             # refresh latest readings every 10 s
"""

import argparse
import io
import sqlite3
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from tabulate import tabulate
from colorama import init as colorama_init, Fore, Style

# Ensure stdout can handle Unicode on Windows terminals
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

from db_setup import DB_PATH

colorama_init(autoreset=True)

HEADER = Fore.CYAN + Style.BRIGHT
RESET  = Style.RESET_ALL


def connect() -> sqlite3.Connection:
    if not DB_PATH.exists():
        raise SystemExit(f"Database '{DB_PATH}' not found. Run generator.py first.")
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


# ---------------------------------------------------------------------------
# Views
# ---------------------------------------------------------------------------

def show_latest(conn: sqlite3.Connection) -> None:
    rows = conn.execute("""
        SELECT
            u.display_name,
            u.location,
            u.profile_type,
            r.timestamp,
            r.usage_kwh,
            r.power_kw
        FROM electricity_readings r
        JOIN users u ON u.user_id = r.user_id
        WHERE r.reading_id IN (
            SELECT MAX(reading_id) FROM electricity_readings GROUP BY user_id
        )
        ORDER BY u.user_id
    """).fetchall()

    if not rows:
        print(Fore.YELLOW + "No readings yet. Start generator.py first.")
        return

    headers = ["User", "Location", "Profile", "Last Reading (UTC)", "Usage (kWh)", "Power (kW)"]
    data = [
        [
            r["display_name"],
            r["location"],
            r["profile_type"],
            r["timestamp"],
            f"{r['usage_kwh']:.4f}",
            f"{r['power_kw']:.4f}",
        ]
        for r in rows
    ]
    print(HEADER + "\n=== Latest Reading Per User ===")
    print(tabulate(data, headers=headers, tablefmt="simple_outline"))


def show_hourly(conn: sqlite3.Connection) -> None:
    rows = conn.execute("""
        SELECT
            u.display_name,
            r.hour_of_day,
            ROUND(SUM(r.usage_kwh), 4) AS total_kwh,
            COUNT(*) AS readings
        FROM electricity_readings r
        JOIN users u ON u.user_id = r.user_id
        WHERE DATE(r.timestamp) = DATE('now')
        GROUP BY r.user_id, r.hour_of_day
        ORDER BY u.user_id, r.hour_of_day
    """).fetchall()

    if not rows:
        print(Fore.YELLOW + "No readings for today yet.")
        return

    headers = ["User", "Hour", "Total kWh (today)", "Readings"]
    data = [
        [r["display_name"], f"{r['hour_of_day']:02d}:00", r["total_kwh"], r["readings"]]
        for r in rows
    ]
    print(HEADER + "\n=== Today's Hourly Totals ===")
    print(tabulate(data, headers=headers, tablefmt="simple_outline"))


def show_user(conn: sqlite3.Connection, username: str, limit: int = 12) -> None:
    user = conn.execute(
        "SELECT * FROM users WHERE username = ?", (username,)
    ).fetchone()

    if not user:
        print(Fore.RED + f"User '{username}' not found.")
        return

    rows = conn.execute("""
        SELECT timestamp, usage_kwh, power_kw, hour_of_day, day_of_week
        FROM electricity_readings
        WHERE user_id = ?
        ORDER BY timestamp DESC
        LIMIT ?
    """, (user["user_id"], limit)).fetchall()

    days = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    headers = ["Timestamp (UTC)", "kWh", "kW", "Hour", "Day"]
    data = [
        [
            r["timestamp"],
            f"{r['usage_kwh']:.4f}",
            f"{r['power_kw']:.4f}",
            f"{r['hour_of_day']:02d}:00",
            days[r["day_of_week"]],
        ]
        for r in rows
    ]
    print(HEADER + f"\n=== Last {limit} readings: {user['display_name']} ({user['profile_type']}) ===")
    print(tabulate(data, headers=headers, tablefmt="simple_outline"))


def show_summary(conn: sqlite3.Connection) -> None:
    stats = conn.execute("""
        SELECT
            u.display_name,
            u.profile_type,
            COUNT(*)                          AS total_readings,
            ROUND(SUM(r.usage_kwh), 3)        AS total_kwh,
            ROUND(AVG(r.power_kw), 4)         AS avg_power_kw,
            ROUND(MAX(r.power_kw), 4)         AS peak_power_kw,
            MIN(r.timestamp)                  AS first_reading,
            MAX(r.timestamp)                  AS last_reading
        FROM electricity_readings r
        JOIN users u ON u.user_id = r.user_id
        GROUP BY r.user_id
        ORDER BY total_kwh DESC
    """).fetchall()

    total_row = conn.execute("""
        SELECT COUNT(*) AS n, ROUND(SUM(usage_kwh), 3) AS total
        FROM electricity_readings
    """).fetchone()

    headers = ["User", "Profile", "Readings", "Total kWh", "Avg kW", "Peak kW", "First", "Last"]
    data = [
        [
            r["display_name"], r["profile_type"],
            r["total_readings"], r["total_kwh"],
            r["avg_power_kw"], r["peak_power_kw"],
            r["first_reading"], r["last_reading"],
        ]
        for r in stats
    ]
    print(HEADER + "\n=== Database Summary ===")
    print(tabulate(data, headers=headers, tablefmt="simple_outline"))
    print(
        Fore.GREEN + f"\n  Total rows: {total_row['n']:,}  |  "
        f"Grand total: {total_row['total']:.3f} kWh"
    )


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(description="View electricity usage data")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--hourly",  action="store_true", help="Today's hourly totals")
    group.add_argument("--user",    metavar="USERNAME",  help="Last 12 readings for a user")
    group.add_argument("--summary", action="store_true", help="Database-wide statistics")
    group.add_argument("--live",    action="store_true", help="Auto-refresh latest readings")
    parser.add_argument("--limit",  type=int, default=12, help="Rows to show with --user")
    args = parser.parse_args()

    conn = connect()

    if args.live:
        try:
            while True:
                print("\033[2J\033[H", end="")   # clear terminal
                now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
                print(Fore.WHITE + Style.BRIGHT + f"Live view  |  {now}  (Ctrl+C to quit)\n")
                show_latest(conn)
                show_summary(conn)
                time.sleep(10)
        except KeyboardInterrupt:
            print("\nExiting live view.")
    elif args.hourly:
        show_hourly(conn)
    elif args.user:
        show_user(conn, args.user, args.limit)
    elif args.summary:
        show_summary(conn)
    else:
        show_latest(conn)

    conn.close()


if __name__ == "__main__":
    main()
