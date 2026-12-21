"""ASDU do IEC 60870-5-104 com os parâmetros fixos da norma: causa de transmissão com 2
octetos (causa + originador), endereço comum com 2 e endereço de objeto (IOA) com 3.

Cabeçalho: tipo (1), VSQ (1: bit 7 = SQ, bits 0-6 = número de objetos), causa (1: bit 7 =
teste, bit 6 = negativo, bits 0-5 = causa), originador (1), endereço comum (2, little-endian).
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from datetime import datetime
from enum import IntEnum

ASDU_HEADER_SIZE = 6
IOA_SIZE = 3
CP56_SIZE = 7
BROADCAST_COMMON_ADDRESS = 0xFFFF


class TypeId(IntEnum):
    M_SP_NA_1 = 1
    M_DP_NA_1 = 3
    M_ME_NC_1 = 13
    M_SP_TB_1 = 30
    M_DP_TB_1 = 31
    C_SC_NA_1 = 45
    C_DC_NA_1 = 46
    C_RC_NA_1 = 47
    C_SE_NA_1 = 48
    C_SE_NB_1 = 49
    C_SE_NC_1 = 50
    C_BO_NA_1 = 51
    C_SC_TA_1 = 58
    C_DC_TA_1 = 59
    C_RC_TA_1 = 60
    C_SE_TA_1 = 61
    C_SE_TB_1 = 62
    C_SE_TC_1 = 63
    C_BO_TA_1 = 64
    C_IC_NA_1 = 100
    C_CI_NA_1 = 101
    C_RD_NA_1 = 102
    C_CS_NA_1 = 103
    C_RP_NA_1 = 105
    C_TS_TA_1 = 107


class Cause(IntEnum):
    PERIODIC = 1
    BACKGROUND = 2
    SPONTANEOUS = 3
    INITIALIZED = 4
    REQUEST = 5
    ACTIVATION = 6
    ACTIVATION_CON = 7
    DEACTIVATION = 8
    DEACTIVATION_CON = 9
    ACTIVATION_TERMINATION = 10
    RETURN_INFO_REMOTE = 11
    RETURN_INFO_LOCAL = 12
    INTERROGATED_BY_STATION = 20
    UNKNOWN_TYPE = 44
    UNKNOWN_CAUSE = 45
    UNKNOWN_COMMON_ADDRESS = 46
    UNKNOWN_IOA = 47


# Tamanho do elemento de informação de cada tipo de comando, sem o IOA.
COMMAND_ELEMENT_SIZE = {
    TypeId.C_SC_NA_1: 1,
    TypeId.C_DC_NA_1: 1,
    TypeId.C_RC_NA_1: 1,
    TypeId.C_SE_NA_1: 3,
    TypeId.C_SE_NB_1: 3,
    TypeId.C_SE_NC_1: 5,
    TypeId.C_BO_NA_1: 4,
    TypeId.C_SC_TA_1: 1 + CP56_SIZE,
    TypeId.C_DC_TA_1: 1 + CP56_SIZE,
    TypeId.C_RC_TA_1: 1 + CP56_SIZE,
    TypeId.C_SE_TA_1: 3 + CP56_SIZE,
    TypeId.C_SE_TB_1: 3 + CP56_SIZE,
    TypeId.C_SE_TC_1: 5 + CP56_SIZE,
    TypeId.C_BO_TA_1: 4 + CP56_SIZE,
    TypeId.C_IC_NA_1: 1,
    TypeId.C_CI_NA_1: 1,
    TypeId.C_RD_NA_1: 0,
    TypeId.C_CS_NA_1: CP56_SIZE,
    TypeId.C_RP_NA_1: 1,
    TypeId.C_TS_TA_1: 2 + CP56_SIZE,
}


class AsduError(Exception):
    pass


@dataclass(frozen=True)
class Asdu:
    type_id: int
    sequence: bool
    count: int
    cause: int
    negative: bool
    test: bool
    originator: int
    common_address: int
    objects: bytes

    def single_object(self) -> tuple[int, bytes]:
        """IOA e elemento de um comando. Comandos levam sempre um único objeto (VSQ = 1)."""
        size = COMMAND_ELEMENT_SIZE.get(self.type_id)
        if size is None:
            raise AsduError(f"tipo {self.type_id} não é comando")
        if self.sequence or self.count != 1:
            raise AsduError(f"comando com VSQ inválido (SQ={int(self.sequence)}, n={self.count})")
        if len(self.objects) != IOA_SIZE + size:
            raise AsduError(
                f"comando tipo {self.type_id} com {len(self.objects)} bytes de objeto, "
                f"esperado {IOA_SIZE + size}"
            )
        return int.from_bytes(self.objects[:IOA_SIZE], "little"), self.objects[IOA_SIZE:]


def parse_asdu(data: bytes) -> Asdu:
    if len(data) < ASDU_HEADER_SIZE:
        raise AsduError(f"ASDU com {len(data)} bytes, mínimo {ASDU_HEADER_SIZE}")
    type_id, vsq, cot, originator = data[:4]
    count = vsq & 0x7F
    if count == 0:
        raise AsduError("ASDU sem objetos (VSQ = 0)")
    return Asdu(
        type_id=type_id,
        sequence=bool(vsq & 0x80),
        count=count,
        cause=cot & 0x3F,
        negative=bool(cot & 0x40),
        test=bool(cot & 0x80),
        originator=originator,
        common_address=int.from_bytes(data[4:6], "little"),
        objects=data[ASDU_HEADER_SIZE:],
    )


def build_asdu(
    type_id: TypeId,
    cause: Cause,
    common_address: int,
    objects: bytes,
    count: int = 1,
    sequence: bool = False,
    negative: bool = False,
    originator: int = 0,
) -> bytes:
    vsq = (0x80 if sequence else 0) | count
    cot = cause | (0x40 if negative else 0)
    return bytes([type_id, vsq, cot, originator]) + common_address.to_bytes(2, "little") + objects


def mirror(asdu: Asdu, cause: Cause, negative: bool = False) -> bytes:
    """Resposta que repete a ASDU recebida trocando só a causa (confirmações e recusas)."""
    vsq = (0x80 if asdu.sequence else 0) | asdu.count
    cot = cause | (0x40 if negative else 0) | (0x80 if asdu.test else 0)
    return (
        bytes([asdu.type_id, vsq, cot, asdu.originator])
        + asdu.common_address.to_bytes(2, "little")
        + asdu.objects
    )


def ioa_bytes(ioa: int) -> bytes:
    return ioa.to_bytes(IOA_SIZE, "little")


def single_point(value: bool) -> bytes:
    return bytes([int(value)])


def double_point(closed: bool) -> bytes:
    # DIQ: 01 = desligado (aberto), 10 = ligado (fechado). 00 e 11 são indeterminados.
    return bytes([0b10 if closed else 0b01])


def short_float(value: float) -> bytes:
    return struct.pack("<fB", value, 0)


def cp56time(moment: datetime) -> bytes:
    milliseconds = moment.second * 1000 + moment.microsecond // 1000
    return struct.pack("<H", milliseconds) + bytes(
        [
            moment.minute,
            moment.hour,
            (moment.isoweekday() << 5) | moment.day,
            moment.month,
            moment.year % 100,
        ]
    )


def parse_cp56time(data: bytes) -> str | None:
    if len(data) != CP56_SIZE:
        return None
    milliseconds = int.from_bytes(data[:2], "little")
    minute, hour, day, month, year = (
        data[2] & 0x3F,
        data[3] & 0x1F,
        data[4] & 0x1F,
        data[5] & 0x0F,
        data[6] & 0x7F,
    )
    try:
        moment = datetime(2000 + year, month, day, hour, minute, milliseconds // 1000)
        moment = moment.replace(microsecond=(milliseconds % 1000) * 1000)
    except ValueError:
        return None
    return moment.isoformat(timespec="milliseconds")


def setpoint_value(type_id: int, element: bytes) -> tuple[float, bool]:
    """Valor e flag de seleção (bit 7 do QOS) de um comando de setpoint."""
    if type_id in (TypeId.C_SE_NC_1, TypeId.C_SE_TC_1):
        value, qos = struct.unpack("<fB", element[:5])
    elif type_id in (TypeId.C_SE_NB_1, TypeId.C_SE_TB_1):
        value, qos = struct.unpack("<hB", element[:3])
    else:
        raise AsduError(f"tipo {type_id} não é setpoint suportado")
    return float(value), bool(qos & 0x80)


def type_name(type_id: int) -> str:
    try:
        return TypeId(type_id).name
    except ValueError:
        return f"TYPE_{type_id}"


def cause_name(cause: int) -> str:
    try:
        return Cause(cause).name.lower()
    except ValueError:
        return f"cause_{cause}"
