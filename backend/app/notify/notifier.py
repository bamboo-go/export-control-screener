"""通知機能。

方針: 「正常完了・ヒットなし」は通知しない。以下のイベントのみ発火する。
  * SCREENING_DELTA_DETECTED : 定期スクリーニングで新規ヒット / ステータス悪化（要確認）
  * INGESTION_FAILED         : リスト取込エラー

`Notifier` を実装すれば通知先（Slack/Teams Webhook、メール、チケット起票等）を差し替えられる。
`NOTIFIERS=log,webhook` のようにカンマ区切りで複数指定可能（CompositeNotifier）。
"""

from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Any, Protocol

import httpx

from app.config import Settings

log = logging.getLogger("app.notify")

EVENT_SCREENING_DELTA = "SCREENING_DELTA_DETECTED"
EVENT_INGESTION_FAILED = "INGESTION_FAILED"


@dataclass
class NotificationEvent:
    event_type: str
    title: str
    summary: str
    details: dict[str, Any] = field(default_factory=dict)
    occurred_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class DeliveryResult:
    channel: str
    success: bool
    error: str | None = None


class Notifier(Protocol):
    channel: str

    def notify(self, event: NotificationEvent) -> list[DeliveryResult]: ...


class LogNotifier:
    channel = "log"

    def notify(self, event: NotificationEvent) -> list[DeliveryResult]:
        log.warning("NOTIFY %s | %s | %s", event.event_type, event.title, json.dumps(event.details, ensure_ascii=False))
        return [DeliveryResult(self.channel, True)]


class WebhookNotifier:
    """汎用 JSON Webhook。URL はシークレット扱い（ログ・DB・エラー文言に含めない）。"""

    channel = "webhook"

    def __init__(self, url: str, timeout: float = 5.0, client: httpx.Client | None = None):
        self._url = url
        self._timeout = timeout
        self._client = client

    def notify(self, event: NotificationEvent) -> list[DeliveryResult]:
        body = {"text": f"[{event.event_type}] {event.title}\n{event.summary}", "event": event.to_dict()}
        try:
            client = self._client or httpx.Client(timeout=self._timeout)
            try:
                resp = client.post(self._url, json=body)
                resp.raise_for_status()
            finally:
                if self._client is None:
                    client.close()
            return [DeliveryResult(self.channel, True)]
        except httpx.HTTPStatusError as exc:
            return [DeliveryResult(self.channel, False, f"HTTP {exc.response.status_code}")]
        except Exception as exc:
            # 例外メッセージには URL が含まれ得るため型名のみ記録する
            return [DeliveryResult(self.channel, False, type(exc).__name__)]


class EmailStubNotifier:
    """メール送信のスタブ。SMTP/SES 等の実装に差し替える想定。"""

    channel = "email"

    def __init__(self, to: str | None):
        self.to = to

    def notify(self, event: NotificationEvent) -> list[DeliveryResult]:
        if not self.to:
            return [DeliveryResult(self.channel, False, "NOTIFY_EMAIL_TO not set")]
        log.warning("EMAIL(stub) to=%s subject=%s", self.to, event.title)
        return [DeliveryResult(self.channel, True)]


class CompositeNotifier:
    channel = "composite"

    def __init__(self, notifiers: list[Notifier]):
        self.notifiers = notifiers

    def notify(self, event: NotificationEvent) -> list[DeliveryResult]:
        results: list[DeliveryResult] = []
        for n in self.notifiers:
            try:
                results.extend(n.notify(event))
            except Exception as exc:  # 1 チャネルの失敗で他を止めない
                results.append(DeliveryResult(getattr(n, "channel", "?"), False, type(exc).__name__))
        for r in results:
            if not r.success:
                log.error("notification delivery failed channel=%s error=%s", r.channel, r.error)
        return results


def build_notifier(settings: Settings) -> CompositeNotifier:
    notifiers: list[Notifier] = []
    for name in settings.notifier_list:
        if name == "log":
            notifiers.append(LogNotifier())
        elif name == "webhook":
            if settings.notify_webhook_url is None:
                log.error("NOTIFIERS includes webhook but NOTIFY_WEBHOOK_URL is not set; skipping")
                continue
            notifiers.append(
                WebhookNotifier(settings.notify_webhook_url.get_secret_value(), settings.notify_webhook_timeout_seconds)
            )
        elif name == "email":
            notifiers.append(EmailStubNotifier(settings.notify_email_to))
        else:
            log.error("unknown notifier: %s", name)
    if not notifiers:
        notifiers.append(LogNotifier())
    return CompositeNotifier(notifiers)


def dispatch(notifier: Notifier, event: NotificationEvent, session=None) -> list[DeliveryResult]:
    """通知を送り、結果を notification_logs に記録する（session が与えられた場合）。"""
    results = notifier.notify(event)
    if session is not None:
        from app.models import NotificationLog

        for r in results:
            session.add(
                NotificationLog(
                    event_type=event.event_type, channel=r.channel, success=r.success, title=event.title,
                    error_message=r.error,
                )
            )
    return results
