from pydantic import BaseModel, EmailStr, Field
from typing import Optional, Literal


# ── Request bodies ───────────────────────────────────────────────────────────

class LoginRequest(BaseModel):
    username: str = Field(..., examples=["admin"])
    password: str = Field(..., examples=["admin123"])


class AppUserCreate(BaseModel):
    username: str          = Field(..., min_length=3, examples=["jane_doe"])
    email:    EmailStr     = Field(..., examples=["jane@example.com"])
    password: str          = Field(..., min_length=6, examples=["s3cur3pass"])
    role:     Literal["admin", "user"] = Field("user", examples=["user"])


class AppUserUpdate(BaseModel):
    email:     Optional[EmailStr]              = Field(None, examples=["new@example.com"])
    role:      Optional[Literal["admin","user"]] = Field(None, examples=["admin"])
    is_active: Optional[bool]                  = Field(None, examples=[True])


class PasswordChange(BaseModel):
    current_password: str = Field(..., examples=["oldpass"])
    new_password:     str = Field(..., min_length=6, examples=["newpass123"])


class AdminPasswordReset(BaseModel):
    new_password: str = Field(..., min_length=6, examples=["resetpass1"])


# ── Response models ───────────────────────────────────────────────────────────

class UserInfo(BaseModel):
    id:       int
    username: str
    email:    str
    role:     str

    model_config = {"json_schema_extra": {"example": {
        "id": 1, "username": "admin",
        "email": "admin@electricity.local", "role": "admin",
    }}}


class LoginResponse(BaseModel):
    access_token: str
    token_type:   str = "bearer"
    user:         UserInfo

    model_config = {"json_schema_extra": {"example": {
        "access_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxIn0.abc",
        "token_type": "bearer",
        "user": {"id": 1, "username": "admin",
                 "email": "admin@electricity.local", "role": "admin"},
    }}}


class MeResponse(BaseModel):
    id:         int
    username:   str
    email:      str
    role:       str
    created_at: str

    model_config = {"json_schema_extra": {"example": {
        "id": 1, "username": "admin", "email": "admin@electricity.local",
        "role": "admin", "created_at": "2026-05-16T10:00:00",
    }}}


class AppUserResponse(BaseModel):
    id:         int
    username:   str
    email:      str
    role:       str
    is_active:  bool
    created_at: str
    updated_at: Optional[str] = None

    model_config = {"json_schema_extra": {"example": {
        "id": 2, "username": "jane_doe", "email": "jane@example.com",
        "role": "user", "is_active": True,
        "created_at": "2026-05-16T12:00:00", "updated_at": "2026-05-16T12:00:00",
    }}}


class SimUser(BaseModel):
    user_id:      int
    username:     str
    display_name: str
    location:     str
    profile_type: str
    baseline_kwh: float

    model_config = {"json_schema_extra": {"example": {
        "user_id": 1, "username": "alice_chen", "display_name": "Alice Chen",
        "location": "New York, NY", "profile_type": "early_bird", "baseline_kwh": 0.85,
    }}}


class LatestReading(BaseModel):
    user_id:      int
    display_name: str
    location:     str
    profile_type: str
    timestamp:    str
    usage_kwh:    float
    power_kw:     float

    model_config = {"json_schema_extra": {"example": {
        "user_id": 1, "display_name": "Alice Chen", "location": "New York, NY",
        "profile_type": "early_bird", "timestamp": "2026-05-16T14:35:00Z",
        "usage_kwh": 0.0948, "power_kw": 1.1376,
    }}}


class SummaryStats(BaseModel):
    user_id:       int
    display_name:  str
    profile_type:  str
    total_readings: int
    total_kwh:     float
    avg_power_kw:  float
    peak_power_kw: float
    first_reading: Optional[str]
    last_reading:  Optional[str]


class TimeseriesPoint(BaseModel):
    timestamp: str
    usage_kwh: float
    power_kw:  float


class HourlyBucket(BaseModel):
    hour:      int
    total_kwh: float
    readings:  int


class PeakUser(BaseModel):
    name:     str
    power_kw: float


class DashboardKPIs(BaseModel):
    total_kwh_today:         float
    current_total_power_kw:  float
    peak_user:               Optional[PeakUser]
    total_readings_today:    int


class PowerTrendPoint(BaseModel):
    timestamp:      str
    total_power_kw: float


class UserConsumption(BaseModel):
    name:      str
    total_kwh: float


class DashboardResponse(BaseModel):
    kpis:                  DashboardKPIs
    system_power_trend:    list[PowerTrendPoint]
    user_consumption_today: list[UserConsumption]
