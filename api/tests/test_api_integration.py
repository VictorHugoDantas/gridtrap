"""API contra PostGIS e Redis reais.

Os eventos entram pelo mesmo caminho de escrita do ingestor (EventStore e live_payload), então
estes testes também verificam o contrato entre os dois pacotes.
"""

import asyncio
import contextlib
import json
import os
import threading
import time
import uuid
from datetime import UTC, datetime, timedelta

import asyncpg
import pytest
import uvicorn
from fastapi.testclient import TestClient
from gridtrap_ingestor.contract import SensorEvent
from gridtrap_ingestor.geoip import Geolocation
from gridtrap_ingestor.live import live_payload
from gridtrap_ingestor.store import EventRecord, EventStore, load_migrations
from redis import Redis
from websockets.exceptions import ConnectionClosed, InvalidStatus
from websockets.sync.client import connect

from gridtrap_api.app import create_app
from gridtrap_api.config import ApiConfig

REDIS_URL = os.environ.get("GRIDTRAP_TEST_REDIS_URL")
DATABASE_URL = os.environ.get("GRIDTRAP_TEST_DATABASE_URL")

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        REDIS_URL is None or DATABASE_URL is None,
        reason="GRIDTRAP_TEST_REDIS_URL / GRIDTRAP_TEST_DATABASE_URL não definidos",
    ),
]

BASE = datetime(2030, 1, 15, 12, tzinfo=UTC)
WINDOW = {
    "since": (BASE - timedelta(hours=1)).isoformat(),
    "until": (BASE + timedelta(hours=1)).isoformat(),
}
SAO_PAULO = Geolocation("BR", "São Paulo", -23.5475, -46.6361, 20, 64500, "Exemplo Telecom")
BRASILIA = Geolocation("BR", "Brasília", -15.7942, -47.8825, 50, 64502, "Planalto Net")
ASN_ONLY = Geolocation(asn=64501, as_org="Hosting Ltda")
ALLOWED_ORIGIN = "http://localhost:5173"


def record(n, session_id, src_ip, geo, category, severity, offset_s, protocol="modbus", **details):
    event = SensorEvent.model_validate(
        {
            "schema_version": 1,
            "ts": (BASE + timedelta(seconds=offset_s)).isoformat(),
            "sensor_id": "sensor-test",
            "protocol": protocol,
            "session_id": session_id,
            "event_type": "connection_open" if category == "connection" else "request",
            "category": category,
            "severity": severity,
            "src_ip": src_ip,
            "src_port": 40000 + n,
            "details": details,
        }
    )
    return EventRecord(f"1893{n:09d}-0", event, geo)


SEED = [
    record(1, "s-geo", "81.10.20.30", SAO_PAULO, "connection", "info", 0),
    record(
        2,
        "s-geo",
        "81.10.20.30",
        SAO_PAULO,
        "fingerprint",
        "medium",
        1,
        function_code=43,
        function_name="read_device_identification",
    ),
    record(
        3,
        "s-geo",
        "81.10.20.30",
        SAO_PAULO,
        "critical_command",
        "critical",
        2,
        function_code=5,
        function_name="write_single_coil",
        breaker_command="open",
    ),
    record(
        4,
        "s-asn",
        "45.200.1.1",
        ASN_ONLY,
        "read",
        "low",
        10,
        function_name="read_holding_registers",
    ),
    record(
        5,
        "s-asn",
        "45.200.1.1",
        ASN_ONLY,
        "read",
        "low",
        10,
        function_name="read_holding_registers",
    ),
    record(
        6,
        "s-v6",
        "2804:14c:abcd:12::1",
        BRASILIA,
        "write",
        "high",
        20,
        protocol="iec104",
        function_name="C_SE_NC_1",
    ),
]


ACTIVITY_SQL = """
INSERT INTO activity (src_ip, first_seen, last_seen, protocols, sessions, requests,
                      max_severity, signature, digest, status, source, intent, sophistication,
                      confidence, techniques, summary, model, classified_at)
VALUES ($1, $2, $3, $4, 1, $5, $6, repeat('a', 64), '{}', $7, $8, $9, $10, $11, $12, $13, $14,
        $15)
RETURNING id
"""

HOSTILE_SUMMARY = 'Abriu o disjuntor 52. <img src=x onerror="alert(1)">'


async def seed_activities(conn):
    classified = await conn.fetchval(
        ACTIVITY_SQL,
        "81.10.20.30",
        BASE,
        BASE + timedelta(seconds=2),
        ["modbus"],
        2,
        "critical",
        "classified",
        "llm",
        "disruption",
        "medium",
        "high",
        ["T0888", "T0855"],
        HOSTILE_SUMMARY,
        "qwen3.5:4b",
        BASE + timedelta(minutes=20),
    )
    pending = await conn.fetchval(
        ACTIVITY_SQL,
        "45.200.1.1",
        BASE + timedelta(seconds=10),
        BASE + timedelta(seconds=10),
        ["modbus"],
        2,
        "low",
        "pending",
        None,
        None,
        None,
        None,
        [],
        None,
        None,
        None,
    )
    await conn.executemany(
        "INSERT INTO activity_session (session_id, activity_id) VALUES ($1, $2)",
        [("s-geo", classified), ("s-asn", pending)],
    )


async def seed_database():
    store = await EventStore.connect(DATABASE_URL)
    try:
        await store.apply_migrations(load_migrations())
        conn = await asyncpg.connect(DATABASE_URL)
        try:
            await conn.execute(
                "TRUNCATE sensor_event, activity, activity_session, assessment_cache"
            )
            await seed_activities(conn)
        finally:
            await conn.close()
        await store.insert_batch(SEED)
    finally:
        await store.close()


@pytest.fixture(scope="module")
def seeded():
    asyncio.run(seed_database())


def api_config(channel, **overrides):
    return ApiConfig(
        database_url=DATABASE_URL,
        redis_url=REDIS_URL,
        live_channel=channel,
        allowed_origins=(ALLOWED_ORIGIN,),
        **overrides,
    )


@pytest.fixture
def channel():
    return f"test:live:{uuid.uuid4().hex}"


@pytest.fixture
def redis():
    client = Redis.from_url(REDIS_URL)
    yield client
    client.close()


@pytest.fixture
def client(seeded, channel, redis):
    with TestClient(create_app(api_config(channel))) as test_client:
        wait_for_subscribers(redis, channel, 1)
        yield test_client


def wait_for_subscribers(redis, channel, expected, limit=5.0):
    # PUBSUB NUMSUB confirma no servidor que o SUBSCRIBE foi processado; antes disso uma
    # publicação se perderia e o teste ficaria esperando para sempre.
    deadline = time.monotonic() + limit
    while time.monotonic() < deadline:
        if dict(redis.pubsub_numsub(channel))[channel.encode()] >= expected:
            return
        time.sleep(0.02)
    raise AssertionError(f"{expected} inscritos esperados em {channel}")


def all_pages(client, limit, **params):
    items, cursor, pages = [], None, 0
    while True:
        query = {**WINDOW, **params, "limit": limit}
        if cursor:
            query["cursor"] = cursor
        response = client.get("/api/v1/events", params=query)
        assert response.status_code == 200, response.text
        body = response.json()
        items.extend(body["items"])
        pages += 1
        cursor = body["next_cursor"]
        if cursor is None:
            return items, pages


def test_keyset_pagination_walks_every_event_once_in_order(client):
    items, pages = all_pages(client, limit=2)
    assert pages == 3
    assert sorted(item["id"] for item in items) == sorted({item["id"] for item in items})
    assert len(items) == len(SEED)
    keys = [(item["observed_at"], item["id"]) for item in items]
    assert keys == sorted(keys, reverse=True)


def test_events_never_expose_full_ip(client):
    items, _ = all_pages(client, limit=100)
    networks = {item["src_network"] for item in items}
    assert networks == {"81.10.20.0/24", "45.200.1.0/24", "2804:14c:abcd::/48"}
    assert all("src_ip" not in item and "src_port" not in item for item in items)
    assert "81.10.20.30" not in client.get("/api/v1/events", params=WINDOW).text


@pytest.mark.parametrize(
    ("params", "expected"),
    [
        ({"category": "critical_command"}, 1),
        ({"severity": "low"}, 2),
        ({"country_code": "BR"}, 4),
        ({"country_code": "BR", "severity": "high"}, 1),
        ({"protocol": "iec104"}, 1),
        ({"protocol": "modbus", "severity": "low"}, 2),
    ],
)
def test_event_filters(client, params, expected):
    items, _ = all_pages(client, limit=100, **params)
    assert len(items) == expected


@pytest.mark.parametrize(
    "params",
    [
        {"cursor": "nao-e-um-cursor"},
        {"limit": 501},
        {"category": "drop_table"},
        {"country_code": "br"},
        {"protocol": "s7comm"},
        {"since": "2030-01-01T00:00:00+00:00", "until": "2030-03-01T00:00:00+00:00"},
        {"since": "2030-01-15T12:00:00"},
    ],
)
def test_invalid_query_is_rejected(client, params):
    assert client.get("/api/v1/events", params=params).status_code == 422


def test_session_timeline(client):
    response = client.get("/api/v1/sessions/s-geo")
    assert response.status_code == 200
    body = response.json()
    assert body["src_network"] == "81.10.20.0/24"
    assert [e["category"] for e in body["events"]] == [
        "connection",
        "fingerprint",
        "critical_command",
    ]
    assert body["events"][2]["details"]["breaker_command"] == "open"
    assert body["truncated"] is False
    activity = body["activity"]
    assert (activity["status"], activity["source"], activity["intent"]) == (
        "classified",
        "llm",
        "disruption",
    )
    assert activity["techniques"] == ["T0888", "T0855"]
    assert activity["summary"] == HOSTILE_SUMMARY
    assert "src_ip" not in activity and "signature" not in activity and "digest" not in activity
    pending = client.get("/api/v1/sessions/s-asn").json()["activity"]
    assert (pending["status"], pending["intent"], pending["summary"]) == ("pending", None, None)
    assert client.get("/api/v1/sessions/s-v6").json()["activity"] is None
    assert client.get("/api/v1/sessions/inexistente").status_code == 404
    assert client.get("/api/v1/sessions/bad!id").status_code == 422


def test_map_aggregates_by_location_in_lon_lat_order(client):
    body = client.get("/api/v1/map/sources", params=WINDOW).json()
    assert body["type"] == "FeatureCollection"
    by_city = {f["properties"]["city"]: f for f in body["features"]}
    assert set(by_city) == {"São Paulo", "Brasília"}
    sao_paulo = by_city["São Paulo"]
    assert sao_paulo["geometry"]["coordinates"] == [-46.6361, -23.5475]
    assert sao_paulo["properties"]["events"] == 3
    assert sao_paulo["properties"]["sources"] == 1
    assert sao_paulo["properties"]["max_severity"] == "critical"


def test_map_bbox_uses_west_south_east_north(client):
    around_sao_paulo = {**WINDOW, "bbox": "-47.5,-24.5,-45.5,-22.5"}
    features = client.get("/api/v1/map/sources", params=around_sao_paulo).json()["features"]
    assert [f["properties"]["city"] for f in features] == ["São Paulo"]


def test_summary_is_consistent(client):
    body = client.get("/api/v1/stats/summary", params=WINDOW).json()
    assert (body["events"], body["sources"], body["sessions"]) == (6, 3, 3)
    assert sum(b["events"] for b in body["by_category"]) == body["events"]
    assert sum(b["events"] for b in body["by_severity"]) == body["events"]
    assert body["by_protocol"] == [
        {"key": "modbus", "events": 5},
        {"key": "iec104", "events": 1},
    ]
    assert body["by_intent"] == [{"key": "disruption", "activities": 1}]
    assert body["top_countries"] == [{"key": "BR", "events": 4}]
    assert body["top_asns"][0] == {"asn": 64500, "as_org": "Exemplo Telecom", "events": 3}


def test_database_session_refuses_writes(client):
    pool = client.app.state.pool
    with pytest.raises(asyncpg.ReadOnlySQLTransactionError):
        client.portal.call(pool.execute, "DELETE FROM sensor_event")


def test_ready_reports_dependencies(client):
    assert client.get("/ready").json() == {"database": True, "live_channel": True}
    assert client.get("/health").status_code == 200


@contextlib.contextmanager
def live_server(config):
    """Uvicorn real numa thread, em porta efêmera. O TestClient cancela a task da aplicação
    logo depois de mandar o disconnect, o que não acontece no servidor de verdade; aqui o
    handshake, os close codes e o fechamento passam pelo mesmo caminho da produção."""
    app = create_app(config)
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning", ws_max_size=4096)
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started:
        if time.monotonic() > deadline or not thread.is_alive():
            raise AssertionError("uvicorn não subiu")
        time.sleep(0.02)
    port = server.servers[0].sockets[0].getsockname()[1]
    try:
        yield f"ws://127.0.0.1:{port}/api/v1/live", app.state
    finally:
        server.should_exit = True
        thread.join(10)


def wait_until(predicate, limit=5.0):
    deadline = time.monotonic() + limit
    while not predicate():
        if time.monotonic() > deadline:
            raise AssertionError("condição não atingida")
        time.sleep(0.02)


@pytest.fixture
def live(seeded, redis, channel):
    with live_server(api_config(channel)) as (url, state):
        wait_for_subscribers(redis, channel, 1)
        yield url, state


def test_live_feed_delivers_masked_event(live, redis, channel):
    url, state = live
    with connect(url, origin=ALLOWED_ORIGIN, open_timeout=5) as ws:
        wait_until(lambda: state.hub.subscriber_count == 1)
        redis.publish(channel, "isto não é JSON")
        redis.publish(channel, live_payload(SEED[2]))
        message = json.loads(ws.recv(timeout=5))
    assert message["id"] == SEED[2].stream_id
    assert message["src_network"] == "81.10.20.0/24"
    assert message["function_name"] == "write_single_coil"
    assert "src_ip" not in message
    assert state.hub.discarded == 1
    wait_until(lambda: state.hub.subscriber_count == 0)


def test_fan_out_reaches_clients_on_every_worker(seeded, redis, channel):
    # Dois servidores, cada um com seu loop, seu hub e sua inscrição no Redis, fazem o papel
    # dos dois workers do uvicorn. Uma única publicação tem que chegar aos dois clientes.
    config = api_config(channel)
    with live_server(config) as (url_a, state_a), live_server(config) as (url_b, state_b):
        wait_for_subscribers(redis, channel, 2)
        with connect(url_a, open_timeout=5) as ws_a, connect(url_b, open_timeout=5) as ws_b:
            wait_until(lambda: state_a.hub.subscriber_count == state_b.hub.subscriber_count == 1)
            assert redis.publish(channel, live_payload(SEED[5])) == 2
            for ws in (ws_a, ws_b):
                assert json.loads(ws.recv(timeout=5))["src_network"] == "2804:14c:abcd::/48"


def test_live_feed_refuses_handshake_from_foreign_origin(live):
    url, state = live
    with pytest.raises(InvalidStatus) as err:
        connect(url, origin="https://evil.example", open_timeout=5)
    assert err.value.response.status_code == 403
    assert state.hub.subscriber_count == 0


def test_live_feed_closes_on_inbound_data(live):
    url, state = live
    with connect(url, open_timeout=5) as ws:
        ws.send("subscribe *")
        with pytest.raises(ConnectionClosed) as err:
            ws.recv(timeout=5)
    assert err.value.rcvd.code == 1003
    wait_until(lambda: state.hub.subscriber_count == 0)


def test_live_feed_capacity(seeded, redis, channel):
    with live_server(api_config(channel, max_live_clients=1)) as (url, state):
        with connect(url, open_timeout=5):
            wait_until(lambda: state.hub.subscriber_count == 1)
            with connect(url, open_timeout=5) as refused, pytest.raises(ConnectionClosed) as err:
                refused.recv(timeout=5)
            assert err.value.rcvd.code == 1013
        wait_until(lambda: state.hub.subscriber_count == 0)
        with connect(url, open_timeout=5):
            wait_until(lambda: state.hub.subscriber_count == 1)
