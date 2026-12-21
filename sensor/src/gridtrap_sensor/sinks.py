from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from typing import Protocol, TextIO

from .events import Event

log = logging.getLogger(__name__)

WRITE_BATCH_SIZE = 512
CLOSE_DRAIN_TIMEOUT_S = 5.0


class EventSink(Protocol):
    async def emit(self, event: Event) -> None: ...

    async def close(self) -> None: ...


class BatchWriter(Protocol):
    async def write_batch(self, lines: list[str]) -> None: ...


class QueuedSink:
    """Desacopla o atendimento das sessões do destino dos eventos.

    O emit só enfileira. Uma task esvazia a fila em lotes e entrega ao BatchWriter.
    Fila cheia descarta o evento e incrementa `dropped`: destino lento ou fora do ar
    nunca atrasa a resposta Modbus.
    """

    def __init__(self, writer: BatchWriter, max_pending: int = 10_000) -> None:
        self._writer = writer
        self._pending: asyncio.Queue[str] = asyncio.Queue(max_pending)
        self._drain_task: asyncio.Task[None] | None = None
        self.dropped = 0

    async def emit(self, event: Event) -> None:
        if self._drain_task is None:
            self._drain_task = asyncio.create_task(self._drain())
        try:
            self._pending.put_nowait(json.dumps(event.to_dict(), ensure_ascii=False))
        except asyncio.QueueFull:
            self.dropped += 1

    async def _drain(self) -> None:
        while True:
            batch = [await self._pending.get()]
            while len(batch) < WRITE_BATCH_SIZE and not self._pending.empty():
                batch.append(self._pending.get_nowait())
            try:
                await self._writer.write_batch(batch)
            finally:
                for _ in batch:
                    self._pending.task_done()

    async def close(self) -> None:
        if self._drain_task is None:
            return
        try:
            await asyncio.wait_for(self._pending.join(), CLOSE_DRAIN_TIMEOUT_S)
        except TimeoutError:
            log.warning("%d eventos não entregues no desligamento", self._pending.qsize())
        self._drain_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await self._drain_task
        if self.dropped:
            log.warning("%d eventos descartados por fila cheia", self.dropped)


class JsonlWriter:
    def __init__(self, stream: TextIO) -> None:
        self._stream = stream

    async def write_batch(self, lines: list[str]) -> None:
        try:
            await asyncio.to_thread(self._write, "".join(line + "\n" for line in lines))
        except OSError:
            log.exception("falha ao gravar %d eventos", len(lines))

    def _write(self, chunk: str) -> None:
        self._stream.write(chunk)
        self._stream.flush()


class FanoutSink:
    def __init__(self, *sinks: EventSink) -> None:
        self._sinks = sinks

    async def emit(self, event: Event) -> None:
        for sink in self._sinks:
            await sink.emit(event)

    async def close(self) -> None:
        for sink in self._sinks:
            await sink.close()
