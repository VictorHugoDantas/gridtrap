"""Entrega de eventos ao Redis Streams. Requer o extra opcional `gridtrap-sensor[redis]`."""

from __future__ import annotations

import asyncio
import logging

from redis.asyncio import Redis
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import ResponseError
from redis.exceptions import TimeoutError as RedisTimeoutError

log = logging.getLogger(__name__)

EVENT_FIELD = "event"
INITIAL_BACKOFF_S = 0.5
MAX_BACKOFF_S = 30.0


class RedisStreamWriter:
    """XADD em pipeline, com MAXLEN aproximado e retentativa com backoff exponencial.

    Enquanto o Redis está fora, o lote atual fica em retentativa e a fila do QueuedSink
    enche e passa a descartar: o sensor continua atendendo.
    """

    def __init__(self, client: Redis, stream: str, maxlen: int) -> None:
        self._client = client
        self._stream = stream
        self._maxlen = maxlen

    async def write_batch(self, lines: list[str]) -> None:
        backoff = INITIAL_BACKOFF_S
        while True:
            try:
                async with self._client.pipeline(transaction=False) as pipe:
                    for line in lines:
                        # MAXLEN ~ deixa o Redis aparar por nó inteiro do radix tree:
                        # bem mais barato que o corte exato a cada XADD.
                        pipe.xadd(
                            self._stream,
                            {EVENT_FIELD: line},
                            maxlen=self._maxlen,
                            approximate=True,
                        )
                    await pipe.execute()
                return
            except ResponseError:
                # NOPERM/WRONGTYPE são erro de configuração (ACL, chave errada), não falha
                # transitória: repetir não resolve, então o lote é descartado.
                log.exception("redis recusou o lote de %d eventos", len(lines))
                return
            except (RedisConnectionError, RedisTimeoutError) as err:
                log.warning("redis indisponível (%s); nova tentativa em %.1fs", err, backoff)
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, MAX_BACKOFF_S)

    async def close(self) -> None:
        await self._client.aclose()
