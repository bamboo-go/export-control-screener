"""認証・認可レイヤー（IdP 非依存）。

  * `AuthProvider` が Bearer トークンを検証して `Principal` を返す。
  * IdP 固有の差異（issuer / JWKS / audience / ロールのクレーム名）は設定値のみで吸収するため、
    Keycloak → Okta への切替は環境変数の変更で済む（README「Okta への切替ポイント」参照）。
  * 認可はロール階層: screener_admin ⊃ screener_operator ⊃ screener_viewer
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx
import jwt
from jwt import PyJWKClient

from app.config import Settings

log = logging.getLogger(__name__)

ROLE_VIEWER = "screener_viewer"
ROLE_OPERATOR = "screener_operator"
ROLE_ADMIN = "screener_admin"
_ROLE_LEVEL = {ROLE_VIEWER: 1, ROLE_OPERATOR: 2, ROLE_ADMIN: 3}


class AuthError(Exception):
    """認証失敗。メッセージはクライアントに返さない（詳細はサーバーログのみ）。"""


@dataclass(frozen=True)
class Principal:
    subject: str
    username: str
    roles: frozenset[str] = field(default_factory=frozenset)
    claims: dict[str, Any] = field(default_factory=dict, compare=False, repr=False)

    @property
    def level(self) -> int:
        return max((_ROLE_LEVEL.get(r, 0) for r in self.roles), default=0)

    def has_role(self, required: str) -> bool:
        return self.level >= _ROLE_LEVEL[required]

    @property
    def effective_roles(self) -> list[str]:
        return [r for r, lv in _ROLE_LEVEL.items() if lv <= self.level]


class AuthProvider(Protocol):
    def authenticate(self, token: str | None, headers: dict[str, str]) -> Principal: ...


def extract_claim(claims: dict[str, Any], path: str) -> Any:
    cur: Any = claims
    for part in path.split("."):
        if not isinstance(cur, dict):
            return None
        cur = cur.get(part)
    return cur


def extract_roles(claims: dict[str, Any], path: str) -> frozenset[str]:
    value = extract_claim(claims, path)
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        return frozenset()
    # 本システムに関係するロールのみ採用（IdP 側の無関係なグループは無視）
    return frozenset(str(v) for v in value if str(v) in _ROLE_LEVEL)


class OidcJwtAuthProvider:
    """OIDC アクセストークン（JWT）をローカル検証する。署名(JWKS)・iss・aud・exp・nbf を検証。"""

    def __init__(self, settings: Settings, jwk_client: PyJWKClient | None = None):
        self.settings = settings
        self.algorithms = [a.strip() for a in settings.oidc_algorithms.split(",") if a.strip()]
        if any(a.lower() == "none" or a.upper().startswith("HS") for a in self.algorithms):
            raise RuntimeError("only asymmetric JWT algorithms are allowed")
        self._jwk_client = jwk_client
        self._lock = threading.Lock()

    def _client(self) -> PyJWKClient:
        if self._jwk_client is None:
            with self._lock:
                if self._jwk_client is None:
                    uri = self.settings.oidc_jwks_uri or self._discover_jwks_uri()
                    self._jwk_client = PyJWKClient(uri, cache_keys=True, lifespan=600)
        return self._jwk_client

    def _discover_jwks_uri(self) -> str:
        url = self.settings.oidc_discovery_url or (
            self.settings.oidc_issuer.rstrip("/") + "/.well-known/openid-configuration"
        )
        resp = httpx.get(url, timeout=5.0)
        resp.raise_for_status()
        return resp.json()["jwks_uri"]

    def authenticate(self, token: str | None, headers: dict[str, str]) -> Principal:
        if not token:
            raise AuthError("missing bearer token")
        try:
            key = self._client().get_signing_key_from_jwt(token).key
            claims = jwt.decode(
                token,
                key,
                algorithms=self.algorithms,
                audience=self.settings.oidc_audience,
                issuer=self.settings.oidc_issuer,
                leeway=self.settings.oidc_leeway_seconds,
                options={"require": ["exp", "iat", "iss", "sub"]},
            )
        except jwt.PyJWTError as exc:
            raise AuthError(f"invalid token: {type(exc).__name__}") from None
        except Exception as exc:  # JWKS 取得失敗など
            raise AuthError(f"token verification unavailable: {type(exc).__name__}") from None

        username = str(extract_claim(claims, self.settings.oidc_username_claim) or claims["sub"])
        return Principal(
            subject=str(claims["sub"]),
            username=username,
            roles=extract_roles(claims, self.settings.oidc_roles_claim),
            claims=claims,
        )


class MockAuthProvider:
    """開発/テスト専用（AUTH_MODE=mock）。APP_ENV=prod では起動時に拒否される。

    `X-Mock-User` / `X-Mock-Roles` ヘッダで利用者を切り替えられる（ロール別の画面確認用）。
    """

    def __init__(self, settings: Settings):
        self.default_user = settings.mock_user
        self.default_roles = settings.mock_role_list

    def authenticate(self, token: str | None, headers: dict[str, str]) -> Principal:
        user = headers.get("x-mock-user") or self.default_user
        roles_header = headers.get("x-mock-roles")
        roles = [r.strip() for r in roles_header.split(",")] if roles_header else self.default_roles
        return Principal(subject=f"mock|{user}", username=user, roles=frozenset(r for r in roles if r in _ROLE_LEVEL))


def build_auth_provider(settings: Settings) -> AuthProvider:
    if settings.auth_mode == "mock":
        log.warning("AUTH_MODE=mock: authentication is BYPASSED (development only)")
        return MockAuthProvider(settings)
    return OidcJwtAuthProvider(settings)
