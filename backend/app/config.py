"""アプリケーション設定。

秘密情報（DB パスワード、Webhook URL、AI API キー等）は必ず環境変数から読み込み、
コードやリポジトリにハードコードしない。`SecretStr` で保持し、repr/ログに平文が出ないようにする。
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=None, extra="ignore", case_sensitive=False)

    # --- 基本 ---
    app_env: Literal["dev", "test", "prod"] = "dev"
    log_level: str = "INFO"

    # --- DB ---
    database_url: SecretStr = SecretStr("postgresql+psycopg://screener:screener@localhost:5432/screener")

    # --- 認証 ---
    # oidc: 本番想定（既定）。mock: 開発/テスト専用のバイパス。prod では mock を拒否する。
    auth_mode: Literal["oidc", "mock"] = "oidc"
    oidc_issuer: str = "http://localhost:8080/realms/screener"
    # コンテナ内から到達できる JWKS URL（未指定時は OIDC Discovery から取得）
    oidc_jwks_uri: str | None = None
    oidc_discovery_url: str | None = None
    oidc_audience: str = "screener-api"
    # ロールが入るクレーム（ドット区切りでネスト指定可: 例 "realm_access.roles"）。Okta なら "groups" 等。
    oidc_roles_claim: str = "roles"
    oidc_username_claim: str = "preferred_username"
    oidc_algorithms: str = "RS256"
    oidc_leeway_seconds: int = 30
    mock_user: str = "dev-admin"
    mock_roles: str = "screener_admin"

    cors_origins: str = "http://localhost:3000"

    # --- スクリーニング ---
    threshold_high: float = Field(0.85, ge=0.0, le=1.0)
    threshold_medium: float = Field(0.60, ge=0.0, le=1.0)
    trgm_candidate_threshold: float = Field(0.20, ge=0.0, le=1.0)
    max_candidates: int = 50

    # --- 取込 ---
    fixtures_dir: str = "/app/fixtures"

    # --- スケジューラ（worker コンテナ） ---
    ingest_cron: str = "0 2 * * *"
    screening_cron: str = "30 2 * * *"
    scheduler_timezone: str = "Asia/Tokyo"
    run_on_startup: bool = True
    seed_counterparties_on_startup: bool = True

    # --- 通知 ---
    # カンマ区切り: log, webhook, email
    notifiers: str = "log"
    notify_webhook_url: SecretStr | None = None
    notify_webhook_timeout_seconds: float = 5.0
    notify_email_to: str | None = None

    # --- AI 拡張（既定は無効） ---
    ai_enabled: bool = False
    ai_provider: Literal["noop", "stub"] = "noop"
    ai_api_key: SecretStr | None = None
    ai_max_candidates: int = 5
    ai_timeout_seconds: float = 10.0

    @field_validator("notify_webhook_url", "ai_api_key", "notify_email_to", "oidc_jwks_uri", "oidc_discovery_url",
                     mode="before")
    @classmethod
    def _empty_to_none(cls, v):
        # docker compose で `VAR=` と空文字が渡された場合は未設定として扱う
        return None if isinstance(v, str) and not v.strip() else v

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def notifier_list(self) -> list[str]:
        return [n.strip().lower() for n in self.notifiers.split(",") if n.strip()]

    @property
    def mock_role_list(self) -> list[str]:
        return [r.strip() for r in self.mock_roles.split(",") if r.strip()]


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    if s.app_env == "prod" and s.auth_mode == "mock":
        raise RuntimeError("AUTH_MODE=mock is not allowed when APP_ENV=prod")
    if s.threshold_medium > s.threshold_high:
        raise RuntimeError("THRESHOLD_MEDIUM must be <= THRESHOLD_HIGH")
    return s
