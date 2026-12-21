from __future__ import annotations

import struct
from dataclasses import dataclass

from ..substation import SubstationDatastore
from .protocol import (
    COIL_OFF,
    COIL_ON,
    ExceptionCode,
    FunctionCode,
    ModbusError,
    Request,
    decode_request,
    exception_pdu,
    pack_bits,
)


@dataclass
class Transaction:
    request: Request
    response_pdu: bytes
    exception: ExceptionCode | None = None
    detail: str = ""


def process_pdu(pdu: bytes, datastore: SubstationDatastore) -> Transaction:
    function_code = pdu[0]
    request = Request(function_code)
    try:
        request = decode_request(pdu)
        return Transaction(request, _execute(request, datastore))
    except ModbusError as err:
        return Transaction(
            err.request or request,
            exception_pdu(function_code, err.code),
            err.code,
            err.detail,
        )


def _register_payload(function_code: int, registers: list[int]) -> bytes:
    return bytes([function_code, len(registers) * 2]) + struct.pack(
        f">{len(registers)}H", *registers
    )


def _execute(req: Request, datastore: SubstationDatastore) -> bytes:
    fc = req.function_code

    if fc == FunctionCode.READ_COILS:
        payload = pack_bits(datastore.read_coils(req.address, req.quantity))
        return bytes([fc, len(payload)]) + payload

    if fc == FunctionCode.READ_DISCRETE_INPUTS:
        payload = pack_bits(datastore.read_discrete_inputs(req.address, req.quantity))
        return bytes([fc, len(payload)]) + payload

    if fc == FunctionCode.READ_HOLDING_REGISTERS:
        return _register_payload(fc, datastore.read_holding_registers(req.address, req.quantity))

    if fc == FunctionCode.READ_INPUT_REGISTERS:
        return _register_payload(fc, datastore.read_input_registers(req.address, req.quantity))

    if fc == FunctionCode.WRITE_SINGLE_COIL:
        datastore.write_coils(req.address, req.values)
        raw = COIL_ON if req.values[0] else COIL_OFF
        return struct.pack(">BHH", fc, req.address, raw)

    if fc == FunctionCode.WRITE_SINGLE_REGISTER:
        datastore.write_registers(req.address, req.values)
        return struct.pack(">BHH", fc, req.address, req.values[0])

    if fc == FunctionCode.WRITE_MULTIPLE_COILS:
        datastore.write_coils(req.address, req.values)
        return struct.pack(">BHH", fc, req.address, len(req.values))

    if fc == FunctionCode.WRITE_MULTIPLE_REGISTERS:
        datastore.write_registers(req.address, req.values)
        return struct.pack(">BHH", fc, req.address, len(req.values))

    if fc == FunctionCode.MASK_WRITE_REGISTER:
        and_mask, or_mask = req.extra["and_mask"], req.extra["or_mask"]
        (current,) = datastore.read_holding_registers(req.address, 1)
        # Seção 6.16: Result = (Current AND And_Mask) OR (Or_Mask AND (NOT And_Mask))
        result = (current & and_mask) | (or_mask & ~and_mask & 0xFFFF)
        datastore.write_registers(req.address, (result,))
        return struct.pack(">BHHH", fc, req.address, and_mask, or_mask)

    if fc == FunctionCode.READ_WRITE_MULTIPLE_REGISTERS:
        # Seção 6.17: a escrita é executada antes da leitura.
        datastore.write_registers(req.extra["write_address"], req.values)
        return _register_payload(fc, datastore.read_holding_registers(req.address, req.quantity))

    if fc == FunctionCode.REPORT_SERVER_ID:
        server_id = datastore.identity.product_code.encode()
        additional = datastore.identity.application_name.encode()
        # 0xFF no run indicator status = equipamento em RUN.
        body = server_id + b"\xff" + additional
        return bytes([fc, len(body)]) + body

    if fc == FunctionCode.ENCAPSULATED_INTERFACE:
        return _read_device_identification(req, datastore)

    raise ModbusError(ExceptionCode.ILLEGAL_FUNCTION, request=req)  # pragma: no cover


def _read_device_identification(req: Request, datastore: SubstationDatastore) -> bytes:
    objects = datastore.identity.objects()
    read_code = req.extra["read_device_id_code"]
    object_id = req.extra["object_id"]

    if read_code == 4:
        if object_id not in objects:
            raise ModbusError(ExceptionCode.ILLEGAL_DATA_ADDRESS, "objeto inexistente", req)
        selected = [object_id]
    else:
        # Código 1 = fluxo básico (objetos 0-2); 2 e 3 = regular (0-6), sem objetos estendidos.
        # Object id fora do fluxo pedido reinicia em 0 (seção 6.21).
        last = 0x02 if read_code == 1 else 0x06
        start = object_id if object_id <= last else 0
        selected = list(range(start, last + 1))

    # Conformidade 0x82 = regular, com acesso individual. More follows 0, next object id 0.
    body = bytearray([FunctionCode.ENCAPSULATED_INTERFACE, 0x0E, read_code, 0x82, 0x00, 0x00])
    body.append(len(selected))
    for oid in selected:
        value = objects[oid].encode()
        body += bytes([oid, len(value)]) + value
    return bytes(body)
