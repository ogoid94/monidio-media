"""Cloudflare Access RS256 JWT validation and authentication claims extraction."""

from __future__ import annotations

import asyncio
import logging
import os
import time
from typing import Any

import httpx
import jwt
from fastapi import Depends, HTTPException, Request, status
from jwt.exceptions import (
    ExpiredSignatureError,
    InvalidAudienceError,
    InvalidIssuerError,
    PyJWTError,
)
from pydantic import BaseModel, Field

from app.core.cache import cf_access_keys_cache, cf_unknown_kids_cache
from app.core.config import Settings, get_settings

logger = logging.getLogger(__name__)

# Single-flight lock and minimum refresh interval to prevent JWKS fetch stampedes and DoS
_jwks_refresh_lock = asyncio.Lock()
_last_jwks_refresh_time: float = 0.0
MIN_JWKS_REFRESH_INTERVAL_SECONDS = 10.0


def reset_jwks_refresh_state() -> None:
    """Reset the JWKS refresh timestamp and caches (used in tests)."""
    global _last_jwks_refresh_time
    _last_jwks_refresh_time = 0.0
    cf_access_keys_cache.clear()
    cf_unknown_kids_cache.clear()


class AuthClaims(BaseModel):
    """Normalized identity claims extracted from validated JWT or dev bypass."""

    email: str
    sub: str
    raw_claims: dict[str, Any] = Field(default_factory=dict)


async def fetch_jwks(certs_url: str) -> dict[str, Any]:
    """Retrieve JWKS public keys from Cloudflare Access certs endpoint."""
    clean_url = certs_url.strip()
    if not clean_url:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Cloudflare Access certs endpoint is unconfigured.",
        )
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(clean_url)
            resp.raise_for_status()
            data = resp.json()
            if not isinstance(data, dict):
                raise ValueError("JWKS response must be a JSON object")
            return data
    except HTTPException:
        raise
    except Exception as exc:
        logger.error("Failed to fetch Cloudflare Access JWKS from %s: %s", clean_url, exc)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Unable to retrieve Cloudflare Access public keys: {exc}",
        ) from exc


async def get_public_key(kid: str, settings: Settings) -> Any:
    """Retrieve and cache the RSA public key matching the token kid."""
    # 1. Reject immediately if kid was recently negatively cached
    if kid in cf_unknown_kids_cache:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Unknown or unverified signing key ID (kid: {kid}).",
        )

    # 2. Fast check: verify domain is configured before taking locks or fetching
    if not settings.cf_access_team_domain.strip() or not settings.cf_access_certs_url:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Cloudflare Access team domain is unconfigured.",
        )

    # 3. Check cached JWKS
    jwks = cf_access_keys_cache.get("jwks")
    if jwks and isinstance(jwks, dict):
        keys = jwks.get("keys", []) if isinstance(jwks, dict) else []
        matching_key = next((k for k in keys if isinstance(k, dict) and k.get("kid") == kid), None)
        if matching_key is not None:
            try:
                return jwt.PyJWK.from_dict(matching_key).key
            except Exception as exc:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail=f"Failed to construct RSA public key from JWK: {exc}",
                ) from exc

    # 4. Single-flight JWKS refresh (for missing kid or initial fetch)
    async with _jwks_refresh_lock:
        # Re-check negative cache
        if kid in cf_unknown_kids_cache:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=f"Unknown or unverified signing key ID (kid: {kid}).",
            )

        # Check if another concurrent coroutine populated/refreshed the cache while waiting
        if "jwks" in cf_access_keys_cache:
            current_jwks = cf_access_keys_cache.get("jwks")
            if current_jwks and isinstance(current_jwks, dict):
                keys = current_jwks.get("keys", []) if isinstance(current_jwks, dict) else []
                matching_key = next(
                    (k for k in keys if isinstance(k, dict) and k.get("kid") == kid),
                    None,
                )
                if matching_key is not None:
                    try:
                        return jwt.PyJWK.from_dict(matching_key).key
                    except Exception as exc:
                        raise HTTPException(
                            status_code=status.HTTP_401_UNAUTHORIZED,
                            detail=f"Failed to construct RSA public key from JWK: {exc}",
                        ) from exc

                # If this JWKS was refreshed recently, rate limit outbound calls
                fetched_at = current_jwks.get("_fetched_at")
                if (
                    isinstance(fetched_at, (int, float))
                    and (time.monotonic() - fetched_at) < MIN_JWKS_REFRESH_INTERVAL_SECONDS
                ):
                    cf_unknown_kids_cache.set(kid, True)
                    raise HTTPException(
                        status_code=status.HTTP_401_UNAUTHORIZED,
                        detail=f"Unknown or unverified signing key ID (kid: {kid}).",
                    )

        # Fetch from network with single flight
        new_jwks = await fetch_jwks(settings.cf_access_certs_url)
        new_jwks["_fetched_at"] = time.monotonic()
        cf_access_keys_cache.set("jwks", new_jwks)

        keys = new_jwks.get("keys", []) if isinstance(new_jwks, dict) else []
        matching_key = next((k for k in keys if isinstance(k, dict) and k.get("kid") == kid), None)

        if matching_key is None:
            cf_unknown_kids_cache.set(kid, True)
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=f"Unknown or unverified signing key ID (kid: {kid}).",
            )

        try:
            return jwt.PyJWK.from_dict(matching_key).key
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=f"Failed to construct RSA public key from JWK: {exc}",
            ) from exc


async def verify_cf_access_token(token: str, settings: Settings) -> AuthClaims:
    """Validate RS256 token against JWKS public keys, aud, iss, and exp claims."""
    clean_token = token.strip()
    if not clean_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Cf-Access-Jwt-Assertion header must not be empty.",
        )

    segments = clean_token.split(".")
    if len(segments) != 3:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Malformed JWT: token must contain exactly 3 segments.",
        )

    try:
        header = jwt.get_unverified_header(clean_token)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Malformed JWT header: {exc}",
        ) from exc

    alg = header.get("alg")
    if alg != "RS256":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Invalid algorithm: expected RS256, got {alg}.",
        )

    kid = header.get("kid")
    if not kid:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="JWT header missing 'kid' claim.",
        )

    public_key = await get_public_key(kid, settings)

    decode_kwargs: dict[str, Any] = {
        "algorithms": ["RS256"],
        "options": {
            "verify_signature": True,
            "verify_exp": True,
            "verify_aud": bool(settings.cf_access_aud),
            "verify_iss": bool(settings.cf_access_team_domain),
            "require": ["exp", "sub", "email"],
        },
    }
    if settings.cf_access_aud:
        decode_kwargs["audience"] = settings.cf_access_aud
    if settings.cf_access_team_domain:
        decode_kwargs["issuer"] = settings.cf_access_team_url

    try:
        payload = jwt.decode(clean_token, key=public_key, **decode_kwargs)
    except ExpiredSignatureError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Cloudflare Access token has expired.",
        ) from exc
    except InvalidAudienceError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Cloudflare Access token audience mismatch.",
        ) from exc
    except InvalidIssuerError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Cloudflare Access token issuer mismatch.",
        ) from exc
    except PyJWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Cloudflare Access token validation failed: {exc}",
        ) from exc

    email = str(payload.get("email", "")).strip().lower()
    sub = str(payload.get("sub", "")).strip()
    if not email or not sub:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Cloudflare Access token missing required 'email' or 'sub' claim.",
        )

    return AuthClaims(email=email, sub=sub, raw_claims=payload)


async def get_auth_claims(
    request: Request,
    settings: Settings = Depends(get_settings),
) -> AuthClaims:
    """FastAPI dependency to extract and authenticate request identity claims."""
    has_auth_cookie = any(
        k.lower() == "cf_authorization" for k in request.cookies
    )
    raw_token = request.headers.get("cf-access-jwt-assertion")
    token = raw_token.strip() if raw_token else None

    # 1. Cookie rejection rule (FT-1 / AC-5): Cookie without header is strictly forbidden
    if has_auth_cookie and not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Cookie-based authentication is strictly prohibited; "
            "Cf-Access-Jwt-Assertion header is required.",
        )

    # 2. Dev auth bypass via X-Dev-Auth-Email header (AC-7)
    is_production = (
        settings.env == "production"
        or os.environ.get("ENV", "").lower() == "production"
    )
    dev_header = request.headers.get("x-dev-auth-email")
    if dev_header:
        if is_production:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Development auth bypass is strictly forbidden when ENV=production.",
            )
        clean_dev_email = dev_header.strip().lower()
        return AuthClaims(
            email=clean_dev_email,
            sub=f"dev-sub-{clean_dev_email}",
            raw_claims={
                "email": clean_dev_email,
                "sub": f"dev-sub-{clean_dev_email}",
                "dev": True,
            },
        )

    # 3. Dev auth bypass via Settings.dev_auth_email (when no token header)
    if not token and settings.dev_auth_email:
        if is_production:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Development auth bypass is strictly forbidden when ENV=production.",
            )
        clean_dev_email = settings.dev_auth_email.strip().lower()
        return AuthClaims(
            email=clean_dev_email,
            sub=f"dev-sub-{clean_dev_email}",
            raw_claims={
                "email": clean_dev_email,
                "sub": f"dev-sub-{clean_dev_email}",
                "dev": True,
            },
        )

    # 4. Enforce non-empty header
    if raw_token is not None and not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Cf-Access-Jwt-Assertion header must not be empty.",
        )
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing Cf-Access-Jwt-Assertion header.",
        )

    # 5. Verify cryptographic RS256 token
    return await verify_cf_access_token(token, settings)
