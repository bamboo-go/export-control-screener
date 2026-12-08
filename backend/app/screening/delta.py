"""前回スキャン結果との差分（デルタ）検出。純粋関数。

  * NEW_HIT   : 前回マッチしていなかったリストエントリが今回 MEDIUM 以上でマッチした
                （初回スキャンでのヒットもこれに該当）
  * ESCALATED : 判定レベルが悪化した（NONE→MEDIUM, NONE→HIGH, MEDIUM→HIGH）
両方に該当する場合は 2 件のデルタを返す。改善（HIGH→NONE 等）は通知対象外のため返さない。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.screening.matcher import LEVEL_RANK

DELTA_NEW_HIT = "NEW_HIT"
DELTA_ESCALATED = "ESCALATED"


@dataclass(frozen=True)
class PreviousState:
    status: str | None
    score: float | None
    matched_entry_ids: frozenset[int] = field(default_factory=frozenset)


@dataclass(frozen=True)
class Delta:
    delta_type: str
    previous_status: str | None
    current_status: str
    previous_score: float | None
    current_score: float
    new_entry_ids: tuple[int, ...] = ()


def detect_deltas(
    previous: PreviousState | None,
    current_status: str,
    current_score: float,
    current_entry_ids: list[int],
) -> list[Delta]:
    prev = previous or PreviousState(status=None, score=None)
    deltas: list[Delta] = []

    new_ids = tuple(sorted(set(current_entry_ids) - set(prev.matched_entry_ids)))
    if new_ids:
        deltas.append(
            Delta(DELTA_NEW_HIT, prev.status, current_status, prev.score, current_score, new_ids)
        )

    if LEVEL_RANK.get(current_status, 0) > LEVEL_RANK.get(prev.status, 0):
        deltas.append(
            Delta(DELTA_ESCALATED, prev.status, current_status, prev.score, current_score, new_ids)
        )
    return deltas
