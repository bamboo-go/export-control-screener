"""FastAPI 用の認証・認可依存性。"""

from __future__ import annotations

import logging
from collections.abc import Callable
from functools import lru_cache

from fastapi import Depends, HTTPException, Request, status

from app.auth.core import AuthError, AuthProvider, Principal, build_auth_provider
from app.config import get_settings

log = logging.getLogger(__name__)


@lru_cache
def get_auth_provider() -> AuthProvider:
    return build_auth_provider(get_settings())


def _bearer(request: Request) -> str | None:
    auth = request.headers.get("authorization", "")
    scheme, _, token = auth.partition(" ")
    return token.strip() if scheme.lower() == "bearer" and token.strip() else None


def current_principal(request: Request, provider: AuthProvider = Depends(get_auth_provider)) -> Principal:
    try:
        principal = provider.authenticate(_bearer(request), {k.lower(): v for k, v in request.headers.items()})
    except AuthError as exc:
        log.info("authentication failed: %s", exc)  # トークン本体はログに出さない
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="unauthorized",
            headers={"WWW-Authenticate": "Bearer"},
        ) from None
    request.state.principal = principal
    return principal


def require_role(role: str) -> Callable[..., Principal]:
    def _dep(principal: Principal = Depends(current_principal)) -> Principal:
        if not principal.has_role(role):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="forbidden")
        return principal

    return _dep
