import base64
from datetime import UTC, datetime

import pytest

from gridtrap_api.pagination import EventCursor, InvalidCursor


def encode(raw: str) -> str:
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


def test_round_trip_keeps_microseconds_and_timezone():
    cursor = EventCursor(datetime(2030, 1, 15, 12, 0, 0, 123456, tzinfo=UTC), 42)
    assert EventCursor.decode(cursor.encode()) == cursor


def test_token_is_url_safe():
    token = EventCursor(datetime(2030, 1, 15, tzinfo=UTC), 2**62).encode()
    assert "=" not in token and "+" not in token and "/" not in token


@pytest.mark.parametrize(
    "token",
    [
        "%%%",
        encode("sem-separador"),
        encode("2030-01-15T12:00:00+00:00|abc"),
        encode("2030-01-15T12:00:00|7"),
        encode("2030-01-15T12:00:00+00:00|0"),
        encode("2030-01-15T12:00:00+00:00|-5"),
        "A" * 200,
        base64.urlsafe_b64encode(b"\xff\xfe|1").decode(),
    ],
)
def test_rejects_tampered_cursor(token):
    with pytest.raises(InvalidCursor):
        EventCursor.decode(token)
