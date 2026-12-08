"""照合スコアリング（純粋関数・DB 非依存）。

スコア (0.0〜1.0) は以下の最大値をベースに国一致補正をかける:
  - IDENTIFIER : 識別子（法人番号・LEI 等）の完全一致            → 1.00
  - EXACT      : 正規化後の完全一致（空白無視）                  → 1.00
  - PARTIAL    : 一方のトークン列が他方を包含 / 部分文字列         → 0.70〜0.95（長さ比に比例）
  - FUZZY      : 文字 trigram 類似度（pg_trgm 互換）と編集類似度の平均

国補正: 双方の国が判明していて一致 +0.05 / 不一致 -0.05（取りこぼし回避のため減点は小さく）。
判定: score >= HIGH → HIGH、>= MEDIUM → MEDIUM、それ以外 NONE。
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Any

from app.screening.normalize import NormalizedName, normalize_country, normalize_identifier, normalize_name

LEVEL_NONE = "NONE"
LEVEL_MEDIUM = "MEDIUM"
LEVEL_HIGH = "HIGH"
LEVEL_RANK = {None: 0, LEVEL_NONE: 0, LEVEL_MEDIUM: 1, LEVEL_HIGH: 2}

COUNTRY_BONUS = 0.05
COUNTRY_PENALTY = 0.05
MIN_PARTIAL_LEN = 4  # 短すぎる部分一致（"abc" ⊂ "abcd trading"）による誤検知を抑える


@dataclass(frozen=True)
class Thresholds:
    high: float = 0.85
    medium: float = 0.60

    def level(self, score: float) -> str:
        if score >= self.high:
            return LEVEL_HIGH
        if score >= self.medium:
            return LEVEL_MEDIUM
        return LEVEL_NONE


@dataclass
class QueryInfo:
    """照合クエリ（取引先 or 画面入力）。"""

    name: str
    aliases: list[str] = field(default_factory=list)
    country: str | None = None
    address: str | None = None
    identifiers: dict[str, Any] = field(default_factory=dict)

    def all_names(self) -> list[str]:
        seen: list[str] = []
        for n in [self.name, *self.aliases]:
            if n and n.strip() and n not in seen:
                seen.append(n)
        return seen

    def identifier_values(self) -> list[str]:
        return identifier_values(self.identifiers)


@dataclass
class CandidateEntry:
    """照合対象となるリストエントリ（DB 行から生成）。"""

    id: int
    list_source: str
    source_entry_id: str
    primary_name: str
    aliases: list[str] = field(default_factory=list)
    country: str | None = None
    address: str | None = None
    identifiers: dict[str, Any] = field(default_factory=dict)

    def all_names(self) -> list[str]:
        return [n for n in [self.primary_name, *self.aliases] if n and n.strip()]


@dataclass
class MatchResult:
    entry: CandidateEntry
    score: float
    level: str
    match_type: str
    matched_name: str
    query_name: str
    name_score: float
    country_adjustment: float
    ai_summary: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "entry_id": self.entry.id,
            "list_source": self.entry.list_source,
            "source_entry_id": self.entry.source_entry_id,
            "primary_name": self.entry.primary_name,
            "aliases": self.entry.aliases,
            "country": self.entry.country,
            "address": self.entry.address,
            "matched_name": self.matched_name,
            "query_name": self.query_name,
            "match_type": self.match_type,
            "name_score": round(self.name_score, 4),
            "country_adjustment": self.country_adjustment,
            "score": round(self.score, 4),
            "level": self.level,
            "ai_summary": self.ai_summary,
        }


def identifier_values(identifiers: dict[str, Any] | None) -> list[str]:
    """識別子 dict から比較用の値リストを作る（値が配列でも可）。6 文字未満は誤一致防止のため除外。"""
    out: list[str] = []
    for v in (identifiers or {}).values():
        values: Iterable[Any] = v if isinstance(v, (list, tuple)) else [v]
        for item in values:
            n = normalize_identifier(item)
            if len(n) >= 6 and n not in out:
                out.append(n)
    return out


# --- 類似度 -----------------------------------------------------------------
_TRGM_WORD_RE = re.compile(r"\w+", re.UNICODE)


def trigrams(text: str) -> set[str]:
    """pg_trgm 互換の trigram 集合（各単語を "  w " でパディング）。"""
    grams: set[str] = set()
    for word in _TRGM_WORD_RE.findall(text.lower()):
        padded = f"  {word} "
        for i in range(len(padded) - 2):
            grams.add(padded[i : i + 3])
    return grams


def trigram_similarity(a: str, b: str) -> float:
    ta, tb = trigrams(a), trigrams(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def sequence_similarity(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    return SequenceMatcher(None, a, b, autojunk=False).ratio()


def _token_contains(container: Sequence[str], part: Sequence[str]) -> bool:
    """part のトークン列が container に連続部分列として現れるか。"""
    n, m = len(container), len(part)
    if m == 0 or m > n:
        return False
    return any(list(container[i : i + m]) == list(part) for i in range(n - m + 1))


def name_similarity(q: NormalizedName, c: NormalizedName) -> tuple[float, str]:
    """正規化済み名称 2 つの類似度と一致種別を返す。"""
    if not q.compact or not c.compact:
        return 0.0, LEVEL_NONE
    if q.compact == c.compact:
        return 1.0, "EXACT"

    scores: list[tuple[float, str]] = []

    shorter, longer = sorted([q, c], key=lambda x: len(x.compact))
    if len(shorter.compact) >= MIN_PARTIAL_LEN and (
        _token_contains(longer.tokens, shorter.tokens) or shorter.compact in longer.compact
    ):
        ratio = len(shorter.compact) / len(longer.compact)
        scores.append((0.70 + 0.25 * ratio, "PARTIAL"))

    # trigram（語順・語の欠落に強い）と編集類似度（タイポに強い）の平均。
    # 編集類似度単独だと長い共通語（"northwind ..."）を持つ別会社を過大評価するため平均を取る。
    fuzzy = (trigram_similarity(q.normalized, c.normalized) + sequence_similarity(q.compact, c.compact)) / 2
    scores.append((fuzzy, "FUZZY"))
    return max(scores, key=lambda x: x[0])


def country_adjustment(query_country: str | None, entry_country: str | None) -> float:
    qc, ec = normalize_country(query_country), normalize_country(entry_country)
    if not qc or not ec:
        return 0.0
    return COUNTRY_BONUS if qc == ec else -COUNTRY_PENALTY


def score_entry(query: QueryInfo, entry: CandidateEntry, thresholds: Thresholds) -> MatchResult:
    """クエリとエントリの全名称ペアのうち最良のスコアを返す。"""
    best: tuple[float, str, str, str] = (0.0, LEVEL_NONE, "", "")
    q_ids = set(query.identifier_values())
    if q_ids and q_ids & set(identifier_values(entry.identifiers)):
        best = (1.0, "IDENTIFIER", entry.primary_name, query.name)
    else:
        q_norms = [normalize_name(n) for n in query.all_names()]
        for cn in entry.all_names():
            c_norm = normalize_name(cn)
            for q_norm in q_norms:
                s, mtype = name_similarity(q_norm, c_norm)
                if s > best[0]:
                    best = (s, mtype, cn, q_norm.original)
                if best[0] >= 1.0:
                    break

    name_score, mtype, matched_name, query_name = best
    # 識別子一致は国表記に関わらず確定的なので補正しない
    adj = country_adjustment(query.country, entry.country) if name_score > 0 and mtype != "IDENTIFIER" else 0.0
    score = min(1.0, max(0.0, name_score + adj))
    return MatchResult(
        entry=entry,
        score=score,
        level=thresholds.level(score),
        match_type=mtype,
        matched_name=matched_name,
        query_name=query_name,
        name_score=name_score,
        country_adjustment=adj,
    )


def rank_candidates(
    query: QueryInfo,
    candidates: Iterable[CandidateEntry],
    thresholds: Thresholds,
    min_score: float | None = None,
) -> list[MatchResult]:
    """候補をスコアリングし、min_score（既定は MEDIUM しきい値）以上をスコア降順で返す。"""
    floor = thresholds.medium if min_score is None else min_score
    results = [score_entry(query, c, thresholds) for c in candidates]
    hits = [r for r in results if r.score >= floor and r.score > 0]
    hits.sort(key=lambda r: (-r.score, r.entry.list_source, r.entry.id))
    return hits


def overall_level(matches: Sequence[MatchResult], thresholds: Thresholds) -> tuple[str, float]:
    if not matches:
        return LEVEL_NONE, 0.0
    top = max(m.score for m in matches)
    return thresholds.level(top), top
