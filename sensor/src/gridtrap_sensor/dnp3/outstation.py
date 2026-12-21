"""Outstation DNP3: o que a RTU responde a cada fragmento de aplicação.

Mapa de pontos em docs/mapa-de-registradores.md. O estado do equipamento (indicação de
reinício) é compartilhado entre conexões; a seleção de controle (SBO) é de cada conexão.
"""

from __future__ import annotations

import math
import struct
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import IntEnum
from typing import Any

from ..events import Category, Severity
from ..substation import (
    COIL_BREAKER,
    COIL_LOCKOUT,
    COIL_RECLOSER_ENABLED,
    DI_BREAKER_CLOSED,
    DI_PANEL_DOOR_OPEN,
    DI_REMOTE_MODE,
    DI_SPRING_CHARGED,
    DI_TRIP_50_51,
    SETPOINTS,
    SubstationDatastore,
)
from .application import (
    ANALOG_ENCODINGS,
    APP_SEQ_MASK,
    AppError,
    AppFunction,
    AppRequest,
    Iin1,
    Iin2,
    ObjectHeader,
    Qualifier,
    analog_value,
    binary_with_flags,
    build_response,
    count_header,
    function_name,
    packed_bits,
    parse_request,
    range_header,
)

CROB_POINTS = {0: COIL_BREAKER, 1: COIL_RECLOSER_ENABLED, 2: COIL_LOCKOUT}
CRITICAL_CROB_POINTS = frozenset({0, 2})
CONTROL_OBJECTS = frozenset({(12, 1), (41, 1), (41, 2), (41, 3)})
SELECT_TIMEOUT_S = 10.0
COLD_RESTART_DELAY_MS = 30_000
WARM_RESTART_DELAY_MS = 5_000
MAX_SETPOINT = 0xFFFF
MAX_LOGGED_OBJECTS = 16

DEFAULT_VARIATION = {1: 2, 10: 2, 30: 5, 40: 3}
VSTR = 1  # código de tipo "string visível" dos atributos de dispositivo (grupo 0)

NO_RESPONSE_FUNCTIONS = frozenset(
    {
        AppFunction.CONFIRM,
        AppFunction.DIRECT_OPERATE_NR,
        AppFunction.IMMED_FREEZE_NR,
        AppFunction.FREEZE_CLEAR_NR,
        AppFunction.FREEZE_AT_TIME_NR,
        AppFunction.AUTH_REQ_NO_ACK,
        AppFunction.RESPONSE,
        AppFunction.UNSOLICITED_RESPONSE,
        AppFunction.AUTHENTICATE_RESP,
    }
)
SESSION_FUNCTIONS = frozenset(
    {
        AppFunction.CONFIRM,
        AppFunction.ENABLE_UNSOLICITED,
        AppFunction.DISABLE_UNSOLICITED,
        AppFunction.DELAY_MEASURE,
        AppFunction.RECORD_CURRENT_TIME,
    }
)
CONTROL_FUNCTIONS = frozenset(
    {
        AppFunction.SELECT,
        AppFunction.OPERATE,
        AppFunction.DIRECT_OPERATE,
        AppFunction.DIRECT_OPERATE_NR,
    }
)


class ControlStatus(IntEnum):
    SUCCESS = 0
    TIMEOUT = 1
    NO_SELECT = 2
    FORMAT_ERROR = 3
    NOT_SUPPORTED = 4


class OperationType(IntEnum):
    NUL = 0
    PULSE_ON = 1
    PULSE_OFF = 2
    LATCH_ON = 3
    LATCH_OFF = 4


class TripCloseCode(IntEnum):
    NUL = 0
    CLOSE = 1
    TRIP = 2


@dataclass
class SelectState:
    objects: tuple[bytes, ...] = ()
    seq: int = 0
    at: float = 0.0


@dataclass
class OutstationReply:
    response: bytes | None
    category: Category
    severity: Severity
    details: dict[str, Any] = field(default_factory=dict)
    restart: bool = False


@dataclass
class _ControlItem:
    header: ObjectHeader
    index: int
    data: bytes
    status: ControlStatus
    apply: Callable[[], None] | None
    log: dict[str, Any]


class DNP3Outstation:
    def __init__(
        self,
        datastore: SubstationDatastore,
        address: int,
        clock: Callable[[], float] = time.monotonic,
        wall_clock: Callable[[], float] = time.time,
    ) -> None:
        self.datastore = datastore
        self.address = address
        self._clock = clock
        self._wall_clock = wall_clock
        # Indicação IIN1.7: fica ativa até o mestre limpar com WRITE g80v1 índice 7.
        self.restart_pending = True

    def handle(self, fragment: bytes, select: SelectState) -> OutstationReply:
        try:
            request = parse_request(fragment)
        except AppError as err:
            code = fragment[1] if len(fragment) > 1 else -1
            seq = fragment[0] & APP_SEQ_MASK if fragment else 0
            details = {
                "function_code": code,
                "function_name": function_name(code),
                "error": str(err),
            }
            response = None if code in NO_RESPONSE_FUNCTIONS else self._respond(seq, err.iin)
            return OutstationReply(response, Category.MALFORMED, Severity.MEDIUM, details)

        details: dict[str, Any] = {
            "function_code": request.function,
            "function_name": request.function_name,
            "app_seq": request.seq,
            "objects": [
                f"{h.label} q{h.qualifier:02x}" for h in request.headers[:MAX_LOGGED_OBJECTS]
            ],
        }
        if not request.single_fragment:
            details["error"] = "requisição em mais de um fragmento"
            return OutstationReply(None, Category.MALFORMED, Severity.MEDIUM, details)

        function = request.function
        if function == AppFunction.READ:
            return self._read(request, details)
        if function == AppFunction.WRITE:
            return self._write(request, details)
        if function in CONTROL_FUNCTIONS:
            return self._control(request, select, details)
        if function in (AppFunction.COLD_RESTART, AppFunction.WARM_RESTART):
            self.restart_pending = True
            delay = (
                COLD_RESTART_DELAY_MS
                if function == AppFunction.COLD_RESTART
                else WARM_RESTART_DELAY_MS
            )
            response = self._respond(
                request.seq, Iin2(0), count_header(52, 2, 1) + struct.pack("<H", delay)
            )
            return OutstationReply(
                response, Category.CRITICAL_COMMAND, Severity.CRITICAL, details, restart=True
            )
        if function in SESSION_FUNCTIONS:
            response = None
            if function == AppFunction.DELAY_MEASURE:
                response = self._respond(
                    request.seq, Iin2(0), count_header(52, 2, 1) + struct.pack("<H", 0)
                )
            elif function != AppFunction.CONFIRM:
                response = self._respond(request.seq, Iin2(0))
            return OutstationReply(response, Category.CONNECTION, Severity.INFO, details)

        response = None
        if function not in NO_RESPONSE_FUNCTIONS:
            response = self._respond(request.seq, Iin2.NO_FUNC_CODE_SUPPORT)
        return OutstationReply(response, Category.INVALID_FUNCTION, Severity.MEDIUM, details)

    def _respond(self, seq: int, iin2: Iin2, objects: bytes = b"") -> bytes:
        iin1 = Iin1.DEVICE_RESTART if self.restart_pending else Iin1(0)
        return build_response(seq, iin1, iin2, objects)

    def _binary_inputs(self) -> list[bool]:
        inputs = self.datastore.discrete_inputs()
        coils = self.datastore.coils
        return [
            inputs[DI_BREAKER_CLOSED],
            inputs[DI_SPRING_CHARGED],
            inputs[DI_TRIP_50_51],
            inputs[DI_REMOTE_MODE],
            inputs[DI_PANEL_DOOR_OPEN],
            coils[COIL_LOCKOUT],
            coils[COIL_RECLOSER_ENABLED],
        ]

    def _binary_outputs(self) -> list[bool]:
        coils = self.datastore.coils
        return [coils[COIL_BREAKER], coils[COIL_RECLOSER_ENABLED], coils[COIL_LOCKOUT]]

    def _analog_outputs(self) -> list[float]:
        return [float(self.datastore.setpoint(address)) for address in SETPOINTS]

    def _read(self, request: AppRequest, details: dict[str, Any]) -> OutstationReply:
        objects = bytearray()
        iin2 = Iin2(0)
        fingerprint = False
        for header in request.headers:
            try:
                if header.group == 0:
                    fingerprint = True
                    objects += self._device_attributes(header)
                else:
                    objects += self._static(header)
            except AppError as err:
                iin2 |= err.iin
        if iin2:
            details["iin2"] = str(iin2.name)
        category, severity = (
            (Category.FINGERPRINT, Severity.MEDIUM)
            if fingerprint
            else (Category.READ, Severity.LOW)
        )
        return OutstationReply(
            self._respond(request.seq, iin2, bytes(objects)), category, severity, details
        )

    def _static(self, header: ObjectHeader) -> bytes:
        group = header.group
        if group == 60:
            if header.variation == 1:
                return self.integrity_objects()
            if header.variation in (2, 3, 4):
                return b""
            raise AppError(f"{header.label} desconhecido", Iin2.OBJECT_UNKNOWN)
        if group == 50 and header.variation == 1:
            milliseconds = round(self._wall_clock() * 1000)
            return count_header(50, 1, 1) + milliseconds.to_bytes(6, "little")

        variation = header.variation or DEFAULT_VARIATION.get(group, 0)
        if group == 1 and variation in (1, 2):
            values: list[Any] = self._binary_inputs()
        elif group == 10 and variation == 2:
            values = self._binary_outputs()
        elif (group, variation) in ANALOG_ENCODINGS:
            values = self.datastore.analog_values() if group == 30 else self._analog_outputs()
        else:
            raise AppError(f"{header.label} desconhecido", Iin2.OBJECT_UNKNOWN)

        indices = header.indices(len(values))
        if not indices:
            return b""
        selected = [values[i] for i in indices]
        head = range_header(group, variation, indices.start, indices.stop - 1)
        if group == 1 and variation == 1:
            return head + packed_bits(selected)
        if group in (1, 10):
            return head + binary_with_flags(selected)
        return head + b"".join(analog_value(v, group, variation) for v in selected)

    def integrity_objects(self) -> bytes:
        analogs = self.datastore.analog_values()
        setpoints = self._analog_outputs()
        binaries = self._binary_inputs()
        outputs = self._binary_outputs()
        return (
            range_header(1, 2, 0, len(binaries) - 1)
            + binary_with_flags(binaries)
            + range_header(10, 2, 0, len(outputs) - 1)
            + binary_with_flags(outputs)
            + range_header(30, 5, 0, len(analogs) - 1)
            + b"".join(analog_value(v, 30, 5) for v in analogs)
            + range_header(40, 3, 0, len(setpoints) - 1)
            + b"".join(analog_value(v, 40, 3) for v in setpoints)
        )

    def _device_attributes(self, header: ObjectHeader) -> bytes:
        identity = self.datastore.identity
        attributes = {
            242: identity.revision,
            243: identity.model_name,
            246: identity.application_name,
            250: identity.product_name,
            252: identity.vendor_name,
        }
        if header.variation == 254:
            wanted = sorted(attributes)
        elif header.variation in attributes:
            wanted = [header.variation]
        else:
            raise AppError(f"{header.label} desconhecido", Iin2.OBJECT_UNKNOWN)
        objects = bytearray()
        for variation in wanted:
            value = attributes[variation].encode("ascii")
            objects += range_header(0, variation, 0, 0) + bytes([VSTR, len(value)]) + value
        return bytes(objects)

    def _write(self, request: AppRequest, details: dict[str, Any]) -> OutstationReply:
        iin2 = Iin2(0)
        for header in request.headers:
            if (header.group, header.variation) == (80, 1):
                if header.items == ((7, b"\x00"),):
                    self.restart_pending = False
                    details["clear_restart"] = True
                else:
                    iin2 |= Iin2.PARAMETER_ERROR
            elif (header.group, header.variation) == (50, 1) and len(header.items) == 1:
                details["time_ms"] = int.from_bytes(header.items[0][1], "little")
            else:
                iin2 |= Iin2.OBJECT_UNKNOWN
        if iin2:
            details["iin2"] = str(iin2.name)
        return OutstationReply(
            self._respond(request.seq, iin2), Category.WRITE, Severity.MEDIUM, details
        )

    def _control(
        self, request: AppRequest, select: SelectState, details: dict[str, Any]
    ) -> OutstationReply:
        function = request.function
        no_response = function == AppFunction.DIRECT_OPERATE_NR
        for header in request.headers:
            iin2 = Iin2(0)
            if (header.group, header.variation) not in CONTROL_OBJECTS:
                iin2 = Iin2.OBJECT_UNKNOWN
            elif header.qualifier not in (Qualifier.INDEX_8_COUNT_8, Qualifier.INDEX_16_COUNT_16):
                iin2 = Iin2.PARAMETER_ERROR
            if iin2:
                details["iin2"] = str(iin2.name)
                response = None if no_response else self._respond(request.seq, iin2)
                return OutstationReply(response, Category.WRITE, Severity.HIGH, details)

        items = [
            self._control_item(header, index, data)
            for header in request.headers
            for index, data in header.items
        ]
        critical = any(
            item.header.group == 12 and item.index in CRITICAL_CROB_POINTS for item in items
        )
        key = tuple(header.raw for header in request.headers)

        if function == AppFunction.OPERATE:
            selected = (
                select.objects == key
                and request.seq == (select.seq + 1) % (APP_SEQ_MASK + 1)
                and self._clock() - select.at <= SELECT_TIMEOUT_S
            )
            select.objects = ()
            if not selected:
                for item in items:
                    if item.status == ControlStatus.SUCCESS:
                        item.status = ControlStatus.NO_SELECT
        if function == AppFunction.SELECT:
            if items and all(item.status == ControlStatus.SUCCESS for item in items):
                select.objects, select.seq, select.at = key, request.seq, self._clock()
        else:
            for item in items:
                if item.status == ControlStatus.SUCCESS and item.apply is not None:
                    item.apply()

        controls = []
        for item in items:
            item.log["status"] = item.status.name
            controls.append(item.log)
            if item.header.group == 12 and item.index == 0 and "state" in item.log:
                details["breaker_command"] = "close" if item.log["state"] else "open"
        details["controls"] = controls[:MAX_LOGGED_OBJECTS]

        category, severity = (
            (Category.CRITICAL_COMMAND, Severity.CRITICAL)
            if critical
            else (Category.WRITE, Severity.HIGH)
        )
        if no_response:
            return OutstationReply(None, category, severity, details)
        return OutstationReply(
            self._respond(request.seq, Iin2(0), _echo(request.headers, items)),
            category,
            severity,
            details,
        )

    def _control_item(self, header: ObjectHeader, index: int, data: bytes) -> _ControlItem:
        if header.group == 12:
            code, count = data[0], data[1]
            operation, trip_close = code & 0x0F, code >> 6
            log: dict[str, Any] = {"group": 12, "index": index, "code": code, "count": count}
            state: bool | None = None
            if trip_close == TripCloseCode.CLOSE:
                state = True
            elif trip_close == TripCloseCode.TRIP:
                state = False
            elif operation == OperationType.LATCH_ON:
                state = True
            elif operation == OperationType.LATCH_OFF:
                state = False
            coil = CROB_POINTS.get(index)
            if state is None or coil is None:
                return _ControlItem(header, index, data, ControlStatus.NOT_SUPPORTED, None, log)
            log["state"] = state
            if count == 0:
                return _ControlItem(header, index, data, ControlStatus.SUCCESS, None, log)
            return _ControlItem(
                header,
                index,
                data,
                ControlStatus.SUCCESS,
                lambda: self.datastore.write_coils(coil, (int(state),)),
                log,
            )

        fmt = {1: "<iB", 2: "<hB", 3: "<fB"}[header.variation]
        value = float(struct.unpack(fmt, data)[0])
        log = {"group": 41, "index": index, "value": value if math.isfinite(value) else str(value)}
        if not 0 <= index < len(SETPOINTS) or not math.isfinite(value):
            return _ControlItem(header, index, data, ControlStatus.NOT_SUPPORTED, None, log)
        if not 0 <= value <= MAX_SETPOINT:
            return _ControlItem(header, index, data, ControlStatus.NOT_SUPPORTED, None, log)
        address = SETPOINTS[index]
        return _ControlItem(
            header,
            index,
            data,
            ControlStatus.SUCCESS,
            lambda: self.datastore.write_registers(address, (round(value),)),
            log,
        )


def _echo(headers: tuple[ObjectHeader, ...], items: list[_ControlItem]) -> bytes:
    """Resposta a SELECT e OPERATE: os mesmos objetos, com o status de cada um preenchido."""
    by_header: dict[int, list[_ControlItem]] = {}
    for item in items:
        by_header.setdefault(id(item.header), []).append(item)
    echo = bytearray()
    for header in headers:
        width = 1 if header.qualifier == Qualifier.INDEX_8_COUNT_8 else 2
        echo += bytes([header.group, header.variation, header.qualifier])
        echo += (header.count or 0).to_bytes(width, "little")
        for item in by_header.get(id(header), []):
            echo += item.index.to_bytes(width, "little") + item.data[:-1] + bytes([item.status])
    return bytes(echo)
