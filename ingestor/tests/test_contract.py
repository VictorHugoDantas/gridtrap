from ipaddress import IPv4Address

import pytest
from conftest import sensor_event_json

from gridtrap_ingestor.contract import MAX_EVENT_BYTES, ContractViolation, parse_event


def test_valid_event_is_parsed():
    event = parse_event(sensor_event_json())
    assert event.src_ip == IPv4Address("81.10.20.30")
    assert event.ts.tzinfo is not None
    assert event.details["breaker_command"] == "open"


@pytest.mark.parametrize(
    "overrides",
    [
        {"schema_version": 2},
        {"src_ip": "not-an-ip"},
        {"src_port": 70000},
        {"severity": "apocalyptic"},
        {"protocol": "http"},
        {"ts": "2026-12-08T18:45:00"},
        {"sensor_id": "sensor; DROP TABLE sensor_event"},
        {"session_id": "x" * 65},
        {"unexpected": True},
    ],
    ids=[
        "schema_version",
        "src_ip",
        "src_port",
        "severity",
        "protocol",
        "naive_ts",
        "sensor_id_charset",
        "session_id_length",
        "extra_field",
    ],
)
def test_contract_violations(overrides):
    with pytest.raises(ContractViolation):
        parse_event(sensor_event_json(**overrides))


def test_missing_payload():
    with pytest.raises(ContractViolation):
        parse_event(None)


def test_not_json():
    with pytest.raises(ContractViolation):
        parse_event("GET / HTTP/1.1")


def test_oversized_event_is_rejected_before_parsing():
    huge = sensor_event_json(details={"raw_hex": "00" * MAX_EVENT_BYTES})
    with pytest.raises(ContractViolation, match="acima de"):
        parse_event(huge)
