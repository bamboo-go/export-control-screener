"""DB 接続とスキーマ初期化。

PoC のため Alembic は使わず、起動時に `create_all` + 追加 DDL（拡張・インデックス・監査保護トリガ）を
冪等に適用する。本番化時は Alembic 等のマイグレーションツールへ移行すること。
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings

log = logging.getLogger(__name__)

_engine: Engine | None = None
_SessionLocal: sessionmaker[Session] | None = None


def get_engine() -> Engine:
    global _engine, _SessionLocal
    if _engine is None:
        url = get_settings().database_url.get_secret_value()
        _engine = create_engine(url, pool_pre_ping=True, future=True)
        _SessionLocal = sessionmaker(bind=_engine, expire_on_commit=False)
    return _engine


def session_factory() -> sessionmaker[Session]:
    get_engine()
    assert _SessionLocal is not None
    return _SessionLocal


@contextmanager
def session_scope() -> Iterator[Session]:
    session = session_factory()()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def get_db() -> Iterator[Session]:
    """FastAPI 依存性。"""
    session = session_factory()()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


# 監査・履歴テーブルの意図しない上書き/削除を DB レベルで防ぐ。
#  - 追記専用テーブル: UPDATE / DELETE を全面禁止
#  - 実行履歴テーブル: RUNNING 状態の行のみ 1 回だけ終了状態へ更新可、DELETE 禁止
_EXTRA_DDL = [
    "CREATE EXTENSION IF NOT EXISTS pg_trgm",
    # 既存 DB への列追加（create_all は既存テーブルに列を足さないため）
    "ALTER TABLE list_entries ADD COLUMN IF NOT EXISTS deactivated_at timestamptz",
    "CREATE INDEX IF NOT EXISTS ix_list_entry_names_norm_trgm ON list_entry_names USING gin (normalized_name gin_trgm_ops)",
    "CREATE INDEX IF NOT EXISTS ix_list_entry_names_compact ON list_entry_names (compact_name)",
    "CREATE INDEX IF NOT EXISTS ix_list_entries_identifier_values ON list_entries USING gin (identifier_values)",
    """
    CREATE OR REPLACE FUNCTION audit_append_only() RETURNS trigger AS $$
    BEGIN
      RAISE EXCEPTION 'table % is append-only (% not allowed)', TG_TABLE_NAME, TG_OP;
    END;
    $$ LANGUAGE plpgsql
    """,
    """
    CREATE OR REPLACE FUNCTION audit_finish_once() RETURNS trigger AS $$
    BEGIN
      IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'table % does not allow DELETE', TG_TABLE_NAME;
      END IF;
      IF OLD.status <> 'RUNNING' THEN
        RAISE EXCEPTION 'finished run in % cannot be modified', TG_TABLE_NAME;
      END IF;
      IF NEW.id <> OLD.id OR NEW.started_at <> OLD.started_at THEN
        RAISE EXCEPTION 'immutable columns changed in %', TG_TABLE_NAME;
      END IF;
      RETURN NEW;
    END;
    $$ LANGUAGE plpgsql
    """,
]

_APPEND_ONLY_TABLES = ["report_exports", "list_entry_changes", "screening_results", "screening_deltas", "adhoc_screening_logs", "notification_logs"]
_FINISH_ONCE_TABLES = ["ingestion_job_runs", "screening_runs"]


def init_db() -> None:
    """テーブル・拡張・トリガを冪等に作成する。"""
    from app import models  # noqa: F401  (モデル登録)
    from app.models import Base

    engine = get_engine()
    with engine.begin() as conn:
        # api / worker 同時起動時の DDL 競合（CREATE EXTENSION の一意制約違反等）を避ける
        conn.execute(text("SELECT pg_advisory_xact_lock(424242)"))
        # pg_trgm は gin_trgm_ops を使うインデックスより先に必要
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS pg_trgm"))
        Base.metadata.create_all(conn)
        for ddl in _EXTRA_DDL:
            conn.execute(text(ddl))
        for t in _APPEND_ONLY_TABLES:
            conn.execute(text(f"DROP TRIGGER IF EXISTS trg_{t}_append_only ON {t}"))
            conn.execute(
                text(
                    f"CREATE TRIGGER trg_{t}_append_only BEFORE UPDATE OR DELETE ON {t} "
                    "FOR EACH ROW EXECUTE FUNCTION audit_append_only()"
                )
            )
        for t in _FINISH_ONCE_TABLES:
            conn.execute(text(f"DROP TRIGGER IF EXISTS trg_{t}_finish_once ON {t}"))
            conn.execute(
                text(
                    f"CREATE TRIGGER trg_{t}_finish_once BEFORE UPDATE OR DELETE ON {t} "
                    "FOR EACH ROW EXECUTE FUNCTION audit_finish_once()"
                )
            )
    log.info("database schema initialized")
