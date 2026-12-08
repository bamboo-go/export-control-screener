import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from app.auth.core import (
    ROLE_ADMIN,
    ROLE_OPERATOR,
    AuthError,
    MockAuthProvider,
    OidcJwtAuthProvider,
    Principal,
    extract_roles,
)
from app.config import Settings

ISS = "http://idp.test/realms/screener"
AUD = "screener-api"


class FakeJwkClient:
    def __init__(self, public_key):
        self._key = public_key

    def get_signing_key_from_jwt(self, token):
        class K:
            key = self._key
        return K()


@pytest.fixture(scope="module")
def keys():
    priv = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return priv, priv.public_key()


def _token(priv, **overrides):
    now = int(time.time())
    claims = {"iss": ISS, "aud": AUD, "sub": "u1", "iat": now, "exp": now + 300,
              "preferred_username": "alice", "roles": ["screener_operator", "offline_access"]}
    claims.update(overrides)
    return jwt.encode(claims, priv, algorithm="RS256")


def _provider(pub, **kw):
    s = Settings(oidc_issuer=ISS, oidc_audience=AUD, **kw)
    return OidcJwtAuthProvider(s, jwk_client=FakeJwkClient(pub))


def test_valid_token(keys):
    priv, pub = keys
    p = _provider(pub).authenticate(_token(priv), {})
    assert p.username == "alice"
    assert p.roles == frozenset({"screener_operator"})  # 無関係なロールは無視
    assert p.has_role(ROLE_OPERATOR) and not p.has_role(ROLE_ADMIN)


@pytest.mark.parametrize(
    "override",
    [{"aud": "other"}, {"iss": "http://evil"}, {"exp": int(time.time()) - 3600}],
)
def test_invalid_claims_rejected(keys, override):
    priv, pub = keys
    with pytest.raises(AuthError):
        _provider(pub).authenticate(_token(priv, **override), {})


def test_wrong_signature_and_missing_token(keys):
    _, pub = keys
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    with pytest.raises(AuthError):
        _provider(pub).authenticate(_token(other), {})
    with pytest.raises(AuthError):
        _provider(pub).authenticate(None, {})


def test_hs256_not_allowed(keys):
    with pytest.raises(RuntimeError):
        _provider(keys[1], oidc_algorithms="HS256")


def test_nested_roles_claim_for_other_idps(keys):
    priv, pub = keys
    tok = _token(priv, roles=None, realm_access={"roles": ["screener_admin"]})
    p = _provider(pub, oidc_roles_claim="realm_access.roles").authenticate(tok, {})
    assert p.has_role(ROLE_ADMIN)
    assert extract_roles({"groups": "screener_operator"}, "groups") == frozenset({"screener_operator"})
    # 廃止した参照専用ロールは無視される（ロールなし扱い）
    assert extract_roles({"groups": ["screener_viewer"]}, "groups") == frozenset()


def test_mock_provider_headers():
    m = MockAuthProvider(Settings(auth_mode="mock", mock_user="dev", mock_roles="screener_operator"))
    assert m.authenticate(None, {}).username == "dev"
    p = m.authenticate(None, {"x-mock-user": "bob", "x-mock-roles": "screener_admin,bogus"})
    assert p.username == "bob" and p.roles == frozenset({"screener_admin"})


def test_prod_rejects_mock(monkeypatch):
    from app import config
    config.get_settings.cache_clear()
    monkeypatch.setenv("APP_ENV", "prod")
    monkeypatch.setenv("AUTH_MODE", "mock")
    with pytest.raises(RuntimeError):
        config.get_settings()
    config.get_settings.cache_clear()


def test_api_requires_auth_and_roles(keys):
    from app.auth.deps import get_auth_provider
    from app.main import create_app

    priv, pub = keys
    app = create_app()
    app.dependency_overrides[get_auth_provider] = lambda: _provider(pub)
    client = TestClient(app)  # lifespan（DB 初期化）は走らせない

    assert client.get("/api/health").status_code == 200
    r = client.get("/api/me")
    assert r.status_code == 401 and r.json() == {"detail": "unauthorized"}
    assert client.get("/api/me", headers={"Authorization": "Bearer garbage"}).status_code == 401
    ok = client.get("/api/me", headers={"Authorization": f"Bearer {_token(priv)}"})
    assert ok.status_code == 200 and ok.json()["effective_roles"] == [ROLE_OPERATOR]
    # ロールのないユーザーは参照 API も呼べない
    norole = _token(priv, roles=["offline_access"])
    assert client.get("/api/settings", headers={"Authorization": f"Bearer {norole}"}).status_code == 403
    # operator は admin 専用 API を呼べない（DB に触れる前に 403）
    forbidden = client.post("/api/lists/ingest", json={}, headers={"Authorization": f"Bearer {_token(priv)}"})
    assert forbidden.status_code == 403
