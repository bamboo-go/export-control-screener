"""候補エントリの取得（一次絞り込み）。

`CandidateSource` を差し替えることで、DB（pg_trgm）とテスト用インメモリ実装を切り替えられる。
最終スコアは matcher.py（Python 側）で一貫して計算し、DB は高速な候補絞り込みのみを担う。
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.models import ListEntry
from app.screening.matcher import CandidateEntry, QueryInfo
from app.screening.normalize import normalize_name


class CandidateSource(Protocol):
    def find_candidates(self, query: QueryInfo, limit: int) -> list[CandidateEntry]: ...


def entry_to_candidate(e: ListEntry) -> CandidateEntry:
    return CandidateEntry(
        id=e.id,
        list_source=e.list_source,
        source_entry_id=e.source_entry_id,
        primary_name=e.primary_name,
        aliases=list(e.aliases or []),
        country=e.country,
        address=e.address,
        identifiers=dict(e.identifiers or {}),
    )


class InMemoryCandidateSource:
    """テスト用: 全件を候補として返す。"""

    def __init__(self, entries: Sequence[CandidateEntry]):
        self._entries = list(entries)

    def find_candidates(self, query: QueryInfo, limit: int) -> list[CandidateEntry]:
        return list(self._entries)


_CANDIDATE_SQL = text(
    """
    SELECT n.entry_id, max(similarity(n.normalized_name, :q)) AS sim
    FROM list_entry_names n
    JOIN list_entries e ON e.id = n.entry_id AND e.is_active
    WHERE n.normalized_name % :q
       OR n.compact_name = :qc
       OR (length(:qc) >= 4 AND n.compact_name LIKE '%' || :qc || '%')
       OR (length(n.compact_name) >= 4 AND :qc LIKE '%' || n.compact_name || '%')
    GROUP BY n.entry_id
    ORDER BY sim DESC
    LIMIT :limit
    """
)


class PgTrgmCandidateSource:
    """pg_trgm の類似度演算子 `%` と部分一致で候補を絞り込む。"""

    def __init__(self, session: Session, trgm_threshold: float):
        self.session = session
        self.trgm_threshold = trgm_threshold

    def find_candidates(self, query: QueryInfo, limit: int) -> list[CandidateEntry]:
        # SET LOCAL はトランザクション内のみ有効（他リクエストへ影響しない）
        self.session.execute(
            text("SELECT set_config('pg_trgm.similarity_threshold', :t, true)"),
            {"t": str(self.trgm_threshold)},
        )
        entry_ids: list[int] = []
        for raw in query.all_names():
            norm = normalize_name(raw)
            if not norm.compact:
                continue
            # 正規化後の文字列は英数字・空白のみ（LIKE のワイルドカード % _ は含まれない）
            rows = self.session.execute(
                _CANDIDATE_SQL, {"q": norm.normalized, "qc": norm.compact, "limit": limit}
            ).all()
            for row in rows:
                if row.entry_id not in entry_ids:
                    entry_ids.append(row.entry_id)

        id_values = query.identifier_values()
        if id_values:
            stmt = select(ListEntry.id).where(
                ListEntry.is_active.is_(True), ListEntry.identifier_values.overlap(id_values)
            )
            for (eid,) in self.session.execute(stmt).all():
                if eid not in entry_ids:
                    entry_ids.append(eid)

        if not entry_ids:
            return []
        entries = self.session.scalars(select(ListEntry).where(ListEntry.id.in_(entry_ids))).all()
        return [entry_to_candidate(e) for e in entries]
