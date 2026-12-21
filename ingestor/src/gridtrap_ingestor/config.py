from __future__ import annotations

import os
import socket
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class IngestorConfig:
    redis_url: str
    database_url: str
    stream: str = "gridtrap:events"
    dead_letter_stream: str = "gridtrap:events:dead"
    dead_letter_maxlen: int = 100_000
    group: str = "ingestors"
    consumer: str = socket.gethostname()
    batch_size: int = 200
    block_ms: int = 5_000
    reclaim_idle_ms: int = 60_000
    reclaim_interval_s: float = 30.0
    geoip_city_path: Path | None = None
    geoip_asn_path: Path | None = None
    live_channel: str = "gridtrap:live"

    @classmethod
    def from_env(cls) -> IngestorConfig:
        env = os.environ.get

        def optional_path(name: str) -> Path | None:
            value = env(name)
            return Path(value) if value else None

        return cls(
            redis_url=os.environ["GRIDTRAP_REDIS_URL"],
            database_url=os.environ["GRIDTRAP_DATABASE_URL"],
            stream=env("GRIDTRAP_REDIS_STREAM", cls.stream),
            dead_letter_stream=env("GRIDTRAP_DEAD_LETTER_STREAM", cls.dead_letter_stream),
            group=env("GRIDTRAP_CONSUMER_GROUP", cls.group),
            consumer=env("GRIDTRAP_CONSUMER_NAME", cls.consumer),
            batch_size=int(env("GRIDTRAP_BATCH_SIZE", str(cls.batch_size))),
            reclaim_idle_ms=int(env("GRIDTRAP_RECLAIM_IDLE_MS", str(cls.reclaim_idle_ms))),
            geoip_city_path=optional_path("GRIDTRAP_GEOIP_CITY_DB"),
            geoip_asn_path=optional_path("GRIDTRAP_GEOIP_ASN_DB"),
            live_channel=env("GRIDTRAP_LIVE_CHANNEL", cls.live_channel),
        )
