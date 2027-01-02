"""Shared URL-safe base64 JSON cursor codec for keyset pagination."""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import secrets
from collections.abc import Mapping
from decimal import Decimal
from typing import Any

from fastapi import status
from sqlalchemy import ColumnElement, String, cast, func

from app.core.errors import ValidationError

MAX_INT32 = 2**31 - 1


def encode_cursor(payload: Mapping[str, Any]) -> str:
    """Encode a keyset cursor dictionary as an unpadded URL-safe base64 string."""
    raw = json.dumps(dict(payload), separators=(",", ":"), default=str).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def decode_cursor(
    cursor: str,
    *,
    required_keys: tuple[str, ...] = (),
    error_status_code: int = status.HTTP_400_BAD_REQUEST,
) -> dict[str, Any]:
    """Decode and validate a URL-safe base64 JSON cursor.

    Raises ValidationError (which is also a ValueError) if malformed or missing keys.
    """
    cleaned = (cursor or "").strip()
    if not cleaned:
        raise ValidationError("Malformed pagination cursor.", status_code=error_status_code)

    padding = "=" * (-len(cleaned) % 4)
    try:
        decoded_bytes = base64.urlsafe_b64decode((cleaned + padding).encode("ascii"))
        data = json.loads(decoded_bytes.decode("utf-8"))
    except (binascii.Error, UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        raise ValidationError(
            "Malformed pagination cursor.",
            status_code=error_status_code,
        ) from exc

    if not isinstance(data, dict):
        raise ValidationError(
            "Pagination cursor payload must be a JSON object.",
            status_code=error_status_code,
        )

    for key in required_keys:
        if key not in data:
            raise ValidationError(
                f"Pagination cursor missing required field '{key}'.",
                status_code=error_status_code,
            )

    return data


def decode_position(cursor: str | None, key: str, *, default: int = 0) -> int:
    """Return the whole number stored under `key`, or `default` without a cursor."""
    if not cursor:
        return default
    value = decode_cursor(cursor, required_keys=(key,))[key]
    if type(value) is not int or not 0 <= value <= MAX_INT32:
        raise ValidationError(
            "Malformed pagination cursor.", status_code=status.HTTP_400_BAD_REQUEST
        )
    return value


def decode_number[N: (int, Decimal)](value: Any, number_type: type[N]) -> N:
    """Return the sort value of a cursor as a number that the database accepts."""
    try:
        number = number_type(str(value))
        if abs(number) <= MAX_INT32:  # False for NaN
            return number
    except (ValueError, ArithmeticError):
        pass
    raise ValidationError(
        "Malformed pagination cursor.", status_code=status.HTTP_400_BAD_REQUEST
    )


def shuffle_seed(cursor: str | None) -> int:
    """Return the seed of a list in random order: a new one, or that of the cursor."""
    return decode_position(cursor, "seed") if cursor else secrets.randbelow(MAX_INT32)


def shuffle_key(seed: int, item_id: int | str) -> str:
    """Return the sort value that `shuffle_order` gives to an item."""
    return hashlib.md5(f"{seed}:{item_id}".encode(), usedforsecurity=False).hexdigest()


def shuffle_order(seed: int, id_column: Any) -> ColumnElement[str]:
    """Return an SQL sort value that puts rows in an order that only depends on the seed."""
    return func.md5(func.concat(f"{seed}:", cast(id_column, String)))
