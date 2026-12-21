from datetime import UTC, datetime, timedelta

import pytest
from fastapi import HTTPException

from gridtrap_api.config import ApiConfig
from gridtrap_api.queries import BoundingBox
from gridtrap_api.routes import bounding_box, time_window

CONFIG = ApiConfig(database_url="postgresql://unused", redis_url="redis://unused")
UNTIL = datetime(2030, 1, 15, 12, tzinfo=UTC)


def test_window_defaults_to_last_24_hours():
    window = time_window(CONFIG, since=None, until=UNTIL)
    assert window.until == UNTIL
    assert window.until - window.since == timedelta(hours=24)


def test_window_without_until_ends_now():
    window = time_window(CONFIG, since=None, until=None)
    assert abs(datetime.now(UTC) - window.until) < timedelta(seconds=5)


@pytest.mark.parametrize(
    "since",
    [UNTIL, UNTIL + timedelta(seconds=1), UNTIL - timedelta(days=30, seconds=1)],
)
def test_window_rejects_inverted_or_too_wide(since):
    with pytest.raises(HTTPException) as err:
        time_window(CONFIG, since=since, until=UNTIL)
    assert err.value.status_code == 422


def test_bbox_parses_west_south_east_north():
    assert bounding_box("-47,-24,-46,-23") == BoundingBox(-47, -24, -46, -23)


def test_bbox_wider_than_half_globe_disables_filter():
    assert bounding_box("-180,-85,180,85") is None


@pytest.mark.parametrize(
    "bbox",
    [
        "",
        "1,2,3",
        "1,2,3,4,5",
        "a,b,c,d",
        "-46,-24,-47,-23",
        "-47,-23,-46,-24",
        "-181,0,0,1",
        "0,-91,1,0",
        "nan,0,1,1",
    ],
)
def test_bbox_rejects_malformed_or_inverted(bbox):
    with pytest.raises(HTTPException) as err:
        bounding_box(bbox)
    assert err.value.status_code == 422
