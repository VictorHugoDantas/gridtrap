from __future__ import annotations

import asyncio
import contextlib
import logging
import signal
import sys
from typing import TextIO

from .config import SensorConfig
from .rtu import RtuSensor
from .sinks import EventSink, FanoutSink, JsonlWriter, QueuedSink


async def run(config: SensorConfig, streams: list[TextIO]) -> None:
    sinks: list[EventSink] = [QueuedSink(JsonlWriter(stream)) for stream in streams]
    redis_writer = None
    if config.redis_url:
        from redis.asyncio import Redis

        from .redis_stream import RedisStreamWriter

        client = Redis.from_url(
            config.redis_url,
            decode_responses=True,
            socket_timeout=5,
            socket_connect_timeout=5,
            health_check_interval=30,
        )
        redis_writer = RedisStreamWriter(client, config.redis_stream, config.redis_maxlen)
        sinks.append(QueuedSink(redis_writer))

    sink = FanoutSink(*sinks)
    sensor = RtuSensor(config, sink)
    await sensor.start()

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        # add_signal_handler não existe no Windows; lá o Ctrl+C chega como KeyboardInterrupt.
        with contextlib.suppress(NotImplementedError):
            loop.add_signal_handler(sig, stop.set)

    try:
        await stop.wait()
    finally:
        await sensor.stop()
        await sink.close()
        if redis_writer is not None:
            await redis_writer.close()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    config = SensorConfig.from_env()
    with contextlib.ExitStack() as stack:
        streams: list[TextIO] = []
        if config.log_path:
            config.log_path.parent.mkdir(parents=True, exist_ok=True)
            streams.append(stack.enter_context(config.log_path.open("a", encoding="utf-8")))
        if config.log_stdout:
            streams.append(sys.stdout)
        with contextlib.suppress(KeyboardInterrupt):
            asyncio.run(run(config, streams))


if __name__ == "__main__":
    main()
