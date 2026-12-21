"""Camada de aplicação DNP3: leitura de requisições e montagem de respostas.

Requisição: controle de aplicação (FIR, FIN, CON, UNS, sequência de 4 bits), código de função
e cabeçalhos de objeto. Cada cabeçalho tem grupo, variação e qualificador; o qualificador
diz como vem a faixa (início/fim, contagem ou todos) e se cada objeto traz índice como prefixo.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from enum import IntEnum, IntFlag

APP_FIR = 0x80
APP_FIN = 0x40
APP_CON = 0x20
APP_UNS = 0x10
APP_SEQ_MASK = 0x0F


class AppFunction(IntEnum):
    CONFIRM = 0x00
    READ = 0x01
    WRITE = 0x02
    SELECT = 0x03
    OPERATE = 0x04
    DIRECT_OPERATE = 0x05
    DIRECT_OPERATE_NR = 0x06
    IMMED_FREEZE = 0x07
    IMMED_FREEZE_NR = 0x08
    FREEZE_CLEAR = 0x09
    FREEZE_CLEAR_NR = 0x0A
    FREEZE_AT_TIME = 0x0B
    FREEZE_AT_TIME_NR = 0x0C
    COLD_RESTART = 0x0D
    WARM_RESTART = 0x0E
    INITIALIZE_DATA = 0x0F
    INITIALIZE_APPLICATION = 0x10
    START_APPLICATION = 0x11
    STOP_APPLICATION = 0x12
    SAVE_CONFIGURATION = 0x13
    ENABLE_UNSOLICITED = 0x14
    DISABLE_UNSOLICITED = 0x15
    ASSIGN_CLASS = 0x16
    DELAY_MEASURE = 0x17
    RECORD_CURRENT_TIME = 0x18
    OPEN_FILE = 0x19
    CLOSE_FILE = 0x1A
    DELETE_FILE = 0x1B
    GET_FILE_INFO = 0x1C
    AUTHENTICATE_FILE = 0x1D
    ABORT_FILE = 0x1E
    ACTIVATE_CONFIG = 0x1F
    AUTHENTICATE_REQ = 0x20
    AUTH_REQ_NO_ACK = 0x21
    RESPONSE = 0x81
    UNSOLICITED_RESPONSE = 0x82
    AUTHENTICATE_RESP = 0x83


class Iin1(IntFlag):
    BROADCAST = 0x01
    CLASS_1_EVENTS = 0x02
    CLASS_2_EVENTS = 0x04
    CLASS_3_EVENTS = 0x08
    NEED_TIME = 0x10
    LOCAL_CONTROL = 0x20
    DEVICE_TROUBLE = 0x40
    DEVICE_RESTART = 0x80


class Iin2(IntFlag):
    NO_FUNC_CODE_SUPPORT = 0x01
    OBJECT_UNKNOWN = 0x02
    PARAMETER_ERROR = 0x04
    EVENT_BUFFER_OVERFLOW = 0x08
    ALREADY_EXECUTING = 0x10
    CONFIG_CORRUPT = 0x20


class Qualifier(IntEnum):
    START_STOP_8 = 0x00
    START_STOP_16 = 0x01
    ALL = 0x06
    COUNT_8 = 0x07
    COUNT_16 = 0x08
    INDEX_8_COUNT_8 = 0x17
    INDEX_16_COUNT_16 = 0x28


FUNCTIONS_WITH_DATA = frozenset(
    {
        AppFunction.WRITE,
        AppFunction.SELECT,
        AppFunction.OPERATE,
        AppFunction.DIRECT_OPERATE,
        AppFunction.DIRECT_OPERATE_NR,
    }
)

# Tamanho de cada objeto que pode vir com dados numa requisição (grupo, variação).
REQUEST_OBJECT_SIZE = {
    (12, 1): 11,  # CROB: código, contagem, on-time, off-time, status
    (41, 1): 5,  # saída analógica int32 + status
    (41, 2): 3,  # saída analógica int16 + status
    (41, 3): 5,  # saída analógica float32 + status
    (50, 1): 6,  # tempo absoluto, ms desde 1970
}
PACKED_BITS_OBJECTS = frozenset({(80, 1)})


class AppError(Exception):
    def __init__(self, message: str, iin: Iin2) -> None:
        super().__init__(message)
        self.iin = iin


@dataclass(frozen=True)
class ObjectHeader:
    group: int
    variation: int
    qualifier: int
    start: int | None = None
    stop: int | None = None
    count: int | None = None
    items: tuple[tuple[int, bytes], ...] = ()
    raw: bytes = b""

    @property
    def label(self) -> str:
        return f"g{self.group}v{self.variation}"

    def indices(self, available: int) -> range:
        """Índices pedidos por um cabeçalho de leitura, limitados aos pontos existentes."""
        if self.qualifier == Qualifier.ALL:
            return range(available)
        if self.start is not None and self.stop is not None:
            if self.stop >= available:
                raise AppError(f"{self.label} índice {self.stop} inexistente", Iin2.PARAMETER_ERROR)
            return range(self.start, self.stop + 1)
        if self.count is not None:
            return range(min(self.count, available))
        raise AppError(f"{self.label} sem faixa de leitura", Iin2.PARAMETER_ERROR)


@dataclass(frozen=True)
class AppRequest:
    control: int
    function: int
    headers: tuple[ObjectHeader, ...]

    @property
    def seq(self) -> int:
        return self.control & APP_SEQ_MASK

    @property
    def single_fragment(self) -> bool:
        return bool(self.control & APP_FIR) and bool(self.control & APP_FIN)

    @property
    def function_name(self) -> str:
        return function_name(self.function)


def function_name(code: int) -> str:
    try:
        return AppFunction(code).name
    except ValueError:
        return f"FUNCTION_{code:#04x}"


class _Cursor:
    def __init__(self, data: bytes, position: int) -> None:
        self.data = data
        self.position = position

    def take(self, size: int, what: str) -> bytes:
        if self.position + size > len(self.data):
            raise AppError(f"{what} incompleto", Iin2.PARAMETER_ERROR)
        chunk = self.data[self.position : self.position + size]
        self.position += size
        return chunk

    def number(self, size: int, what: str) -> int:
        return int.from_bytes(self.take(size, what), "little")


def parse_request(fragment: bytes) -> AppRequest:
    if len(fragment) < 2:
        raise AppError("fragmento sem controle e função", Iin2.PARAMETER_ERROR)
    control, function = fragment[0], fragment[1]
    cursor = _Cursor(fragment, 2)
    headers = []
    while cursor.position < len(fragment):
        headers.append(_parse_header(cursor, function))
    return AppRequest(control, function, tuple(headers))


def _parse_header(cursor: _Cursor, function: int) -> ObjectHeader:
    begin = cursor.position
    group, variation, qualifier = cursor.take(3, "cabeçalho de objeto")
    label = f"g{group}v{variation}"
    with_data = function in FUNCTIONS_WITH_DATA

    if qualifier in (Qualifier.START_STOP_8, Qualifier.START_STOP_16):
        size = 1 if qualifier == Qualifier.START_STOP_8 else 2
        start = cursor.number(size, "início da faixa")
        stop = cursor.number(size, "fim da faixa")
        if stop < start:
            raise AppError(f"{label} com faixa invertida", Iin2.PARAMETER_ERROR)
        items: tuple[tuple[int, bytes], ...] = ()
        if with_data:
            items = _range_data(cursor, group, variation, start, stop)
        return ObjectHeader(
            group,
            variation,
            qualifier,
            start,
            stop,
            items=items,
            raw=cursor.data[begin : cursor.position],
        )

    if qualifier == Qualifier.ALL:
        return ObjectHeader(group, variation, qualifier, raw=cursor.data[begin : cursor.position])

    if qualifier in (Qualifier.COUNT_8, Qualifier.COUNT_16):
        count = cursor.number(1 if qualifier == Qualifier.COUNT_8 else 2, "contagem")
        items = ()
        if with_data:
            items = _range_data(cursor, group, variation, 0, count - 1) if count else ()
        return ObjectHeader(
            group,
            variation,
            qualifier,
            count=count,
            items=items,
            raw=cursor.data[begin : cursor.position],
        )

    if qualifier in (Qualifier.INDEX_8_COUNT_8, Qualifier.INDEX_16_COUNT_16):
        width = 1 if qualifier == Qualifier.INDEX_8_COUNT_8 else 2
        count = cursor.number(width, "contagem")
        size = _object_size(group, variation)
        indexed = tuple(
            (cursor.number(width, "índice"), cursor.take(size, label)) for _ in range(count)
        )
        return ObjectHeader(
            group,
            variation,
            qualifier,
            count=count,
            items=indexed,
            raw=cursor.data[begin : cursor.position],
        )

    raise AppError(
        f"{label} com qualificador 0x{qualifier:02x} não suportado", Iin2.PARAMETER_ERROR
    )


def _object_size(group: int, variation: int) -> int:
    size = REQUEST_OBJECT_SIZE.get((group, variation))
    if size is None:
        raise AppError(f"g{group}v{variation} desconhecido nesta função", Iin2.OBJECT_UNKNOWN)
    return size


def _range_data(
    cursor: _Cursor, group: int, variation: int, start: int, stop: int
) -> tuple[tuple[int, bytes], ...]:
    count = stop - start + 1
    if (group, variation) in PACKED_BITS_OBJECTS:
        packed = cursor.take(-(-count // 8), f"g{group}v{variation}")
        return tuple((start + n, bytes([(packed[n // 8] >> (n % 8)) & 1])) for n in range(count))
    size = _object_size(group, variation)
    return tuple((start + n, cursor.take(size, f"g{group}v{variation}")) for n in range(count))


def build_response(
    seq: int,
    iin1: Iin1,
    iin2: Iin2,
    objects: bytes = b"",
    function: AppFunction = AppFunction.RESPONSE,
) -> bytes:
    control = APP_FIR | APP_FIN | (seq & APP_SEQ_MASK)
    return bytes([control, function, int(iin1), int(iin2)]) + objects


def range_header(group: int, variation: int, start: int, stop: int) -> bytes:
    return bytes([group, variation, Qualifier.START_STOP_8, start, stop])


def count_header(group: int, variation: int, count: int) -> bytes:
    return bytes([group, variation, Qualifier.COUNT_8, count])


FLAG_ONLINE = 0x01
FLAG_OVER_RANGE = 0x20
FLAG_STATE = 0x80


def binary_with_flags(states: list[bool]) -> bytes:
    return bytes(FLAG_ONLINE | (FLAG_STATE if state else 0) for state in states)


def packed_bits(states: list[bool]) -> bytes:
    packed = bytearray(-(-len(states) // 8))
    for index, state in enumerate(states):
        if state:
            packed[index // 8] |= 1 << (index % 8)
    return bytes(packed)


# Formato de cada variação de entrada analógica (g30) e status de saída analógica (g40):
# (struct, tem octeto de flags).
ANALOG_ENCODINGS = {
    (30, 1): ("i", True),
    (30, 2): ("h", True),
    (30, 3): ("i", False),
    (30, 4): ("h", False),
    (30, 5): ("f", True),
    (40, 1): ("i", True),
    (40, 2): ("h", True),
    (40, 3): ("f", True),
}


def analog_value(value: float, group: int, variation: int) -> bytes:
    """Codifica uma medição. Fora da faixa inteira, satura e marca OVER_RANGE."""
    fmt, flagged = ANALOG_ENCODINGS[(group, variation)]
    flag = FLAG_ONLINE
    if fmt == "f":
        packed = struct.pack("<f", value)
    else:
        bits = 32 if fmt == "i" else 16
        low, high = -(1 << (bits - 1)), (1 << (bits - 1)) - 1
        integer = round(value)
        if not low <= integer <= high:
            integer = max(low, min(high, integer))
            flag |= FLAG_OVER_RANGE
        packed = struct.pack(f"<{fmt}", integer)
    return (bytes([flag]) if flagged else b"") + packed
