"""Consumidor do Redis Streams com entrega at-least-once.

Garantias:
- XACK só depois do COMMIT no PostGIS. Se o processo morrer entre os dois, a entrada
  continua no PEL (Pending Entries List) e é reentregue; o UNIQUE em stream_id descarta
  a duplicata.
- Entradas presas no PEL de um consumidor morto são assumidas via XAUTOCLAIM.
- Entrada que viola o contrato ou é recusada pelo banco vai para o stream de dead letter
  e é confirmada: uma mensagem envenenada nunca trava o grupo.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from typing import Any

import asyncpg
from redis.asyncio import Redis
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import ResponseError
from redis.exceptions import TimeoutError as RedisTimeoutError

from .config import IngestorConfig
from .contract import MAX_EVENT_BYTES, ContractViolation, parse_event
from .geoip import GeoIPResolver
from .live import live_payload
from .store import EventRecord, EventStore

log = logging.getLogger(__name__)

EVENT_FIELD = "event"
INITIAL_BACKOFF_S = 0.5
MAX_BACKOFF_S = 30.0

TRANSIENT_ERRORS = (
    RedisConnectionError,
    RedisTimeoutError,
    asyncpg.PostgresConnectionError,
    asyncpg.InterfaceError,
    asyncpg.CannotConnectNowError,
    OSError,
    TimeoutError,
)
# Erros que dependem do conteúdo da linha: repetir o lote nunca vai passar.
ROW_REJECTION_ERRORS = (asyncpg.DataError, asyncpg.IntegrityConstraintViolationError)

StreamEntry = tuple[str, dict[str, str] | None]


@dataclass(frozen=True)
class DeadLetter:
    stream_id: str
    payload: str | None
    reason: str


class StreamConsumer:
    def __init__(
        self,
        redis: Redis,
        store: EventStore,
        resolver: GeoIPResolver,
        config: IngestorConfig,
    ) -> None:
        self._redis = redis
        self._store = store
        self._resolver = resolver
        self._config = config

    async def ensure_group(self) -> None:
        try:
            await self._redis.xgroup_create(
                self._config.stream, self._config.group, id="0", mkstream=True
            )
        except ResponseError as err:
            if "BUSYGROUP" not in str(err):
                raise

    async def run(self) -> None:
        await self.ensure_group()
        loop = asyncio.get_running_loop()
        # Ao subir, primeiro reprocessa o que este consumidor leu e não confirmou na
        # execução anterior (XREADGROUP com ID 0); depois passa a ler entradas novas (">").
        backlog = True
        next_reclaim = loop.time()
        backoff = INITIAL_BACKOFF_S
        while True:
            try:
                if loop.time() >= next_reclaim:
                    await self.reclaim_stale()
                    next_reclaim = loop.time() + self._config.reclaim_interval_s
                entries = await self._read("0" if backlog else ">")
                if entries:
                    await self.process(entries)
                elif backlog:
                    backlog = False
                backoff = INITIAL_BACKOFF_S
            except TRANSIENT_ERRORS as err:
                log.warning("falha transitória (%s); nova tentativa em %.1fs", err, backoff)
                backlog = True
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, MAX_BACKOFF_S)

    async def _read(self, start_id: str) -> list[StreamEntry]:
        response = await self._redis.xreadgroup(
            self._config.group,
            self._config.consumer,
            {self._config.stream: start_id},
            count=self._config.batch_size,
            block=None if start_id == "0" else self._config.block_ms,
        )
        return response[0][1] if response else []

    async def reclaim_stale(self) -> None:
        start = "0-0"
        while True:
            next_start, claimed, *_ = await self._redis.xautoclaim(
                self._config.stream,
                self._config.group,
                self._config.consumer,
                min_idle_time=self._config.reclaim_idle_ms,
                start_id=start,
                count=self._config.batch_size,
            )
            if claimed:
                log.info("%d entradas assumidas de consumidores inativos", len(claimed))
                await self.process(claimed)
            if next_start == "0-0":
                return
            start = next_start

    async def process(self, entries: list[StreamEntry]) -> None:
        records: list[EventRecord] = []
        dead: list[DeadLetter] = []
        for stream_id, fields in entries:
            if fields is None:
                # Entrada aparada pelo MAXLEN enquanto pendente: não há o que gravar.
                continue
            raw = fields.get(EVENT_FIELD)
            try:
                event = parse_event(raw)
            except ContractViolation as err:
                dead.append(DeadLetter(stream_id, raw, f"contrato: {err}"))
                continue
            records.append(EventRecord(stream_id, event, self._resolver.resolve(event.src_ip)))

        rejected = await self._persist(records)
        dead.extend(rejected)
        if dead:
            await self._dead_letter(dead)
        await self._redis.xack(
            self._config.stream, self._config.group, *(stream_id for stream_id, _ in entries)
        )
        rejected_ids = {letter.stream_id for letter in rejected}
        await self._publish_live([r for r in records if r.stream_id not in rejected_ids])

    async def _publish_live(self, records: list[EventRecord]) -> None:
        if not records or not self._config.live_channel:
            return
        try:
            async with self._redis.pipeline(transaction=False) as pipe:
                for record in records:
                    pipe.publish(self._config.live_channel, live_payload(record))
                await pipe.execute()
        except (RedisConnectionError, RedisTimeoutError, ResponseError) as err:
            # O evento já está no banco e confirmado; perder a notificação ao vivo é aceitável.
            log.warning("falha ao publicar %d eventos ao vivo: %s", len(records), err)

    async def _persist(self, records: list[EventRecord]) -> list[DeadLetter]:
        if not records:
            return []
        try:
            await self._store.insert_batch(records)
            return []
        except ROW_REJECTION_ERRORS:
            log.warning("lote recusado pelo banco; isolando linhas inválidas")

        rejected = []
        for record in records:
            try:
                await self._store.insert_one(record)
            except ROW_REJECTION_ERRORS as err:
                rejected.append(
                    DeadLetter(record.stream_id, record.event.model_dump_json(), f"banco: {err}")
                )
        return rejected

    async def _dead_letter(self, letters: list[DeadLetter]) -> None:
        log.warning("%d entradas enviadas para %s", len(letters), self._config.dead_letter_stream)
        async with self._redis.pipeline(transaction=False) as pipe:
            for letter in letters:
                fields: dict[str, Any] = {
                    "source_id": letter.stream_id,
                    "reason": letter.reason[:1024],
                    "payload": (letter.payload or "")[:MAX_EVENT_BYTES],
                }
                pipe.xadd(
                    self._config.dead_letter_stream,
                    fields,
                    maxlen=self._config.dead_letter_maxlen,
                    approximate=True,
                )
            await pipe.execute()
