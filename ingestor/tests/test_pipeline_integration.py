import asyncio
import dataclasses
import json
import os
import uuid

import asyncpg
import pytest
from conftest import ASN_ONLY_IP, SAO_PAULO_IP, SAO_PAULO_LAT, SAO_PAULO_LON, sensor_event_json
from redis.asyncio import Redis

from gridtrap_ingestor.config import IngestorConfig
from gridtrap_ingestor.consumer import EVENT_FIELD, StreamConsumer
from gridtrap_ingestor.store import EventStore, load_migrations

REDIS_URL = os.environ.get("GRIDTRAP_TEST_REDIS_URL")
DATABASE_URL = os.environ.get("GRIDTRAP_TEST_DATABASE_URL")

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        REDIS_URL is None or DATABASE_URL is None,
        reason="GRIDTRAP_TEST_REDIS_URL / GRIDTRAP_TEST_DATABASE_URL não definidos",
    ),
]

BRASILIA_LON, BRASILIA_LAT = -47.8825, -15.7942


@pytest.fixture
async def pipeline(resolver):
    suffix = uuid.uuid4().hex
    config = IngestorConfig(
        redis_url=REDIS_URL,
        database_url=DATABASE_URL,
        stream=f"test:events:{suffix}",
        dead_letter_stream=f"test:dead:{suffix}",
        consumer="ingestor-a",
        block_ms=100,
        live_channel=f"test:live:{suffix}",
    )
    redis = Redis.from_url(REDIS_URL, decode_responses=True)
    store = await EventStore.connect(DATABASE_URL)
    await store.apply_migrations(load_migrations())
    db = await asyncpg.connect(DATABASE_URL)
    await db.execute("TRUNCATE sensor_event")
    consumer = StreamConsumer(redis, store, resolver, config)
    await consumer.ensure_group()

    yield config, redis, db, consumer, store, resolver

    await redis.delete(config.stream, config.dead_letter_stream)
    await db.close()
    await store.close()
    await redis.aclose()


async def publish(redis, stream, *payloads):
    for payload in payloads:
        await redis.xadd(stream, {EVENT_FIELD: payload})


async def wait_until_acked(redis, config, limit=5.0):
    async with asyncio.timeout(limit):
        while True:
            info = await redis.xinfo_groups(config.stream)
            group = next(g for g in info if g["name"] == config.group)
            if group["pending"] == 0 and group["lag"] == 0:
                return
            await asyncio.sleep(0.05)


async def test_end_to_end_with_geolocation_and_dead_letters(pipeline):
    config, redis, db, consumer, *_ = pipeline
    await publish(
        redis,
        config.stream,
        sensor_event_json(session_id="geo"),
        sensor_event_json(session_id="private", src_ip="10.0.0.7"),
        sensor_event_json(session_id="asn", src_ip=ASN_ONLY_IP),
        "GET / HTTP/1.1",
        # jsonb do PostgreSQL não aceita \u0000: o lote falha e só esta linha é isolada.
        sensor_event_json(session_id="nul", details={"payload": "a\u0000b"}),
    )

    task = asyncio.create_task(consumer.run())
    try:
        await wait_until_acked(redis, config)
    finally:
        task.cancel()

    rows = {
        r["session_id"]: r
        for r in await db.fetch(
            """
            SELECT session_id, country_code, asn,
                   ST_X(location::geometry) AS lon, ST_Y(location::geometry) AS lat
            FROM sensor_event
            """
        )
    }
    assert set(rows) == {"geo", "private", "asn"}
    assert (rows["geo"]["lon"], rows["geo"]["lat"]) == (SAO_PAULO_LON, SAO_PAULO_LAT)
    assert rows["geo"]["country_code"] == "BR"
    assert rows["private"]["lon"] is None
    assert rows["asn"]["asn"] == 64501 and rows["asn"]["lon"] is None

    dead = await redis.xrange(config.dead_letter_stream)
    reasons = sorted(fields["reason"].split(":")[0] for _, fields in dead)
    assert reasons == ["banco", "contrato"]


async def test_redelivery_does_not_duplicate_rows(pipeline):
    config, redis, db, consumer, *_ = pipeline
    await publish(redis, config.stream, sensor_event_json(), sensor_event_json(session_id="b"))
    entries = (await redis.xreadgroup(config.group, "ingestor-a", {config.stream: ">"}, count=10))[
        0
    ][1]

    await consumer.process(entries)
    await consumer.process(entries)

    assert await db.fetchval("SELECT count(*) FROM sensor_event") == 2


async def test_entries_of_a_dead_consumer_are_reclaimed(pipeline):
    config, redis, db, _, store, resolver = pipeline
    await publish(redis, config.stream, sensor_event_json(session_id="orphan"))
    await redis.xreadgroup(config.group, "ingestor-dead", {config.stream: ">"}, count=10)

    survivor = StreamConsumer(
        redis,
        store,
        resolver,
        dataclasses.replace(config, consumer="ingestor-b", reclaim_idle_ms=0),
    )
    await survivor.reclaim_stale()

    assert await db.fetchval("SELECT session_id FROM sensor_event") == "orphan"
    pending = await redis.xpending(config.stream, config.group)
    assert pending["pending"] == 0


async def test_migrations_are_idempotent(pipeline):
    *_, store, _ = pipeline
    await store.apply_migrations(load_migrations())
    await store.apply_migrations(load_migrations())


async def test_geography_distance_is_in_meters(pipeline):
    config, redis, db, consumer, *_ = pipeline
    await publish(redis, config.stream, sensor_event_json(src_ip=SAO_PAULO_IP))
    entries = (await redis.xreadgroup(config.group, "ingestor-a", {config.stream: ">"}, count=10))[
        0
    ][1]
    await consumer.process(entries)

    meters = await db.fetchval(
        """
        SELECT ST_Distance(location, ST_SetSRID(ST_MakePoint($1, $2), 4326)::geography)
        FROM sensor_event
        """,
        BRASILIA_LON,
        BRASILIA_LAT,
    )
    assert 860_000 < meters < 890_000


async def test_only_persisted_events_are_published_live(pipeline):
    config, redis, _, consumer, *_ = pipeline
    pubsub = redis.pubsub()
    await pubsub.subscribe(config.live_channel)
    await pubsub.get_message(timeout=1)

    await publish(
        redis,
        config.stream,
        sensor_event_json(session_id="live"),
        sensor_event_json(session_id="nul", details={"payload": "a\u0000b"}),
        "lixo",
    )
    entries = (await redis.xreadgroup(config.group, "ingestor-a", {config.stream: ">"}, count=10))[
        0
    ][1]
    await consumer.process(entries)

    received = []
    async with asyncio.timeout(2):
        while len(received) < 1:
            message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=0.2)
            if message:
                received.append(json.loads(message["data"]))
    assert await pubsub.get_message(ignore_subscribe_messages=True, timeout=0.3) is None
    await pubsub.aclose()

    assert [m["session_id"] for m in received] == ["live"]
    assert (received[0]["longitude"], received[0]["latitude"]) == (SAO_PAULO_LON, SAO_PAULO_LAT)
    assert received[0]["function_name"] is None
