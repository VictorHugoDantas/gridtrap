from __future__ import annotations

import asyncio

from ..events import EventType, Protocol
from ..session import SensorSession
from ..substation import SubstationDatastore
from .classification import classify, transaction_details
from .handler import process_pdu
from .protocol import MBAP_HEADER_SIZE, ProtocolError, build_adu, parse_mbap


class ModbusSessionHandler:
    protocol = Protocol.MODBUS

    def __init__(self, datastore: SubstationDatastore) -> None:
        self.datastore = datastore

    async def serve(
        self, session: SensorSession, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> str:
        while not session.exhausted:
            header_bytes = await session.read_exactly(reader, MBAP_HEADER_SIZE)
            try:
                header = parse_mbap(header_bytes)
            except ProtocolError as err:
                await session.record_unrecognized(reader, header_bytes, str(err))
                return "malformed"

            # length já validado em parse_mbap: no máximo 253 bytes de PDU.
            pdu = await session.read_exactly(reader, header.pdu_length)
            if not await session.admit_request():
                return "rate_limited"

            tx = process_pdu(pdu, self.datastore)
            writer.write(build_adu(header, tx.response_pdu))
            await writer.drain()

            category, severity = classify(tx)
            await session.emit(
                EventType.REQUEST,
                category,
                severity,
                transaction_details(tx, header.unit_id, header_bytes + pdu),
            )
        return "max_requests"
