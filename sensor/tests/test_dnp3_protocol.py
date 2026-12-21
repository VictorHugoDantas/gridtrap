import math
import random
import struct

import pytest

from gridtrap_sensor.dnp3.application import (
    AppError,
    AppFunction,
    Iin1,
    Iin2,
    Qualifier,
    analog_value,
    build_response,
    parse_request,
)
from gridtrap_sensor.dnp3.link import (
    LinkError,
    build_frame,
    dnp3_crc,
    extract_user_data,
    parse_link_header,
)
from gridtrap_sensor.dnp3.outstation import (
    SELECT_TIMEOUT_S,
    DNP3Outstation,
    SelectState,
)
from gridtrap_sensor.dnp3.transport import (
    MAX_FRAGMENT_SIZE,
    TransportError,
    TransportReassembler,
    TransportSegment,
    parse_segment,
    segment_fragment,
)
from gridtrap_sensor.events import Category, Severity
from gridtrap_sensor.substation import SETPOINT_51_PICKUP, SubstationDatastore


def crob(index: int, code: int, count: int = 1, qualifier: int = 0x28) -> bytes:
    width = 1 if qualifier == 0x17 else 2
    return (
        bytes([12, 1, qualifier])
        + (1).to_bytes(width, "little")
        + index.to_bytes(width, "little")
        + bytes([code, count])
        + struct.pack("<II", 100, 0)
        + b"\x00"
    )


def analog_output(index: int, value: float, variation: int = 3) -> bytes:
    fmt = {1: "<i", 2: "<h", 3: "<f"}[variation]
    return bytes([41, variation, 0x17, 1, index]) + struct.pack(fmt, value) + b"\x00"


def request(function: int, objects: bytes = b"", seq: int = 0) -> bytes:
    return bytes([0xC0 | seq, function]) + objects


class TestLink:
    def test_crc_check_value(self):
        assert dnp3_crc(b"123456789") == 0xEA82

    @pytest.mark.parametrize("size", [0, 1, 16, 17, 32, 250])
    def test_frame_round_trip(self, size):
        data = bytes(range(256))[:size]
        frame = build_frame(0xC4, 10, 1, data)
        header = parse_link_header(frame[:10])
        assert (header.destination, header.source, header.length) == (10, 1, 5 + size)
        assert header.from_master and header.primary and header.function == 4
        assert len(frame) == 10 + header.body_size
        assert extract_user_data(header, frame[10:]) == data

    def test_rejects_oversized_user_data(self):
        with pytest.raises(ValueError):
            build_frame(0xC4, 10, 1, b"\x00" * 251)

    @pytest.mark.parametrize(
        "mutate",
        [
            lambda f: b"\x05\x65" + f[2:],
            lambda f: f[:8] + bytes([f[8] ^ 1]) + f[9:],
            lambda f: f[:9],
        ],
    )
    def test_rejects_bad_header(self, mutate):
        with pytest.raises(LinkError):
            parse_link_header(mutate(build_frame(0xC9, 10, 1))[:10])

    def test_rejects_short_length(self):
        head = b"\x05\x64\x04\xc9\x0a\x00\x01\x00"
        with pytest.raises(LinkError):
            parse_link_header(head + dnp3_crc(head).to_bytes(2, "little"))

    def test_block_crc_is_checked(self):
        frame = bytearray(build_frame(0xC4, 10, 1, b"\x00" * 20))
        frame[30] ^= 0xFF
        header = parse_link_header(bytes(frame[:10]))
        with pytest.raises(LinkError, match="bloco 1"):
            extract_user_data(header, bytes(frame[10:]))
        with pytest.raises(LinkError):
            extract_user_data(header, bytes(frame[10:-1]))


class TestTransport:
    def test_reassembles_segments(self):
        reassembler = TransportReassembler()
        assert reassembler.push(TransportSegment(False, True, 62, b"ab")) is None
        assert reassembler.push(TransportSegment(False, False, 63, b"cd")) is None
        assert reassembler.push(TransportSegment(True, False, 0, b"ef")) == b"abcdef"

    def test_out_of_sequence_is_discarded(self):
        reassembler = TransportReassembler()
        reassembler.push(TransportSegment(False, True, 0, b"ab"))
        with pytest.raises(TransportError):
            reassembler.push(TransportSegment(True, False, 5, b"cd"))
        with pytest.raises(TransportError):
            reassembler.push(TransportSegment(True, False, 1, b"cd"))

    def test_fragment_size_is_bounded(self):
        reassembler = TransportReassembler()
        with pytest.raises(TransportError):
            reassembler.push(TransportSegment(True, True, 0, b"\x00" * (MAX_FRAGMENT_SIZE + 1)))

    def test_segmentation_marks_first_and_last(self):
        segments = segment_fragment(b"\x00" * 500, first_seq=63)
        parsed = [parse_segment(s) for s in segments]
        assert [(p.fir, p.fin, p.seq) for p in parsed] == [
            (True, False, 63),
            (False, False, 0),
            (False, True, 1),
        ]
        assert sum(len(p.payload) for p in parsed) == 500

    def test_empty_segment_is_rejected(self):
        with pytest.raises(TransportError):
            parse_segment(b"")


class TestApplication:
    def test_parses_every_range_qualifier(self):
        parsed = parse_request(
            request(
                AppFunction.READ,
                bytes([1, 2, 0x00, 1, 3])
                + bytes([30, 5, 0x01, 0, 0, 10, 0])
                + bytes([60, 1, 0x06])
                + bytes([30, 1, 0x07, 4])
                + bytes([1, 1, 0x08, 2, 0]),
                seq=9,
            )
        )
        assert parsed.seq == 9 and parsed.single_fragment
        assert [h.label for h in parsed.headers] == ["g1v2", "g30v5", "g60v1", "g30v1", "g1v1"]
        assert list(parsed.headers[0].indices(7)) == [1, 2, 3]
        assert list(parsed.headers[2].indices(3)) == [0, 1, 2]
        assert list(parsed.headers[3].indices(11)) == [0, 1, 2, 3]
        assert list(parsed.headers[4].indices(1)) == [0]
        with pytest.raises(AppError):
            parsed.headers[1].indices(5)

    def test_parses_index_prefixed_controls(self):
        parsed = parse_request(request(AppFunction.OPERATE, crob(2, 0x41)))
        (header,) = parsed.headers
        assert header.qualifier == Qualifier.INDEX_16_COUNT_16
        assert header.items[0][0] == 2 and header.items[0][1][0] == 0x41

    def test_parses_packed_bits_write(self):
        (header,) = parse_request(request(AppFunction.WRITE, bytes([80, 1, 0, 7, 7, 0]))).headers
        assert header.items == ((7, b"\x00"),)

    @pytest.mark.parametrize(
        ("objects", "iin"),
        [
            (bytes([1, 2, 0x00, 5, 3]), Iin2.PARAMETER_ERROR),
            (bytes([1, 2, 0x5B, 1]), Iin2.PARAMETER_ERROR),
            (bytes([1, 2]), Iin2.PARAMETER_ERROR),
            (bytes([12, 1, 0x28, 1, 0, 0, 0, 0x41]), Iin2.PARAMETER_ERROR),
            (bytes([20, 1, 0x17, 1, 0, 0]), Iin2.OBJECT_UNKNOWN),
        ],
    )
    def test_rejects_bad_headers(self, objects, iin):
        with pytest.raises(AppError) as err:
            parse_request(request(AppFunction.DIRECT_OPERATE, objects))
        assert err.value.iin == iin

    def test_rejects_short_fragment(self):
        with pytest.raises(AppError):
            parse_request(b"\xc0")

    def test_analog_encodings(self):
        assert analog_value(13_800.4, 30, 1) == b"\x01" + struct.pack("<i", 13_800)
        assert analog_value(-2.5, 30, 4) == struct.pack("<h", -2)
        assert analog_value(40_000, 30, 2) == b"\x21" + struct.pack("<h", 32_767)
        assert analog_value(0.965, 30, 5) == b"\x01" + struct.pack("<f", 0.965)
        assert analog_value(420, 40, 3) == b"\x01" + struct.pack("<f", 420)

    def test_response_header(self):
        response = build_response(5, Iin1.DEVICE_RESTART, Iin2.OBJECT_UNKNOWN, b"\xaa")
        assert response == bytes([0xC5, 0x81, 0x80, 0x02, 0xAA])


@pytest.fixture
def clock():
    return [100.0]


@pytest.fixture
def outstation(clock):
    datastore = SubstationDatastore(rng=random.Random(3), clock=lambda: 0)
    return DNP3Outstation(datastore, 10, clock=lambda: clock[0], wall_clock=lambda: 1_700_000_000.5)


def iin(response: bytes) -> tuple[int, int]:
    return response[2], response[3]


class TestOutstation:
    def test_integrity_poll(self, outstation):
        reply = outstation.handle(
            request(AppFunction.READ, bytes([60, 2, 6, 60, 3, 6, 60, 4, 6, 60, 1, 6])),
            SelectState(),
        )
        response = reply.response
        assert response[:2] == bytes([0xC0, 0x81])
        assert iin(response) == (Iin1.DEVICE_RESTART, 0)
        objects = response[4:]
        assert objects[:5] == bytes([1, 2, 0, 0, 6])
        assert objects[5] == 0x81  # disjuntor fechado: ONLINE + STATE
        assert bytes([30, 5, 0, 0, 10]) in objects
        assert bytes([40, 3, 0, 0, 4]) in objects
        assert (reply.category, reply.severity) == (Category.READ, Severity.LOW)

    def test_write_clears_restart_indication(self, outstation):
        reply = outstation.handle(
            request(AppFunction.WRITE, bytes([80, 1, 0, 7, 7, 0])), SelectState()
        )
        assert iin(reply.response) == (0, 0)
        assert not outstation.restart_pending

    @pytest.mark.parametrize(
        ("objects", "expected"),
        [
            (bytes([80, 1, 0, 7, 7, 1]), Iin2.PARAMETER_ERROR),
            (bytes([12, 1, 0x17, 1, 0]) + b"\x00" * 11, Iin2.OBJECT_UNKNOWN),
        ],
    )
    def test_invalid_write(self, outstation, objects, expected):
        reply = outstation.handle(request(AppFunction.WRITE, objects), SelectState())
        assert iin(reply.response)[1] == expected
        assert outstation.restart_pending

    def test_time_write(self, outstation):
        objects = bytes([50, 1, 0x07, 1]) + (1_700_000_000_000).to_bytes(6, "little")
        reply = outstation.handle(request(AppFunction.WRITE, objects), SelectState())
        assert reply.details["time_ms"] == 1_700_000_000_000

    def test_device_attributes_are_fingerprinting(self, outstation):
        reply = outstation.handle(request(AppFunction.READ, bytes([0, 254, 6])), SelectState())
        assert b"Voltara Automation" in reply.response
        assert bytes([0, 252, 0, 0, 0, 1, 18]) in reply.response
        assert (reply.category, reply.severity) == (Category.FINGERPRINT, Severity.MEDIUM)

    def test_unknown_objects_still_answer(self, outstation):
        reply = outstation.handle(
            request(AppFunction.READ, bytes([20, 1, 6, 0, 255, 6, 1, 2, 0, 0, 0])), SelectState()
        )
        assert iin(reply.response)[1] == Iin2.OBJECT_UNKNOWN
        assert reply.response.endswith(bytes([1, 2, 0, 0, 0, 0x81]))

    def test_read_out_of_range(self, outstation):
        reply = outstation.handle(
            request(AppFunction.READ, bytes([30, 1, 0, 0, 40])), SelectState()
        )
        assert iin(reply.response)[1] == Iin2.PARAMETER_ERROR

    @pytest.mark.parametrize(
        ("objects", "prefix"),
        [
            (bytes([1, 1, 6]), bytes([1, 1, 0, 0, 6])),
            (bytes([10, 0, 6]), bytes([10, 2, 0, 0, 2])),
            (bytes([30, 0, 0x07, 2]), bytes([30, 5, 0, 0, 1])),
            (bytes([40, 1, 0x00, 1, 1]), bytes([40, 1, 0, 1, 1])),
            (bytes([50, 1, 0x07, 1]), bytes([50, 1, 0x07, 1])),
            (bytes([60, 3, 6]), b""),
        ],
    )
    def test_static_reads(self, outstation, objects, prefix):
        reply = outstation.handle(request(AppFunction.READ, objects), SelectState())
        assert iin(reply.response)[1] == 0
        assert reply.response[4:].startswith(prefix)

    def test_select_before_operate_trips_breaker(self, outstation, clock):
        select = SelectState()
        selected = outstation.handle(request(AppFunction.SELECT, crob(0, 0x81), seq=3), select)
        assert outstation.datastore.breaker_closed
        assert selected.response[-1] == 0
        clock[0] += 2
        operated = outstation.handle(request(AppFunction.OPERATE, crob(0, 0x81), seq=4), select)
        assert not outstation.datastore.breaker_closed
        assert operated.response[4:-1] == crob(0, 0x81)[:-1]
        assert operated.details["breaker_command"] == "open"
        assert (operated.category, operated.severity) == (
            Category.CRITICAL_COMMAND,
            Severity.CRITICAL,
        )

    @pytest.mark.parametrize(
        ("select_seq", "operate_seq", "elapsed", "operate_code"),
        [
            (None, 4, 0, 0x81),
            (3, 5, 0, 0x81),
            (3, 4, SELECT_TIMEOUT_S + 1, 0x81),
            (3, 4, 0, 0x41),
        ],
    )
    def test_operate_without_matching_select(
        self, outstation, clock, select_seq, operate_seq, elapsed, operate_code
    ):
        select = SelectState()
        if select_seq is not None:
            outstation.handle(request(AppFunction.SELECT, crob(0, 0x81), seq=select_seq), select)
        clock[0] += elapsed
        reply = outstation.handle(
            request(AppFunction.OPERATE, crob(0, operate_code), seq=operate_seq), select
        )
        assert reply.response[-1] == 2  # NO_SELECT
        assert outstation.datastore.breaker_closed

    def test_operate_consumes_selection(self, outstation):
        select = SelectState()
        outstation.handle(request(AppFunction.SELECT, crob(1, 0x04), seq=1), select)
        outstation.handle(request(AppFunction.OPERATE, crob(1, 0x04), seq=2), select)
        assert select.objects == ()

    def test_direct_operate_latches_recloser(self, outstation):
        reply = outstation.handle(
            request(AppFunction.DIRECT_OPERATE, crob(1, 0x04, qualifier=0x17)), SelectState()
        )
        assert not outstation.datastore.coils[1]
        assert (reply.category, reply.severity) == (Category.WRITE, Severity.HIGH)

    def test_direct_operate_without_response(self, outstation):
        reply = outstation.handle(
            request(AppFunction.DIRECT_OPERATE_NR, crob(2, 0x03)), SelectState()
        )
        assert reply.response is None
        assert outstation.datastore.coils[2]

    @pytest.mark.parametrize(("index", "code"), [(7, 0x81), (0, 0x01), (0, 0x00)])
    def test_unsupported_crob(self, outstation, index, code):
        reply = outstation.handle(
            request(AppFunction.DIRECT_OPERATE, crob(index, code)), SelectState()
        )
        assert reply.response[-1] == 4
        assert outstation.datastore.breaker_closed

    def test_crob_with_zero_count_does_nothing(self, outstation):
        reply = outstation.handle(
            request(AppFunction.DIRECT_OPERATE, crob(0, 0x81, count=0)), SelectState()
        )
        assert reply.response[-1] == 0
        assert outstation.datastore.breaker_closed

    @pytest.mark.parametrize("variation", [1, 2, 3])
    def test_analog_output_changes_setpoint(self, outstation, variation):
        outstation.handle(
            request(AppFunction.DIRECT_OPERATE, analog_output(0, 300, variation)), SelectState()
        )
        assert outstation.datastore.setpoint(SETPOINT_51_PICKUP) == 300

    @pytest.mark.parametrize(("index", "value"), [(9, 1.0), (0, -5.0), (0, 1e9), (0, math.nan)])
    def test_rejected_analog_output(self, outstation, index, value):
        reply = outstation.handle(
            request(AppFunction.DIRECT_OPERATE, analog_output(index, value)), SelectState()
        )
        assert reply.response[-1] == 4
        assert outstation.datastore.setpoint(SETPOINT_51_PICKUP) == 420

    @pytest.mark.parametrize(
        ("objects", "expected"),
        [
            (bytes([12, 1, 0x07, 1]) + b"\x81\x01" + b"\x00" * 9, Iin2.PARAMETER_ERROR),
            (bytes([1, 2, 6]), Iin2.OBJECT_UNKNOWN),
        ],
    )
    def test_control_with_wrong_objects(self, outstation, objects, expected):
        reply = outstation.handle(request(AppFunction.DIRECT_OPERATE, objects), SelectState())
        assert iin(reply.response)[1] == expected
        assert outstation.datastore.breaker_closed

    @pytest.mark.parametrize(
        ("function", "delay"),
        [(AppFunction.COLD_RESTART, 30_000), (AppFunction.WARM_RESTART, 5_000)],
    )
    def test_restart(self, outstation, function, delay):
        outstation.restart_pending = False
        reply = outstation.handle(request(function), SelectState())
        assert reply.restart and outstation.restart_pending
        assert reply.response[4:] == bytes([52, 2, 0x07, 1]) + struct.pack("<H", delay)
        assert reply.category is Category.CRITICAL_COMMAND

    @pytest.mark.parametrize(
        "function",
        [
            AppFunction.ENABLE_UNSOLICITED,
            AppFunction.DISABLE_UNSOLICITED,
            AppFunction.RECORD_CURRENT_TIME,
            AppFunction.DELAY_MEASURE,
        ],
    )
    def test_session_functions(self, outstation, function):
        reply = outstation.handle(request(function), SelectState())
        assert reply.response is not None
        assert (reply.category, reply.severity) == (Category.CONNECTION, Severity.INFO)

    def test_confirm_has_no_response(self, outstation):
        assert outstation.handle(request(AppFunction.CONFIRM), SelectState()).response is None

    def test_unsupported_function(self, outstation):
        reply = outstation.handle(request(AppFunction.IMMED_FREEZE), SelectState())
        assert iin(reply.response)[1] == Iin2.NO_FUNC_CODE_SUPPORT
        assert reply.category is Category.INVALID_FUNCTION
        assert outstation.handle(request(0x81), SelectState()).response is None

    def test_multi_fragment_request_is_ignored(self, outstation):
        reply = outstation.handle(bytes([0x80, AppFunction.READ, 60, 1, 6]), SelectState())
        assert reply.response is None and reply.category is Category.MALFORMED

    def test_malformed_request_gets_parameter_error(self, outstation):
        reply = outstation.handle(request(AppFunction.READ, bytes([60, 1])), SelectState())
        assert iin(reply.response)[1] == Iin2.PARAMETER_ERROR
        assert reply.category is Category.MALFORMED
