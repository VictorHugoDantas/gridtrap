import struct

import pytest

from gridtrap_sensor.modbus.protocol import (
    ExceptionCode,
    FunctionCode,
    MBAPHeader,
    ModbusError,
    ProtocolError,
    build_adu,
    decode_request,
    exception_pdu,
    pack_bits,
    parse_mbap,
    unpack_bits,
)


def test_parse_mbap_valid():
    header = parse_mbap(bytes.fromhex("00010000000601"))
    assert header == MBAPHeader(transaction_id=1, protocol_id=0, length=6, unit_id=1)
    assert header.pdu_length == 5


@pytest.mark.parametrize(
    "raw",
    [
        b"GET / H",
        bytes.fromhex("00010001000601"),
        bytes.fromhex("00010000000101"),
        bytes.fromhex("00010000010001"),
        bytes.fromhex("000100"),
    ],
    ids=["http", "protocol_id", "length_too_short", "length_too_long", "short_header"],
)
def test_parse_mbap_rejects_non_modbus(raw):
    with pytest.raises(ProtocolError):
        parse_mbap(raw)


def test_build_adu_echoes_transaction_and_unit():
    header = MBAPHeader(transaction_id=0xBEEF, protocol_id=0, length=6, unit_id=7)
    assert build_adu(header, b"\x03\x02\x00\x2a") == bytes.fromhex("beef00000005070302002a")


def test_bits_roundtrip_lsb_first():
    bits = [True, False, True, True, False, False, False, False, True]
    packed = pack_bits(bits)
    assert packed == bytes([0b00001101, 0b00000001])
    assert unpack_bits(packed, len(bits)) == bits


def test_exception_pdu_sets_high_bit():
    assert exception_pdu(0x03, ExceptionCode.ILLEGAL_DATA_ADDRESS) == b"\x83\x02"


def test_decode_read_holding():
    req = decode_request(struct.pack(">BHH", 0x03, 10, 5))
    assert req.function_code == FunctionCode.READ_HOLDING_REGISTERS
    assert (req.address, req.quantity) == (10, 5)


@pytest.mark.parametrize("quantity", [0, 126])
def test_decode_read_registers_quantity_limits(quantity):
    with pytest.raises(ModbusError) as exc:
        decode_request(struct.pack(">BHH", 0x03, 0, quantity))
    assert exc.value.code == ExceptionCode.ILLEGAL_DATA_VALUE


def test_decode_read_coils_accepts_up_to_2000():
    assert decode_request(struct.pack(">BHH", 0x01, 0, 2000)).quantity == 2000


def test_decode_unknown_function():
    with pytest.raises(ModbusError) as exc:
        decode_request(b"\x5a\x00")
    assert exc.value.code == ExceptionCode.ILLEGAL_FUNCTION


def test_decode_truncated_pdu():
    with pytest.raises(ModbusError) as exc:
        decode_request(b"\x03\x00\x01")
    assert exc.value.code == ExceptionCode.ILLEGAL_DATA_VALUE


def test_decode_write_single_coil_values():
    assert decode_request(struct.pack(">BHH", 0x05, 0, 0xFF00)).values == (1,)
    assert decode_request(struct.pack(">BHH", 0x05, 0, 0x0000)).values == (0,)
    with pytest.raises(ModbusError):
        decode_request(struct.pack(">BHH", 0x05, 0, 0x1234))


def test_decode_write_multiple_registers():
    req = decode_request(struct.pack(">BHHB2H", 0x10, 100, 2, 4, 500, 30))
    assert (req.address, req.quantity, req.values) == (100, 2, (500, 30))


def test_decode_write_multiple_registers_byte_count_mismatch():
    with pytest.raises(ModbusError):
        decode_request(struct.pack(">BHHB2H", 0x10, 100, 2, 3, 500, 30))


def test_decode_write_multiple_header_too_short():
    with pytest.raises(ModbusError) as exc:
        decode_request(b"\x10\x00\x64")
    assert exc.value.code == ExceptionCode.ILLEGAL_DATA_VALUE


def test_decode_write_multiple_coils():
    assert decode_request(struct.pack(">BHHBB", 0x0F, 0, 3, 1, 0b101)).values == (1, 0, 1)


def test_decode_mask_write():
    req = decode_request(struct.pack(">BHHH", 0x16, 100, 0x00F2, 0x0025))
    assert req.extra == {"and_mask": 0x00F2, "or_mask": 0x0025}


def test_decode_read_write_multiple():
    pdu = struct.pack(">BHHHHB2H", 0x17, 0, 3, 100, 2, 4, 1, 2)
    req = decode_request(pdu)
    assert (req.address, req.quantity, req.values) == (0, 3, (1, 2))
    assert req.extra == {"write_address": 100, "write_quantity": 2}


def test_decode_read_write_multiple_rejects_bad_byte_count():
    pdu = struct.pack(">BHHHHB2H", 0x17, 0, 3, 100, 2, 5, 1, 2)
    with pytest.raises(ModbusError):
        decode_request(pdu)


def test_decode_device_identification():
    req = decode_request(bytes([0x2B, 0x0E, 0x01, 0x00]))
    assert req.extra == {"read_device_id_code": 1, "object_id": 0}


def test_decode_device_identification_rejects_other_mei():
    with pytest.raises(ModbusError) as exc:
        decode_request(bytes([0x2B, 0x0D, 0x01, 0x00]))
    assert exc.value.code == ExceptionCode.ILLEGAL_FUNCTION
