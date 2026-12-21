from __future__ import annotations

import asyncio
import contextlib
import functools
import json
from collections.abc import AsyncIterator

import asyncpg
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from redis.asyncio import Redis

from . import __version__
from .config import ApiConfig
from .live import LiveFeedHub
from .privacy import mask_ip
from .routes import api, router


async def _init_connection(conn: asyncpg.Connection) -> None:
    await conn.set_type_codec("jsonb", encoder=json.dumps, decoder=json.loads, schema="pg_catalog")


def create_app(config: ApiConfig | None = None) -> FastAPI:
    config = config or ApiConfig.from_env()
    mask = functools.partial(
        mask_ip, v4_prefix=config.ipv4_public_prefix, v6_prefix=config.ipv6_public_prefix
    )

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        pool = await asyncpg.create_pool(
            config.database_url,
            min_size=1,
            max_size=config.db_pool_size,
            init=_init_connection,
            # Defesa em profundidade além do role somente leitura: a sessão recusa escrita e
            # nenhuma consulta pesada segura uma conexão do pool por mais que o limite.
            server_settings={
                "application_name": "gridtrap-api",
                "default_transaction_read_only": "on",
                "statement_timeout": str(config.statement_timeout_ms),
            },
        )
        redis = Redis.from_url(config.redis_url, health_check_interval=30)
        hub = LiveFeedHub(redis, config, mask)
        hub_task = asyncio.create_task(hub.run(), name="live-feed")
        app.state.pool = pool
        app.state.hub = hub
        try:
            yield
        finally:
            hub_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await hub_task
            await redis.aclose()
            await pool.close()

    app = FastAPI(
        title="GridTrap API",
        version=__version__,
        description="Eventos capturados pelos sensores OT do GridTrap. IPs saem mascarados.",
        lifespan=lifespan,
    )
    app.state.config = config
    app.state.mask = mask
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(config.allowed_origins),
        allow_methods=["GET"],
        allow_headers=[],
    )
    app.include_router(router)
    app.include_router(api)
    return app
