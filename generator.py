"""
Electricity Usage Data Generator
---------------------------------
Continuously generates realistic electricity readings for 10 simulated users
and writes them to the SQLite time-series database every 5 minutes.

Run:
    python generator.py              # live mode (every 5 min)
    python generator.py --backfill 24  # backfill last 24 hours first, then go live
    python generator.py --once       # generate one batch and exit
"""

import argparse
import logging
import random
import sqlite3
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path

import schedule

from db_setup import init_db, USER_PROFILES, DB_PATH

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Hourly usage multipliers per profile type
# Index 0 = midnight (00:00), index 23 = 11 PM.
# Multiplier is applied to the user's baseline_kwh to shape the daily curve.
# ---------------------------------------------------------------------------

HOURLY_PATTERNS: dict[str, list[float]] = {
    # Active early morning, light evening
    "early_bird": [
        0.20, 0.10, 0.10, 0.10, 0.30, 1.50,   # 00-05
        2.20, 2.00, 1.40, 0.80, 0.70, 0.80,   # 06-11
        0.90, 0.70, 0.60, 0.70, 1.20, 1.80,   # 12-17
        1.60, 1.30, 1.00, 0.70, 0.40, 0.25,   # 18-23
    ],
    # Barely active mornings, spikes late evening / past midnight
    "night_owl": [
        1.80, 2.00, 1.50, 0.80, 0.30, 0.20,   # 00-05
        0.20, 0.30, 0.50, 0.60, 0.65, 0.70,   # 06-11
        0.80, 0.70, 0.70, 0.80, 1.00, 1.40,   # 12-17
        1.80, 2.00, 2.20, 2.40, 2.50, 2.20,   # 18-23
    ],
    # Low during office hours (9-17), high evening
    "office_worker": [
        0.20, 0.10, 0.10, 0.10, 0.20, 0.50,   # 00-05
        0.80, 0.60, 0.35, 0.30, 0.30, 0.30,   # 06-11
        0.30, 0.30, 0.30, 0.35, 0.55, 1.60,   # 12-17
        2.00, 2.20, 1.80, 1.40, 0.90, 0.40,   # 18-23
    ],
    # Consistently high all day — large family home
    "large_household": [
        0.55, 0.45, 0.45, 0.45, 0.65, 1.20,   # 00-05
        1.80, 2.00, 1.80, 1.60, 1.50, 1.65,   # 06-11
        1.75, 1.55, 1.55, 1.65, 2.00, 2.40,   # 12-17
        2.60, 2.40, 2.00, 1.60, 1.20, 0.75,   # 18-23
    ],
    # Very low baseline, energy-efficient appliances
    "eco_conscious": [
        0.10, 0.08, 0.08, 0.08, 0.12, 0.40,   # 00-05
        0.80, 0.70, 0.50, 0.40, 0.40, 0.45,   # 06-11
        0.55, 0.45, 0.45, 0.50, 0.70, 1.00,   # 12-17
        1.20, 1.10, 0.90, 0.70, 0.45, 0.18,   # 18-23
    ],
    # EV charging overnight (00-05) + normal residential evening
    "ev_owner": [
        2.50, 2.50, 2.50, 2.50, 2.50, 2.00,   # 00-05  ← EV charging
        1.40, 0.80, 0.50, 0.40, 0.40, 0.50,   # 06-11
        0.60, 0.50, 0.50, 0.60, 0.90, 1.30,   # 12-17
        1.60, 1.50, 1.20, 2.00, 2.50, 2.50,   # 18-23  ← plug-in after drive
    ],
    # Steady 8-18 workday at home, relaxed evenings
    "remote_worker": [
        0.20, 0.10, 0.10, 0.10, 0.20, 0.55,   # 00-05
        0.90, 1.50, 1.70, 1.80, 1.80, 1.65,   # 06-11
        1.55, 1.55, 1.65, 1.55, 1.45, 1.55,   # 12-17
        1.70, 1.60, 1.30, 1.00, 0.65, 0.30,   # 18-23
    ],
    # Retired — active mid-morning and early evening
    "retiree": [
        0.20, 0.10, 0.10, 0.10, 0.20, 0.45,   # 00-05
        0.75, 1.25, 1.80, 2.00, 1.80, 1.55,   # 06-11
        1.45, 1.25, 1.05, 1.15, 1.45, 1.85,   # 12-17
        2.00, 1.90, 1.60, 1.20, 0.80, 0.40,   # 18-23
    ],
    # Night-shift worker: sleeps 08-16, active before & after shift
    "shift_worker": [
        1.00, 0.80, 0.60, 0.50, 0.50, 0.50,   # 00-05  ← back from shift
        0.40, 0.30, 0.20, 0.20, 0.20, 0.20,   # 06-11  ← sleeping
        0.20, 0.22, 0.35, 0.55, 0.85, 1.25,   # 12-17  ← waking, prepping
        1.60, 1.80, 1.60, 1.40, 1.40, 1.30,   # 18-23  ← active before shift
    ],
    # Single occupant, small flat, minimal appliances
    "small_apartment": [
        0.10, 0.08, 0.08, 0.08, 0.10, 0.22,   # 00-05
        0.42, 0.55, 0.42, 0.32, 0.30, 0.30,   # 06-11
        0.40, 0.32, 0.30, 0.32, 0.52, 0.82,   # 12-17
        1.00, 0.90, 0.78, 0.60, 0.38, 0.18,   # 18-23
    ],
}

INTERVAL_SECONDS = 300           # 5 minutes
INTERVAL_HOURS   = INTERVAL_SECONDS / 3600   # = 1/12 hour


# ---------------------------------------------------------------------------
# Core calculation
# ---------------------------------------------------------------------------

def compute_reading(user: dict, ts: datetime) -> dict:
    """
    Compute one 5-minute electricity reading for a user at the given UTC timestamp.

    Returns a dict ready to INSERT into electricity_readings.
    """
    hour       = ts.hour
    dow        = ts.weekday()   # 0=Mon … 6=Sun
    is_weekend = dow >= 5

    pattern    = HOURLY_PATTERNS[user["profile_type"]]
    multiplier = pattern[hour]
    if is_weekend:
        multiplier *= user["weekend_factor"]

    # Gaussian noise centred at 1.0, bounded to avoid negatives
    noise = max(0.05, random.gauss(1.0, user["noise_factor"]))

    # kWh consumed in this 5-minute window
    usage_kwh = user["baseline_kwh"] * multiplier * INTERVAL_HOURS * noise
    usage_kwh = round(max(0.001, usage_kwh), 4)

    # Average power during the interval
    power_kw = round(usage_kwh / INTERVAL_HOURS, 4)

    return {
        "user_id":     user["user_id"],
        "timestamp":   ts.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "usage_kwh":   usage_kwh,
        "power_kw":    power_kw,
        "hour_of_day": hour,
        "day_of_week": dow,
    }


# ---------------------------------------------------------------------------
# Database write
# ---------------------------------------------------------------------------

def insert_readings(conn: sqlite3.Connection, readings: list[dict]) -> None:
    conn.executemany(
        """
        INSERT INTO electricity_readings
            (user_id, timestamp, usage_kwh, power_kw, hour_of_day, day_of_week)
        VALUES
            (:user_id, :timestamp, :usage_kwh, :power_kw, :hour_of_day, :day_of_week)
        """,
        readings,
    )
    conn.commit()


# ---------------------------------------------------------------------------
# Batch generation (one tick)
# ---------------------------------------------------------------------------

def generate_and_store(conn: sqlite3.Connection, ts: datetime | None = None) -> None:
    if ts is None:
        ts = datetime.now(timezone.utc).replace(second=0, microsecond=0)
        # Snap to nearest 5-minute mark
        ts = ts.replace(minute=(ts.minute // 5) * 5)

    readings = [compute_reading(u, ts) for u in USER_PROFILES]
    insert_readings(conn, readings)

    total_kwh = sum(r["usage_kwh"] for r in readings)
    log.info(
        "Stored %d readings @ %s | total=%.4f kWh | avg=%.4f kW",
        len(readings),
        ts.strftime("%Y-%m-%dT%H:%M:%SZ"),
        total_kwh,
        total_kwh / INTERVAL_HOURS / len(readings),
    )


# ---------------------------------------------------------------------------
# Back-fill historical data
# ---------------------------------------------------------------------------

def backfill(conn: sqlite3.Connection, hours: int) -> None:
    """Insert readings for every 5-minute slot in the past `hours` hours."""
    now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    now = now.replace(minute=(now.minute // 5) * 5)
    start = now - timedelta(hours=hours)

    log.info("Backfilling %d hours (%d slots) …", hours, hours * 12)
    slot = start
    batch: list[dict] = []
    while slot <= now:
        for u in USER_PROFILES:
            batch.append(compute_reading(u, slot))
        slot += timedelta(minutes=5)
        if len(batch) >= 500:
            insert_readings(conn, batch)
            batch.clear()

    if batch:
        insert_readings(conn, batch)

    log.info("Backfill complete. %d total readings inserted.", hours * 12 * len(USER_PROFILES))


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(description="Electricity usage data generator")
    parser.add_argument(
        "--backfill", type=int, metavar="HOURS", default=0,
        help="Seed historical data for the last N hours before going live",
    )
    parser.add_argument(
        "--once", action="store_true",
        help="Generate exactly one batch and exit (useful for testing)",
    )
    args = parser.parse_args()

    log.info("Initializing database at '%s' …", DB_PATH)
    conn = init_db(DB_PATH)

    if args.backfill > 0:
        backfill(conn, args.backfill)

    if args.once:
        generate_and_store(conn)
        log.info("--once mode: exiting.")
        conn.close()
        return

    # Live mode — schedule every 5 minutes and run immediately at startup
    log.info("Starting live generator (interval = %d seconds). Press Ctrl+C to stop.", INTERVAL_SECONDS)
    generate_and_store(conn)   # first push immediately on start

    schedule.every(5).minutes.do(generate_and_store, conn=conn)

    try:
        while True:
            schedule.run_pending()
            time.sleep(1)
    except KeyboardInterrupt:
        log.info("Generator stopped by user.")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
