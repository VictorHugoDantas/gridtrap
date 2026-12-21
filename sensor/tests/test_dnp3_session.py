import asyncio
import struct

from conftest import wait_for_event

from gridtrap_sensor.dnp3.link import build_frame, extract_user_data, parse_link_header
from gridtrap_sensor.events import Category, EventType, Protocol

MASTER, OUTSTATION = 1, 10
INTEGRITY_POLL = bytes([0xC0, 0x01, 60, 1, 6])


def user_data(app: bytes, destination=OUTSTATION, control=0xC4, transport=0xC0) -> bytes:
    return build_frame(control, destination, MASTER, bytes([transport]) + app)


async def connect(sensor):
    return await asyncio.open_connection("127.0.0.1", sensor.port(Protocol.DNP3))


async def read_frame(reader, limit=2.0):
    async with asyncio.timeout(limit):
        head = await reader.readexactly(10)
        header = parse_link_header(head)
        body = await reader.readexactly(header.body_size)
    return header, extract_user_data(header, body)


async def send(writer, data):
    writer.write(data)
    await writer.drain()


async def test_link_status_and_integrity_poll(start_sensor):
    sensor, sink = await start_sensor()
    reader, writer = await connect(sensor)
    await send(writer, build_frame(0xC9, OUTSTATION, MASTER))
    header, _ = await read_frame(reader)
    assert (header.control, header.destination, header.source) == (0x0B, MASTER, OUTSTATION)

    await send(writer, user_data(INTEGRITY_POLL))
    header, data = await read_frame(reader)
    assert header.control == 0x44
    assert data[0] & 0xC0 == 0xC0
    assert data[1:3] == bytes([0xC0, 0x81])
    writer.close()
    await wait_for_event(sink, EventType.CONNECTION_CLOSE)
    assert {e.protocol for e in sink.events} == {Protocol.DNP3}


async def test_confirmed_user_data_is_acknowledged_first(start_sensor):
    sensor, _ = await start_sensor()
    reader, writer = await connect(sensor)
    await send(writer, user_data(INTEGRITY_POLL, control=0xF3))
    ack, _ = await read_frame(reader)
    assert ack.control == 0x00
    response, _ = await read_frame(reader)
    assert response.control == 0x44
    writer.close()


async def test_wrong_address_is_silent_fingerprint(start_sensor):
    sensor, sink = await start_sensor()
    reader, writer = await connect(sensor)
    await send(writer, build_frame(0xC9, 1234, MASTER))
    await send(writer, build_frame(0xC9, OUTSTATION, MASTER))
    header, _ = await read_frame(reader)
    assert header.control == 0x0B
    writer.close()
    probe = next(e for e in sink.events if e.details.get("error") == "address_mismatch")
    assert probe.category is Category.FINGERPRINT
    assert probe.details["destination"] == 1234


async def test_bad_block_crc_is_discarded_and_session_continues(start_sensor):
    sensor, sink = await start_sensor()
    reader, writer = await connect(sensor)
    corrupted = bytearray(user_data(INTEGRITY_POLL))
    corrupted[11] ^= 0xFF
    await send(writer, bytes(corrupted) + user_data(INTEGRITY_POLL))
    header, data = await read_frame(reader)
    assert data[2] == 0x81
    writer.close()
    assert any(
        e.category is Category.MALFORMED and "CRC" in e.details.get("error", "")
        for e in sink.events
    )


async def test_bad_header_crc_closes(start_sensor):
    sensor, sink = await start_sensor()
    reader, writer = await connect(sensor)
    frame = bytearray(build_frame(0xC9, OUTSTATION, MASTER))
    frame[9] ^= 0xFF
    await send(writer, bytes(frame))
    assert await reader.read() == b""
    close = await wait_for_event(sink, EventType.CONNECTION_CLOSE)
    assert close.details["reason"] == "malformed"
    writer.close()


async def test_http_probe_is_malformed(start_sensor):
    sensor, sink = await start_sensor()
    reader, writer = await connect(sensor)
    await send(writer, b"GET / HTTP/1.1\r\n\r\n")
    assert await reader.read() == b""
    close = await wait_for_event(sink, EventType.CONNECTION_CLOSE)
    assert close.details["reason"] == "malformed"
    writer.close()


async def test_unsupported_link_function(start_sensor):
    sensor, sink = await start_sensor()
    reader, writer = await connect(sensor)
    await send(writer, build_frame(0xC1, OUTSTATION, MASTER))
    header, _ = await read_frame(reader)
    assert header.control == 0x0F
    await send(writer, build_frame(0x0B, OUTSTATION, MASTER))
    await send(writer, build_frame(0xC2, OUTSTATION, MASTER))
    header, _ = await read_frame(reader)
    assert header.control == 0x00
    writer.close()
    await wait_for_event(sink, EventType.CONNECTION_CLOSE)
    assert sum(e.category is Category.INVALID_FUNCTION for e in sink.events) == 2


async def test_broadcast_is_processed_without_reply(start_sensor):
    sensor, _ = await start_sensor()
    reader, writer = await connect(sensor)
    clear_restart = bytes([0xC0, 0x02, 80, 1, 0, 7, 7, 0])
    await send(writer, user_data(clear_restart, destination=0xFFFF))
    await send(writer, user_data(INTEGRITY_POLL))
    _, data = await read_frame(reader)
    assert data[3] == 0  # IIN1 sem DEVICE_RESTART: o WRITE em broadcast foi processado
    writer.close()


async def test_multi_segment_request(start_sensor):
    sensor, _ = await start_sensor()
    reader, writer = await connect(sensor)
    await send(writer, user_data(INTEGRITY_POLL[:2], transport=0x40))
    await send(writer, user_data(INTEGRITY_POLL[2:], transport=0x81))
    _, data = await read_frame(reader)
    assert data[2] == 0x81
    writer.close()


async def test_transport_sequence_error_is_reported(start_sensor):
    sensor, sink = await start_sensor()
    reader, writer = await connect(sensor)
    await send(writer, user_data(INTEGRITY_POLL, transport=0x85))
    await send(writer, user_data(INTEGRITY_POLL))
    await read_frame(reader)
    writer.close()
    assert any("sequência" in e.details.get("error", "") for e in sink.events)


async def test_dnp3_trip_is_seen_by_modbus(start_sensor):
    sensor, sink = await start_sensor()
    reader, writer = await connect(sensor)
    trip = bytes([0xC0, 0x05, 12, 1, 0x17, 1, 0, 0x81, 1]) + struct.pack("<II", 100, 0) + b"\x00"
    await send(writer, user_data(trip))
    _, data = await read_frame(reader)
    assert data[-1] == 0
    writer.close()

    modbus_reader, modbus_writer = await asyncio.open_connection(
        "127.0.0.1", sensor.port(Protocol.MODBUS)
    )
    modbus_writer.write(bytes.fromhex("000100000006010400030001"))
    await modbus_writer.drain()
    answer = await modbus_reader.readexactly(11)
    assert answer[-2:] == b"\x00\x00"
    modbus_writer.close()
    critical = next(e for e in sink.events if e.category is Category.CRITICAL_COMMAND)
    assert critical.protocol is Protocol.DNP3


async def test_cold_restart_drops_connection(start_sensor):
    sensor, sink = await start_sensor()
    reader, writer = await connect(sensor)
    await send(writer, user_data(bytes([0xC0, 0x0D])))
    _, data = await read_frame(reader)
    assert data[-6:] == bytes([52, 2, 0x07, 1]) + struct.pack("<H", 30_000)
    assert await reader.read() == b""
    close = await wait_for_event(sink, EventType.CONNECTION_CLOSE)
    assert close.details["reason"] == "device_restart"
    writer.close()
