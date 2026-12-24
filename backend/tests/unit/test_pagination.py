"""Cursors come from the URL, so any text can arrive (S-17)."""

from __future__ import annotations

from typing import Any

import pytest

from app.core.errors import ValidationError
from app.core.pagination import decode_position, encode_cursor


def test_position_round_trip() -> None:
    assert decode_position(None, "page", default=1) == 1
    assert decode_position("", "page") == 0
    assert decode_position(encode_cursor({"page": 7}), "page") == 7


@pytest.mark.parametrize(
    "value", ["7", None, True, 1.5, -1, 10**30, [1], float("nan"), float("inf")]
)
def test_malformed_position_is_a_client_error(value: Any) -> None:
    with pytest.raises(ValidationError) as caught:
        decode_position(encode_cursor({"page": value}), "page")
    assert caught.value.status_code == 400
