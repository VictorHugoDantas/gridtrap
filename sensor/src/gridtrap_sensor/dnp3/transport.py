"""Função de transporte DNP3: um octeto (FIN, FIR, sequência de 6 bits) antes de cada pedaço
de fragmento de aplicação. Um fragmento pode ocupar vários quadros de enlace.
"""

from __future__ import annotations

from dataclasses import dataclass

from .link import MAX_USER_DATA

FIN = 0x80
FIR = 0x40
SEQUENCE_MODULO = 64
MAX_SEGMENT_PAYLOAD = MAX_USER_DATA - 1
# Tamanho máximo de fragmento de aplicação recomendado pela norma.
MAX_FRAGMENT_SIZE = 2048


class TransportError(Exception):
    pass


@dataclass(frozen=True)
class TransportSegment:
    fin: bool
    fir: bool
    seq: int
    payload: bytes


def parse_segment(user_data: bytes) -> TransportSegment:
    if not user_data:
        raise TransportError("segmento sem cabeçalho de transporte")
    header = user_data[0]
    return TransportSegment(
        fin=bool(header & FIN),
        fir=bool(header & FIR),
        seq=header & 0x3F,
        payload=user_data[1:],
    )


class TransportReassembler:
    def __init__(self) -> None:
        self._buffer: bytearray | None = None
        self._next_seq = 0

    def push(self, segment: TransportSegment) -> bytes | None:
        if segment.fir:
            self._buffer = bytearray()
        elif self._buffer is None or segment.seq != self._next_seq:
            self._buffer = None
            raise TransportError("segmento fora de sequência descartado")
        self._buffer += segment.payload
        self._next_seq = (segment.seq + 1) % SEQUENCE_MODULO
        if len(self._buffer) > MAX_FRAGMENT_SIZE:
            self._buffer = None
            raise TransportError(f"fragmento acima de {MAX_FRAGMENT_SIZE} bytes")
        if not segment.fin:
            return None
        fragment = bytes(self._buffer)
        self._buffer = None
        return fragment


def segment_fragment(fragment: bytes, first_seq: int) -> list[bytes]:
    chunks = [
        fragment[start : start + MAX_SEGMENT_PAYLOAD]
        for start in range(0, len(fragment), MAX_SEGMENT_PAYLOAD)
    ] or [b""]
    segments = []
    for number, chunk in enumerate(chunks):
        header = (first_seq + number) % SEQUENCE_MODULO
        if number == 0:
            header |= FIR
        if number == len(chunks) - 1:
            header |= FIN
        segments.append(bytes([header]) + chunk)
    return segments
