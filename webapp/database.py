import sqlite3
from pathlib import Path
from typing import Optional, Generator

DB_PATH = Path(__file__).parent.parent / "electricity.db"


def get_db() -> Generator:
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA journal_mode=WAL")
    try:
        yield conn
    finally:
        conn.close()


def init_app_tables() -> None:
    """Add app_users table to the existing DB and seed a default admin."""
    from webapp.auth import hash_password, verify_password

    conn = sqlite3.connect(str(DB_PATH))
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS app_users (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            username        TEXT UNIQUE NOT NULL,
            email           TEXT UNIQUE NOT NULL,
            hashed_password TEXT NOT NULL,
            role            TEXT NOT NULL DEFAULT 'user'
                            CHECK(role IN ('admin', 'user')),
            is_active       INTEGER NOT NULL DEFAULT 1,
            created_at      TEXT NOT NULL DEFAULT (datetime('now', 'utc')),
            updated_at      TEXT NOT NULL DEFAULT (datetime('now', 'utc'))
        );
    """)
    conn.commit()

    row = conn.execute(
        "SELECT id, hashed_password FROM app_users WHERE username='admin'"
    ).fetchone()
    if row is None:
        conn.execute(
            "INSERT INTO app_users (username, email, hashed_password, role) VALUES (?,?,?,'admin')",
            ("admin", "admin@electricity.local", hash_password("admin123")),
        )
        conn.commit()
        print("Default admin created  —  username: admin  |  password: admin123")
    elif not verify_password("admin123", row[1]):
        conn.execute(
            "UPDATE app_users SET hashed_password=?, updated_at=datetime('now','utc') WHERE id=?",
            (hash_password("admin123"), row[0]),
        )
        conn.commit()
        print("Default admin password re-synced to admin123")

    conn.close()


# ---------------------------------------------------------------------------
# App user CRUD
# ---------------------------------------------------------------------------

def get_user_by_username(conn: sqlite3.Connection, username: str) -> Optional[dict]:
    row = conn.execute("SELECT * FROM app_users WHERE username = ?", (username,)).fetchone()
    return dict(row) if row else None


def get_user_by_id(conn: sqlite3.Connection, user_id: int) -> Optional[dict]:
    row = conn.execute("SELECT * FROM app_users WHERE id = ?", (user_id,)).fetchone()
    return dict(row) if row else None


def list_app_users(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute(
        "SELECT id, username, email, role, is_active, created_at, updated_at "
        "FROM app_users ORDER BY id"
    ).fetchall()
    return [dict(r) for r in rows]


def create_app_user(
    conn: sqlite3.Connection, username: str, email: str, hashed_password: str, role: str
) -> int:
    cur = conn.execute(
        "INSERT INTO app_users (username, email, hashed_password, role) VALUES (?,?,?,?)",
        (username, email, hashed_password, role),
    )
    conn.commit()
    return cur.lastrowid


def update_app_user(
    conn: sqlite3.Connection,
    user_id: int,
    email: Optional[str] = None,
    role: Optional[str] = None,
    is_active: Optional[bool] = None,
    hashed_password: Optional[str] = None,
) -> None:
    parts, values = [], []
    if email is not None:
        parts.append("email = ?"); values.append(email)
    if role is not None:
        parts.append("role = ?"); values.append(role)
    if is_active is not None:
        parts.append("is_active = ?"); values.append(int(is_active))
    if hashed_password is not None:
        parts.append("hashed_password = ?"); values.append(hashed_password)
    if not parts:
        return
    parts.append("updated_at = datetime('now', 'utc')")
    values.append(user_id)
    conn.execute(f"UPDATE app_users SET {', '.join(parts)} WHERE id = ?", values)
    conn.commit()


def delete_app_user(conn: sqlite3.Connection, user_id: int) -> None:
    conn.execute("DELETE FROM app_users WHERE id = ?", (user_id,))
    conn.commit()


def count_active_admins(conn: sqlite3.Connection) -> int:
    return conn.execute(
        "SELECT COUNT(*) FROM app_users WHERE role='admin' AND is_active=1"
    ).fetchone()[0]


# ---------------------------------------------------------------------------
# Electricity data queries
# ---------------------------------------------------------------------------

def get_sim_users(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute(
        "SELECT user_id, username, display_name, location, profile_type, baseline_kwh "
        "FROM users ORDER BY user_id"
    ).fetchall()
    return [dict(r) for r in rows]


def get_latest_readings(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute("""
        SELECT u.user_id, u.display_name, u.location, u.profile_type,
               r.timestamp, r.usage_kwh, r.power_kw
        FROM electricity_readings r
        JOIN users u ON u.user_id = r.user_id
        WHERE r.reading_id IN (
            SELECT MAX(reading_id) FROM electricity_readings GROUP BY user_id
        )
        ORDER BY u.user_id
    """).fetchall()
    return [dict(r) for r in rows]


def get_summary_stats(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute("""
        SELECT u.user_id, u.display_name, u.profile_type,
               COUNT(*)                       AS total_readings,
               ROUND(SUM(r.usage_kwh), 3)     AS total_kwh,
               ROUND(AVG(r.power_kw), 4)      AS avg_power_kw,
               ROUND(MAX(r.power_kw), 4)      AS peak_power_kw,
               MIN(r.timestamp)               AS first_reading,
               MAX(r.timestamp)               AS last_reading
        FROM electricity_readings r
        JOIN users u ON u.user_id = r.user_id
        GROUP BY r.user_id
        ORDER BY total_kwh DESC
    """).fetchall()
    return [dict(r) for r in rows]


def get_timeseries(conn: sqlite3.Connection, sim_user_id: int, hours: int = 24) -> list[dict]:
    rows = conn.execute("""
        SELECT timestamp, usage_kwh, power_kw
        FROM electricity_readings
        WHERE user_id = ? AND timestamp >= datetime('now', ?)
        ORDER BY timestamp ASC
    """, (sim_user_id, f"-{hours} hours")).fetchall()
    return [dict(r) for r in rows]


def get_hourly_today(conn: sqlite3.Connection, sim_user_id: int) -> list[dict]:
    rows = conn.execute("""
        SELECT hour_of_day AS hour,
               ROUND(SUM(usage_kwh), 4) AS total_kwh,
               COUNT(*) AS readings
        FROM electricity_readings
        WHERE user_id = ? AND DATE(timestamp) = DATE('now')
        GROUP BY hour_of_day
        ORDER BY hour_of_day
    """, (sim_user_id,)).fetchall()
    filled = {h: {"hour": h, "total_kwh": 0.0, "readings": 0} for h in range(24)}
    for row in rows:
        filled[row["hour"]] = dict(row)
    return list(filled.values())


def get_dashboard_data(conn: sqlite3.Connection) -> dict:
    today_kwh = conn.execute("""
        SELECT COALESCE(ROUND(SUM(usage_kwh), 3), 0)
        FROM electricity_readings WHERE DATE(timestamp) = DATE('now')
    """).fetchone()[0]

    current_power = conn.execute("""
        SELECT COALESCE(ROUND(SUM(r.power_kw), 4), 0)
        FROM electricity_readings r
        WHERE r.reading_id IN (
            SELECT MAX(reading_id) FROM electricity_readings GROUP BY user_id
        )
    """).fetchone()[0]

    peak_row = conn.execute("""
        SELECT u.display_name AS name, ROUND(r.power_kw, 4) AS power_kw
        FROM electricity_readings r
        JOIN users u ON u.user_id = r.user_id
        WHERE r.reading_id IN (
            SELECT MAX(reading_id) FROM electricity_readings GROUP BY user_id
        )
        ORDER BY r.power_kw DESC LIMIT 1
    """).fetchone()

    readings_today = conn.execute(
        "SELECT COUNT(*) FROM electricity_readings WHERE DATE(timestamp) = DATE('now')"
    ).fetchone()[0]

    power_trend = conn.execute("""
        SELECT timestamp, ROUND(SUM(power_kw), 4) AS total_power_kw
        FROM electricity_readings
        WHERE timestamp >= datetime('now', '-2 hours')
        GROUP BY timestamp
        ORDER BY timestamp ASC
    """).fetchall()

    user_consumption = conn.execute("""
        SELECT u.display_name AS name, ROUND(SUM(r.usage_kwh), 3) AS total_kwh
        FROM electricity_readings r
        JOIN users u ON u.user_id = r.user_id
        WHERE DATE(r.timestamp) = DATE('now')
        GROUP BY r.user_id
        ORDER BY total_kwh DESC
    """).fetchall()

    return {
        "kpis": {
            "total_kwh_today": today_kwh,
            "current_total_power_kw": current_power,
            "peak_user": dict(peak_row) if peak_row else None,
            "total_readings_today": readings_today,
        },
        "system_power_trend": [dict(r) for r in power_trend],
        "user_consumption_today": [dict(r) for r in user_consumption],
    }
