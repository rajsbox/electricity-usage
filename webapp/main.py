from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.responses import FileResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.staticfiles import StaticFiles
import sqlite3

from webapp import auth, database as db
from webapp.models import (
    AdminPasswordReset, AppUserCreate, AppUserUpdate,
    AppUserResponse, DashboardResponse, HourlyBucket,
    LatestReading, LoginRequest, LoginResponse, MeResponse,
    PasswordChange, SimUser, SummaryStats, TimeseriesPoint,
)

STATIC_DIR = Path(__file__).parent / "static"

_DESCRIPTION = """
## Overview

The **EnergyTrack API** exposes time-series electricity usage data for 10 simulated
households and provides role-based web-application user management.

## Authentication

Obtain a **JWT Bearer token** from `POST /api/auth/login` and include it in the
`Authorization` header of every protected request:

```
Authorization: Bearer <token>
```

Tokens expire after **8 hours**.

## Roles

| Role | Access |
|------|--------|
| `admin` | Full access — electricity data + user management |
| `user`  | Read-only access to electricity data |

## Interactive Docs

* **Swagger UI** — [`/docs`](/docs)
* **ReDoc** — [`/redoc`](/redoc)
* **Full Reference** — [`/api-docs`](/api-docs)
"""

app = FastAPI(
    title="EnergyTrack Electricity Usage API",
    description=_DESCRIPTION,
    version="1.0.0",
    contact={"name": "EnergyTrack", "email": "admin@energytrack.example.com"},
    openapi_tags=[
        {
            "name": "auth",
            "description": "Login, current-user info, and password management.",
        },
        {
            "name": "users",
            "description": "Web-application user CRUD. **Admin role required.**",
        },
        {
            "name": "electricity",
            "description": (
                "Electricity usage data for the 10 simulated household users. "
                "Any authenticated user may read this data."
            ),
        },
    ],
)

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
security = HTTPBearer()


@app.on_event("startup")
def startup() -> None:
    db.init_app_tables()


# ── Dependencies ──────────────────────────────────────────────────────────────

def get_db():
    yield from db.get_db()


def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(security),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict:
    payload = auth.decode_token(credentials.credentials)
    if not payload:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired token")
    user = db.get_user_by_id(conn, int(payload["sub"]))
    if not user or not user["is_active"]:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "User not found or disabled")
    return user


def require_admin(current_user: dict = Depends(get_current_user)) -> dict:
    if current_user["role"] != "admin":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Admin access required")
    return current_user


# ── Static pages ──────────────────────────────────────────────────────────────

@app.get("/", include_in_schema=False)
def root() -> FileResponse:
    return FileResponse(str(STATIC_DIR / "index.html"))


@app.get("/api-docs", include_in_schema=False)
def api_reference() -> FileResponse:
    return FileResponse(str(STATIC_DIR / "api-docs.html"))


# ── Authentication ────────────────────────────────────────────────────────────

@app.post(
    "/api/auth/login",
    tags=["auth"],
    summary="Log in and receive a JWT access token",
    response_model=LoginResponse,
    responses={
        401: {"description": "Invalid credentials"},
        403: {"description": "Account is disabled"},
    },
)
def login(body: LoginRequest, conn: sqlite3.Connection = Depends(get_db)) -> dict:
    """
    Authenticate with **username** and **password**.
    Returns a Bearer JWT token valid for 8 hours, plus basic user info.
    """
    user = db.get_user_by_username(conn, body.username)
    if not user or not auth.verify_password(body.password, user["hashed_password"]):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid credentials")
    if not user["is_active"]:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Account disabled")
    token = auth.create_access_token(user["id"], user["username"], user["role"])
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": {k: user[k] for k in ("id", "username", "email", "role")},
    }


@app.get(
    "/api/auth/me",
    tags=["auth"],
    summary="Return the current authenticated user",
    response_model=MeResponse,
    responses={401: {"description": "Missing or invalid token"}},
)
def get_me(current_user: dict = Depends(get_current_user)) -> dict:
    """Return profile of the user whose JWT token was supplied."""
    return {k: current_user[k] for k in ("id", "username", "email", "role", "created_at")}


@app.post(
    "/api/auth/change-password",
    tags=["auth"],
    summary="Change the current user's own password",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={
        204: {"description": "Password changed successfully"},
        400: {"description": "Current password incorrect, or new password too short"},
        401: {"description": "Not authenticated"},
    },
)
def change_password(
    body: PasswordChange,
    current_user: dict = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> None:
    """Verify the current password, then replace it with the new one (min 6 chars)."""
    if not auth.verify_password(body.current_password, current_user["hashed_password"]):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Current password is incorrect")
    if len(body.new_password) < 6:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "New password must be at least 6 characters")
    db.update_app_user(conn, current_user["id"], hashed_password=auth.hash_password(body.new_password))


# ── User management ───────────────────────────────────────────────────────────

@app.get(
    "/api/users",
    tags=["users"],
    summary="List all web-application users",
    response_model=list[AppUserResponse],
    responses={403: {"description": "Admin role required"}},
)
def list_users(
    _: dict = Depends(require_admin),
    conn: sqlite3.Connection = Depends(get_db),
) -> list[dict]:
    """Return every registered web-app user with role and status. **Admin only.**"""
    return db.list_app_users(conn)


@app.post(
    "/api/users",
    tags=["users"],
    summary="Create a new web-application user",
    status_code=status.HTTP_201_CREATED,
    response_model=AppUserResponse,
    responses={
        409: {"description": "Username already taken"},
        400: {"description": "Password too short"},
        403: {"description": "Admin role required"},
    },
)
def create_user(
    body: AppUserCreate,
    _: dict = Depends(require_admin),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict:
    """Create a user with the given username, email, password, and role. **Admin only.**"""
    if db.get_user_by_username(conn, body.username):
        raise HTTPException(status.HTTP_409_CONFLICT, "Username already exists")
    if len(body.password) < 6:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Password must be at least 6 characters")
    new_id = db.create_app_user(conn, body.username, body.email,
                                auth.hash_password(body.password), body.role)
    user = db.get_user_by_id(conn, new_id)
    return {k: user[k] for k in ("id", "username", "email", "role", "is_active", "created_at")}


@app.put(
    "/api/users/{user_id}",
    tags=["users"],
    summary="Update a user's email, role, or active status",
    response_model=AppUserResponse,
    responses={
        404: {"description": "User not found"},
        400: {"description": "Cannot demote the last active admin"},
        403: {"description": "Admin role required"},
    },
)
def update_user(
    user_id: int,
    body: AppUserUpdate,
    admin: dict = Depends(require_admin),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict:
    """
    Update one or more fields of a user. All fields are optional — omit what
    you don't want to change. **Admin only.**

    Attempting to demote or deactivate the last active admin returns `400`.
    """
    target = db.get_user_by_id(conn, user_id)
    if not target:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")
    if (body.role == "user" or body.is_active is False) and target["role"] == "admin":
        if db.count_active_admins(conn) <= 1:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Cannot remove the last active admin")
    db.update_app_user(conn, user_id, email=body.email, role=body.role, is_active=body.is_active)
    user = db.get_user_by_id(conn, user_id)
    return {k: user[k] for k in ("id", "username", "email", "role", "is_active", "updated_at")}


@app.delete(
    "/api/users/{user_id}",
    tags=["users"],
    summary="Permanently delete a web-application user",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={
        404: {"description": "User not found"},
        400: {"description": "Cannot delete yourself or the last admin"},
        403: {"description": "Admin role required"},
    },
)
def delete_user(
    user_id: int,
    admin: dict = Depends(require_admin),
    conn: sqlite3.Connection = Depends(get_db),
) -> None:
    """
    Permanently delete a user. **Admin only.**

    * You cannot delete your own account.
    * You cannot delete the last remaining admin.
    """
    if user_id == admin["id"]:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Cannot delete your own account")
    target = db.get_user_by_id(conn, user_id)
    if not target:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")
    if target["role"] == "admin" and db.count_active_admins(conn) <= 1:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Cannot delete the last admin")
    db.delete_app_user(conn, user_id)


@app.post(
    "/api/users/{user_id}/reset-password",
    tags=["users"],
    summary="Admin-reset any user's password",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={
        404: {"description": "User not found"},
        400: {"description": "Password too short"},
        403: {"description": "Admin role required"},
    },
)
def reset_user_password(
    user_id: int,
    body: AdminPasswordReset,
    _: dict = Depends(require_admin),
    conn: sqlite3.Connection = Depends(get_db),
) -> None:
    """Override any user's password without knowing the current one. **Admin only.**"""
    if not db.get_user_by_id(conn, user_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")
    if len(body.new_password) < 6:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Password must be at least 6 characters")
    db.update_app_user(conn, user_id, hashed_password=auth.hash_password(body.new_password))


# ── Electricity data ──────────────────────────────────────────────────────────

@app.get(
    "/api/electricity/sim-users",
    tags=["electricity"],
    summary="List the 10 electricity simulation user profiles",
    response_model=list[SimUser],
    responses={401: {"description": "Not authenticated"}},
)
def sim_users(
    _: dict = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> list[dict]:
    """
    Return the 10 simulated household users whose electricity readings are
    stored in the database. Useful for populating filter dropdowns.
    """
    return db.get_sim_users(conn)


@app.get(
    "/api/electricity/latest",
    tags=["electricity"],
    summary="Latest reading for every simulation user",
    response_model=list[LatestReading],
    responses={401: {"description": "Not authenticated"}},
)
def latest_readings(
    _: dict = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> list[dict]:
    """
    Return the single most-recent electricity reading (power + energy) for
    each of the 10 simulation users. Refreshes every 5 minutes as new data
    arrives from the generator.
    """
    return db.get_latest_readings(conn)


@app.get(
    "/api/electricity/summary",
    tags=["electricity"],
    summary="All-time aggregated statistics per simulation user",
    response_model=list[SummaryStats],
    responses={401: {"description": "Not authenticated"}},
)
def summary_stats(
    _: dict = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> list[dict]:
    """
    Return totals, averages, and peaks across all stored readings for each
    simulation user, ordered by total kWh (highest consumer first).
    """
    return db.get_summary_stats(conn)


@app.get(
    "/api/electricity/timeseries",
    tags=["electricity"],
    summary="5-minute power and energy readings for one user",
    response_model=list[TimeseriesPoint],
    responses={
        400: {"description": "hours must be one of 1, 6, 12, 24, 48"},
        401: {"description": "Not authenticated"},
    },
)
def timeseries(
    sim_user_id: int,
    hours: int = 24,
    _: dict = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> list[dict]:
    """
    Return every 5-minute reading for the specified simulation user over the
    last `hours` hours, ordered oldest → newest.

    | `hours` | Points returned |
    |---------|-----------------|
    | 1       | up to 12        |
    | 6       | up to 72        |
    | 12      | up to 144       |
    | 24      | up to 288       |
    | 48      | up to 576       |
    """
    if hours not in (1, 6, 12, 24, 48):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "hours must be 1, 6, 12, 24, or 48")
    return db.get_timeseries(conn, sim_user_id, hours)


@app.get(
    "/api/electricity/hourly",
    tags=["electricity"],
    summary="Hourly kWh totals for today for one user",
    response_model=list[HourlyBucket],
    responses={401: {"description": "Not authenticated"}},
)
def hourly_today(
    sim_user_id: int,
    _: dict = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> list[dict]:
    """
    Return a 24-element array (hours 00 – 23) with the total kWh consumed
    per hour today for the specified simulation user.
    Hours with no data are included with `total_kwh: 0`.
    """
    return db.get_hourly_today(conn, sim_user_id)


@app.get(
    "/api/electricity/dashboard",
    tags=["electricity"],
    summary="Aggregated KPIs and chart data for the main dashboard",
    response_model=DashboardResponse,
    responses={401: {"description": "Not authenticated"}},
)
def dashboard(
    _: dict = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict:
    """
    Return four KPI values, the 2-hour system power trend (all users summed),
    and today's kWh breakdown per user — everything the dashboard needs in one
    request.
    """
    return db.get_dashboard_data(conn)
