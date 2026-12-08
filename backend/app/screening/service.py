"""スクリーニングのユースケース（定期 / 即時）。"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.ai.advisor import build_ai_advisor
from app.config import Settings
from app.db import session_scope
from app.models import AdhocScreeningLog, Counterparty, ScreeningDelta, ScreeningResult, ScreeningRun
from app.notify.notifier import EVENT_SCREENING_DELTA, NotificationEvent, Notifier, dispatch
from app.sanitize import safe_error_message
from app.screening.candidates import PgTrgmCandidateSource
from app.screening.delta import PreviousState, detect_deltas
from app.screening.engine import ScreeningEngine, ScreeningOutcome
from app.screening.matcher import LEVEL_NONE, QueryInfo, Thresholds

log = logging.getLogger(__name__)

PERIODIC_LOCK_KEY = 0x5C2EE7  # 定期スクリーニングの同時実行防止


def thresholds_from(settings: Settings) -> Thresholds:
    return Thresholds(high=settings.threshold_high, medium=settings.threshold_medium)


def build_engine(session: Session, settings: Settings, thresholds: Thresholds | None = None) -> ScreeningEngine:
    return ScreeningEngine(
        candidates=PgTrgmCandidateSource(session, settings.trgm_candidate_threshold),
        thresholds=thresholds or thresholds_from(settings),
        ai_advisor=build_ai_advisor(settings),
        max_candidates=settings.max_candidates,
    )


def counterparty_query(cp: Counterparty) -> QueryInfo:
    # internal_note / notify_target は照合に不要なので含めない
    return QueryInfo(
        name=cp.name,
        aliases=list(cp.aliases or []),
        country=cp.country,
        address=cp.address,
        identifiers=dict(cp.identifiers or {}),
    )


def _previous_state(session: Session, cp: Counterparty) -> PreviousState | None:
    last = session.scalars(
        select(ScreeningResult)
        .where(ScreeningResult.counterparty_id == cp.id)
        .order_by(ScreeningResult.id.desc())
        .limit(1)
    ).first()
    if last is None:
        return None
    return PreviousState(status=last.status, score=last.top_score, matched_entry_ids=frozenset(last.matched_entry_ids))


@dataclass
class PeriodicResult:
    run_id: int
    status: str
    counterparty_count: int = 0
    hit_count: int = 0
    delta_count: int = 0
    error_message: str | None = None


def run_periodic_screening(
    settings: Settings, notifier: Notifier, trigger: str, triggered_by: str | None = None
) -> PeriodicResult:
    thresholds = thresholds_from(settings)
    with session_scope() as s:
        run = ScreeningRun(
            trigger=trigger, triggered_by=triggered_by, status="RUNNING",
            threshold_high=thresholds.high, threshold_medium=thresholds.medium,
        )
        s.add(run)
        s.flush()
        run_id = run.id

    result = PeriodicResult(run_id=run_id, status="FAILED")
    delta_summaries: list[dict[str, Any]] = []
    try:
        with session_scope() as s:
            if not s.execute(text("SELECT pg_try_advisory_xact_lock(:k)"), {"k": PERIODIC_LOCK_KEY}).scalar():
                raise RuntimeError("another periodic screening is running")
            engine = build_engine(s, settings, thresholds)
            cps = s.scalars(select(Counterparty).where(Counterparty.is_active.is_(True)).order_by(Counterparty.id)).all()
            now = datetime.now(UTC)
            hit_count = delta_count = 0
            for cp in cps:
                prev = _previous_state(s, cp)
                # 定期バッチでは AI を呼ばない（コスト抑制）。必要なら delta 発生分のみ後段で要約する。
                outcome = engine.screen(counterparty_query(cp), use_ai=False)
                entry_ids = outcome.matched_entry_ids
                s.add(
                    ScreeningResult(
                        run_id=run_id, counterparty_id=cp.id, status=outcome.level, top_score=outcome.top_score,
                        matched_entry_ids=entry_ids, matches=[m.to_dict() for m in outcome.matches[:10]],
                    )
                )
                if outcome.level != LEVEL_NONE:
                    hit_count += 1
                deltas = detect_deltas(prev, outcome.level, outcome.top_score, entry_ids)
                top = outcome.matches[0].to_dict() if outcome.matches else {}
                for d in deltas:
                    delta_count += 1
                    s.add(
                        ScreeningDelta(
                            run_id=run_id, counterparty_id=cp.id, delta_type=d.delta_type,
                            previous_status=d.previous_status, current_status=d.current_status,
                            previous_score=d.previous_score, current_score=d.current_score,
                            new_entry_ids=list(d.new_entry_ids),
                            detail={"top_match": top},
                        )
                    )
                if deltas:
                    # 通知は取引先単位にまとめる（NEW_HIT と ESCALATED が同時発生しても 1 行）
                    delta_summaries.append(
                        {
                            "counterparty_id": cp.id,
                            "counterparty_name": cp.name,
                            "notify_target": cp.notify_target,
                            "delta_types": [d.delta_type for d in deltas],
                            "previous_status": deltas[0].previous_status,
                            "current_status": outcome.level,
                            "score": round(outcome.top_score, 3),
                            "top_match": {k: top.get(k) for k in ("list_source", "primary_name", "match_type")},
                        }
                    )
                cp.last_status = outcome.level
                cp.last_score = outcome.top_score
                cp.last_screened_at = now

            run = s.get(ScreeningRun, run_id)
            run.status = "SUCCESS"
            run.finished_at = datetime.now(UTC)
            run.counterparty_count = len(cps)
            run.hit_count = hit_count
            run.delta_count = delta_count
            result = PeriodicResult(run_id, "SUCCESS", len(cps), hit_count, delta_count)

            # 正常・ヒットなし（差分なし）のときは通知しない
            if delta_summaries:
                dispatch(
                    notifier,
                    NotificationEvent(
                        event_type=EVENT_SCREENING_DELTA,
                        title=f"定期スクリーニング: 要確認 {len(delta_summaries)} 社",
                        summary="新規ヒットまたはステータス悪化を検知しました。画面で内容を確認してください。",
                        details={"run_id": run_id, "deltas": delta_summaries},
                    ),
                    s,
                )
    except Exception as exc:
        msg = safe_error_message(exc)
        log.error("periodic screening failed run=%s: %s", run_id, msg)
        with session_scope() as s:
            run = s.get(ScreeningRun, run_id)
            run.status = "FAILED"
            run.finished_at = datetime.now(UTC)
            run.error_message = msg
        result.error_message = msg
    return result


def run_adhoc_screening(
    session: Session,
    settings: Settings,
    query: QueryInfo,
    executed_by: str,
    min_score: float | None,
    query_payload: dict[str, Any],
) -> tuple[AdhocScreeningLog, ScreeningOutcome]:
    engine = build_engine(session, settings)
    outcome = engine.screen(query, min_score=min_score, use_ai=True)
    entry = AdhocScreeningLog(
        executed_by=executed_by,
        query_payload=query_payload,
        match_count=len(outcome.matches),
        top_score=outcome.top_score,
        top_status=outcome.level,
        result_snapshot=[
            {k: m.to_dict()[k] for k in ("entry_id", "list_source", "source_entry_id", "primary_name", "score", "level")}
            for m in outcome.matches[:20]
        ],
    )
    session.add(entry)
    session.flush()
    return entry, outcome
