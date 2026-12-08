"""ORM モデル（DB スキーマ）。"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


TS = DateTime(timezone=True)


# ---------------------------------------------------------------------------
# A. 懸念事業者リスト
# ---------------------------------------------------------------------------
class ListEntry(Base):
    """各国リストのエントリ（共通スキーマ）。(list_source, source_entry_id) で一意。"""

    __tablename__ = "list_entries"
    __table_args__ = (UniqueConstraint("list_source", "source_entry_id", name="uq_list_entries_source"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    list_source: Mapped[str] = mapped_column(String(32), index=True)
    source_entry_id: Mapped[str] = mapped_column(String(128))
    primary_name: Mapped[str] = mapped_column(Text)
    aliases: Mapped[list[str]] = mapped_column(JSONB, default=list)
    country: Mapped[str | None] = mapped_column(String(64))
    address: Mapped[str | None] = mapped_column(Text)
    identifiers: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    raw_payload: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    fetched_at: Mapped[datetime] = mapped_column(TS)
    # 以下は運用上の補助列
    identifier_values: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)
    content_hash: Mapped[str] = mapped_column(String(64))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    first_seen_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())
    # ソースから消えた（削除された）日時。再登録されると NULL に戻る。履歴は list_entry_changes を参照
    deactivated_at: Mapped[datetime | None] = mapped_column(TS)
    last_ingestion_run_id: Mapped[int | None] = mapped_column(ForeignKey("ingestion_job_runs.id"))

    names: Mapped[list[ListEntryName]] = relationship(
        back_populates="entry", cascade="all, delete-orphan", passive_deletes=True
    )


class ListEntryName(Base):
    """照合用の正規化済み名称（primary + aliases）。pg_trgm GIN インデックスを張る。"""

    __tablename__ = "list_entry_names"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    entry_id: Mapped[int] = mapped_column(ForeignKey("list_entries.id", ondelete="CASCADE"), index=True)
    name_type: Mapped[str] = mapped_column(String(16))  # PRIMARY / ALIAS
    original_name: Mapped[str] = mapped_column(Text)
    normalized_name: Mapped[str] = mapped_column(Text)
    compact_name: Mapped[str] = mapped_column(Text)

    entry: Mapped[ListEntry] = relationship(back_populates="names")


class IngestionJobRun(Base):
    """リスト取込ジョブの実行履歴（終了後は変更不可・削除不可: DB トリガで保護）。"""

    __tablename__ = "ingestion_job_runs"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    list_source: Mapped[str] = mapped_column(String(32), index=True)
    trigger: Mapped[str] = mapped_column(String(16))  # SCHEDULED / API / CLI
    triggered_by: Mapped[str | None] = mapped_column(String(255))
    started_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(TS)
    status: Mapped[str] = mapped_column(String(16), default="RUNNING")  # RUNNING / SUCCESS / FAILED
    fetched_count: Mapped[int] = mapped_column(Integer, default=0)
    inserted_count: Mapped[int] = mapped_column(Integer, default=0)
    updated_count: Mapped[int] = mapped_column(Integer, default=0)
    deactivated_count: Mapped[int] = mapped_column(Integer, default=0)
    error_message: Mapped[str | None] = mapped_column(Text)


class ListEntryChange(Base):
    """リストエントリ（対象事業者）単位の変更履歴（追記専用）。

    change_type:
      ADDED       : 初めてリストに登録された
      UPDATED     : 名称・別名・国・住所・識別子のいずれかが変わった
      REMOVED     : ソースから消えた（エントリは削除せず is_active=false）
      REACTIVATED : 一度消えたエントリが再びソースに現れた
    """

    __tablename__ = "list_entry_changes"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    ingestion_run_id: Mapped[int] = mapped_column(ForeignKey("ingestion_job_runs.id"), index=True)
    list_entry_id: Mapped[int] = mapped_column(ForeignKey("list_entries.id"), index=True)
    list_source: Mapped[str] = mapped_column(String(32), index=True)
    source_entry_id: Mapped[str] = mapped_column(String(128))
    change_type: Mapped[str] = mapped_column(String(16), index=True)
    primary_name: Mapped[str] = mapped_column(Text)
    changed_fields: Mapped[list[str]] = mapped_column(JSONB, default=list)
    # 変更前後の主要項目（raw_payload は含めない）
    before: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    after: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    changed_at: Mapped[datetime] = mapped_column(TS, server_default=func.now(), index=True)

    # 新規エントリは flush 前に id が無いため relationship 経由で紐付ける
    list_entry: Mapped[ListEntry] = relationship()


# ---------------------------------------------------------------------------
# B. 取引先 / スクリーニング
# ---------------------------------------------------------------------------
class Counterparty(Base):
    __tablename__ = "counterparties"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    aliases: Mapped[list[str]] = mapped_column(JSONB, default=list)
    country: Mapped[str | None] = mapped_column(String(64))
    address: Mapped[str | None] = mapped_column(Text)
    identifiers: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    notify_target: Mapped[str | None] = mapped_column(String(255))
    # 社内メモ。機微情報になり得るため AI 連携・通知には決して送らない。
    internal_note: Mapped[str | None] = mapped_column(Text)
    last_status: Mapped[str | None] = mapped_column(String(16))  # NONE / MEDIUM / HIGH
    last_score: Mapped[float | None] = mapped_column(Float)
    last_screened_at: Mapped[datetime | None] = mapped_column(TS)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(TS, server_default=func.now(), onupdate=func.now())


class ScreeningRun(Base):
    """定期スクリーニングの実行単位（終了後は変更不可）。"""

    __tablename__ = "screening_runs"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    trigger: Mapped[str] = mapped_column(String(16))
    triggered_by: Mapped[str | None] = mapped_column(String(255))
    started_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(TS)
    status: Mapped[str] = mapped_column(String(16), default="RUNNING")
    counterparty_count: Mapped[int] = mapped_column(Integer, default=0)
    hit_count: Mapped[int] = mapped_column(Integer, default=0)
    delta_count: Mapped[int] = mapped_column(Integer, default=0)
    threshold_high: Mapped[float] = mapped_column(Float)
    threshold_medium: Mapped[float] = mapped_column(Float)
    error_message: Mapped[str | None] = mapped_column(Text)


class ScreeningResult(Base):
    """定期スクリーニングの取引先ごとの結果（追記専用）。"""

    __tablename__ = "screening_results"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("screening_runs.id"), index=True)
    counterparty_id: Mapped[int] = mapped_column(ForeignKey("counterparties.id"), index=True)
    status: Mapped[str] = mapped_column(String(16))
    top_score: Mapped[float] = mapped_column(Float)
    matched_entry_ids: Mapped[list[int]] = mapped_column(JSONB, default=list)
    matches: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    created_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())


class ScreeningDelta(Base):
    """前回結果からの差分（新規ヒット / ステータス悪化）。追記専用。"""

    __tablename__ = "screening_deltas"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("screening_runs.id"), index=True)
    counterparty_id: Mapped[int] = mapped_column(ForeignKey("counterparties.id"), index=True)
    delta_type: Mapped[str] = mapped_column(String(16))  # NEW_HIT / ESCALATED
    previous_status: Mapped[str | None] = mapped_column(String(16))
    current_status: Mapped[str] = mapped_column(String(16))
    previous_score: Mapped[float | None] = mapped_column(Float)
    current_score: Mapped[float] = mapped_column(Float)
    new_entry_ids: Mapped[list[int]] = mapped_column(JSONB, default=list)
    detail: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())


class AdhocScreeningLog(Base):
    """画面からの即時照合の実行履歴（追記専用）。"""

    __tablename__ = "adhoc_screening_logs"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    executed_by: Mapped[str] = mapped_column(String(255), index=True)
    query_payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    match_count: Mapped[int] = mapped_column(Integer)
    top_score: Mapped[float] = mapped_column(Float)
    top_status: Mapped[str] = mapped_column(String(16))
    result_snapshot: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    executed_at: Mapped[datetime] = mapped_column(TS, server_default=func.now(), index=True)


# ---------------------------------------------------------------------------
# C. 通知
# ---------------------------------------------------------------------------
class NotificationLog(Base):
    """通知の発火履歴（追記専用）。送信先 URL 等のシークレットは保存しない。"""

    __tablename__ = "notification_logs"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    event_type: Mapped[str] = mapped_column(String(48))
    channel: Mapped[str] = mapped_column(String(32))
    success: Mapped[bool] = mapped_column(Boolean)
    title: Mapped[str] = mapped_column(Text)
    error_message: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())


# ---------------------------------------------------------------------------
# D. 取引先調査レポート
# ---------------------------------------------------------------------------
class ReportExport(Base):
    """取引先調査レポート（PDF）の出力記録（追記専用）。

    調査内容そのものは保存せず、内容のハッシュ値だけを残す。PDF にも同じ値を印字するので、
    手元の JSON/PDF がどの出力に当たるかを後から照合できる。
    """

    __tablename__ = "report_exports"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    document_id: Mapped[str] = mapped_column(String(64), index=True)
    subject_name: Mapped[str] = mapped_column(Text)
    schema_version: Mapped[int] = mapped_column(Integer)
    content_sha256: Mapped[str] = mapped_column(String(64))
    unverified_sections: Mapped[list[str]] = mapped_column(JSONB, default=list)
    screening_count: Mapped[int] = mapped_column(Integer)
    exported_by: Mapped[str] = mapped_column(String(255), index=True)
    exported_at: Mapped[datetime] = mapped_column(TS, server_default=func.now(), index=True)
