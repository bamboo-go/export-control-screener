"""スクリーニングエンジン: 候補取得 → スコアリング → (任意) AI 助言。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.ai.advisor import NoopAiAdvisor, ScreeningAiAdvisor
from app.screening.candidates import CandidateSource
from app.screening.matcher import (
    LEVEL_NONE,
    MatchResult,
    QueryInfo,
    Thresholds,
    overall_level,
    rank_candidates,
)

AMBIGUITY_SCORE_GAP = 0.05  # 上位候補のスコア差がこれ以内なら曖昧と見なす


@dataclass
class ScreeningOutcome:
    level: str
    top_score: float
    matches: list[MatchResult]
    ai_assessment: dict[str, Any] | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def matched_entry_ids(self) -> list[int]:
        return [m.entry.id for m in self.matches if m.level != LEVEL_NONE]


class ScreeningEngine:
    def __init__(
        self,
        candidates: CandidateSource,
        thresholds: Thresholds,
        ai_advisor: ScreeningAiAdvisor | None = None,
        max_candidates: int = 50,
    ):
        self.candidates = candidates
        self.thresholds = thresholds
        self.ai = ai_advisor or NoopAiAdvisor()
        self.max_candidates = max_candidates

    def screen(self, query: QueryInfo, min_score: float | None = None, use_ai: bool = True) -> ScreeningOutcome:
        cands = self.candidates.find_candidates(query, self.max_candidates)
        matches = rank_candidates(query, cands, self.thresholds, min_score)
        level, top = overall_level(matches, self.thresholds)
        outcome = ScreeningOutcome(level=level, top_score=top, matches=matches)

        if use_ai and not isinstance(self.ai, NoopAiAdvisor):
            self._apply_ai(query, outcome)
        return outcome

    def _apply_ai(self, query: QueryInfo, outcome: ScreeningOutcome) -> None:
        # AI は助言のみ: level / score は変更しない
        hits = [m for m in outcome.matches if m.level != LEVEL_NONE]
        for m in hits[:3]:
            m.ai_summary = self.ai.summarize_hit(query, m.entry, m.score)
        if len(hits) >= 2 and hits[0].score - hits[1].score <= AMBIGUITY_SCORE_GAP:
            outcome.ai_assessment = self.ai.evaluate_ambiguity(query, [(m.entry, m.score) for m in hits])
