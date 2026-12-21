from __future__ import annotations

import asyncio
from typing import Any

from ..events import Category, EventType, Protocol, Severity, raw_hex
from ..session import SensorSession
from .apci import (
    HEADER_SIZE,
    ApciError,
    ApciWindow,
    FrameFormat,
    UFunction,
    build_u_frame,
    parse_apdu,
    parse_length,
)
from .asdu import AsduError, Cause, parse_asdu, type_name
from .station import ControlledStation

# Fila de saída por conexão. Um cliente que pede dados sem nunca confirmar enche a janela k;
# passado este limite a conexão é encerrada, como faria o t1 de uma estação real.
MAX_QUEUED_ASDUS = 64

U_REPLIES = {
    UFunction.STARTDT_ACT: UFunction.STARTDT_CON,
    UFunction.STOPDT_ACT: UFunction.STOPDT_CON,
    UFunction.TESTFR_ACT: UFunction.TESTFR_CON,
}


class IEC104SessionHandler:
    """Máquina de estados APCI de uma conexão: STOPPED até STARTDT act, STARTED depois.

    Em STOPPED só quadros U são aceitos. Quadro I antes do STARTDT encerra a conexão, como
    faz a lib60870, e é um bom indício de cliente que não segue a norma.
    """

    protocol = Protocol.IEC104

    def __init__(self, station: ControlledStation, cyclic_period: float, tick: float = 1.0):
        self.station = station
        self.cyclic_period = cyclic_period
        self.tick = min(tick, cyclic_period)

    async def serve(
        self, session: SensorSession, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> str:
        loop = asyncio.get_running_loop()
        window = ApciWindow(clock=loop.time)
        started = False
        reported_breaker = self.station.breaker_closed
        last_rx = loop.time()
        next_cyclic = last_rx + self.cyclic_period

        while not session.exhausted:
            try:
                header = await session.read_exactly(reader, HEADER_SIZE, limit=self.tick)
            except TimeoutError:
                now = loop.time()
                if now - last_rx >= session.config.read_timeout:
                    return "read_timeout"
                if window.ack_overdue():
                    return "t1_timeout"
                if started:
                    if self.station.breaker_closed != reported_breaker:
                        window.enqueue(self.station.breaker_report(Cause.SPONTANEOUS))
                        reported_breaker = self.station.breaker_closed
                    if now >= next_cyclic:
                        window.enqueue(self.station.measurements(Cause.PERIODIC))
                        next_cyclic = now + self.cyclic_period
                await _send(writer, window.take_frames() + window.take_ack(force=True))
                continue

            last_rx = loop.time()
            try:
                length = parse_length(header)
            except ApciError as err:
                await session.record_unrecognized(reader, header, str(err))
                return "malformed"
            body = await session.read_exactly(reader, length)
            if not await session.admit_request():
                return "rate_limited"
            raw = header + body

            try:
                apdu = parse_apdu(body)
            except ApciError as err:
                await _malformed(session, raw, str(err))
                return "malformed"

            if apdu.u_function is not None:
                reply = U_REPLIES.get(apdu.u_function)
                if apdu.u_function is UFunction.STARTDT_ACT:
                    started = True
                    reported_breaker = self.station.breaker_closed
                    next_cyclic = loop.time() + self.cyclic_period
                elif apdu.u_function is UFunction.STOPDT_ACT:
                    started = False
                    window.discard_queue()
                if reply is not None:
                    await _send(writer, build_u_frame(reply))
                category, severity = (
                    (Category.CONNECTION, Severity.INFO)
                    if reply is not None
                    else (Category.INVALID_FUNCTION, Severity.MEDIUM)
                )
                await session.emit(
                    EventType.REQUEST,
                    category,
                    severity,
                    {"frame": "U", "function_name": apdu.u_function.name, "raw_hex": raw_hex(raw)},
                )
                continue

            if not window.acknowledge(apdu.recv_seq):
                await _malformed(session, raw, f"N(R)={apdu.recv_seq} confirma quadro não enviado")
                return "invalid_ack"
            if apdu.format is FrameFormat.S:
                await _send(writer, window.take_frames())
                continue

            if not started:
                await _malformed(session, raw, "quadro I antes do STARTDT", _peek_asdu(apdu.asdu))
                return "i_frame_before_startdt"
            if not window.receive(apdu.send_seq):
                await _malformed(
                    session,
                    raw,
                    f"N(S)={apdu.send_seq}, esperado {window.recv_seq}",
                    _peek_asdu(apdu.asdu),
                )
                return "sequence_error"

            try:
                result = self.station.handle(parse_asdu(apdu.asdu))
            except AsduError as err:
                await _malformed(session, raw, str(err), _peek_asdu(apdu.asdu))
            else:
                for asdu in result.asdus:
                    window.enqueue(asdu)
                if result.breaker_reported:
                    reported_breaker = self.station.breaker_closed
                result.details["frame"] = "I"
                result.details["raw_hex"] = raw_hex(raw)
                await session.emit(
                    EventType.REQUEST, result.category, result.severity, result.details
                )
            if window.queued > MAX_QUEUED_ASDUS:
                return "send_window_stalled"
            await _send(writer, window.take_frames() + window.take_ack())
        return "max_requests"


def _peek_asdu(data: bytes) -> dict[str, Any]:
    if not data:
        return {}
    return {"type_id": data[0], "function_name": type_name(data[0])}


async def _malformed(
    session: SensorSession, raw: bytes, error: str, extra: dict[str, Any] | None = None
) -> None:
    details = {**(extra or {}), "error": error, "raw_hex": raw_hex(raw)}
    await session.emit(EventType.REQUEST, Category.MALFORMED, Severity.MEDIUM, details)


async def _send(writer: asyncio.StreamWriter, data: bytes) -> None:
    if data:
        writer.write(data)
        await writer.drain()
