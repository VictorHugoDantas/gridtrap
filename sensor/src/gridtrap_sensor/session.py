from __future__ import annotations

import asyncio
import contextlib
import time
import uuid
from typing import Any

from .config import SensorConfig
from .events import Category, Event, EventType, Protocol, Severity, raw_hex
from .ratelimit import TokenBucketLimiter
from .sinks import EventSink

UNRECOGNIZED_CAPTURE_BYTES = 256
UNRECOGNIZED_CAPTURE_TIMEOUT = 0.5


class SensorSession:
    """Uma conexão TCP, de qualquer protocolo: identidade, contadores e emissão de eventos."""

    def __init__(
        self,
        protocol: Protocol,
        ip: str,
        port: int,
        config: SensorConfig,
        sink: EventSink,
        limiter: TokenBucketLimiter,
    ) -> None:
        self.protocol = protocol
        self.ip = ip
        self.port = port
        self.config = config
        self.sink = sink
        self.limiter = limiter
        self.id = uuid.uuid4().hex[:16]
        self.requests = 0
        self.bytes_in = 0
        self.started = time.monotonic()

    @property
    def exhausted(self) -> bool:
        return self.requests >= self.config.max_requests_per_session

    async def emit(
        self,
        event_type: EventType,
        category: Category,
        severity: Severity,
        details: dict[str, Any] | None = None,
    ) -> None:
        await self.sink.emit(
            Event(
                session_id=self.id,
                src_ip=self.ip,
                src_port=self.port,
                event_type=event_type,
                category=category,
                severity=severity,
                sensor_id=self.config.sensor_id,
                details=details or {},
                protocol=self.protocol,
            )
        )

    async def read_exactly(
        self, reader: asyncio.StreamReader, size: int, limit: float | None = None
    ) -> bytes:
        data = await asyncio.wait_for(
            reader.readexactly(size), self.config.read_timeout if limit is None else limit
        )
        self.bytes_in += len(data)
        return data

    async def admit_request(self) -> bool:
        self.requests += 1
        if self.limiter.allow(self.ip):
            return True
        await self.emit(
            EventType.REQUEST, Category.RATE_LIMITED, Severity.LOW, {"reason": "rate_limit"}
        )
        return False

    async def record_unrecognized(
        self, reader: asyncio.StreamReader, head: bytes, error: str
    ) -> None:
        trailing = b""
        with contextlib.suppress(TimeoutError, ConnectionError):
            trailing = await asyncio.wait_for(
                reader.read(UNRECOGNIZED_CAPTURE_BYTES), UNRECOGNIZED_CAPTURE_TIMEOUT
            )
        self.bytes_in += len(trailing)
        await self.emit(
            EventType.REQUEST,
            Category.MALFORMED,
            Severity.MEDIUM,
            {"error": error, "raw_hex": raw_hex(head + trailing)},
        )

    def close_details(self, reason: str) -> dict[str, Any]:
        return {
            "reason": reason,
            "requests": self.requests,
            "bytes_in": self.bytes_in,
            "duration_ms": round((time.monotonic() - self.started) * 1000),
        }
