from __future__ import annotations

import asyncio
import contextlib
import logging
import signal

from redis.asyncio import Redis

from .config import IngestorConfig
from .consumer import StreamConsumer
from .geoip import GeoIPResolver
from .store import EventStore, Migration, load_migrations


async def run(config: IngestorConfig, resolver: GeoIPResolver, migrations: list[Migration]) -> None:
    store = await EventStore.connect(config.database_url)
    redis = Redis.from_url(
        config.redis_url,
        decode_responses=True,
        socket_connect_timeout=5,
        health_check_interval=30,
    )
    try:
        await store.apply_migrations(migrations)
        consumer = StreamConsumer(redis, store, resolver, config)
        consuming = asyncio.create_task(consumer.run())

        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            with contextlib.suppress(NotImplementedError):
                loop.add_signal_handler(sig, stop.set)
        stopping = asyncio.create_task(stop.wait())

        await asyncio.wait({consuming, stopping}, return_when=asyncio.FIRST_COMPLETED)
        consuming.cancel()
        stopping.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await consuming
    finally:
        await redis.aclose()
        await store.close()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    config = IngestorConfig.from_env()
    migrations = load_migrations()
    resolver = GeoIPResolver.from_files(config.geoip_city_path, config.geoip_asn_path)
    try:
        with contextlib.suppress(KeyboardInterrupt):
            asyncio.run(run(config, resolver, migrations))
    finally:
        resolver.close()


if __name__ == "__main__":
    main()
