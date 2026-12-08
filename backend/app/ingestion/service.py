"""リスト取込サービス（バッチ・API・CLI 共通）。

安全策:
  * 1 件でも不正エントリ、または 0 件の取得結果なら FAILED とし DB は変更しない
    （空フィードで全件が非アクティブ化される事故を防ぐ）
  * ソース単位に advisory lock を取り、同一ソースの同時取込を防ぐ
  * ソースから消えたエントリは削除せず is_active=false にする（監査のため履歴を残す）
"""

from __future__ import annotations

import logging
import zlib
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.db import session_scope
from app.ingestion.fetchers.base import FetchError, ListEntryData, ListFetcher
from app.models import IngestionJobRun, ListEntry, ListEntryChange, ListEntryName
from app.notify.notifier import EVENT_INGESTION_FAILED, NotificationEvent, Notifier, dispatch
from app.sanitize import safe_error_message
from app.screening.matcher import identifier_values
from app.screening.normalize import normalize_name

log = logging.getLogger(__name__)


@dataclass
class IngestionResult:
    run_id: int
    list_source: str
    status: str
    fetched: int = 0
    inserted: int = 0
    updated: int = 0
    deactivated: int = 0
    error_message: str | None = None


def build_names(entry: ListEntry) -> list[ListEntryName]:
    names: list[ListEntryName] = []
    seen: set[str] = set()
    for name_type, raw in [("PRIMARY", entry.primary_name)] + [("ALIAS", a) for a in entry.aliases or []]:
        norm = normalize_name(raw)
        if not norm.compact or norm.normalized in seen:
            continue
        seen.add(norm.normalized)
        names.append(
            ListEntryName(
                name_type=name_type, original_name=raw, normalized_name=norm.normalized, compact_name=norm.compact
            )
        )
    return names


CHANGE_ADDED = "ADDED"
CHANGE_UPDATED = "UPDATED"
CHANGE_REMOVED = "REMOVED"
CHANGE_REACTIVATED = "REACTIVATED"

# 変更履歴で比較・保存する項目（raw_payload は大きく比較対象にもしない）
TRACKED_FIELDS = ("primary_name", "aliases", "country", "address", "identifiers")


def entry_snapshot(obj) -> dict:
    """ListEntry / ListEntryData から追跡対象項目のスナップショットを作る。"""
    return {
        "primary_name": obj.primary_name,
        "aliases": list(obj.aliases or []),
        "country": obj.country,
        "address": obj.address,
        "identifiers": dict(obj.identifiers or {}),
    }


def diff_fields(before: dict, after: dict) -> list[str]:
    return [f for f in TRACKED_FIELDS if before.get(f) != after.get(f)]


def _record(session: Session, run: IngestionJobRun, e: ListEntry, change_type: str,
            before: dict | None, after: dict | None, fields: list[str]) -> None:
    session.add(
        ListEntryChange(
            ingestion_run_id=run.id, list_entry=e, list_source=run.list_source,
            source_entry_id=e.source_entry_id, change_type=change_type,
            primary_name=(after or before or {}).get("primary_name") or e.primary_name,
            changed_fields=fields, before=before, after=after,
        )
    )


def _apply_entries(session: Session, run: IngestionJobRun, entries: list[ListEntryData]) -> tuple[int, int, int]:
    """取込結果を反映し、(登録数, 更新数, 削除数) を返す。登録数には REACTIVATED を含む。"""
    now = datetime.now(UTC)
    existing = {
        e.source_entry_id: e
        for e in session.scalars(select(ListEntry).where(ListEntry.list_source == run.list_source)).all()
    }
    inserted = updated = 0
    seen_ids: set[str] = set()
    for d in entries:
        if d.source_entry_id in seen_ids:
            raise FetchError(f"duplicate source_entry_id {d.source_entry_id}")
        seen_ids.add(d.source_entry_id)
        h = d.content_hash()
        after = entry_snapshot(d)
        e = existing.get(d.source_entry_id)
        if e is None:
            e = ListEntry(list_source=run.list_source, source_entry_id=d.source_entry_id)
            session.add(e)
            change, before, fields = CHANGE_ADDED, None, []
            inserted += 1
        elif e.is_active and e.content_hash == h:
            e.fetched_at = now
            e.last_ingestion_run_id = run.id
            continue
        else:
            before = entry_snapshot(e)
            fields = diff_fields(before, after)
            if not e.is_active:
                change = CHANGE_REACTIVATED
                inserted += 1
            else:
                change = CHANGE_UPDATED
                updated += 1
        e.primary_name = d.primary_name
        e.aliases = d.aliases
        e.country = d.country
        e.address = d.address
        e.identifiers = d.identifiers
        e.identifier_values = identifier_values(d.identifiers)
        e.raw_payload = d.raw_payload
        e.content_hash = h
        e.is_active = True
        e.deactivated_at = None
        e.fetched_at = now
        e.last_ingestion_run_id = run.id
        e.names = build_names(e)
        # raw_payload だけが変わった場合（追跡項目に差分なし）は履歴を残さない
        if change != CHANGE_UPDATED or fields:
            _record(session, run, e, change, before, after, fields)

    removed = 0
    for sid, e in existing.items():
        if sid in seen_ids or not e.is_active:
            continue
        e.is_active = False
        e.deactivated_at = now
        e.last_ingestion_run_id = run.id
        snap = entry_snapshot(e)
        _record(session, run, e, CHANGE_REMOVED, snap, None, [])
        removed += 1
    return inserted, updated, removed


def run_ingestion(
    fetcher: ListFetcher, notifier: Notifier, trigger: str, triggered_by: str | None = None
) -> IngestionResult:
    source = fetcher.list_source
    # 1) 実行履歴を RUNNING で先に確定させる（後続が失敗しても記録が残る）
    with session_scope() as s:
        run = IngestionJobRun(list_source=source, trigger=trigger, triggered_by=triggered_by, status="RUNNING")
        s.add(run)
        s.flush()
        run_id = run.id

    result = IngestionResult(run_id=run_id, list_source=source, status="FAILED")
    try:
        with session_scope() as s:
            lock_key = zlib.crc32(f"ingest:{source}".encode())
            if not s.execute(text("SELECT pg_try_advisory_xact_lock(:k)"), {"k": lock_key}).scalar():
                raise FetchError(f"another ingestion for {source} is running")
            entries = fetcher.fetch()
            if not entries:
                raise FetchError("source returned 0 entries; refusing to deactivate existing entries")
            for d in entries:
                d.validate()
            run = s.get(IngestionJobRun, run_id)
            inserted, updated, deactivated = _apply_entries(s, run, entries)
            run.status = "SUCCESS"
            run.finished_at = datetime.now(UTC)
            run.fetched_count = len(entries)
            run.inserted_count, run.updated_count, run.deactivated_count = inserted, updated, deactivated
        result.status = "SUCCESS"
        result.fetched, result.inserted, result.updated, result.deactivated = (
            len(entries), inserted, updated, deactivated,
        )
        log.info("ingestion %s success run=%s fetched=%s", source, run_id, len(entries))
    except Exception as exc:
        msg = safe_error_message(exc)
        result.error_message = msg
        log.error("ingestion %s failed run=%s: %s", source, run_id, msg)
        with session_scope() as s:
            run = s.get(IngestionJobRun, run_id)
            run.status = "FAILED"
            run.finished_at = datetime.now(UTC)
            run.error_message = msg
            dispatch(
                notifier,
                NotificationEvent(
                    event_type=EVENT_INGESTION_FAILED,
                    title=f"リスト取込エラー: {source}",
                    summary=msg,
                    details={"run_id": run_id, "list_source": source, "trigger": trigger},
                ),
                s,
            )
    return result
