"""REST API。

権限:
  viewer   : 参照系すべて
  operator : + 即時スクリーニング、取引先の登録/更新、定期スクリーニングの手動実行
  admin    : + リスト取込の手動実行、取引先の無効化、全ユーザーの照合履歴・通知履歴の参照
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.auth.core import ROLE_ADMIN, ROLE_OPERATOR, ROLE_VIEWER, Principal
from app.auth.deps import current_principal, require_role
from app.config import get_settings
from app.db import get_db
from app.ingestion.registry import build_registry
from app.ingestion.service import run_ingestion
from app.models import (
    AdhocScreeningLog,
    Counterparty,
    IngestionJobRun,
    ListEntry,
    ListEntryChange,
    NotificationLog,
    ScreeningDelta,
    ScreeningResult,
    ScreeningRun,
)
from app.notify.notifier import build_notifier
from app.schemas import (
    AdhocLogOut,
    AdhocScreeningRequest,
    AdhocScreeningResponse,
    CounterpartyIn,
    CounterpartyOut,
    IngestionRunOut,
    IngestRequest,
    ListEntryChangePage,
    ListEntryOut,
    MatchOut,
    NotificationOut,
    ScreeningDeltaOut,
    ScreeningResultOut,
    ScreeningRunOut,
)
from app.screening.matcher import QueryInfo
from app.screening.service import run_adhoc_screening, run_periodic_screening

router = APIRouter(prefix="/api")

viewer = require_role(ROLE_VIEWER)
operator = require_role(ROLE_OPERATOR)
admin = require_role(ROLE_ADMIN)


# --- 共通 ---------------------------------------------------------------------
@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/me")
def me(p: Principal = Depends(current_principal)) -> dict[str, Any]:
    return {"username": p.username, "subject": p.subject, "roles": sorted(p.roles), "effective_roles": p.effective_roles}


@router.get("/settings")
def public_settings(_: Principal = Depends(viewer)) -> dict[str, Any]:
    s = get_settings()
    return {
        "threshold_high": s.threshold_high,
        "threshold_medium": s.threshold_medium,
        "ai_enabled": s.ai_enabled,
        "list_sources": sorted(build_registry(s).keys()),
    }


# --- 即時スクリーニング --------------------------------------------------------
@router.post("/screening/adhoc", response_model=AdhocScreeningResponse)
def adhoc_screening(
    req: AdhocScreeningRequest, p: Principal = Depends(operator), db: Session = Depends(get_db)
) -> AdhocScreeningResponse:
    s = get_settings()
    query = QueryInfo(
        name=req.name.strip(), aliases=req.aliases, country=req.country, address=req.address,
        identifiers=req.identifiers,
    )
    log_entry, outcome = run_adhoc_screening(
        db, s, query, executed_by=p.username, min_score=req.min_score, query_payload=req.model_dump()
    )
    return AdhocScreeningResponse(
        log_id=log_entry.id,
        level=outcome.level,
        top_score=round(outcome.top_score, 4),
        thresholds={"high": s.threshold_high, "medium": s.threshold_medium},
        matches=[MatchOut(**m.to_dict()) for m in outcome.matches],
        ai_assessment=outcome.ai_assessment,
    )


@router.get("/screening/adhoc-logs", response_model=list[AdhocLogOut])
def adhoc_logs(
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    p: Principal = Depends(viewer),
    db: Session = Depends(get_db),
) -> list[AdhocScreeningLog]:
    stmt = select(AdhocScreeningLog).order_by(AdhocScreeningLog.id.desc()).limit(limit).offset(offset)
    if not p.has_role(ROLE_ADMIN):
        stmt = stmt.where(AdhocScreeningLog.executed_by == p.username)
    return list(db.scalars(stmt).all())


# --- 定期スクリーニング --------------------------------------------------------
@router.post("/screening/periodic/run")
def periodic_run(p: Principal = Depends(operator)) -> dict[str, Any]:
    s = get_settings()
    r = run_periodic_screening(s, build_notifier(s), trigger="API", triggered_by=p.username)
    if r.status != "SUCCESS":
        raise HTTPException(status_code=409, detail={"run_id": r.run_id, "error": r.error_message})
    return r.__dict__


@router.get("/screening/runs", response_model=list[ScreeningRunOut])
def screening_runs(
    limit: int = Query(30, ge=1, le=200), _: Principal = Depends(viewer), db: Session = Depends(get_db)
) -> list[ScreeningRun]:
    return list(db.scalars(select(ScreeningRun).order_by(ScreeningRun.id.desc()).limit(limit)).all())


@router.get("/screening/deltas", response_model=list[ScreeningDeltaOut])
def screening_deltas(
    run_id: int | None = None,
    limit: int = Query(100, ge=1, le=500),
    _: Principal = Depends(viewer),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    stmt = (
        select(ScreeningDelta, Counterparty.name)
        .join(Counterparty, Counterparty.id == ScreeningDelta.counterparty_id)
        .order_by(ScreeningDelta.id.desc())
        .limit(limit)
    )
    if run_id is not None:
        stmt = stmt.where(ScreeningDelta.run_id == run_id)
    out = []
    for d, name in db.execute(stmt).all():
        row = {c.name: getattr(d, c.name) for c in ScreeningDelta.__table__.columns}
        row["counterparty_name"] = name
        out.append(row)
    return out


# --- 取引先 -------------------------------------------------------------------
@router.get("/counterparties", response_model=list[CounterpartyOut])
def list_counterparties(
    q: str | None = Query(None, max_length=100),
    status: str | None = Query(None, pattern="^(NONE|MEDIUM|HIGH)$"),
    include_inactive: bool = False,
    _: Principal = Depends(viewer),
    db: Session = Depends(get_db),
) -> list[Counterparty]:
    stmt = select(Counterparty).order_by(Counterparty.id)
    if not include_inactive:
        stmt = stmt.where(Counterparty.is_active.is_(True))
    if q:
        stmt = stmt.where(Counterparty.name.ilike(f"%{_escape_like(q)}%", escape="\\"))
    if status:
        stmt = stmt.where(Counterparty.last_status == status)
    return list(db.scalars(stmt).all())


@router.post("/counterparties", response_model=CounterpartyOut, status_code=201)
def create_counterparty(
    body: CounterpartyIn, _: Principal = Depends(operator), db: Session = Depends(get_db)
) -> Counterparty:
    cp = Counterparty(**body.model_dump())
    db.add(cp)
    db.flush()
    db.refresh(cp)
    return cp


@router.put("/counterparties/{cp_id}", response_model=CounterpartyOut)
def update_counterparty(
    cp_id: int, body: CounterpartyIn, _: Principal = Depends(operator), db: Session = Depends(get_db)
) -> Counterparty:
    cp = db.get(Counterparty, cp_id)
    if cp is None:
        raise HTTPException(404, "not found")
    for k, v in body.model_dump().items():
        setattr(cp, k, v)
    db.flush()
    db.refresh(cp)
    return cp


@router.delete("/counterparties/{cp_id}", status_code=204, response_class=Response)
def deactivate_counterparty(cp_id: int, _: Principal = Depends(admin), db: Session = Depends(get_db)) -> Response:
    # 履歴（screening_results 等）を保持するため物理削除はしない
    cp = db.get(Counterparty, cp_id)
    if cp is None:
        raise HTTPException(404, "not found")
    cp.is_active = False
    return Response(status_code=204)


@router.get("/counterparties/{cp_id}/results", response_model=list[ScreeningResultOut])
def counterparty_results(
    cp_id: int, limit: int = Query(20, ge=1, le=200), _: Principal = Depends(viewer), db: Session = Depends(get_db)
) -> list[ScreeningResult]:
    return list(
        db.scalars(
            select(ScreeningResult)
            .where(ScreeningResult.counterparty_id == cp_id)
            .order_by(ScreeningResult.id.desc())
            .limit(limit)
        ).all()
    )


# --- リスト取込 ---------------------------------------------------------------
@router.get("/lists/sources")
def list_sources(_: Principal = Depends(viewer), db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    registry = build_registry(get_settings())
    counts = dict(
        db.execute(
            select(ListEntry.list_source, func.count()).where(ListEntry.is_active.is_(True)).group_by(ListEntry.list_source)
        ).all()
    )
    out = []
    for code, fetcher in sorted(registry.items()):
        last = db.scalars(
            select(IngestionJobRun).where(IngestionJobRun.list_source == code).order_by(IngestionJobRun.id.desc()).limit(1)
        ).first()
        out.append(
            {
                "list_source": code,
                "fetcher": fetcher.describe(),
                "active_entries": counts.get(code, 0),
                "last_run": IngestionRunOut.model_validate(last).model_dump() if last else None,
            }
        )
    return out


@router.get("/lists/entries", response_model=list[ListEntryOut])
def list_entries(
    source: str | None = Query(None, max_length=32),
    q: str | None = Query(None, max_length=100),
    include_inactive: bool = False,
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    _: Principal = Depends(viewer),
    db: Session = Depends(get_db),
) -> list[ListEntry]:
    stmt = select(ListEntry).order_by(ListEntry.list_source, ListEntry.id)
    if not include_inactive:
        stmt = stmt.where(ListEntry.is_active.is_(True))
    if source:
        stmt = stmt.where(ListEntry.list_source == source)
    if q:
        stmt = stmt.where(
            or_(
                ListEntry.primary_name.ilike(f"%{_escape_like(q)}%", escape="\\"),
                ListEntry.source_entry_id == q,
            )
        )
    return list(db.scalars(stmt.limit(limit).offset(offset)).all())


CHANGE_TYPES = "^(ADDED|UPDATED|REMOVED|REACTIVATED)$"


@router.get("/lists/changes", response_model=ListEntryChangePage)
def list_entry_changes(
    source: str | None = Query(None, max_length=32),
    change_type: str | None = Query(None, pattern=CHANGE_TYPES),
    run_id: int | None = None,
    entry_id: int | None = None,
    q: str | None = Query(None, max_length=100, description="名称（部分一致）またはソース ID（完全一致）"),
    date_from: date | None = Query(None, description="この日（JST）以降"),
    date_to: date | None = Query(None, description="この日（JST）まで"),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    _: Principal = Depends(viewer),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """リストエントリ（対象事業者）単位の登録・更新・削除履歴。全ロール参照可。"""
    conds = []
    if source:
        conds.append(ListEntryChange.list_source == source)
    if change_type:
        conds.append(ListEntryChange.change_type == change_type)
    if run_id is not None:
        conds.append(ListEntryChange.ingestion_run_id == run_id)
    if entry_id is not None:
        conds.append(ListEntryChange.list_entry_id == entry_id)
    if q:
        conds.append(
            or_(
                ListEntryChange.primary_name.ilike(f"%{_escape_like(q)}%", escape="\\"),
                ListEntryChange.source_entry_id == q,
            )
        )
    tz = ZoneInfo(get_settings().scheduler_timezone)
    if date_from:
        conds.append(ListEntryChange.changed_at >= datetime.combine(date_from, time.min, tz))
    if date_to:
        conds.append(ListEntryChange.changed_at < datetime.combine(date_to + timedelta(days=1), time.min, tz))

    total = db.scalar(select(func.count()).select_from(ListEntryChange).where(*conds)) or 0
    items = db.scalars(
        select(ListEntryChange).where(*conds).order_by(ListEntryChange.id.desc()).limit(limit).offset(offset)
    ).all()
    return {"total": total, "items": list(items)}


@router.post("/lists/ingest")
def ingest(body: IngestRequest, p: Principal = Depends(admin)) -> list[dict[str, Any]]:
    s = get_settings()
    registry = build_registry(s)
    sources = body.sources or sorted(registry.keys())
    unknown = [x for x in sources if x not in registry]
    if unknown:
        raise HTTPException(400, f"unknown list source: {', '.join(unknown)}")
    notifier = build_notifier(s)
    return [run_ingestion(registry[src], notifier, trigger="API", triggered_by=p.username).__dict__ for src in sources]


@router.get("/lists/jobs", response_model=list[IngestionRunOut])
def ingestion_jobs(
    limit: int = Query(50, ge=1, le=500), _: Principal = Depends(viewer), db: Session = Depends(get_db)
) -> list[IngestionJobRun]:
    return list(db.scalars(select(IngestionJobRun).order_by(IngestionJobRun.id.desc()).limit(limit)).all())


# --- 通知履歴 -----------------------------------------------------------------
@router.get("/notifications", response_model=list[NotificationOut])
def notifications(
    limit: int = Query(50, ge=1, le=500), _: Principal = Depends(admin), db: Session = Depends(get_db)
) -> list[NotificationLog]:
    return list(db.scalars(select(NotificationLog).order_by(NotificationLog.id.desc()).limit(limit)).all())


def _escape_like(s: str) -> str:
    return s.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
