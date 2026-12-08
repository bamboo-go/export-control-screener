"""取込の変更履歴（list_entry_changes）の結合テスト。

PostgreSQL が必要。DATABASE_URL のサーバーに専用 DB `screener_test` を作って使う
（開発データを汚さない）。DB に接続できない環境ではスキップする。
  docker compose exec api pytest tests/test_ingestion_history_db.py
"""

import os
import uuid
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import make_url

from app.ingestion.fetchers.base import ListEntryData, ListFetcher
from app.ingestion.service import diff_fields, entry_snapshot


def test_diff_fields_only_tracked():
    a = entry_snapshot(ListEntryData("1", "Foo", ["A"], "CN", "x", {"lei": "1"}, {"raw": 1}))
    b = entry_snapshot(ListEntryData("1", "Foo", ["A", "B"], "HK", "x", {"lei": "1"}, {"raw": 2}))
    assert diff_fields(a, b) == ["aliases", "country"]
    assert "raw_payload" not in a


@pytest.fixture(scope="module")
def test_db():
    url = os.environ.get("DATABASE_URL")
    if not url:
        pytest.skip("DATABASE_URL not set")
    base = make_url(url)
    try:
        admin = create_engine(base, isolation_level="AUTOCOMMIT")
        with admin.connect() as c:
            if not c.execute(text("SELECT 1 FROM pg_database WHERE datname='screener_test'")).scalar():
                c.execute(text("CREATE DATABASE screener_test"))
        admin.dispose()
    except Exception as exc:
        pytest.skip(f"database not available: {type(exc).__name__}")

    from app import config, db

    os.environ["DATABASE_URL"] = base.set(database="screener_test").render_as_string(hide_password=False)
    config.get_settings.cache_clear()
    db._engine = None
    db.init_db()
    yield db
    db.get_engine().dispose()
    db._engine = None
    os.environ["DATABASE_URL"] = url
    config.get_settings.cache_clear()


class ListFetcherStub(ListFetcher):
    def __init__(self, source, entries):
        self.list_source = source
        self.entries = entries

    def fetch(self):
        return self.entries


class NullNotifier:
    channel = "null"

    def notify(self, event):
        return []


def test_change_history_lifecycle(test_db):
    from app.ingestion.service import run_ingestion
    from app.models import ListEntry, ListEntryChange

    src = f"T{uuid.uuid4().hex[:8]}"  # 追記専用で消せないため、毎回別ソースにする
    n = NullNotifier()

    def ingest(*entries):
        r = run_ingestion(ListFetcherStub(src, list(entries)), n, trigger="CLI", triggered_by="pytest")
        assert r.status == "SUCCESS", r.error_message
        return r

    a1 = ListEntryData("A", "Alpha Trading Ltd", ["Alpha"], "CN")
    b1 = ListEntryData("B", "Beta Corp", [], "RU")
    r1 = ingest(a1, b1)
    assert (r1.inserted, r1.updated, r1.deactivated) == (2, 0, 0)

    r2 = ingest(a1, b1)  # 変化なし → 履歴なし
    a2 = ListEntryData("A", "Alpha Trading Ltd", ["Alpha", "Alfa"], "HK", raw_payload={"x": 1})
    r3 = ingest(a2)  # A は更新、B は削除
    assert (r3.inserted, r3.updated, r3.deactivated) == (0, 1, 1)
    r4 = ingest(a2, b1)  # B が再登録
    assert (r4.inserted, r4.updated, r4.deactivated) == (1, 0, 0)

    with test_db.session_scope() as s:
        rows = s.scalars(
            select(ListEntryChange).where(ListEntryChange.list_source == src).order_by(ListEntryChange.id)
        ).all()
        got = [(c.ingestion_run_id, c.source_entry_id, c.change_type, c.changed_fields) for c in rows]
        assert got == [
            (r1.run_id, "A", "ADDED", []),
            (r1.run_id, "B", "ADDED", []),
            (r3.run_id, "A", "UPDATED", ["aliases", "country"]),
            (r3.run_id, "B", "REMOVED", []),
            (r4.run_id, "B", "REACTIVATED", []),
        ]
        assert not any(c.ingestion_run_id == r2.run_id for c in rows)
        upd = rows[2]
        assert upd.before["country"] == "CN" and upd.after["country"] == "HK"
        removed = rows[3]
        assert removed.before["primary_name"] == "Beta Corp" and removed.after is None
        b = s.scalars(select(ListEntry).where(ListEntry.list_source == src, ListEntry.source_entry_id == "B")).one()
        assert b.is_active and b.deactivated_at is None

    # 履歴は追記専用
    with pytest.raises(Exception):
        with test_db.session_scope() as s:
            s.execute(text("DELETE FROM list_entry_changes WHERE list_source = :s"), {"s": src})
