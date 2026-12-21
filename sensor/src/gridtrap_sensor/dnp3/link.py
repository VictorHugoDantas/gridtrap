"""Camada de enlace DNP3 (IEEE 1815, cláusula 9).

Quadro: 0x05 0x64, LEN, CTRL, destino (2, LE), origem (2, LE) e CRC dos 8 primeiros bytes.
LEN conta CTRL, endereços e dados do usuário, sem os CRCs; vai de 5 a 255. Os dados vêm em
blocos de até 16 bytes, cada um seguido do próprio CRC.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum

START = b"\x05\x64"
HEADER_SIZE = 10
BLOCK_SIZE = 16
CRC_SIZE = 2
MIN_LENGTH = 5
MAX_USER_DATA = 250

DIR_FROM_MASTER = 0x80
PRIMARY = 0x40
FUNCTION_MASK = 0x0F

# Destinos reservados para broadcast (IEEE 1815, 9.2.5.3): a estação processa e não responde.
BROADCAST_ADDRESSES = frozenset({0xFFFD, 0xFFFE, 0xFFFF})


class PrimaryFunction(IntEnum):
    RESET_LINK_STATES = 0
    TEST_LINK_STATES = 2
    CONFIRMED_USER_DATA = 3
    UNCONFIRMED_USER_DATA = 4
    REQUEST_LINK_STATUS = 9


class SecondaryFunction(IntEnum):
    ACK = 0
    NACK = 1
    LINK_STATUS = 11
    NOT_SUPPORTED = 15


class LinkError(Exception):
    pass


def _crc_table() -> tuple[int, ...]:
    # CRC-16/DNP: polinômio 0x3D65 refletido (0xA6BC), valor inicial 0, saída invertida.
    table = []
    for byte in range(256):
        crc = byte
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA6BC if crc & 1 else crc >> 1
        table.append(crc)
    return tuple(table)


_CRC_TABLE = _crc_table()


def dnp3_crc(data: bytes) -> int:
    crc = 0
    for byte in data:
        crc = (crc >> 8) ^ _CRC_TABLE[(crc ^ byte) & 0xFF]
    return ~crc & 0xFFFF


def _with_crc(block: bytes) -> bytes:
    return block + dnp3_crc(block).to_bytes(CRC_SIZE, "little")


@dataclass(frozen=True)
class LinkHeader:
    length: int
    control: int
    destination: int
    source: int

    @property
    def from_master(self) -> bool:
        return bool(self.control & DIR_FROM_MASTER)

    @property
    def primary(self) -> bool:
        return bool(self.control & PRIMARY)

    @property
    def function(self) -> int:
        return self.control & FUNCTION_MASK

    @property
    def user_data_size(self) -> int:
        return self.length - MIN_LENGTH

    @property
    def body_size(self) -> int:
        size = self.user_data_size
        blocks = -(-size // BLOCK_SIZE)
        return size + blocks * CRC_SIZE


def parse_link_header(data: bytes) -> LinkHeader:
    if len(data) != HEADER_SIZE:
        raise LinkError("cabeçalho de enlace incompleto")
    if data[:2] != START:
        raise LinkError(f"sincronismo {data[:2].hex()}, esperado 0564")
    if dnp3_crc(data[:8]) != int.from_bytes(data[8:10], "little"):
        raise LinkError("CRC do cabeçalho inválido")
    if data[2] < MIN_LENGTH:
        raise LinkError(f"LEN {data[2]} menor que {MIN_LENGTH}")
    return LinkHeader(
        length=data[2],
        control=data[3],
        destination=int.from_bytes(data[4:6], "little"),
        source=int.from_bytes(data[6:8], "little"),
    )


def extract_user_data(header: LinkHeader, body: bytes) -> bytes:
    if len(body) != header.body_size:
        raise LinkError("corpo do quadro com tamanho diferente do LEN")
    data = bytearray()
    position = 0
    remaining = header.user_data_size
    block_number = 0
    while remaining:
        size = min(BLOCK_SIZE, remaining)
        block = body[position : position + size]
        crc = int.from_bytes(body[position + size : position + size + CRC_SIZE], "little")
        if dnp3_crc(block) != crc:
            raise LinkError(f"CRC do bloco {block_number} inválido")
        data += block
        position += size + CRC_SIZE
        remaining -= size
        block_number += 1
    return bytes(data)


def build_frame(control: int, destination: int, source: int, user_data: bytes = b"") -> bytes:
    if len(user_data) > MAX_USER_DATA:
        raise ValueError(f"dados do usuário acima de {MAX_USER_DATA} bytes")
    frame = bytearray(
        _with_crc(
            START
            + bytes([MIN_LENGTH + len(user_data), control])
            + destination.to_bytes(2, "little")
            + source.to_bytes(2, "little")
        )
    )
    for start in range(0, len(user_data), BLOCK_SIZE):
        frame += _with_crc(user_data[start : start + BLOCK_SIZE])
    return bytes(frame)


def function_name(header: LinkHeader) -> str:
    enum = PrimaryFunction if header.primary else SecondaryFunction
    try:
        return enum(header.function).name
    except ValueError:
        return f"LINK_FUNCTION_{header.function}"
