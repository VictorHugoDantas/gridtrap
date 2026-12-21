from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

SCHEMA_VERSION = 1
MAX_RAW_BYTES = 256
MAX_LOGGED_VALUES = 32


class Protocol(StrEnum):
    MODBUS = "modbus"
    IEC104 = "iec104"
    DNP3 = "dnp3"


class EventType(StrEnum):
    CONNECTION_OPEN = "connection_open"
    REQUEST = "request"
    CONNECTION_CLOSE = "connection_close"


class Category(StrEnum):
    CONNECTION = "connection"
    FINGERPRINT = "fingerprint"
    READ = "read"
    WRITE = "write"
    CRITICAL_COMMAND = "critical_command"
    INVALID_FUNCTION = "invalid_function"
    MALFORMED = "malformed"
    RATE_LIMITED = "rate_limited"


class Severity(StrEnum):
    INFO = "info"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


@dataclass
class Event:
    session_id: str
    src_ip: str
    src_port: int
    event_type: EventType
    category: Category
    severity: Severity
    sensor_id: str
    details: dict[str, Any] = field(default_factory=dict)
    protocol: Protocol = Protocol.MODBUS
    ts: str = field(default_factory=lambda: datetime.now(UTC).isoformat())
    schema_version: int = SCHEMA_VERSION

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def raw_hex(data: bytes) -> str:
    return data[:MAX_RAW_BYTES].hex()
