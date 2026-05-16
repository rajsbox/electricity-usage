"""
Initialize the electricity usage SQLite time-series database.
Run once before starting the generator, or let generator.py call it automatically.
"""

import sqlite3
from pathlib import Path

DB_PATH = Path("electricity.db")

# 10 distinct user profiles seeded into the users table
USER_PROFILES = [
    {
        "user_id": 1, "username": "alice_chen", "display_name": "Alice Chen",
        "location": "New York, NY", "profile_type": "early_bird",
        "baseline_kwh": 0.85, "weekend_factor": 1.35, "noise_factor": 0.12,
    },
    {
        "user_id": 2, "username": "bob_martin", "display_name": "Bob Martin",
        "location": "Los Angeles, CA", "profile_type": "night_owl",
        "baseline_kwh": 1.10, "weekend_factor": 1.20, "noise_factor": 0.18,
    },
    {
        "user_id": 3, "username": "carol_white", "display_name": "Carol White",
        "location": "Chicago, IL", "profile_type": "office_worker",
        "baseline_kwh": 0.75, "weekend_factor": 1.50, "noise_factor": 0.10,
    },
    {
        "user_id": 4, "username": "david_lee", "display_name": "David Lee",
        "location": "Houston, TX", "profile_type": "large_household",
        "baseline_kwh": 1.60, "weekend_factor": 1.15, "noise_factor": 0.20,
    },
    {
        "user_id": 5, "username": "emma_jones", "display_name": "Emma Jones",
        "location": "Portland, OR", "profile_type": "eco_conscious",
        "baseline_kwh": 0.45, "weekend_factor": 1.10, "noise_factor": 0.08,
    },
    {
        "user_id": 6, "username": "frank_miller", "display_name": "Frank Miller",
        "location": "Phoenix, AZ", "profile_type": "ev_owner",
        "baseline_kwh": 1.30, "weekend_factor": 1.25, "noise_factor": 0.22,
    },
    {
        "user_id": 7, "username": "grace_kim", "display_name": "Grace Kim",
        "location": "Seattle, WA", "profile_type": "remote_worker",
        "baseline_kwh": 0.95, "weekend_factor": 1.30, "noise_factor": 0.14,
    },
    {
        "user_id": 8, "username": "henry_brown", "display_name": "Henry Brown",
        "location": "Miami, FL", "profile_type": "retiree",
        "baseline_kwh": 1.05, "weekend_factor": 1.05, "noise_factor": 0.10,
    },
    {
        "user_id": 9, "username": "iris_davis", "display_name": "Iris Davis",
        "location": "Denver, CO", "profile_type": "shift_worker",
        "baseline_kwh": 0.80, "weekend_factor": 1.40, "noise_factor": 0.16,
    },
    {
        "user_id": 10, "username": "jake_wilson", "display_name": "Jake Wilson",
        "location": "Austin, TX", "profile_type": "small_apartment",
        "baseline_kwh": 0.35, "weekend_factor": 1.20, "noise_factor": 0.09,
    },
]


def init_db(db_path: Path = DB_PATH) -> sqlite3.Connection:
    """Create tables and seed users. Idempotent — safe to call multiple times."""
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA journal_mode=WAL")   # concurrent reads while writing
    conn.execute("PRAGMA foreign_keys=ON")

    conn.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            user_id        INTEGER PRIMARY KEY,
            username       TEXT    UNIQUE NOT NULL,
            display_name   TEXT    NOT NULL,
            location       TEXT    NOT NULL,
            profile_type   TEXT    NOT NULL,
            baseline_kwh   REAL    NOT NULL,  -- base consumption per hour
            weekend_factor REAL    NOT NULL,  -- multiplier on Sat/Sun
            noise_factor   REAL    NOT NULL,  -- std-dev fraction for random noise
            created_at     TEXT    DEFAULT (datetime('now', 'utc'))
        );

        -- Time-series readings table (one row per user per 5-minute interval)
        CREATE TABLE IF NOT EXISTS electricity_readings (
            reading_id   INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id      INTEGER NOT NULL,
            timestamp    TEXT    NOT NULL,   -- ISO-8601 UTC, e.g. "2026-05-16T14:35:00Z"
            usage_kwh    REAL    NOT NULL,   -- energy consumed in this 5-min interval (kWh)
            power_kw     REAL    NOT NULL,   -- average power during interval (kW)
            hour_of_day  INTEGER NOT NULL,   -- 0-23, derived from timestamp for fast filtering
            day_of_week  INTEGER NOT NULL,   -- 0=Mon … 6=Sun
            FOREIGN KEY (user_id) REFERENCES users(user_id)
        );

        CREATE INDEX IF NOT EXISTS idx_readings_user_time
            ON electricity_readings(user_id, timestamp DESC);

        CREATE INDEX IF NOT EXISTS idx_readings_time
            ON electricity_readings(timestamp DESC);

        CREATE INDEX IF NOT EXISTS idx_readings_hour
            ON electricity_readings(user_id, hour_of_day);
    """)

    # Seed users — INSERT OR IGNORE so re-runs are safe
    conn.executemany(
        """
        INSERT OR IGNORE INTO users
            (user_id, username, display_name, location, profile_type,
             baseline_kwh, weekend_factor, noise_factor)
        VALUES
            (:user_id, :username, :display_name, :location, :profile_type,
             :baseline_kwh, :weekend_factor, :noise_factor)
        """,
        USER_PROFILES,
    )
    conn.commit()
    return conn


if __name__ == "__main__":
    conn = init_db()
    count = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    print(f"Database initialized at '{DB_PATH}'. {count} users registered.")
    conn.close()
