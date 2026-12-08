"""AI 連携の拡張ポイント（既定は無効）。

設計方針:
  * AI は「助言（advisory）」のみ。ルール/類似度による判定レベル（HIGH/MEDIUM/NONE）を
    AI の出力で自動的に引き下げたり上げたりしない。最終判断は人が行う。
  * 外部 LLM に送るデータは `build_minimal_payload` を必ず経由させ、許可リスト方式で
    最小限の項目（社名・別名・国・候補の名称/国/リスト種別/スコア）だけに絞る。
    住所・識別子・社内メモ・raw_payload・実行者情報は送らない。
  * 失敗（タイムアウト・API エラー）してもスクリーニング本体は継続する（None を返す）。
  * API キーは環境変数 `AI_API_KEY` から読み、ログ・例外メッセージに出さない。
"""

from __future__ import annotations

import logging
from typing import Any, Protocol

from app.config import Settings
from app.screening.matcher import CandidateEntry, QueryInfo

log = logging.getLogger(__name__)

MAX_FIELD_LEN = 200
MAX_ALIASES = 5


class ScreeningAiAdvisor(Protocol):
    """スクリーニング一次判定の後段に差し込む AI アドバイザ。"""

    def summarize_hit(self, query_info: QueryInfo, matched_entry: CandidateEntry, score: float) -> str | None:
        """ヒット理由の要約（人が読む説明文）。不要/失敗時は None。"""
        ...

    def evaluate_ambiguity(
        self, query_info: QueryInfo, candidates: list[tuple[CandidateEntry, float]]
    ) -> dict[str, Any] | None:
        """表記ゆれ・同名異社などの曖昧さ評価。例: {"likely_same_entity": [...], "comment": "..."}"""
        ...


# --- 送信データ最小化ガード ---------------------------------------------------
def _clip(value: Any) -> str | None:
    if value is None:
        return None
    s = str(value).strip()
    return s[:MAX_FIELD_LEN] if s else None


def build_minimal_payload(
    query_info: QueryInfo, candidates: list[tuple[CandidateEntry, float]], max_candidates: int
) -> dict[str, Any]:
    """外部 LLM へ送ってよい項目だけを許可リスト方式で抽出する。

    ここに含めない項目（address / identifiers / internal_note / raw_payload / executed_by 等）は
    たとえ呼び出し側が渡しても外部に出ない。項目を追加する場合はセキュリティレビューを経ること。
    """
    return {
        "query": {
            "name": _clip(query_info.name),
            "aliases": [a for a in (_clip(x) for x in query_info.aliases[:MAX_ALIASES]) if a],
            "country": _clip(query_info.country),
        },
        "candidates": [
            {
                "list_source": c.list_source,
                "primary_name": _clip(c.primary_name),
                "aliases": [a for a in (_clip(x) for x in c.aliases[:MAX_ALIASES]) if a],
                "country": _clip(c.country),
                "score": round(float(score), 3),
            }
            for c, score in candidates[:max_candidates]
        ],
    }


# --- 実装 ---------------------------------------------------------------------
class NoopAiAdvisor:
    """既定（AI_ENABLED=false）。何もしない＝外部送信もコストも発生しない。"""

    def summarize_hit(self, query_info, matched_entry, score):  # noqa: D401
        return None

    def evaluate_ambiguity(self, query_info, candidates):
        return None


class LlmClient(Protocol):
    """外部 LLM 呼び出しの抽象。実プロバイダはこのインターフェースを実装して差し込む。"""

    def complete(self, system: str, payload: dict[str, Any]) -> str: ...


class StubLlmClient:
    """外部通信しないスタブ。最小化済み payload だけを受け取り、定型文を返す（デモ/テスト用）。"""

    def complete(self, system: str, payload: dict[str, Any]) -> str:
        cands = payload.get("candidates", [])
        if not cands:
            return "候補なし"
        c = cands[0]
        return (
            f"[stub] 照会名『{payload['query']['name']}』はリスト {c['list_source']} の"
            f"『{c['primary_name']}』と類似（score={c['score']}）。国: {c.get('country') or '不明'}。"
            "人手で同一性を確認してください。"
        )


class LlmScreeningAdvisor:
    """LlmClient を使う ScreeningAiAdvisor 実装。payload は必ず最小化してから渡す。"""

    SYSTEM_SUMMARY = (
        "You assist export-control screening. Explain briefly why the query may match the listed entity. "
        "Do not make a final legal determination."
    )
    SYSTEM_AMBIGUITY = (
        "Assess whether the candidates likely refer to the same entity as the query, considering transliteration "
        "and spelling variants. Answer concisely."
    )

    def __init__(self, client: LlmClient, max_candidates: int = 5):
        self.client = client
        self.max_candidates = max_candidates

    def summarize_hit(self, query_info, matched_entry, score):
        payload = build_minimal_payload(query_info, [(matched_entry, score)], 1)
        try:
            return self.client.complete(self.SYSTEM_SUMMARY, payload)[:1000]
        except Exception as exc:  # 本体処理は止めない。例外詳細（URL/キーを含み得る）はログに出さない
            log.warning("AI summarize_hit failed: %s", type(exc).__name__)
            return None

    def evaluate_ambiguity(self, query_info, candidates):
        if len(candidates) < 2:
            return None
        payload = build_minimal_payload(query_info, candidates, self.max_candidates)
        try:
            return {"comment": self.client.complete(self.SYSTEM_AMBIGUITY, payload)[:2000]}
        except Exception as exc:
            log.warning("AI evaluate_ambiguity failed: %s", type(exc).__name__)
            return None


def build_ai_advisor(settings: Settings) -> ScreeningAiAdvisor:
    if not settings.ai_enabled:
        return NoopAiAdvisor()
    if settings.ai_provider == "stub":
        return LlmScreeningAdvisor(StubLlmClient(), settings.ai_max_candidates)
    # 実プロバイダ追加時: ここで settings.ai_api_key を使うクライアントを生成する
    return NoopAiAdvisor()
