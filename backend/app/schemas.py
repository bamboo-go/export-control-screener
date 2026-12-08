"""API 入出力スキーマ。"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

MAX_NAME = 300
MAX_ALIASES = 20


def _clean_aliases(v: list[str]) -> list[str]:
    out = []
    for a in v or []:
        a = (a or "").strip()
        if a and a not in out:
            out.append(a[:MAX_NAME])
    return out[:MAX_ALIASES]


class AdhocScreeningRequest(BaseModel):
    name: str = Field(min_length=1, max_length=MAX_NAME)
    aliases: list[str] = Field(default_factory=list, max_length=MAX_ALIASES)
    country: str | None = Field(default=None, max_length=64)
    address: str | None = Field(default=None, max_length=500)
    identifiers: dict[str, str] = Field(default_factory=dict, max_length=10)
    min_score: float | None = Field(default=None, ge=0.0, le=1.0)

    _aliases = field_validator("aliases")(_clean_aliases)


class MatchOut(BaseModel):
    entry_id: int
    list_source: str
    source_entry_id: str
    primary_name: str
    aliases: list[str]
    country: str | None
    address: str | None
    matched_name: str
    query_name: str
    match_type: str
    name_score: float
    country_adjustment: float
    score: float
    level: str
    ai_summary: str | None = None


class AdhocScreeningResponse(BaseModel):
    log_id: int
    level: str
    top_score: float
    thresholds: dict[str, float]
    matches: list[MatchOut]
    ai_assessment: dict[str, Any] | None = None


class CounterpartyIn(BaseModel):
    name: str = Field(min_length=1, max_length=MAX_NAME)
    aliases: list[str] = Field(default_factory=list, max_length=MAX_ALIASES)
    country: str | None = Field(default=None, max_length=64)
    address: str | None = Field(default=None, max_length=500)
    identifiers: dict[str, str] = Field(default_factory=dict, max_length=10)
    notify_target: str | None = Field(default=None, max_length=255)
    internal_note: str | None = Field(default=None, max_length=2000)

    _aliases = field_validator("aliases")(_clean_aliases)


class CounterpartyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    aliases: list[str]
    country: str | None
    address: str | None
    identifiers: dict[str, Any]
    notify_target: str | None
    internal_note: str | None
    last_status: str | None
    last_score: float | None
    last_screened_at: datetime | None
    is_active: bool
    updated_at: datetime


class ListEntryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    list_source: str
    source_entry_id: str
    primary_name: str
    aliases: list[str]
    country: str | None
    address: str | None
    identifiers: dict[str, Any]
    fetched_at: datetime
    first_seen_at: datetime
    deactivated_at: datetime | None
    is_active: bool


class IngestionRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    list_source: str
    trigger: str
    triggered_by: str | None
    started_at: datetime
    finished_at: datetime | None
    status: str
    fetched_count: int
    inserted_count: int
    updated_count: int
    deactivated_count: int
    error_message: str | None


class ListEntryChangeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    ingestion_run_id: int
    list_entry_id: int
    list_source: str
    source_entry_id: str
    change_type: str
    primary_name: str
    changed_fields: list[str]
    before: dict[str, Any] | None
    after: dict[str, Any] | None
    changed_at: datetime


class ListEntryChangePage(BaseModel):
    total: int
    items: list[ListEntryChangeOut]


class IngestRequest(BaseModel):
    sources: list[str] | None = None


class ScreeningRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    trigger: str
    triggered_by: str | None
    started_at: datetime
    finished_at: datetime | None
    status: str
    counterparty_count: int
    hit_count: int
    delta_count: int
    threshold_high: float
    threshold_medium: float
    error_message: str | None


class ScreeningDeltaOut(BaseModel):
    id: int
    run_id: int
    counterparty_id: int
    counterparty_name: str
    delta_type: str
    previous_status: str | None
    current_status: str
    previous_score: float | None
    current_score: float
    new_entry_ids: list[int]
    detail: dict[str, Any]
    created_at: datetime


class ScreeningResultOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    run_id: int
    counterparty_id: int
    status: str
    top_score: float
    matched_entry_ids: list[int]
    matches: list[dict[str, Any]]
    created_at: datetime


class AdhocLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    executed_by: str
    query_payload: dict[str, Any]
    match_count: int
    top_score: float
    top_status: str
    result_snapshot: list[dict[str, Any]]
    executed_at: datetime


class NotificationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    event_type: str
    channel: str
    success: bool
    title: str
    error_message: str | None
    created_at: datetime
