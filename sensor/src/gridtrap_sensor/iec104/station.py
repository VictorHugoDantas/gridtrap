"""Estação controlada IEC 104: o que a RTU responde a cada ASDU de controle.

Mapa de pontos em docs/mapa-de-registradores.md. A estação não guarda estado de conexão;
sequência, janela e STARTDT ficam na sessão.
"""

from __future__ import annotations

import dataclasses
import math
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from ..events import Category, Severity
from ..substation import (
    COIL_BREAKER,
    COIL_LOCKOUT,
    COIL_RECLOSER_ENABLED,
    DI_PANEL_DOOR_OPEN,
    DI_REMOTE_MODE,
    DI_SPRING_CHARGED,
    DI_TRIP_50_51,
    SETPOINTS,
    Analog,
    SubstationDatastore,
)
from .asdu import (
    BROADCAST_COMMON_ADDRESS,
    Asdu,
    Cause,
    TypeId,
    build_asdu,
    cause_name,
    cp56time,
    double_point,
    ioa_bytes,
    mirror,
    parse_cp56time,
    setpoint_value,
    short_float,
    single_point,
    type_name,
)

IOA_BREAKER = 1001
IOA_SINGLE_POINTS_START = 1002
IOA_ANALOG_START = 2001
IOA_CMD_BREAKER = 3001
IOA_CMD_RECLOSER = 3002
IOA_CMD_LOCKOUT = 3003
IOA_SETPOINT_START = 4001

QOI_STATION = 20
QOI_GROUPS = range(21, 37)
MAX_SETPOINT = 0xFFFF

COMMAND_COILS = {
    IOA_CMD_BREAKER: COIL_BREAKER,
    IOA_CMD_RECLOSER: COIL_RECLOSER_ENABLED,
    IOA_CMD_LOCKOUT: COIL_LOCKOUT,
}
CRITICAL_COMMAND_IOAS = frozenset({IOA_CMD_BREAKER, IOA_CMD_LOCKOUT})

SINGLE_COMMANDS = frozenset({TypeId.C_SC_NA_1, TypeId.C_SC_TA_1})
DOUBLE_COMMANDS = frozenset({TypeId.C_DC_NA_1, TypeId.C_DC_TA_1})
SETPOINT_COMMANDS = frozenset(
    {TypeId.C_SE_NB_1, TypeId.C_SE_NC_1, TypeId.C_SE_TB_1, TypeId.C_SE_TC_1}
)
UNSUPPORTED_WRITES = frozenset(
    {
        TypeId.C_RC_NA_1,
        TypeId.C_RC_TA_1,
        TypeId.C_SE_NA_1,
        TypeId.C_SE_TA_1,
        TypeId.C_BO_NA_1,
        TypeId.C_BO_TA_1,
    }
)
SYSTEM_COMMANDS = frozenset(
    {
        TypeId.C_IC_NA_1,
        TypeId.C_CI_NA_1,
        TypeId.C_RD_NA_1,
        TypeId.C_CS_NA_1,
        TypeId.C_RP_NA_1,
        TypeId.C_TS_TA_1,
    }
)
SUPPORTED_TYPES = SINGLE_COMMANDS | DOUBLE_COMMANDS | SETPOINT_COMMANDS | SYSTEM_COMMANDS
# Endereço comum de broadcast só vale para comandos de sistema (IEC 60870-5-101, 7.2.4).
BROADCAST_TYPES = frozenset(
    {TypeId.C_IC_NA_1, TypeId.C_CI_NA_1, TypeId.C_CS_NA_1, TypeId.C_RP_NA_1}
)


@dataclass
class StationReply:
    asdus: list[bytes]
    category: Category
    severity: Severity
    details: dict[str, Any] = field(default_factory=dict)
    breaker_reported: bool = False


def classify(type_id: int, ioa: int | None) -> tuple[Category, Severity]:
    if type_id in SINGLE_COMMANDS | DOUBLE_COMMANDS:
        if ioa in CRITICAL_COMMAND_IOAS:
            return Category.CRITICAL_COMMAND, Severity.CRITICAL
        return Category.WRITE, Severity.HIGH
    if type_id in SETPOINT_COMMANDS | UNSUPPORTED_WRITES:
        return Category.WRITE, Severity.HIGH
    if type_id == TypeId.C_RP_NA_1:
        return Category.CRITICAL_COMMAND, Severity.CRITICAL
    if type_id == TypeId.C_CS_NA_1:
        return Category.WRITE, Severity.MEDIUM
    if type_id in SYSTEM_COMMANDS:
        return Category.READ, Severity.LOW
    return Category.INVALID_FUNCTION, Severity.MEDIUM


class ControlledStation:
    def __init__(
        self,
        datastore: SubstationDatastore,
        common_address: int,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.datastore = datastore
        self.common_address = common_address
        self._clock = clock

    @property
    def breaker_closed(self) -> bool:
        return self.datastore.breaker_closed

    def handle(self, asdu: Asdu) -> StationReply:
        details: dict[str, Any] = {
            "type_id": asdu.type_id,
            "function_name": type_name(asdu.type_id),
            "cause": cause_name(asdu.cause),
            "common_address": asdu.common_address,
        }
        if asdu.type_id not in SUPPORTED_TYPES:
            category, severity = classify(asdu.type_id, None)
            details["response"] = "unknown_type"
            return StationReply(
                [mirror(asdu, Cause.UNKNOWN_TYPE, negative=True)], category, severity, details
            )

        ioa, element = asdu.single_object()
        details["ioa"] = ioa
        category, severity = classify(asdu.type_id, ioa)
        reply = StationReply([], category, severity, details)

        expected_cause = Cause.REQUEST if asdu.type_id == TypeId.C_RD_NA_1 else Cause.ACTIVATION
        if asdu.cause not in (expected_cause, Cause.DEACTIVATION):
            return self._refuse(reply, asdu, Cause.UNKNOWN_CAUSE, "unknown_cause")
        if asdu.common_address == BROADCAST_COMMON_ADDRESS and asdu.type_id in BROADCAST_TYPES:
            # A resposta a um broadcast sai com o endereço da própria estação.
            asdu = dataclasses.replace(asdu, common_address=self.common_address)
        elif asdu.common_address != self.common_address:
            return self._refuse(reply, asdu, Cause.UNKNOWN_COMMON_ADDRESS, "unknown_common_address")
        if asdu.cause == Cause.DEACTIVATION:
            reply.asdus.append(mirror(asdu, Cause.DEACTIVATION_CON))
            details["response"] = "deactivation_con"
            return reply

        if asdu.type_id in SINGLE_COMMANDS | DOUBLE_COMMANDS:
            return self._command(reply, asdu, ioa, element)
        if asdu.type_id in SETPOINT_COMMANDS:
            return self._setpoint(reply, asdu, ioa, element)
        return self._system(reply, asdu, ioa, element)

    def _refuse(self, reply: StationReply, asdu: Asdu, cause: Cause, label: str) -> StationReply:
        reply.asdus.append(mirror(asdu, cause, negative=True))
        reply.details["response"] = label
        return reply

    def _confirm(self, reply: StationReply, asdu: Asdu, terminate: bool) -> None:
        reply.asdus.append(mirror(asdu, Cause.ACTIVATION_CON))
        if terminate:
            reply.asdus.append(mirror(asdu, Cause.ACTIVATION_TERMINATION))
        reply.details["response"] = "activation_con"

    def _command(self, reply: StationReply, asdu: Asdu, ioa: int, element: bytes) -> StationReply:
        qualifier = element[0]
        select = bool(qualifier & 0x80)
        if asdu.type_id in SINGLE_COMMANDS:
            state = bool(qualifier & 0x01)
        else:
            dcs = qualifier & 0x03
            if dcs not in (0b01, 0b10):
                reply.asdus.append(mirror(asdu, Cause.ACTIVATION_CON, negative=True))
                reply.details["response"] = "invalid_double_command"
                return reply
            state = dcs == 0b10
        reply.details["command"] = "on" if state else "off"
        reply.details["select"] = select
        if len(element) > 1:
            reply.details["command_time"] = parse_cp56time(element[1:])

        coil = COMMAND_COILS.get(ioa)
        if coil is None:
            return self._refuse(reply, asdu, Cause.UNKNOWN_IOA, "unknown_ioa")
        if coil == COIL_BREAKER:
            reply.details["breaker_command"] = "close" if state else "open"
        if select:
            self._confirm(reply, asdu, terminate=False)
            return reply

        self.datastore.write_coils(coil, (int(state),))
        reply.asdus.append(mirror(asdu, Cause.ACTIVATION_CON))
        if coil in (COIL_BREAKER, COIL_LOCKOUT):
            # Informação de retorno (causa 11) entre a confirmação e o término da ativação.
            reply.asdus.append(self.breaker_report(Cause.RETURN_INFO_REMOTE))
            reply.breaker_reported = True
        reply.asdus.append(mirror(asdu, Cause.ACTIVATION_TERMINATION))
        reply.details["response"] = "activation_con"
        return reply

    def _setpoint(self, reply: StationReply, asdu: Asdu, ioa: int, element: bytes) -> StationReply:
        value, select = setpoint_value(asdu.type_id, element)
        reply.details["value"] = value if math.isfinite(value) else str(value)
        reply.details["select"] = select
        index = ioa - IOA_SETPOINT_START
        if not 0 <= index < len(SETPOINTS):
            return self._refuse(reply, asdu, Cause.UNKNOWN_IOA, "unknown_ioa")
        if not math.isfinite(value) or not 0 <= value <= MAX_SETPOINT:
            reply.asdus.append(mirror(asdu, Cause.ACTIVATION_CON, negative=True))
            reply.details["response"] = "value_out_of_range"
            return reply
        if not select:
            self.datastore.write_registers(SETPOINTS[index], (round(value),))
        self._confirm(reply, asdu, terminate=not select)
        return reply

    def _system(self, reply: StationReply, asdu: Asdu, ioa: int, element: bytes) -> StationReply:
        if asdu.type_id == TypeId.C_RD_NA_1:
            data = self.point(ioa, Cause.REQUEST)
            if data is None:
                return self._refuse(reply, asdu, Cause.UNKNOWN_IOA, "unknown_ioa")
            reply.asdus.append(data)
            reply.details["response"] = "requested"
            return reply

        if ioa != 0:
            return self._refuse(reply, asdu, Cause.UNKNOWN_IOA, "unknown_ioa")

        if asdu.type_id == TypeId.C_IC_NA_1:
            qoi = element[0]
            reply.details["qoi"] = qoi
            if qoi == QOI_STATION:
                reply.asdus.append(mirror(asdu, Cause.ACTIVATION_CON))
                reply.asdus.extend(self.interrogation(Cause.INTERROGATED_BY_STATION))
                reply.asdus.append(mirror(asdu, Cause.ACTIVATION_TERMINATION))
                reply.details["response"] = "activation_con"
                reply.breaker_reported = True
            elif qoi in QOI_GROUPS:
                self._confirm(reply, asdu, terminate=True)
            else:
                reply.asdus.append(mirror(asdu, Cause.ACTIVATION_CON, negative=True))
                reply.details["response"] = "invalid_qoi"
            return reply

        if asdu.type_id == TypeId.C_CS_NA_1:
            reply.details["clock"] = parse_cp56time(element)
        elif asdu.type_id == TypeId.C_RP_NA_1:
            reply.details["qrp"] = element[0]
        self._confirm(reply, asdu, terminate=asdu.type_id == TypeId.C_CI_NA_1)
        return reply

    def _single_points(self) -> list[bool]:
        inputs = self.datastore.discrete_inputs()
        coils = self.datastore.coils
        return [
            coils[COIL_RECLOSER_ENABLED],
            coils[COIL_LOCKOUT],
            inputs[DI_SPRING_CHARGED],
            inputs[DI_TRIP_50_51],
            inputs[DI_REMOTE_MODE],
            inputs[DI_PANEL_DOOR_OPEN],
        ]

    def interrogation(self, cause: Cause) -> list[bytes]:
        singles = self._single_points()
        analogs = self.datastore.analog_values()
        return [
            build_asdu(
                TypeId.M_DP_NA_1,
                cause,
                self.common_address,
                ioa_bytes(IOA_BREAKER) + double_point(self.breaker_closed),
            ),
            build_asdu(
                TypeId.M_SP_NA_1,
                cause,
                self.common_address,
                ioa_bytes(IOA_SINGLE_POINTS_START) + b"".join(single_point(v) for v in singles),
                count=len(singles),
                sequence=True,
            ),
            self.measurements(cause, analogs),
        ]

    def measurements(self, cause: Cause, analogs: list[float] | None = None) -> bytes:
        values = analogs if analogs is not None else self.datastore.analog_values()
        return build_asdu(
            TypeId.M_ME_NC_1,
            cause,
            self.common_address,
            ioa_bytes(IOA_ANALOG_START) + b"".join(short_float(v) for v in values),
            count=len(values),
            sequence=True,
        )

    def breaker_report(self, cause: Cause) -> bytes:
        return build_asdu(
            TypeId.M_DP_TB_1,
            cause,
            self.common_address,
            ioa_bytes(IOA_BREAKER) + double_point(self.breaker_closed) + cp56time(self._clock()),
        )

    def point(self, ioa: int, cause: Cause) -> bytes | None:
        if ioa == IOA_BREAKER:
            element = double_point(self.breaker_closed)
            type_id = TypeId.M_DP_NA_1
        elif 0 <= ioa - IOA_SINGLE_POINTS_START < len(singles := self._single_points()):
            element = single_point(singles[ioa - IOA_SINGLE_POINTS_START])
            type_id = TypeId.M_SP_NA_1
        elif 0 <= ioa - IOA_ANALOG_START < len(Analog):
            element = short_float(self.datastore.analog_values()[ioa - IOA_ANALOG_START])
            type_id = TypeId.M_ME_NC_1
        else:
            return None
        return build_asdu(type_id, cause, self.common_address, ioa_bytes(ioa) + element)
