"""Decodificação e montagem de ADUs Modbus/TCP.

Referências: Modbus Application Protocol Specification V1.1b3 e
Modbus Messaging on TCP/IP Implementation Guide V1.0b.

    | transaction id | protocol id | length | unit id | function code | dados    |
    |    2 bytes     |   2 bytes   | 2 bytes| 1 byte  |    1 byte     | 0-252 b  |
    |<------------------- MBAP (7 bytes) -------------->|<------- PDU -------->|
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field
from enum import IntEnum

MBAP_HEADER_SIZE = 7
MAX_PDU_SIZE = 253
# O campo length do MBAP conta o unit id mais o PDU inteiro.
MIN_LENGTH_FIELD = 2
MAX_LENGTH_FIELD = 1 + MAX_PDU_SIZE

# Limites da seção 6 da especificação. Derivam do PDU de 253 bytes.
MAX_READ_BITS = 2000
MAX_READ_REGISTERS = 125
MAX_WRITE_BITS = 1968
MAX_WRITE_REGISTERS = 123
MAX_READ_WRITE_REGISTERS = 121

COIL_ON = 0xFF00
COIL_OFF = 0x0000

MEI_READ_DEVICE_ID = 0x0E


class FunctionCode(IntEnum):
    READ_COILS = 0x01
    READ_DISCRETE_INPUTS = 0x02
    READ_HOLDING_REGISTERS = 0x03
    READ_INPUT_REGISTERS = 0x04
    WRITE_SINGLE_COIL = 0x05
    WRITE_SINGLE_REGISTER = 0x06
    WRITE_MULTIPLE_COILS = 0x0F
    WRITE_MULTIPLE_REGISTERS = 0x10
    REPORT_SERVER_ID = 0x11
    MASK_WRITE_REGISTER = 0x16
    READ_WRITE_MULTIPLE_REGISTERS = 0x17
    ENCAPSULATED_INTERFACE = 0x2B


READ_FUNCTIONS = frozenset(
    {
        FunctionCode.READ_COILS,
        FunctionCode.READ_DISCRETE_INPUTS,
        FunctionCode.READ_HOLDING_REGISTERS,
        FunctionCode.READ_INPUT_REGISTERS,
    }
)
WRITE_FUNCTIONS = frozenset(
    {
        FunctionCode.WRITE_SINGLE_COIL,
        FunctionCode.WRITE_SINGLE_REGISTER,
        FunctionCode.WRITE_MULTIPLE_COILS,
        FunctionCode.WRITE_MULTIPLE_REGISTERS,
        FunctionCode.MASK_WRITE_REGISTER,
        FunctionCode.READ_WRITE_MULTIPLE_REGISTERS,
    }
)
COIL_WRITE_FUNCTIONS = frozenset(
    {FunctionCode.WRITE_SINGLE_COIL, FunctionCode.WRITE_MULTIPLE_COILS}
)
IDENTIFICATION_FUNCTIONS = frozenset(
    {FunctionCode.REPORT_SERVER_ID, FunctionCode.ENCAPSULATED_INTERFACE}
)


def function_name(code: int) -> str:
    try:
        return FunctionCode(code).name.lower()
    except ValueError:
        return f"unknown_0x{code:02x}"


class ExceptionCode(IntEnum):
    ILLEGAL_FUNCTION = 0x01
    ILLEGAL_DATA_ADDRESS = 0x02
    ILLEGAL_DATA_VALUE = 0x03


class ProtocolError(Exception):
    """Quadro que não é Modbus/TCP. Não existe resposta possível; a sessão é encerrada."""


@dataclass
class Request:
    function_code: int
    address: int = 0
    quantity: int = 0
    values: tuple[int, ...] = ()
    extra: dict[str, int] = field(default_factory=dict)


class ModbusError(Exception):
    def __init__(self, code: ExceptionCode, detail: str = "", request: Request | None = None):
        super().__init__(detail or code.name)
        self.code = code
        self.detail = detail
        self.request = request


@dataclass(frozen=True)
class MBAPHeader:
    transaction_id: int
    protocol_id: int
    length: int
    unit_id: int

    @property
    def pdu_length(self) -> int:
        return self.length - 1


def parse_mbap(data: bytes) -> MBAPHeader:
    if len(data) != MBAP_HEADER_SIZE:
        raise ProtocolError(f"cabeçalho com {len(data)} bytes, esperado {MBAP_HEADER_SIZE}")
    transaction_id, protocol_id, length, unit_id = struct.unpack(">HHHB", data)
    if protocol_id != 0:
        raise ProtocolError(f"protocol id {protocol_id}")
    if not MIN_LENGTH_FIELD <= length <= MAX_LENGTH_FIELD:
        raise ProtocolError(f"campo length {length} fora de {MIN_LENGTH_FIELD}..{MAX_LENGTH_FIELD}")
    return MBAPHeader(transaction_id, protocol_id, length, unit_id)


def build_adu(header: MBAPHeader, pdu: bytes) -> bytes:
    return struct.pack(">HHHB", header.transaction_id, 0, len(pdu) + 1, header.unit_id) + pdu


def exception_pdu(function_code: int, code: ExceptionCode) -> bytes:
    return bytes([(function_code | 0x80) & 0xFF, code])


def pack_bits(bits: list[bool]) -> bytes:
    # Coils trafegam 8 por byte, o primeiro endereço no bit menos significativo.
    out = bytearray((len(bits) + 7) // 8)
    for i, bit in enumerate(bits):
        if bit:
            out[i // 8] |= 1 << (i % 8)
    return bytes(out)


def unpack_bits(data: bytes, count: int) -> list[bool]:
    return [bool(data[i // 8] >> (i % 8) & 1) for i in range(count)]


def decode_request(pdu: bytes) -> Request:
    function_code = pdu[0]
    data = pdu[1:]
    decoder = _DECODERS.get(function_code)
    if decoder is None:
        raise ModbusError(
            ExceptionCode.ILLEGAL_FUNCTION,
            f"função 0x{function_code:02x} não suportada",
            Request(function_code),
        )
    return decoder(function_code, data)


def _require_size(function_code: int, data: bytes, size: int) -> None:
    if len(data) != size:
        raise ModbusError(
            ExceptionCode.ILLEGAL_DATA_VALUE,
            f"esperados {size} bytes de dados, recebidos {len(data)}",
            Request(function_code),
        )


def _require_min_size(function_code: int, data: bytes, size: int) -> None:
    if len(data) < size:
        raise ModbusError(
            ExceptionCode.ILLEGAL_DATA_VALUE,
            f"esperados ao menos {size} bytes de dados, recebidos {len(data)}",
            Request(function_code),
        )


def _decode_read(function_code: int, data: bytes) -> Request:
    _require_size(function_code, data, 4)
    address, quantity = struct.unpack(">HH", data)
    request = Request(function_code, address=address, quantity=quantity)
    is_bits = function_code in (FunctionCode.READ_COILS, FunctionCode.READ_DISCRETE_INPUTS)
    limit = MAX_READ_BITS if is_bits else MAX_READ_REGISTERS
    if not 1 <= quantity <= limit:
        raise ModbusError(ExceptionCode.ILLEGAL_DATA_VALUE, f"quantidade {quantity}", request)
    return request


def _decode_write_single_coil(function_code: int, data: bytes) -> Request:
    _require_size(function_code, data, 4)
    address, raw = struct.unpack(">HH", data)
    request = Request(function_code, address=address, quantity=1, values=(raw,))
    if raw not in (COIL_ON, COIL_OFF):
        raise ModbusError(ExceptionCode.ILLEGAL_DATA_VALUE, f"valor de coil 0x{raw:04x}", request)
    request.values = (int(raw == COIL_ON),)
    return request


def _decode_write_single_register(function_code: int, data: bytes) -> Request:
    _require_size(function_code, data, 4)
    address, value = struct.unpack(">HH", data)
    return Request(function_code, address=address, quantity=1, values=(value,))


def _decode_write_multiple(function_code: int, data: bytes) -> Request:
    _require_min_size(function_code, data, 5)
    address, quantity, byte_count = struct.unpack_from(">HHB", data)
    payload = data[5:]
    request = Request(function_code, address=address, quantity=quantity)
    is_coils = function_code == FunctionCode.WRITE_MULTIPLE_COILS
    limit = MAX_WRITE_BITS if is_coils else MAX_WRITE_REGISTERS
    expected_bytes = (quantity + 7) // 8 if is_coils else quantity * 2
    if not 1 <= quantity <= limit or byte_count != expected_bytes or len(payload) != byte_count:
        raise ModbusError(
            ExceptionCode.ILLEGAL_DATA_VALUE,
            f"quantidade {quantity}, byte count {byte_count}, payload {len(payload)}",
            request,
        )
    if is_coils:
        request.values = tuple(int(b) for b in unpack_bits(payload, quantity))
    else:
        request.values = struct.unpack(f">{quantity}H", payload)
    return request


def _decode_mask_write(function_code: int, data: bytes) -> Request:
    _require_size(function_code, data, 6)
    address, and_mask, or_mask = struct.unpack(">HHH", data)
    return Request(
        function_code,
        address=address,
        quantity=1,
        extra={"and_mask": and_mask, "or_mask": or_mask},
    )


def _decode_read_write_multiple(function_code: int, data: bytes) -> Request:
    _require_min_size(function_code, data, 9)
    read_address, read_quantity, write_address, write_quantity, byte_count = struct.unpack_from(
        ">HHHHB", data
    )
    payload = data[9:]
    request = Request(
        function_code,
        address=read_address,
        quantity=read_quantity,
        extra={"write_address": write_address, "write_quantity": write_quantity},
    )
    if (
        not 1 <= read_quantity <= MAX_READ_REGISTERS
        or not 1 <= write_quantity <= MAX_READ_WRITE_REGISTERS
        or byte_count != write_quantity * 2
        or len(payload) != byte_count
    ):
        raise ModbusError(
            ExceptionCode.ILLEGAL_DATA_VALUE,
            f"leitura {read_quantity}, escrita {write_quantity}, byte count {byte_count}",
            request,
        )
    request.values = struct.unpack(f">{write_quantity}H", payload)
    return request


def _decode_report_server_id(function_code: int, data: bytes) -> Request:
    _require_size(function_code, data, 0)
    return Request(function_code)


def _decode_encapsulated(function_code: int, data: bytes) -> Request:
    if not data or data[0] != MEI_READ_DEVICE_ID:
        # MEI 0x0D (CANopen General Reference) não existe em RTU de subestação.
        raise ModbusError(
            ExceptionCode.ILLEGAL_FUNCTION, "tipo MEI não suportado", Request(function_code)
        )
    _require_size(function_code, data, 3)
    _, read_code, object_id = data
    request = Request(
        function_code, extra={"read_device_id_code": read_code, "object_id": object_id}
    )
    if read_code not in (1, 2, 3, 4):
        raise ModbusError(ExceptionCode.ILLEGAL_DATA_VALUE, f"read code {read_code}", request)
    return request


_DECODERS = {
    FunctionCode.READ_COILS: _decode_read,
    FunctionCode.READ_DISCRETE_INPUTS: _decode_read,
    FunctionCode.READ_HOLDING_REGISTERS: _decode_read,
    FunctionCode.READ_INPUT_REGISTERS: _decode_read,
    FunctionCode.WRITE_SINGLE_COIL: _decode_write_single_coil,
    FunctionCode.WRITE_SINGLE_REGISTER: _decode_write_single_register,
    FunctionCode.WRITE_MULTIPLE_COILS: _decode_write_multiple,
    FunctionCode.WRITE_MULTIPLE_REGISTERS: _decode_write_multiple,
    FunctionCode.REPORT_SERVER_ID: _decode_report_server_id,
    FunctionCode.MASK_WRITE_REGISTER: _decode_mask_write,
    FunctionCode.READ_WRITE_MULTIPLE_REGISTERS: _decode_read_write_multiple,
    FunctionCode.ENCAPSULATED_INTERFACE: _decode_encapsulated,
}
