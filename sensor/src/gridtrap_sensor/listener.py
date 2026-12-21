from __future__ import annotations

import asyncio
import contextlib
import logging
from collections import Counter
from typing import Protocol as TypingProtocol

from .config import SensorConfig
from .events import Category, EventType, Protocol, Severity, raw_hex
from .ratelimit import TokenBucketLimiter
from .session import SensorSession
from .sinks import EventSink

log = logging.getLogger(__name__)


class SessionHandler(TypingProtocol):
    protocol: Protocol

    async def serve(
        self, session: SensorSession, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> str:
        """Atende a conexão até o fim e devolve o motivo do encerramento."""
        ...


class ConnectionGate:
    """Limite de conexões compartilhado pelos três protocolos.

    É um recurso do processo: um scanner que abre conexões em 502, 2404 e 20000 ao mesmo
    tempo disputa o mesmo semáforo e o mesmo limite por IP.
    """

    def __init__(self, max_connections: int, max_per_ip: int) -> None:
        self._slots = asyncio.Semaphore(max_connections)
        self._per_ip: Counter[str] = Counter()
        self.max_per_ip = max_per_ip

    async def enter(self, ip: str) -> bool:
        if self._slots.locked() or self._per_ip[ip] >= self.max_per_ip:
            return False
        # Não bloqueia: locked() falso garante uma vaga, e não há await entre o teste e aqui.
        await self._slots.acquire()
        self._per_ip[ip] += 1
        return True

    def leave(self, ip: str) -> None:
        self._per_ip[ip] -= 1
        if self._per_ip[ip] <= 0:
            del self._per_ip[ip]
        self._slots.release()


class ProtocolListener:
    def __init__(
        self,
        handler: SessionHandler,
        port: int,
        config: SensorConfig,
        sink: EventSink,
        gate: ConnectionGate,
        limiter: TokenBucketLimiter,
    ) -> None:
        self.handler = handler
        self.config = config
        self.sink = sink
        self.gate = gate
        self.limiter = limiter
        self._requested_port = port
        self._server: asyncio.Server | None = None

    @property
    def port(self) -> int:
        if self._server is None:
            raise RuntimeError("listener não iniciado")
        return self._server.sockets[0].getsockname()[1]

    async def start(self) -> None:
        self._server = await asyncio.start_server(
            self._accept, self.config.host, self._requested_port
        )
        log.info("%s em %s:%s", self.handler.protocol, self.config.host, self.port)

    async def stop(self) -> None:
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()

    async def _accept(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        peer = writer.get_extra_info("peername") or ("?", 0)
        session = SensorSession(
            self.handler.protocol,
            str(peer[0]),
            int(peer[1]),
            self.config,
            self.sink,
            self.limiter,
        )

        if not await self.gate.enter(session.ip):
            await session.emit(
                EventType.CONNECTION_OPEN,
                Category.RATE_LIMITED,
                Severity.LOW,
                {"reason": "connection_limit"},
            )
            await _close_writer(writer)
            return

        try:
            await session.emit(EventType.CONNECTION_OPEN, Category.CONNECTION, Severity.INFO)
            reason = await self._serve(session, reader, writer)
        finally:
            self.gate.leave(session.ip)
            await _close_writer(writer)

        await session.emit(
            EventType.CONNECTION_CLOSE,
            Category.CONNECTION,
            Severity.INFO,
            session.close_details(reason),
        )

    async def _serve(
        self, session: SensorSession, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> str:
        try:
            return await self.handler.serve(session, reader, writer)
        except asyncio.IncompleteReadError as err:
            if not err.partial:
                return "client_closed"
            session.bytes_in += len(err.partial)
            await session.emit(
                EventType.REQUEST,
                Category.MALFORMED,
                Severity.MEDIUM,
                {"error": "truncated", "raw_hex": raw_hex(err.partial)},
            )
            return "truncated"
        except TimeoutError:
            return "read_timeout"
        except (ConnectionResetError, BrokenPipeError):
            return "connection_reset"


async def _close_writer(writer: asyncio.StreamWriter) -> None:
    writer.close()
    with contextlib.suppress(OSError):
        await writer.wait_closed()
