import math
import random
import struct
from datetime import UTC, datetime

import pytest

from gridtrap_sensor.events import Category, Severity
from gridtrap_sensor.iec104.apci import (
    SEQUENCE_MODULO,
    ApciError,
    ApciWindow,
    FrameFormat,
    UFunction,
    build_i_frame,
    build_s_frame,
    build_u_frame,
    parse_apdu,
    parse_length,
)
from gridtrap_sensor.iec104.asdu import (
    Asdu,
    AsduError,
    Cause,
    TypeId,
    build_asdu,
    cp56time,
    ioa_bytes,
    parse_asdu,
    parse_cp56time,
    type_name,
)
from gridtrap_sensor.iec104.station import (
    IOA_ANALOG_START,
    IOA_BREAKER,
    IOA_CMD_BREAKER,
    IOA_CMD_RECLOSER,
    IOA_SETPOINT_START,
    ControlledStation,
)
from gridtrap_sensor.substation import (
    COIL_RECLOSER_ENABLED,
    SETPOINT_51_PICKUP,
    SubstationDatastore,
)

NOW = datetime(2026, 12, 8, 19, 30, 5, 250_000, tzinfo=UTC)
CA = 1


def apdu(frame: bytes):
    assert parse_length(frame[:2]) == len(frame) - 2
    return parse_apdu(frame[2:])


class TestApci:
    def test_u_frames_round_trip(self):
        for function in UFunction:
            parsed = apdu(build_u_frame(function))
            assert parsed.format is FrameFormat.U
            assert parsed.u_function is function

    def test_i_frame_carries_both_sequence_numbers(self):
        parsed = apdu(build_i_frame(32767, 5, b"\x64\x01\x06\x00\x01\x00"))
        assert (parsed.format, parsed.send_seq, parsed.recv_seq) == (FrameFormat.I, 32767, 5)
        assert parsed.asdu[0] == TypeId.C_IC_NA_1

    def test_s_frame(self):
        parsed = apdu(build_s_frame(1234))
        assert (parsed.format, parsed.recv_seq) == (FrameFormat.S, 1234)

    @pytest.mark.parametrize(
        "header",
        [b"\x67\x04", b"\x68\x03", b"\x68\xfe", b"\x68"],
    )
    def test_rejects_bad_header(self, header):
        with pytest.raises(ApciError):
            parse_length(header)

    @pytest.mark.parametrize(
        "body",
        [
            b"\x07\x00\x00",  # controle incompleto
            b"\x00\x00\x00\x00",  # quadro I sem ASDU
            b"\x00\x00\x01\x00\x64",  # bit reservado no quadro I
            b"\x03\x00\x00\x00",  # quadro U sem função
            b"\x0f\x00\x00\x00",  # STARTDT act e con ao mesmo tempo
            b"\x07\x00\x00\x01",  # quadro U com octeto 4 preenchido
            b"\x07\x00\x00\x00\x00",  # quadro U com dados
            b"\x05\x00\x00\x00",  # quadro S com bit reservado
        ],
    )
    def test_rejects_bad_control_field(self, body):
        with pytest.raises(ApciError):
            parse_apdu(body)


class TestApciWindow:
    def test_respects_k_until_acknowledged(self):
        window = ApciWindow(k=3)
        for _ in range(5):
            window.enqueue(b"\x01")
        assert window.take_frames().count(b"\x68") == 3
        assert (window.unacked, window.queued) == (3, 2)
        assert window.acknowledge(2)
        assert window.take_frames().count(b"\x68") == 2
        assert window.send_seq == 5

    def test_rejects_ack_of_frames_never_sent(self):
        window = ApciWindow()
        window.enqueue(b"\x01")
        window.take_frames()
        assert window.acknowledge(1)
        assert not window.acknowledge(2)

    def test_sends_s_frame_after_w_received(self):
        window = ApciWindow(w=2)
        assert window.receive(0)
        assert window.take_ack() == b""
        assert window.receive(1)
        assert apdu(window.take_ack()).recv_seq == 2
        assert window.take_ack(force=True) == b""

    def test_i_frame_acknowledges_received(self):
        window = ApciWindow()
        window.receive(0)
        window.enqueue(b"\x01")
        assert apdu(window.take_frames()).recv_seq == 1
        assert window.take_ack(force=True) == b""

    def test_rejects_out_of_order(self):
        window = ApciWindow()
        assert not window.receive(1)
        assert window.recv_seq == 0

    def test_sequence_wraps_at_15_bits(self):
        window = ApciWindow()
        for _ in range(SEQUENCE_MODULO + 1):
            window.enqueue(b"")
            window.take_frames()
            assert window.acknowledge(window.send_seq)
        assert window.send_seq == 1
        assert window.unacked == 0

    def test_ack_overdue_uses_oldest_unacked(self):
        now = [0.0]
        window = ApciWindow(clock=lambda: now[0])
        window.enqueue(b"\x01")
        window.take_frames()
        now[0] = 14.9
        assert not window.ack_overdue()
        now[0] = 15.0
        assert window.ack_overdue()
        window.acknowledge(1)
        assert not window.ack_overdue()


class TestAsdu:
    def test_parse_header_fields(self):
        parsed = parse_asdu(bytes([45, 0x01, 0xC6, 7, 0x34, 0x12]) + ioa_bytes(3001) + b"\x81")
        assert (parsed.type_id, parsed.count, parsed.cause) == (45, 1, Cause.ACTIVATION)
        assert parsed.negative and parsed.test
        assert (parsed.originator, parsed.common_address) == (7, 0x1234)
        assert parsed.single_object() == (3001, b"\x81")

    @pytest.mark.parametrize(
        "data",
        [b"\x2d\x01\x06\x00\x01", bytes([45, 0x00, 6, 0, 1, 0]) + ioa_bytes(1) + b"\x01"],
    )
    def test_rejects_short_or_empty(self, data):
        with pytest.raises(AsduError):
            parse_asdu(data)

    @pytest.mark.parametrize(
        "data",
        [
            bytes([45, 0x02, 6, 0, 1, 0]) + ioa_bytes(1) + b"\x01" + ioa_bytes(2) + b"\x01",
            bytes([45, 0x81, 6, 0, 1, 0]) + ioa_bytes(1) + b"\x01",
            bytes([45, 0x01, 6, 0, 1, 0]) + ioa_bytes(1),
            bytes([13, 0x01, 6, 0, 1, 0]) + ioa_bytes(1) + b"\x00" * 5,
        ],
    )
    def test_command_structure_is_validated(self, data):
        with pytest.raises(AsduError):
            parse_asdu(data).single_object()

    def test_cp56time_round_trip(self):
        encoded = cp56time(NOW)
        assert len(encoded) == 7
        assert encoded[4] >> 5 == NOW.isoweekday()
        assert parse_cp56time(encoded) == "2026-12-08T19:30:05.250"

    def test_invalid_cp56time_is_none(self):
        assert parse_cp56time(b"\x00\x00\x00\x00\x00\x00\x00") is None
        assert parse_cp56time(b"\x00") is None

    def test_unknown_type_name(self):
        assert type_name(250) == "TYPE_250"


def command(type_id, ioa, element, cause=Cause.ACTIVATION, common_address=CA) -> Asdu:
    return parse_asdu(build_asdu(type_id, cause, common_address, ioa_bytes(ioa) + element))


def replies(reply) -> list[Asdu]:
    return [parse_asdu(data) for data in reply.asdus]


@pytest.fixture
def station():
    datastore = SubstationDatastore(rng=random.Random(1), clock=lambda: 0)
    return ControlledStation(datastore, CA, clock=lambda: NOW)


class TestControlledStation:
    def test_general_interrogation(self, station):
        reply = station.handle(command(TypeId.C_IC_NA_1, 0, b"\x14"))
        answer = replies(reply)
        assert [a.type_id for a in answer] == [
            TypeId.C_IC_NA_1,
            TypeId.M_DP_NA_1,
            TypeId.M_SP_NA_1,
            TypeId.M_ME_NC_1,
            TypeId.C_IC_NA_1,
        ]
        assert answer[0].cause == Cause.ACTIVATION_CON
        assert {a.cause for a in answer[1:4]} == {Cause.INTERROGATED_BY_STATION}
        assert answer[-1].cause == Cause.ACTIVATION_TERMINATION
        measurements = answer[3]
        assert measurements.sequence and measurements.count == 11
        assert int.from_bytes(measurements.objects[:3], "little") == IOA_ANALOG_START
        voltage, quality = struct.unpack("<fB", measurements.objects[3:8])
        assert 13_000 < voltage < 14_600 and quality == 0
        assert answer[1].objects == ioa_bytes(IOA_BREAKER) + b"\x02"
        assert (reply.category, reply.severity) == (Category.READ, Severity.LOW)

    def test_broadcast_interrogation_answers_with_own_address(self, station):
        reply = station.handle(command(TypeId.C_IC_NA_1, 0, b"\x14", common_address=0xFFFF))
        assert {a.common_address for a in replies(reply)} == {CA}

    def test_group_interrogation_is_empty(self, station):
        answer = replies(station.handle(command(TypeId.C_IC_NA_1, 0, b"\x15")))
        assert [a.cause for a in answer] == [Cause.ACTIVATION_CON, Cause.ACTIVATION_TERMINATION]

    def test_invalid_qoi_is_refused(self, station):
        (answer,) = replies(station.handle(command(TypeId.C_IC_NA_1, 0, b"\x00")))
        assert answer.negative

    def test_open_breaker_with_double_command(self, station):
        reply = station.handle(command(TypeId.C_DC_NA_1, IOA_CMD_BREAKER, b"\x01"))
        answer = replies(reply)
        assert [a.cause for a in answer] == [
            Cause.ACTIVATION_CON,
            Cause.RETURN_INFO_REMOTE,
            Cause.ACTIVATION_TERMINATION,
        ]
        report = answer[1]
        assert report.type_id == TypeId.M_DP_TB_1
        assert report.objects == ioa_bytes(IOA_BREAKER) + b"\x01" + cp56time(NOW)
        assert not station.breaker_closed
        assert station.datastore.analog_values()[3] == 0.0
        assert reply.breaker_reported
        assert reply.details["breaker_command"] == "open"
        assert (reply.category, reply.severity) == (Category.CRITICAL_COMMAND, Severity.CRITICAL)

    def test_select_does_not_operate(self, station):
        reply = station.handle(command(TypeId.C_SC_NA_1, IOA_CMD_BREAKER, b"\x80"))
        assert [a.cause for a in replies(reply)] == [Cause.ACTIVATION_CON]
        assert station.breaker_closed
        assert reply.details["select"] is True

    def test_time_tagged_single_command(self, station):
        reply = station.handle(command(TypeId.C_SC_TA_1, IOA_CMD_RECLOSER, b"\x00" + cp56time(NOW)))
        assert not station.datastore.coils[COIL_RECLOSER_ENABLED]
        assert reply.details["command_time"] == "2026-12-08T19:30:05.250"
        assert (reply.category, reply.severity) == (Category.WRITE, Severity.HIGH)

    @pytest.mark.parametrize("dcs", [0, 3])
    def test_indeterminate_double_command_is_refused(self, station, dcs):
        (answer,) = replies(
            station.handle(command(TypeId.C_DC_NA_1, IOA_CMD_BREAKER, bytes([dcs])))
        )
        assert answer.negative and answer.cause == Cause.ACTIVATION_CON
        assert station.breaker_closed

    def test_unknown_ioa(self, station):
        (answer,) = replies(station.handle(command(TypeId.C_SC_NA_1, 9999, b"\x01")))
        assert answer.negative and answer.cause == Cause.UNKNOWN_IOA

    def test_unknown_common_address(self, station):
        reply = station.handle(
            command(TypeId.C_SC_NA_1, IOA_CMD_BREAKER, b"\x00", common_address=7)
        )
        (answer,) = replies(reply)
        assert answer.cause == Cause.UNKNOWN_COMMON_ADDRESS and answer.negative
        assert station.breaker_closed

    def test_broadcast_command_is_not_accepted(self, station):
        reply = station.handle(
            command(TypeId.C_SC_NA_1, IOA_CMD_BREAKER, b"\x00", common_address=0xFFFF)
        )
        assert replies(reply)[0].cause == Cause.UNKNOWN_COMMON_ADDRESS
        assert station.breaker_closed

    def test_wrong_cause(self, station):
        reply = station.handle(
            command(TypeId.C_SC_NA_1, IOA_CMD_BREAKER, b"\x00", cause=Cause.SPONTANEOUS)
        )
        assert replies(reply)[0].cause == Cause.UNKNOWN_CAUSE
        assert station.breaker_closed

    def test_deactivation_is_confirmed_without_effect(self, station):
        reply = station.handle(
            command(TypeId.C_SC_NA_1, IOA_CMD_BREAKER, b"\x00", cause=Cause.DEACTIVATION)
        )
        assert replies(reply)[0].cause == Cause.DEACTIVATION_CON
        assert station.breaker_closed

    @pytest.mark.parametrize("type_id", [TypeId.M_SP_NA_1, TypeId.C_SE_NA_1, 200])
    def test_unsupported_type(self, station, type_id):
        reply = station.handle(command(type_id, 1, b"\x00\x00\x00"))
        assert replies(reply)[0].cause == Cause.UNKNOWN_TYPE

    def test_float_setpoint(self, station):
        element = struct.pack("<fB", 480.4, 0)
        reply = station.handle(command(TypeId.C_SE_NC_1, IOA_SETPOINT_START, element))
        assert station.datastore.setpoint(SETPOINT_51_PICKUP) == 480
        assert [a.cause for a in replies(reply)][-1] == Cause.ACTIVATION_TERMINATION

    def test_scaled_setpoint_select_keeps_value(self, station):
        element = struct.pack("<hB", 300, 0x80)
        station.handle(command(TypeId.C_SE_NB_1, IOA_SETPOINT_START, element))
        assert station.datastore.setpoint(SETPOINT_51_PICKUP) == 420

    @pytest.mark.parametrize("value", [-1.0, 70_000.0, math.nan, math.inf])
    def test_setpoint_out_of_range(self, station, value):
        element = struct.pack("<fB", value, 0)
        reply = station.handle(command(TypeId.C_SE_NC_1, IOA_SETPOINT_START, element))
        assert replies(reply)[0].negative
        assert station.datastore.setpoint(SETPOINT_51_PICKUP) == 420

    def test_setpoint_unknown_ioa(self, station):
        element = struct.pack("<fB", 1.0, 0)
        reply = station.handle(command(TypeId.C_SE_NC_1, IOA_SETPOINT_START + 50, element))
        assert replies(reply)[0].cause == Cause.UNKNOWN_IOA

    def test_read_measurement(self, station):
        (answer,) = replies(
            station.handle(
                command(TypeId.C_RD_NA_1, IOA_ANALOG_START + 9, b"", cause=Cause.REQUEST)
            )
        )
        assert answer.type_id == TypeId.M_ME_NC_1 and answer.cause == Cause.REQUEST
        assert 59.5 < struct.unpack("<f", answer.objects[3:7])[0] < 60.5

    @pytest.mark.parametrize(
        ("ioa", "type_id"),
        [(IOA_BREAKER, TypeId.M_DP_NA_1), (1003, TypeId.M_SP_NA_1)],
    )
    def test_read_status_points(self, station, ioa, type_id):
        (answer,) = replies(station.handle(command(TypeId.C_RD_NA_1, ioa, b"", Cause.REQUEST)))
        assert answer.type_id == type_id

    def test_read_unknown_point(self, station):
        reply = station.handle(command(TypeId.C_RD_NA_1, 5555, b"", cause=Cause.REQUEST))
        assert replies(reply)[0].cause == Cause.UNKNOWN_IOA

    def test_system_command_needs_ioa_zero(self, station):
        reply = station.handle(command(TypeId.C_IC_NA_1, 7, b"\x14"))
        assert replies(reply)[0].cause == Cause.UNKNOWN_IOA

    def test_clock_sync(self, station):
        reply = station.handle(command(TypeId.C_CS_NA_1, 0, cp56time(NOW)))
        assert replies(reply)[0].cause == Cause.ACTIVATION_CON
        assert reply.details["clock"] == "2026-12-08T19:30:05.250"
        assert (reply.category, reply.severity) == (Category.WRITE, Severity.MEDIUM)

    def test_reset_process_is_critical(self, station):
        reply = station.handle(command(TypeId.C_RP_NA_1, 0, b"\x01"))
        assert reply.category is Category.CRITICAL_COMMAND
        assert reply.details["qrp"] == 1

    def test_counter_interrogation_without_counters(self, station):
        answer = replies(station.handle(command(TypeId.C_CI_NA_1, 0, b"\x05")))
        assert [a.cause for a in answer] == [Cause.ACTIVATION_CON, Cause.ACTIVATION_TERMINATION]
