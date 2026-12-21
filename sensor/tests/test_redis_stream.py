import json
import os
import uuid

import pytest
from redis.asyncio import Redis

from gridtrap_sensor.events import Category, Event, EventType, Severity
from gridtrap_sensor.redis_stream import EVENT_FIELD, RedisStreamWriter
from gridtrap_sensor.sinks import QueuedSink

REDIS_URL = os.environ.get("GRIDTRAP_TEST_REDIS_URL")

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(REDIS_URL is None, reason="GRIDTRAP_TEST_REDIS_URL não definido"),
]


@pytest.fixture
async def redis_client():
    client = Redis.from_url(REDIS_URL, decode_responses=True)
    yield client
    await client.aclose()


def make_event(n: int) -> Event:
    return Event(
        session_id=f"s{n}",
        src_ip="203.0.113.9",
        src_port=50000 + n,
        event_type=EventType.REQUEST,
        category=Category.READ,
        severity=Severity.LOW,
        sensor_id="test",
    )


async def test_events_reach_the_stream_in_order(redis_client):
    stream = f"test:events:{uuid.uuid4().hex}"
    writer = RedisStreamWriter(Redis.from_url(REDIS_URL, decode_responses=True), stream, 1000)
    sink = QueuedSink(writer)
    for n in range(5):
        await sink.emit(make_event(n))
    await sink.close()
    await writer.close()

    entries = await redis_client.xrange(stream)
    sessions = [json.loads(fields[EVENT_FIELD])["session_id"] for _, fields in entries]
    assert sessions == [f"s{n}" for n in range(5)]
    await redis_client.delete(stream)


async def test_stream_is_trimmed_approximately(redis_client):
    stream = f"test:events:{uuid.uuid4().hex}"
    writer = RedisStreamWriter(Redis.from_url(REDIS_URL, decode_responses=True), stream, 100)
    await writer.write_batch([json.dumps({"n": n}) for n in range(1_000)])
    await writer.close()
    length = await redis_client.xlen(stream)
    assert 100 <= length < 1_000
    await redis_client.delete(stream)
