import random
import statistics
import struct

import pytest

from gridtrap_sensor.events import Category, Severity
from gridtrap_sensor.modbus.classification import classify
from gridtrap_sensor.modbus.handler import process_pdu
from gridtrap_sensor.modbus.protocol import ExceptionCode, ModbusError
from gridtrap_sensor.substation import (
    COIL_BREAKER,
    MEASUREMENT_END,
    REG_BREAKER_STATUS,
    REG_FREQ,
    REG_I_A,
    REG_OIL_TEMP,
    REG_P_KW,
    REG_V_AB,
    SETPOINT_51_PICKUP,
    SubstationDatastore,
    daily_load_profile,
)

PEAK_HOUR_EPOCH = 22 * 3600  # 19h em Brasília (UTC-3)


def test_measurements_are_plausible(datastore):
    regs = datastore.read_holding_registers(0, 12)
    assert 13_500 <= regs[REG_V_AB] <= 14_100
    assert 1_900 <= regs[REG_I_A] <= 2_300
    assert regs[REG_P_KW] > 4_000
    assert regs[REG_BREAKER_STATUS] == 1


def test_fresh_datastore_does_not_report_exact_nominal_values():
    readings = {
        tuple(
            SubstationDatastore(
                rng=random.Random(seed), clock=lambda: PEAK_HOUR_EPOCH
            ).read_input_registers(0, 6)
        )
        for seed in range(20)
    }
    assert len(readings) == 20
    assert all(r[REG_V_AB] != 13_800 or r[REG_I_A] != 2_100 for r in readings)


def test_scan_cycle_stays_within_operating_band(datastore):
    voltages, frequencies = [], []
    for _ in range(3_600):
        datastore.advance(1.0)
        regs = datastore.read_input_registers(0, 12)
        voltages.append(regs[REG_V_AB])
        frequencies.append(regs[REG_FREQ])
    # PRODIST Módulo 8: faixa adequada de tensão 0,93-1,05 pu; frequência 59,9-60,1 Hz.
    assert 0.93 * 13_800 <= min(voltages) and max(voltages) <= 1.05 * 13_800
    assert 5_990 <= min(frequencies) and max(frequencies) <= 6_010
    assert statistics.pstdev(voltages) > 0


def test_consecutive_scans_are_correlated(datastore):
    readings = []
    for _ in range(200):
        datastore.advance(1.0)
        readings.append(datastore.read_input_registers(REG_V_AB, 1)[0])
    steps = [abs(b - a) for a, b in zip(readings, readings[1:], strict=False)]
    assert max(steps) < 0.01 * 13_800


def test_reads_between_scans_are_stable(datastore):
    assert datastore.read_input_registers(0, 12) == datastore.read_input_registers(0, 12)


def test_same_seed_is_deterministic():
    a = SubstationDatastore(rng=random.Random(7), clock=lambda: PEAK_HOUR_EPOCH)
    b = SubstationDatastore(rng=random.Random(7), clock=lambda: PEAK_HOUR_EPOCH)
    for _ in range(10):
        a.advance(1.0)
        b.advance(1.0)
    assert a.read_input_registers(0, 12) == b.read_input_registers(0, 12)


def test_daily_load_profile_peaks_in_the_evening():
    assert daily_load_profile(19 * 3600) == pytest.approx(1.0)
    assert daily_load_profile(7 * 3600) == pytest.approx(0.5)


def test_opening_breaker_zeroes_current_but_keeps_voltage(datastore):
    datastore.write_coils(COIL_BREAKER, (0,))
    regs = datastore.read_input_registers(0, 12)
    assert regs[REG_I_A] == 0
    assert regs[REG_P_KW] == 0
    assert regs[REG_V_AB] > 13_000
    assert regs[REG_BREAKER_STATUS] == 0


def test_oil_cools_after_breaker_opens(datastore):
    before = datastore.read_input_registers(REG_OIL_TEMP, 1)[0]
    datastore.write_coils(COIL_BREAKER, (0,))
    for _ in range(60):
        datastore.advance(60.0)
    assert datastore.read_input_registers(REG_OIL_TEMP, 1)[0] < before


def test_setpoints_are_writable(datastore):
    datastore.write_registers(SETPOINT_51_PICKUP, (500,))
    assert datastore.read_holding_registers(SETPOINT_51_PICKUP, 1) == [500]


def test_measurement_registers_are_read_only(datastore):
    with pytest.raises(ModbusError) as exc:
        datastore.write_registers(REG_I_A, (0,))
    assert exc.value.code == ExceptionCode.ILLEGAL_DATA_ADDRESS


def test_out_of_range_read(datastore):
    with pytest.raises(ModbusError):
        datastore.read_holding_registers(SubstationDatastore.HOLDING_COUNT - 1, 2)


def test_holding_registers_span_measurements_and_setpoints(datastore):
    assert datastore.read_holding_registers(MEASUREMENT_END - 1, 2)[1] == 420


def test_process_read_holding_response_format(datastore):
    tx = process_pdu(struct.pack(">BHH", 0x03, 0, 3), datastore)
    assert tx.exception is None
    assert tx.response_pdu[:2] == b"\x03\x06"
    assert classify(tx) == (Category.READ, Severity.LOW)


def test_process_breaker_open_is_critical(datastore):
    tx = process_pdu(struct.pack(">BHH", 0x05, COIL_BREAKER, 0x0000), datastore)
    assert tx.response_pdu == struct.pack(">BHH", 0x05, 0, 0x0000)
    assert classify(tx) == (Category.CRITICAL_COMMAND, Severity.CRITICAL)
    assert not datastore.breaker_closed


def test_process_multiple_coils_covering_breaker_is_critical(datastore):
    tx = process_pdu(struct.pack(">BHHBB", 0x0F, 0, 4, 1, 0), datastore)
    assert classify(tx) == (Category.CRITICAL_COMMAND, Severity.CRITICAL)


def test_process_setpoint_write_is_high(datastore):
    tx = process_pdu(struct.pack(">BHH", 0x06, SETPOINT_51_PICKUP, 9999), datastore)
    assert classify(tx) == (Category.WRITE, Severity.HIGH)


def test_process_mask_write_follows_spec_example(datastore):
    datastore.write_registers(SETPOINT_51_PICKUP, (0x0012,))
    tx = process_pdu(struct.pack(">BHHH", 0x16, SETPOINT_51_PICKUP, 0x00F2, 0x0025), datastore)
    assert tx.exception is None
    assert datastore.read_holding_registers(SETPOINT_51_PICKUP, 1) == [0x0017]


def test_process_read_write_multiple_writes_before_reading(datastore):
    pdu = struct.pack(">BHHHHBH", 0x17, SETPOINT_51_PICKUP, 1, SETPOINT_51_PICKUP, 1, 2, 777)
    tx = process_pdu(pdu, datastore)
    assert tx.response_pdu == struct.pack(">BBH", 0x17, 2, 777)


def test_process_unknown_function(datastore):
    tx = process_pdu(b"\x5a", datastore)
    assert tx.response_pdu == b"\xda\x01"
    assert classify(tx) == (Category.INVALID_FUNCTION, Severity.MEDIUM)


def test_device_identification_basic_stream(datastore):
    tx = process_pdu(bytes([0x2B, 0x0E, 0x01, 0x00]), datastore)
    assert classify(tx) == (Category.FINGERPRINT, Severity.MEDIUM)
    assert b"Voltara Automation" in tx.response_pdu
    # Offset 6 = número de objetos (após MEI, read code, conformidade, more follows, next id).
    assert tx.response_pdu[6] == 3


def test_device_identification_individual_missing_object(datastore):
    tx = process_pdu(bytes([0x2B, 0x0E, 0x04, 0x50]), datastore)
    assert tx.exception == ExceptionCode.ILLEGAL_DATA_ADDRESS


def test_report_server_id(datastore):
    assert b"VRTU-500\xff" in process_pdu(b"\x11", datastore).response_pdu
