import json

import pytest

from gridtrap_api.config import ApiConfig
from gridtrap_api.live import (
    MAX_LIVE_MESSAGE_BYTES,
    LiveFeedHub,
    LiveSubscriber,
    public_message,
)
from gridtrap_api.privacy import mask_ip


def live_message(**overrides) -> dict:
    message = {
        "schema_version": 1,
        "id": "1767000000000-0",
        "observed_at": "2030-01-15T12:00:00+00:00",
        "sensor_id": "sensor-local",
        "protocol": "modbus",
        "session_id": "eaa2b9126ee743c6",
        "event_type": "request",
        "category": "critical_command",
        "severity": "critical",
        "src_ip": "81.10.20.30",
        "country_code": "BR",
        "city": "São Paulo",
        "asn": 64500,
        "as_org": "Exemplo Telecom",
        "longitude": -46.6361,
        "latitude": -23.5475,
        "function_name": "write_single_coil",
    }
    message.update(overrides)
    return message


def hub_config(**overrides) -> ApiConfig:
    return ApiConfig(database_url="postgresql://unused", redis_url="redis://unused", **overrides)


def test_public_message_replaces_ip_with_network():
    out = json.loads(public_message(json.dumps(live_message()), mask_ip))
    assert out["src_network"] == "81.10.20.0/24"
    assert "src_ip" not in out
    assert out["longitude"] == -46.6361 and out["latitude"] == -23.5475


def test_public_message_drops_fields_outside_allowlist():
    raw = json.dumps(live_message(src_port=51967, details={"raw_hex": "00"}))
    out = json.loads(public_message(raw, mask_ip))
    assert "src_port" not in out and "details" not in out


@pytest.mark.parametrize(
    "raw",
    [
        "{",
        "[]",
        "42",
        json.dumps({k: v for k, v in live_message().items() if k != "src_ip"}),
        json.dumps(live_message(src_ip="not-an-ip")),
        json.dumps(live_message(severity="apocalyptic")),
        json.dumps(live_message(schema_version=2)),
        json.dumps(live_message(function_name="x" * 65)),
        json.dumps(live_message(city="x" * MAX_LIVE_MESSAGE_BYTES)),
    ],
)
def test_public_message_rejects_unexpected_input(raw):
    assert public_message(raw, mask_ip) is None


def test_slow_subscriber_keeps_most_recent_messages():
    subscriber = LiveSubscriber(queue_size=3)
    for n in range(5):
        subscriber.offer(str(n))
    assert [subscriber.queue.get_nowait() for _ in range(3)] == ["2", "3", "4"]
    assert subscriber.dropped == 2


def test_hub_refuses_subscribers_beyond_capacity():
    hub = LiveFeedHub(redis=None, config=hub_config(max_live_clients=2), mask=mask_ip)
    first, second = hub.subscribe(), hub.subscribe()
    assert first is not None and second is not None
    assert hub.subscribe() is None
    hub.unsubscribe(first)
    assert hub.subscribe() is not None


def test_broadcast_serializes_once_and_counts_discarded():
    hub = LiveFeedHub(redis=None, config=hub_config(), mask=mask_ip)
    a, b = hub.subscribe(), hub.subscribe()
    hub.broadcast(json.dumps(live_message()).encode())
    hub.broadcast(b"lixo")
    message_a, message_b = a.queue.get_nowait(), b.queue.get_nowait()
    assert message_a is message_b
    assert a.queue.empty() and b.queue.empty()
    assert hub.discarded == 1
