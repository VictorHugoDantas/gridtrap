from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import timedelta


@dataclass(frozen=True)
class ApiConfig:
    database_url: str
    redis_url: str
    live_channel: str = "gridtrap:live"
    allowed_origins: tuple[str, ...] = ("http://localhost:5173",)
    ipv4_public_prefix: int = 24
    ipv6_public_prefix: int = 48
    max_live_clients: int = 500
    live_client_queue: int = 256
    live_send_timeout_s: float = 5.0
    default_window: timedelta = timedelta(hours=24)
    max_window: timedelta = timedelta(days=30)
    db_pool_size: int = 5
    statement_timeout_ms: int = 5_000

    @classmethod
    def from_env(cls) -> ApiConfig:
        env = os.environ.get
        origins = env("GRIDTRAP_ALLOWED_ORIGINS")
        return cls(
            database_url=os.environ["GRIDTRAP_DATABASE_URL"],
            redis_url=os.environ["GRIDTRAP_REDIS_URL"],
            live_channel=env("GRIDTRAP_LIVE_CHANNEL", cls.live_channel),
            allowed_origins=(
                tuple(o.strip() for o in origins.split(",") if o.strip())
                if origins
                else cls.allowed_origins
            ),
            max_live_clients=int(env("GRIDTRAP_MAX_LIVE_CLIENTS", str(cls.max_live_clients))),
            db_pool_size=int(env("GRIDTRAP_DB_POOL_SIZE", str(cls.db_pool_size))),
        )
