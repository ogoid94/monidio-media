"""Unit tests for Cloudflare Access RS256 JWT validation, JWKS caching, and cookie rejection."""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any
from unittest.mock import AsyncMock, patch

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import HTTPException, Request, status
from jwt.algorithms import RSAAlgorithm

from app.core.auth import (
    AuthClaims,
    fetch_jwks,
    get_auth_claims,
    get_public_key,
    verify_cf_access_token,
)
from app.core.cache import cf_access_keys_cache
from app.core.config import Settings


class RSAKeyHelper:
    """RSA 2048-bit keypair generating JWKS and signing RS256 tokens."""

    def __init__(self, kid: str = "test-kid-1") -> None:
        self.kid = kid
        self.private_key = rsa.generate_private_key(
            public_exponent=65537,
            key_size=2048,
        )
        self.public_key = self.private_key.public_key()
        self.pem_private = self.private_key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        )
        self.pem_public = self.public_key.public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        jwk_dict = json.loads(RSAAlgorithm.to_jwk(self.public_key))
        jwk_dict["kid"] = self.kid
        jwk_dict["alg"] = "RS256"
        jwk_dict["use"] = "sig"
        self.jwk = jwk_dict

    @property
    def jwks(self) -> dict[str, Any]:
        return {"keys": [self.jwk]}


@pytest.fixture(scope="session")
def trusted_keys() -> RSAKeyHelper:
    """Session-scoped trusted RSA keypair."""
    return RSAKeyHelper(kid="trusted-kid-001")


@pytest.fixture(scope="session")
def untrusted_keys() -> RSAKeyHelper:
    """Session-scoped untrusted RSA keypair."""
    return RSAKeyHelper(kid="untrusted-kid-999")


@pytest.fixture
def auth_settings() -> Settings:
    """Configured test settings matching Cloudflare Access specifications."""
    return Settings(
        env="development",
        cf_access_team_domain="myteam",
        cf_access_aud="test-audience-aud-12345",
        admin_emails=["admin@example.com"],
    )


def create_token(
    keys: RSAKeyHelper,
    *,
    email: str = "user@example.com",
    sub: str = "sub-uuid-123",
    aud: str = "test-audience-aud-12345",
    iss: str = "https://myteam.cloudflareaccess.com",
    exp_offset_seconds: int = 3600,
    kid: str | None = None,
    unsigned: bool = False,
    custom_headers: dict[str, Any] | None = None,
    custom_payload: dict[str, Any] | None = None,
) -> str:
    """Helper creating RS256 JWT tokens with configurable claims and headers."""
    now = int(time.time())
    payload: dict[str, Any] = {
        "email": email,
        "sub": sub,
        "aud": aud,
        "iss": iss,
        "iat": now,
        "exp": now + exp_offset_seconds,
    }
    if custom_payload:
        payload.update(custom_payload)

    headers: dict[str, Any] = {"kid": kid or keys.kid}
    if custom_headers:
        headers.update(custom_headers)

    if unsigned:
        return jwt.encode(payload, key="", algorithm="none")

    return jwt.encode(
        payload,
        key=keys.pem_private,
        algorithm="RS256",
        headers=headers,
    )


@pytest.fixture(autouse=True)
def setup_jwks_cache(trusted_keys: RSAKeyHelper) -> None:
    """Pre-populate cf_access_keys_cache with trusted JWKS before each test."""
    cf_access_keys_cache.clear()
    cf_access_keys_cache.reset_stats()
    cf_access_keys_cache.set("jwks", trusted_keys.jwks)


# ---------------------------------------------------------------------------
# Valid Token Verification
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_verify_valid_cf_access_token(
    trusted_keys: RSAKeyHelper,
    auth_settings: Settings,
) -> None:
    """Verify that a valid RS256 token returns populated AuthClaims."""
    token = create_token(
        trusted_keys,
        email="Alice@Example.COM",
        sub="alice-sub-001",
    )
    claims = await verify_cf_access_token(token, auth_settings)
    assert isinstance(claims, AuthClaims)
    assert claims.email == "alice@example.com"  # Lowercase normalized
    assert claims.sub == "alice-sub-001"
    assert claims.raw_claims["email"] == "Alice@Example.COM"


@pytest.mark.asyncio
async def test_get_auth_claims_dependency_valid_header(
    trusted_keys: RSAKeyHelper,
    auth_settings: Settings,
) -> None:
    """Verify get_auth_claims dependency extracts and decodes header."""
    token = create_token(trusted_keys, email="bob@example.com", sub="bob-sub-002")
    request = Request(
        scope={
            "type": "http",
            "method": "GET",
            "headers": [(b"cf-access-jwt-assertion", token.encode("utf-8"))],
        }
    )
    claims = await get_auth_claims(request, auth_settings)
    assert claims.email == "bob@example.com"
    assert claims.sub == "bob-sub-002"


# ---------------------------------------------------------------------------
# FT-1 / AC-5: Failure Tests & Rejections
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_rejection_missing_assertion_header(auth_settings: Settings) -> None:
    """Missing Cf-Access-Jwt-Assertion header raises HTTP 401."""
    request = Request(scope={"type": "http", "method": "GET", "headers": []})
    with pytest.raises(HTTPException) as exc_info:
        await get_auth_claims(request, auth_settings)
    assert exc_info.value.status_code == status.HTTP_401_UNAUTHORIZED
    assert "Missing Cf-Access-Jwt-Assertion header" in exc_info.value.detail


@pytest.mark.asyncio
async def test_rejection_cookie_only_request_ft1_ac5(
    trusted_keys: RSAKeyHelper,
    auth_settings: Settings,
) -> None:
    """Request with CF_Authorization cookie but no assertion header raises HTTP 401."""
    token = create_token(trusted_keys)
    request = Request(
        scope={
            "type": "http",
            "method": "GET",
            "headers": [(b"cookie", f"CF_Authorization={token}".encode())],
        }
    )
    with pytest.raises(HTTPException) as exc_info:
        await get_auth_claims(request, auth_settings)
    assert exc_info.value.status_code == status.HTTP_401_UNAUTHORIZED
    assert "Cookie-based authentication is strictly prohibited" in exc_info.value.detail


@pytest.mark.asyncio
async def test_rejection_expired_token(
    trusted_keys: RSAKeyHelper,
    auth_settings: Settings,
) -> None:
    """Expired token raises HTTP 401."""
    token = create_token(trusted_keys, exp_offset_seconds=-3600)
    with pytest.raises(HTTPException) as exc_info:
        await verify_cf_access_token(token, auth_settings)
    assert exc_info.value.status_code == status.HTTP_401_UNAUTHORIZED
    assert "expired" in exc_info.value.detail.lower()


@pytest.mark.asyncio
async def test_rejection_unsigned_token_alg_none(
    trusted_keys: RSAKeyHelper,
    auth_settings: Settings,
) -> None:
    """Unsigned token (alg: none) raises HTTP 401."""
    token = create_token(trusted_keys, unsigned=True)
    with pytest.raises(HTTPException) as exc_info:
        await verify_cf_access_token(token, auth_settings)
    assert exc_info.value.status_code == status.HTTP_401_UNAUTHORIZED
    assert "Invalid algorithm" in exc_info.value.detail


@pytest.mark.asyncio
async def test_rejection_mismatched_audience(
    trusted_keys: RSAKeyHelper,
    auth_settings: Settings,
) -> None:
    """Token with wrong aud claim raises HTTP 401."""
    token = create_token(trusted_keys, aud="wrong-audience-id")
    with pytest.raises(HTTPException) as exc_info:
        await verify_cf_access_token(token, auth_settings)
    assert exc_info.value.status_code == status.HTTP_401_UNAUTHORIZED
    assert "audience" in exc_info.value.detail.lower()


@pytest.mark.asyncio
async def test_rejection_mismatched_issuer(
    trusted_keys: RSAKeyHelper,
    auth_settings: Settings,
) -> None:
    """Token with wrong iss claim raises HTTP 401."""
    token = create_token(trusted_keys, iss="https://evil.cloudflareaccess.com")
    with pytest.raises(HTTPException) as exc_info:
        await verify_cf_access_token(token, auth_settings)
    assert exc_info.value.status_code == status.HTTP_401_UNAUTHORIZED
    assert "issuer" in exc_info.value.detail.lower()


@pytest.mark.asyncio
async def test_rejection_untrusted_signature(
    untrusted_keys: RSAKeyHelper,
    trusted_keys: RSAKeyHelper,
    auth_settings: Settings,
) -> None:
    """Token signed by untrusted private key but with trusted kid raises HTTP 401."""
    # Signed by untrusted private key but claims trusted kid
    token = create_token(
        untrusted_keys,
        custom_headers={"kid": trusted_keys.kid},
    )
    with pytest.raises(HTTPException) as exc_info:
        await verify_cf_access_token(token, auth_settings)
    assert exc_info.value.status_code == status.HTTP_401_UNAUTHORIZED
    assert "validation failed" in exc_info.value.detail.lower()


@pytest.mark.asyncio
async def test_rejection_unknown_kid(
    untrusted_keys: RSAKeyHelper,
    auth_settings: Settings,
) -> None:
    """Token with kid missing from JWKS raises HTTP 401."""
    token = create_token(untrusted_keys, kid="unknown-kid-xyz")
    with pytest.raises(HTTPException) as exc_info:
        await verify_cf_access_token(token, auth_settings)
    assert exc_info.value.status_code == status.HTTP_401_UNAUTHORIZED
    assert "signing key ID" in exc_info.value.detail


@pytest.mark.asyncio
async def test_rejection_empty_and_whitespace_token(auth_settings: Settings) -> None:
    """Empty or whitespace token header raises HTTP 401."""
    for bad_token in ["", "   ", "\t", "\n"]:
        request = Request(
            scope={
                "type": "http",
                "method": "GET",
                "headers": [(b"cf-access-jwt-assertion", bad_token.encode("utf-8"))],
            }
        )
        with pytest.raises(HTTPException) as exc_info:
            await get_auth_claims(request, auth_settings)
        assert exc_info.value.status_code == status.HTTP_401_UNAUTHORIZED


@pytest.mark.asyncio
async def test_rejection_malformed_token_segments(auth_settings: Settings) -> None:
    """Non-3 segment token raises HTTP 401."""
    for malformed in ["header.payload", "a.b.c.d", "not-a-jwt"]:
        with pytest.raises(HTTPException) as exc_info:
            await verify_cf_access_token(malformed, auth_settings)
        assert exc_info.value.status_code == status.HTTP_401_UNAUTHORIZED


@pytest.mark.asyncio
async def test_rejection_missing_email_or_sub_claim(
    trusted_keys: RSAKeyHelper,
    auth_settings: Settings,
) -> None:
    """Token missing email or sub claim raises HTTP 401."""
    # Missing email
    token_no_email = jwt.encode(
        {
            "sub": "sub-1",
            "aud": auth_settings.cf_access_aud,
            "iss": auth_settings.cf_access_team_url,
            "exp": int(time.time()) + 3600,
        },
        key=trusted_keys.pem_private,
        algorithm="RS256",
        headers={"kid": trusted_keys.kid},
    )
    with pytest.raises(HTTPException) as exc_info:
        await verify_cf_access_token(token_no_email, auth_settings)
    assert exc_info.value.status_code == status.HTTP_401_UNAUTHORIZED


# ---------------------------------------------------------------------------
# AC-7: Dev Auth Bypass Guard
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_dev_auth_bypass_in_development(auth_settings: Settings) -> None:
    """X-Dev-Auth-Email in non-production returns AuthClaims without token."""
    request = Request(
        scope={
            "type": "http",
            "method": "GET",
            "headers": [(b"x-dev-auth-email", b"DevUser@Example.COM")],
        }
    )
    claims = await get_auth_claims(request, auth_settings)
    assert claims.email == "devuser@example.com"
    assert claims.sub == "dev-sub-devuser@example.com"


@pytest.mark.asyncio
async def test_dev_auth_bypass_rejection_in_production(auth_settings: Settings) -> None:
    """X-Dev-Auth-Email in ENV=production raises HTTP 401."""
    prod_settings = Settings(
        env="production",
        cf_access_team_domain="myteam",
        cf_access_aud="test-aud",
    )
    request = Request(
        scope={
            "type": "http",
            "method": "GET",
            "headers": [(b"x-dev-auth-email", b"dev@example.com")],
        }
    )
    with pytest.raises(HTTPException) as exc_info:
        await get_auth_claims(request, prod_settings)
    assert exc_info.value.status_code == status.HTTP_401_UNAUTHORIZED
    assert "strictly forbidden when ENV=production" in exc_info.value.detail


@pytest.mark.asyncio
async def test_dev_auth_email_settings_in_development() -> None:
    """Settings.dev_auth_email in non-production returns AuthClaims when no header is present."""
    settings = Settings(
        env="development",
        dev_auth_email="developer@example.com",
    )
    request = Request(scope={"type": "http", "method": "GET", "headers": []})
    claims = await get_auth_claims(request, settings)
    assert claims.email == "developer@example.com"
    assert claims.sub == "dev-sub-developer@example.com"


# ---------------------------------------------------------------------------
# JWKS Caching & Rotation Behavior
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_jwks_cache_hit_and_miss_stats(
    trusted_keys: RSAKeyHelper,
    auth_settings: Settings,
) -> None:
    """Verify BoundedTTLCache tracks hits and misses properly."""
    cf_access_keys_cache.clear()
    cf_access_keys_cache.reset_stats()
    assert cf_access_keys_cache.hits == 0
    assert cf_access_keys_cache.misses == 0

    # Mock fetch_jwks to return trusted keys
    with patch("app.core.auth.fetch_jwks", new_callable=AsyncMock) as mock_fetch:
        mock_fetch.return_value = trusted_keys.jwks

        # Call 1: Cache Miss
        key1 = await get_public_key(trusted_keys.kid, auth_settings)
        assert key1 is not None
        assert cf_access_keys_cache.misses == 1
        assert cf_access_keys_cache.hits == 0
        assert mock_fetch.call_count == 1

        # Call 2: Cache Hit
        key2 = await get_public_key(trusted_keys.kid, auth_settings)
        assert key2 is not None
        assert cf_access_keys_cache.misses == 1
        assert cf_access_keys_cache.hits == 1
        assert mock_fetch.call_count == 1  # Not called again!


@pytest.mark.asyncio
async def test_jwks_fetch_network_error(auth_settings: Settings) -> None:
    """Network failure when fetching JWKS raises HTTP 401."""
    with patch("app.core.auth.httpx.AsyncClient.get", side_effect=Exception("Connection refused")):
        with pytest.raises(HTTPException) as exc_info:
            await fetch_jwks("https://invalid.url")
        assert exc_info.value.status_code == status.HTTP_401_UNAUTHORIZED


# ---------------------------------------------------------------------------
# Additional Empirical Adversarial Challenges (M0.2 Dispatch)
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_rejection_whitespace_token_with_cookie_present_ft1(
    trusted_keys: RSAKeyHelper,
    auth_settings: Settings,
) -> None:
    """Empty or whitespace assertion header with cookie present raises HTTP 401."""
    token = create_token(trusted_keys)
    for bad_header in ["", "   ", "\t"]:
        request = Request(
            scope={
                "type": "http",
                "method": "GET",
                "headers": [
                    (b"cookie", f"CF_Authorization={token}".encode()),
                    (b"cf-access-jwt-assertion", bad_header.encode()),
                ],
            }
        )
        with pytest.raises(HTTPException) as exc_info:
            await get_auth_claims(request, auth_settings)
        assert exc_info.value.status_code == status.HTTP_401_UNAUTHORIZED


@pytest.mark.asyncio
async def test_rejection_cookie_case_insensitivity_ft1(
    trusted_keys: RSAKeyHelper,
    auth_settings: Settings,
) -> None:
    """Cookie-only requests in any casing (Cf_Authorization, CF_AUTHORIZATION) raise HTTP 401."""
    token = create_token(trusted_keys)
    for cookie_name in [
        "cf_authorization",
        "Cf_Authorization",
        "CF_AUTHORIZATION",
        "cF_AuThOrIzAtIoN",
    ]:
        request = Request(
            scope={
                "type": "http",
                "method": "GET",
                "headers": [(b"cookie", f"{cookie_name}={token}".encode())],
            }
        )
        with pytest.raises(HTTPException) as exc_info:
            await get_auth_claims(request, auth_settings)
        assert exc_info.value.status_code == status.HTTP_401_UNAUTHORIZED
        assert "Cookie-based authentication is strictly prohibited" in exc_info.value.detail


@pytest.mark.asyncio
async def test_rejection_hmac_hs256_algorithm_ft1(auth_settings: Settings) -> None:
    """Token signed with HMAC HS256 instead of RS256 raises HTTP 401."""
    now = int(time.time())
    payload = {
        "email": "attacker@example.com",
        "sub": "attacker-sub",
        "aud": auth_settings.cf_access_aud,
        "iss": auth_settings.cf_access_team_url,
        "iat": now,
        "exp": now + 3600,
    }
    hs256_token = jwt.encode(
        payload,
        key="supersecretkey",
        algorithm="HS256",
        headers={"kid": "trusted-kid-001"},
    )
    with pytest.raises(HTTPException) as exc_info:
        await verify_cf_access_token(hs256_token, auth_settings)
    assert exc_info.value.status_code == status.HTTP_401_UNAUTHORIZED
    assert "Invalid algorithm" in exc_info.value.detail


@pytest.mark.asyncio
async def test_jwks_rotation_on_unknown_kid(
    trusted_keys: RSAKeyHelper,
    auth_settings: Settings,
) -> None:
    """Token with rotated kid triggers JWKS refresh and succeeds when found in refreshed keys."""
    rotated_keys = RSAKeyHelper(kid="rotated-kid-new")
    token = create_token(rotated_keys, email="rotated@example.com")

    # Cache initially only has trusted_keys (missing rotated-kid-new)
    cf_access_keys_cache.clear()
    cf_access_keys_cache.set("jwks", trusted_keys.jwks)

    combined_jwks = {"keys": [trusted_keys.jwk, rotated_keys.jwk]}
    with patch("app.core.auth.fetch_jwks", new_callable=AsyncMock) as mock_fetch:
        mock_fetch.return_value = combined_jwks

        claims = await verify_cf_access_token(token, auth_settings)
        assert claims.email == "rotated@example.com"
        assert mock_fetch.call_count == 1
        # Verify cache updated with combined keys
        cached = cf_access_keys_cache.get("jwks")
        assert len(cached["keys"]) == 2


# ---------------------------------------------------------------------------
# Unconfigured Team Domain Fail-Fast Tests
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_unconfigured_team_domain_fails_fast_in_get_public_key() -> None:
    """Unconfigured cf_access_team_domain fails fast with HTTP 401 without outbound calls."""
    cf_access_keys_cache.clear()
    settings = Settings(cf_access_team_domain="", cf_access_aud="test-aud")

    with patch("app.core.auth.fetch_jwks", new_callable=AsyncMock) as mock_fetch:
        with pytest.raises(HTTPException) as exc_info:
            await get_public_key("any-kid", settings)
        assert exc_info.value.status_code == status.HTTP_401_UNAUTHORIZED
        assert "unconfigured" in exc_info.value.detail.lower()
        mock_fetch.assert_not_called()


@pytest.mark.asyncio
async def test_whitespace_team_domain_fails_fast_in_get_public_key() -> None:
    """Whitespace cf_access_team_domain fails fast with HTTP 401 without outbound calls."""
    cf_access_keys_cache.clear()
    settings = Settings(cf_access_team_domain="   ", cf_access_aud="test-aud")

    with patch("app.core.auth.fetch_jwks", new_callable=AsyncMock) as mock_fetch:
        with pytest.raises(HTTPException) as exc_info:
            await get_public_key("any-kid", settings)
        assert exc_info.value.status_code == status.HTTP_401_UNAUTHORIZED
        assert "unconfigured" in exc_info.value.detail.lower()
        mock_fetch.assert_not_called()


@pytest.mark.asyncio
async def test_fetch_jwks_empty_or_whitespace_url_fails_fast() -> None:
    """Calling fetch_jwks with empty or whitespace URL raises HTTP 401 without HTTP requests."""
    with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
        with pytest.raises(HTTPException) as exc_info_empty:
            await fetch_jwks("")
        assert exc_info_empty.value.status_code == status.HTTP_401_UNAUTHORIZED
        assert "unconfigured" in exc_info_empty.value.detail.lower()

        with pytest.raises(HTTPException) as exc_info_ws:
            await fetch_jwks("   ")
        assert exc_info_ws.value.status_code == status.HTTP_401_UNAUTHORIZED
        assert "unconfigured" in exc_info_ws.value.detail.lower()

        mock_get.assert_not_called()


@pytest.mark.asyncio
async def test_verify_token_unconfigured_domain_fails_fast_without_network(
    trusted_keys: RSAKeyHelper,
) -> None:
    """verify_cf_access_token fails fast with HTTP 401 and zero network requests
    when unconfigured.
    """
    cf_access_keys_cache.clear()
    settings = Settings(cf_access_team_domain="", cf_access_aud="test-aud")
    token = create_token(trusted_keys, email="test@example.com")

    with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_http_get:
        with pytest.raises(HTTPException) as exc_info:
            await verify_cf_access_token(token, settings)
        assert exc_info.value.status_code == status.HTTP_401_UNAUTHORIZED
        assert "unconfigured" in exc_info.value.detail.lower()
        mock_http_get.assert_not_called()


@pytest.mark.asyncio
async def test_unknown_kid_negative_caching_and_single_flight(
    trusted_keys: RSAKeyHelper,
    auth_settings: Settings,
) -> None:
    """Unknown kid is negatively cached and concurrent requests coalesce via single-flight."""
    from app.core.cache import cf_unknown_kids_cache

    cf_access_keys_cache.clear()
    cf_unknown_kids_cache.clear()

    with patch("app.core.auth.fetch_jwks", new_callable=AsyncMock) as mock_fetch:
        mock_fetch.return_value = trusted_keys.jwks

        # Initial request with unknown kid
        with pytest.raises(HTTPException) as exc1:
            await get_public_key("unknown-kid-1", auth_settings)
        assert exc1.value.status_code == status.HTTP_401_UNAUTHORIZED
        assert mock_fetch.call_count == 1

        # Second request with same unknown kid: should hit negative cache with 0 extra network calls
        with pytest.raises(HTTPException) as exc2:
            await get_public_key("unknown-kid-1", auth_settings)
        assert exc2.value.status_code == status.HTTP_401_UNAUTHORIZED
        assert mock_fetch.call_count == 1  # No additional network fetch

        # Third request with different unknown kid within rate limit interval: 0 extra network calls
        with pytest.raises(HTTPException) as exc3:
            await get_public_key("unknown-kid-2", auth_settings)
        assert exc3.value.status_code == status.HTTP_401_UNAUTHORIZED
        assert mock_fetch.call_count == 1  # Rate limited, no extra network fetch

        # Concurrent requests with unknown kids should coalesce and not trigger stampedes
        tasks = [
            get_public_key(f"concurrent-unknown-{i}", auth_settings)
            for i in range(10)
        ]
        results = await asyncio.gather(*tasks, return_exceptions=True)
        for r in results:
            assert isinstance(r, HTTPException)
            assert r.status_code == status.HTTP_401_UNAUTHORIZED
        assert mock_fetch.call_count == 1  # Still 1, zero stampede

