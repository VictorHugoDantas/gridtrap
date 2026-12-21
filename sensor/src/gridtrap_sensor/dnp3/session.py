from __future__ import annotations

import asyncio
from typing import Any

from ..events import Category, EventType, Protocol, Severity, raw_hex
from ..session import SensorSession
from .link import (
    BROADCAST_ADDRESSES,
    HEADER_SIZE,
    START,
    LinkError,
    LinkHeader,
    PrimaryFunction,
    SecondaryFunction,
    build_frame,
    extract_user_data,
    function_name,
    parse_link_header,
)
from .outstation import DNP3Outstation, SelectState
from .transport import TransportError, TransportReassembler, parse_segment, segment_fragment

OUTSTATION_USER_DATA = 0x44  # DIR=0, PRM=1, função 4 (dados sem confirmação)


class DNP3SessionHandler:
    """Enlace e transporte DNP3 de uma conexão; a aplicação fica com o DNP3Outstation.

    Quadro com CRC de bloco inválido é descartado sem resposta, como manda a norma, e a
    leitura continua sincronizada porque o LEN do cabeçalho já foi validado pelo próprio CRC.
    """

    protocol = Protocol.DNP3

    def __init__(self, outstation: DNP3Outstation) -> None:
        self.outstation = outstation

    async def serve(
        self, session: SensorSession, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> str:
        reassembler = TransportReassembler()
        select = SelectState()
        transport_seq = 0

        while not session.exhausted:
            head = await session.read_exactly(reader, HEADER_SIZE)
            if head[:2] != START:
                await session.record_unrecognized(reader, head, "sem sincronismo 0x05 0x64")
                return "malformed"
            try:
                header = parse_link_header(head)
            except LinkError as err:
                await _emit(session, Category.MALFORMED, Severity.MEDIUM, head, {"error": str(err)})
                return "malformed"

            body = await session.read_exactly(reader, header.body_size)
            if not await session.admit_request():
                return "rate_limited"
            raw = head + body
            link = _link_details(header)

            try:
                user_data = extract_user_data(header, body)
            except LinkError as err:
                await _emit(
                    session, Category.MALFORMED, Severity.MEDIUM, raw, link | {"error": str(err)}
                )
                continue

            if not (header.from_master and header.primary):
                await _emit(session, Category.INVALID_FUNCTION, Severity.MEDIUM, raw, link)
                continue

            broadcast = header.destination in BROADCAST_ADDRESSES
            if header.destination != self.outstation.address and not broadcast:
                # Mestre procurando o endereço da estação: a estação real fica em silêncio.
                link["error"] = "address_mismatch"
                await _emit(session, Category.FINGERPRINT, Severity.MEDIUM, raw, link)
                continue

            function = header.function
            if function in (
                PrimaryFunction.REQUEST_LINK_STATUS,
                PrimaryFunction.RESET_LINK_STATES,
                PrimaryFunction.TEST_LINK_STATES,
            ):
                reply = (
                    SecondaryFunction.LINK_STATUS
                    if function == PrimaryFunction.REQUEST_LINK_STATUS
                    else SecondaryFunction.ACK
                )
                if not broadcast:
                    await _send(writer, self._secondary(header, reply))
                await _emit(session, Category.CONNECTION, Severity.INFO, raw, link)
                continue
            if function not in (
                PrimaryFunction.CONFIRMED_USER_DATA,
                PrimaryFunction.UNCONFIRMED_USER_DATA,
            ):
                if not broadcast:
                    await _send(writer, self._secondary(header, SecondaryFunction.NOT_SUPPORTED))
                await _emit(session, Category.INVALID_FUNCTION, Severity.MEDIUM, raw, link)
                continue
            if function == PrimaryFunction.CONFIRMED_USER_DATA and not broadcast:
                await _send(writer, self._secondary(header, SecondaryFunction.ACK))

            try:
                fragment = reassembler.push(parse_segment(user_data))
            except TransportError as err:
                await _emit(
                    session, Category.MALFORMED, Severity.MEDIUM, raw, link | {"error": str(err)}
                )
                continue
            if fragment is None:
                continue

            result = self.outstation.handle(fragment, select)
            await _emit(session, result.category, result.severity, raw, link | result.details)
            if result.response is not None and not broadcast:
                frames = b""
                for segment in segment_fragment(result.response, transport_seq):
                    frames += build_frame(
                        OUTSTATION_USER_DATA, header.source, self.outstation.address, segment
                    )
                    transport_seq = (transport_seq + 1) % 64
                await _send(writer, frames)
            if result.restart:
                return "device_restart"
        return "max_requests"

    def _secondary(self, request: LinkHeader, function: SecondaryFunction) -> bytes:
        return build_frame(function, request.source, self.outstation.address)


def _link_details(header: LinkHeader) -> dict[str, Any]:
    return {
        "link_function": function_name(header),
        "destination": header.destination,
        "source": header.source,
    }


async def _emit(
    session: SensorSession,
    category: Category,
    severity: Severity,
    raw: bytes,
    details: dict[str, Any],
) -> None:
    details.setdefault("function_name", details.get("link_function"))
    details["raw_hex"] = raw_hex(raw)
    await session.emit(EventType.REQUEST, category, severity, details)


async def _send(writer: asyncio.StreamWriter, data: bytes) -> None:
    writer.write(data)
    await writer.drain()
