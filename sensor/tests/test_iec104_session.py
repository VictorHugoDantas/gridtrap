import asyncio
import time

import pytest
from conftest import wait_for_event

from gridtrap_sensor.events import Category, EventType, Protocol
from gridtrap_sensor.iec104.apci import (
    FrameFormat,
    UFunction,
    build_i_frame,
    build_s_frame,
    build_u_frame,
    parse_apdu,
)
from gridtrap_sensor.iec104.asdu import Cause, TypeId, build_asdu, ioa_bytes, parse_asdu
from gridtrap_sensor.iec104.station import IOA_BREAKER, IOA_CMD_BREAKER
from gridtrap_sensor.substation import COIL_BREAKER

GENERAL_INTERROGATION = build_asdu(TypeId.C_IC_NA_1, Cause.ACTIVATION, 1, ioa_bytes(0) + b"\x14")


async def connect(sensor):
    return await asyncio.open_connection("127.0.0.1", sensor.port(Protocol.IEC104))


async def read_apdu(reader, limit=2.0):
    async with asyncio.timeout(limit):
        header = await reader.readexactly(2)
        body = await reader.readexactly(header[1])
    return parse_apdu(body)


async def send(writer, frame):
    writer.write(frame)
    await writer.drain()


async def start_dt(reader, writer):
    await send(writer, build_u_frame(UFunction.STARTDT_ACT))
    reply = await read_apdu(reader)
    assert reply.u_function is UFunction.STARTDT_CON


async def read_until(reader, predicate, limit=3.0):
    deadline = time.monotonic() + limit
    while True:
        frame = await read_apdu(reader, deadline - time.monotonic())
        if predicate(frame):
            return frame


async def test_testfr_startdt_and_interrogation(start_sensor):
    sensor, sink = await start_sensor()
    reader, writer = await connect(sensor)
    await send(writer, build_u_frame(UFunction.TESTFR_ACT))
    assert (await read_apdu(reader)).u_function is UFunction.TESTFR_CON
    await start_dt(reader, writer)

    await send(writer, build_i_frame(0, 0, GENERAL_INTERROGATION))
    frames = [await read_apdu(reader) for _ in range(5)]
    assert [f.send_seq for f in frames] == [0, 1, 2, 3, 4]
    assert {f.recv_seq for f in frames} == {1}
    causes = [parse_asdu(f.asdu).cause for f in frames]
    assert causes[0] == Cause.ACTIVATION_CON and causes[-1] == Cause.ACTIVATION_TERMINATION
    writer.close()

    await wait_for_event(sink, EventType.CONNECTION_CLOSE)
    assert {e.protocol for e in sink.events} == {Protocol.IEC104}
    interrogation = next(e for e in sink.events if e.details.get("type_id") == 100)
    assert interrogation.category is Category.READ


async def test_i_frame_before_startdt_closes(start_sensor):
    sensor, sink = await start_sensor()
    reader, writer = await connect(sensor)
    await send(writer, build_i_frame(0, 0, GENERAL_INTERROGATION))
    assert await reader.read() == b""
    close = await wait_for_event(sink, EventType.CONNECTION_CLOSE)
    assert close.details["reason"] == "i_frame_before_startdt"
    malformed = next(e for e in sink.events if e.category is Category.MALFORMED)
    assert malformed.details["function_name"] == "C_IC_NA_1"
    writer.close()


async def test_sequence_error_closes(start_sensor):
    sensor, sink = await start_sensor()
    reader, writer = await connect(sensor)
    await start_dt(reader, writer)
    await send(writer, build_i_frame(5, 0, GENERAL_INTERROGATION))
    assert await reader.read() == b""
    close = await wait_for_event(sink, EventType.CONNECTION_CLOSE)
    assert close.details["reason"] == "sequence_error"
    writer.close()


async def test_ack_of_unsent_frame_closes(start_sensor):
    sensor, sink = await start_sensor()
    reader, writer = await connect(sensor)
    await start_dt(reader, writer)
    await send(writer, build_s_frame(3))
    assert await reader.read() == b""
    close = await wait_for_event(sink, EventType.CONNECTION_CLOSE)
    assert close.details["reason"] == "invalid_ack"
    writer.close()


async def test_http_probe_is_malformed(start_sensor):
    sensor, sink = await start_sensor()
    reader, writer = await connect(sensor)
    await send(writer, b"GET / HTTP/1.1\r\n\r\n")
    assert await reader.read() == b""
    close = await wait_for_event(sink, EventType.CONNECTION_CLOSE)
    assert close.details["reason"] == "malformed"
    writer.close()


async def test_breaker_opened_over_modbus_is_reported_spontaneously(start_sensor):
    sensor, _ = await start_sensor(iec104_cyclic_period=30)
    reader, writer = await connect(sensor)
    await start_dt(reader, writer)
    sensor.datastore.write_coils(COIL_BREAKER, (0,))

    frame = await read_apdu(reader, 3)
    report = parse_asdu(frame.asdu)
    assert (report.type_id, report.cause) == (TypeId.M_DP_TB_1, Cause.SPONTANEOUS)
    assert report.objects[:4] == ioa_bytes(IOA_BREAKER) + b"\x01"
    writer.close()


async def test_own_command_is_not_reported_twice(start_sensor):
    sensor, _ = await start_sensor(iec104_cyclic_period=30)
    reader, writer = await connect(sensor)
    await start_dt(reader, writer)
    command = build_asdu(
        TypeId.C_DC_NA_1, Cause.ACTIVATION, 1, ioa_bytes(IOA_CMD_BREAKER) + b"\x01"
    )
    await send(writer, build_i_frame(0, 0, command))
    causes = [parse_asdu((await read_apdu(reader)).asdu).cause for _ in range(3)]
    assert causes == [
        Cause.ACTIVATION_CON,
        Cause.RETURN_INFO_REMOTE,
        Cause.ACTIVATION_TERMINATION,
    ]
    with pytest.raises(TimeoutError):
        await read_until(reader, lambda f: f.format is FrameFormat.I, limit=1.5)
    writer.close()


async def test_cyclic_measurements_stop_after_stopdt(start_sensor):
    sensor, _ = await start_sensor()
    reader, writer = await connect(sensor)
    await start_dt(reader, writer)
    cyclic = await read_until(reader, lambda f: f.format is FrameFormat.I)
    assert parse_asdu(cyclic.asdu).cause == Cause.PERIODIC
    assert parse_asdu(cyclic.asdu).type_id == TypeId.M_ME_NC_1

    await send(writer, build_s_frame(cyclic.send_seq + 1))
    await send(writer, build_u_frame(UFunction.STOPDT_ACT))
    await read_until(reader, lambda f: f.u_function is UFunction.STOPDT_CON)
    with pytest.raises(TimeoutError):
        await read_until(reader, lambda f: f.format is FrameFormat.I, limit=1.0)
    writer.close()


async def test_s_frame_after_w_frames_without_reply(start_sensor):
    sensor, _ = await start_sensor(iec104_cyclic_period=30)
    reader, writer = await connect(sensor)
    await start_dt(reader, writer)
    # Comando com VSQ = 2: estrutura inválida, sem resposta da estação.
    broken = build_asdu(TypeId.C_SC_NA_1, Cause.ACTIVATION, 1, b"\x00" * 8, count=2)
    await send(writer, b"".join(build_i_frame(n, 0, broken) for n in range(8)))
    ack = await read_apdu(reader)
    assert (ack.format, ack.recv_seq) == (FrameFormat.S, 8)
    writer.close()


async def test_client_that_never_acknowledges_is_dropped(start_sensor):
    sensor, sink = await start_sensor(rate_burst=100, iec104_cyclic_period=30)
    reader, writer = await connect(sensor)
    await start_dt(reader, writer)
    await send(writer, b"".join(build_i_frame(n, 0, GENERAL_INTERROGATION) for n in range(20)))
    close = await wait_for_event(sink, EventType.CONNECTION_CLOSE, limit=3)
    assert close.details["reason"] == "send_window_stalled"
    received = await reader.read()
    assert received.count(b"\x68") >= 12
    writer.close()


async def test_lib60870_client_trips_breaker(start_sensor):
    c104 = pytest.importorskip("c104")
    sensor, sink = await start_sensor(iec104_cyclic_period=30)

    def scada_session():
        client = c104.Client(tick_rate_ms=50, command_timeout_ms=2000)
        connection = client.add_connection(
            ip="127.0.0.1", port=sensor.port(Protocol.IEC104), init=c104.Init.ALL
        )
        station = connection.add_station(common_address=1)
        current = station.add_point(io_address=2004, type=c104.Type.M_ME_NC_1)
        breaker = station.add_point(io_address=IOA_CMD_BREAKER, type=c104.Type.C_DC_NA_1)
        client.start()
        try:
            deadline = time.monotonic() + 5
            while current.value == 0 and time.monotonic() < deadline:
                time.sleep(0.05)
            before = current.value
            breaker.value = c104.Double.OFF
            accepted = breaker.transmit(cause=c104.Cot.ACTIVATION)
            current.read()
            return before, accepted, current.value
        finally:
            client.stop()

    before, accepted, after = await asyncio.to_thread(scada_session)
    assert 100 < before < 400
    assert accepted
    assert after == 0
    assert not sensor.datastore.breaker_closed

    await wait_for_event(sink, EventType.CONNECTION_CLOSE, limit=3)
    critical = next(e for e in sink.events if e.category is Category.CRITICAL_COMMAND)
    assert critical.details["breaker_command"] == "open"
    assert any(e.details.get("function_name") == "C_CS_NA_1" for e in sink.events)
