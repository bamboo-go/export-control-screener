"""社名・別名の正規化。

処理順:
  1. Unicode NFKC 正規化（全角英数→半角、半角カナ→全角、㈱→(株) 等）
  2. casefold（大文字/小文字統一）
  3. 日本語の法人格（株式会社, (株), 有限会社 …）の除去
  4. `&` → `and`、ピリオド/アポストロフィは詰める（"S.A." → "sa"）、その他記号は空白へ
  5. 英語圏ほかの法人格トークン（inc, ltd, corp, co, llc, gmbh …）の除去
  6. 空白の正規化

法人格を除去した結果が空になる場合（例: 社名が "Company" だけ）は除去前の文字列を返す。
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

# 日本語法人格（NFKC 後の表記）。長いものから順に除去する。
_JA_LEGAL_FORMS = sorted(
    [
        "株式会社",
        "有限会社",
        "合同会社",
        "合資会社",
        "合名会社",
        "一般社団法人",
        "一般財団法人",
        "公益社団法人",
        "公益財団法人",
        "特定非営利活動法人",
        "独立行政法人",
        "国立研究開発法人",
        # 中国語圏の法人格
        "股份有限公司",
        "有限责任公司",
        "有限責任公司",
        "有限公司",
        "集团公司",
        "(株)",
        "(有)",
        "(同)",
        "(合)",
        "(資)",
        "(名)",
        "(社)",
        "(財)",
        "(独)",
    ],
    key=len,
    reverse=True,
)

# 英語圏ほかの法人格・会社種別トークン（記号除去後・小文字のトークン単位で除去）
_LEGAL_TOKENS = frozenset(
    {
        "inc", "incorporated", "corp", "corporation", "co", "company", "companies",
        "ltd", "limited", "llc", "llp", "lp", "plc", "pllc",
        "gmbh", "mbh", "ag", "kg", "se",
        "sa", "sas", "sarl", "srl", "spa", "sl", "sae",
        "bv", "nv", "oy", "oyj", "ab", "as", "asa", "aps",
        "pte", "pty", "pvt", "private",
        "jsc", "ojsc", "cjsc", "pjsc", "ooo", "zao", "oao", "pao", "tov",
        "kk", "kabushiki", "kaisha", "yugen", "godo",
        "bhd", "sdn", "tbk", "pt", "fze", "fzco", "fzc", "fzllc",
    }
)

# 誤除去を避けるため、先頭トークンでは除去しない法人格（"PT Example" の PT は先頭が正しいので例外）
_LEADING_LEGAL_TOKENS = frozenset({"pt", "ooo", "zao", "oao", "pao", "pjsc", "jsc", "ojsc", "cjsc", "tov"})

_DROP_CHARS_RE = re.compile(r"[.'’`´]")
_NON_WORD_RE = re.compile(r"[^\w]|_", re.UNICODE)
_SPACE_RE = re.compile(r"\s+")


@dataclass(frozen=True)
class NormalizedName:
    original: str
    normalized: str  # トークンを空白区切り
    compact: str  # 空白なし（"Huawei Tech" と "HuaweiTech" の同一視用）

    @property
    def tokens(self) -> list[str]:
        return self.normalized.split()


def _basic(text: str) -> str:
    s = unicodedata.normalize("NFKC", text or "")
    s = s.casefold()
    return s


def _strip_ja_legal(s: str) -> str:
    for form in _JA_LEGAL_FORMS:
        s = s.replace(form, " ")
    return s


def _symbols_to_space(s: str) -> str:
    s = s.replace("&", " and ").replace("＋", " ").replace("+", " ")
    s = _DROP_CHARS_RE.sub("", s)
    s = _NON_WORD_RE.sub(" ", s)
    return _SPACE_RE.sub(" ", s).strip()


def _strip_legal_tokens(tokens: list[str]) -> list[str]:
    kept: list[str] = []
    for i, tok in enumerate(tokens):
        if tok in _LEGAL_TOKENS:
            if i == 0 and tok not in _LEADING_LEGAL_TOKENS:
                # 先頭の "co" 等は社名本体である可能性が高いので残す（例: "Co Op Trading"）
                kept.append(tok)
            continue
        kept.append(tok)
    return kept


def normalize_name(text: str) -> NormalizedName:
    original = text or ""
    base = _basic(original)
    without_symbols = _symbols_to_space(base)

    stripped = _symbols_to_space(_strip_ja_legal(base))
    tokens = _strip_legal_tokens(stripped.split())
    # "and" だけが残るケース（"& Co." 等）を掃除
    while tokens and tokens[-1] == "and":
        tokens.pop()

    normalized = " ".join(tokens) if tokens else without_symbols
    return NormalizedName(original=original, normalized=normalized, compact=normalized.replace(" ", ""))


def normalize_identifier(value: str) -> str:
    """識別子（法人番号・LEI・登録番号等）の比較用正規化: 英数字のみ・大文字。"""
    s = unicodedata.normalize("NFKC", str(value or "")).upper()
    return re.sub(r"[^0-9A-Z]", "", s)


def normalize_country(value: str | None) -> str | None:
    if not value:
        return None
    s = unicodedata.normalize("NFKC", value).strip().upper()
    return _COUNTRY_ALIASES.get(s, s) or None


# 国名表記ゆれの最小限のマッピング（PoC 用。本番は ISO 3166 マスタを用意する）
_COUNTRY_ALIASES = {
    "JAPAN": "JP", "日本": "JP", "JPN": "JP",
    "CHINA": "CN", "中国": "CN", "CHN": "CN", "PRC": "CN",
    "RUSSIA": "RU", "RUSSIAN FEDERATION": "RU", "ロシア": "RU", "RUS": "RU",
    "IRAN": "IR", "IRN": "IR", "イラン": "IR",
    "NORTH KOREA": "KP", "DPRK": "KP", "PRK": "KP", "北朝鮮": "KP",
    "UNITED STATES": "US", "USA": "US", "アメリカ": "US",
    "HONG KONG": "HK", "HKG": "HK", "香港": "HK",
    "SINGAPORE": "SG", "SGP": "SG",
    "UNITED ARAB EMIRATES": "AE", "UAE": "AE",
    "GERMANY": "DE", "DEU": "DE",
    "UNITED KINGDOM": "GB", "UK": "GB", "GBR": "GB",
}
