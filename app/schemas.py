from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field


class LinkCreate(BaseModel):
    original_url: str
    alias: str | None = None
    expires_at: AwareDatetime | None = None
    password: str | None = Field(default=None, min_length=4, max_length=128)
    track_clicks: bool = True


class InspectRequest(BaseModel):
    original_url: str


class RiskOut(BaseModel):
    model_config = ConfigDict(from_attributes=True, protected_namespaces=())
    score: float | None
    action: Literal["allow", "warn", "block"]
    reasons: list[str]
    model_version: str | None


class LinkCreated(BaseModel):
    code: str
    short_url: str
    original_url: str
    created_at: AwareDatetime
    expires_at: AwareDatetime | None
    has_password: bool
    track_clicks: bool
    manage_token: str
    risk: RiskOut


class LinkKey(BaseModel):
    code: str
    manage_token: str


class SummaryRequest(BaseModel):
    links: list[LinkKey] = Field(max_length=100)


class LinkSummary(BaseModel):
    code: str
    status: Literal["active", "expired", "disabled"]
    clicks: int
    track_clicks: bool


class Summary(BaseModel):
    links: list[LinkSummary]


class DayClicks(BaseModel):
    date: str
    clicks: int


class LinkStats(BaseModel):
    code: str
    original_url: str
    created_at: AwareDatetime
    expires_at: AwareDatetime | None
    status: Literal["active", "expired", "disabled"]
    clicks: int
    bot_clicks: int
    daily_unique_visitors: int
    by_day: list[DayClicks]
    devices: dict[str, int]
    referrers: dict[str, int]
