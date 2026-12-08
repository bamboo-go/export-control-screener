from __future__ import annotations

import logging

from app.sanitize import mask_secrets


class SecretMaskingFilter(logging.Filter):
    """ログメッセージ中の URL・password=・Bearer トークン等をマスクする最終防衛線。"""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
        except Exception:
            return True
        record.msg = mask_secrets(msg)
        record.args = ()
        return True


def setup_logging(level: str = "INFO") -> None:
    root = logging.getLogger()
    if getattr(root, "_screener_configured", False):
        return
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    handler.addFilter(SecretMaskingFilter())
    root.handlers = [handler]
    root.setLevel(level.upper())
    for noisy in ("httpx", "httpcore", "apscheduler.executors.default", "fontTools", "weasyprint"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    root._screener_configured = True  # type: ignore[attr-defined]
