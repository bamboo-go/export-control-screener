"""ログ・DB・レスポンスに出すエラーメッセージの無害化。"""

from __future__ import annotations

import re

_URL_RE = re.compile(r"\b[a-z][a-z0-9+.-]*://\S+", re.IGNORECASE)
_SECRET_KV_RE = re.compile(r"(?i)\b(password|passwd|pwd|secret|token|api[_-]?key|authorization)\b\s*[=:]\s*\S+")
_BEARER_RE = re.compile(r"(?i)bearer\s+[a-z0-9._~+/=-]+")


def mask_secrets(text: str) -> str:
    s = _URL_RE.sub("<url>", text)
    s = _SECRET_KV_RE.sub(lambda m: f"{m.group(1)}=<redacted>", s)
    s = _BEARER_RE.sub("Bearer <redacted>", s)
    return s


def safe_error_message(exc: BaseException, max_len: int = 500) -> str:
    from app.ingestion.fetchers.base import FetchError

    if isinstance(exc, FetchError):
        msg = str(exc)
    else:
        msg = f"{type(exc).__name__}: {exc}"
    return mask_secrets(msg)[:max_len]
