import asyncio
import struct

from conftest import wait_for_event
from pymodbus.client import AsyncModbusTcpClient

from gridtrap_sensor.events import Category, EventType, Protocol


async def test_pymodbus_client_reads_and_trips_breaker(start_sensor):
    sensor, sink = await start_sensor()
    client = AsyncModbusTcpClient("127.0.0.1", port=sensor.port(Protocol.MODBUS), timeout=2)
    await client.connect()
    try:
        regs = await client.read_holding_registers(0, count=12)
        assert not regs.isError()
        assert regs.registers[10] == 1

        assert not (await client.write_coil(0, False)).isError()

        regs = await client.read_holding_registers(0, count=12)
        assert regs.registers[3] == 0
    finally:
        client.close()

    await wait_for_event(sink, EventType.CONNECTION_CLOSE)
    critical = next(e for e in sink.events if e.category == Category.CRITICAL_COMMAND)
    assert critical.details["breaker_command"] == "open"


async def test_measurements_evolve_with_scan_cycle(start_sensor):
    sensor, _ = await start_sensor(scan_period=0.01)
    before = sensor.datastore.read_input_registers(0, 3)
    await asyncio.sleep(0.2)
    assert sensor.datastore.read_input_registers(0, 3) != before


async def test_http_probe_is_logged_as_malformed(start_sensor):
    sensor, sink = await start_sensor()
    reader, writer = await asyncio.open_connection("127.0.0.1", sensor.port(Protocol.MODBUS))
    writer.write(b"GET / HTTP/1.1\r\nHost: x\r\n\r\n")
    await writer.drain()
    assert await reader.read() == b""
    writer.close()

    close = await wait_for_event(sink, EventType.CONNECTION_CLOSE)
    assert close.details["reason"] == "malformed"
    malformed = next(e for e in sink.events if e.category == Category.MALFORMED)
    assert bytes.fromhex(malformed.details["raw_hex"]).startswith(b"GET / HTTP/1.1")


async def test_port_scan_connection_without_data(start_sensor):
    sensor, sink = await start_sensor()
    _, writer = await asyncio.open_connection("127.0.0.1", sensor.port(Protocol.MODBUS))
    writer.close()
    close = await wait_for_event(sink, EventType.CONNECTION_CLOSE)
    assert close.details["requests"] == 0
    assert close.details["reason"] == "client_closed"


async def test_read_timeout(start_sensor):
    sensor, sink = await start_sensor(read_timeout=0.2)
    _, writer = await asyncio.open_connection("127.0.0.1", sensor.port(Protocol.MODBUS))
    close = await wait_for_event(sink, EventType.CONNECTION_CLOSE)
    assert close.details["reason"] == "read_timeout"
    writer.close()


async def test_truncated_frame(start_sensor):
    sensor, sink = await start_sensor()
    _, writer = await asyncio.open_connection("127.0.0.1", sensor.port(Protocol.MODBUS))
    # Length declara 6 bytes (unit + 5 de PDU), mas só 1 byte de PDU é enviado.
    writer.write(bytes.fromhex("0001000000060103"))
    await writer.drain()
    writer.close()
    close = await wait_for_event(sink, EventType.CONNECTION_CLOSE)
    assert close.details["reason"] == "truncated"


async def test_rate_limit_drops_session(start_sensor):
    sensor, sink = await start_sensor(rate_per_second=0.001, rate_burst=2)
    _, writer = await asyncio.open_connection("127.0.0.1", sensor.port(Protocol.MODBUS))
    frame = bytes.fromhex("000100000006") + struct.pack(">BBHH", 1, 3, 0, 1)
    writer.write(frame * 3)
    await writer.drain()
    close = await wait_for_event(sink, EventType.CONNECTION_CLOSE)
    assert close.details["reason"] == "rate_limited"
    writer.close()


async def test_connection_limit_per_ip(start_sensor):
    sensor, sink = await start_sensor(max_connections_per_ip=1)
    _, first = await asyncio.open_connection("127.0.0.1", sensor.port(Protocol.MODBUS))
    await wait_for_event(sink, EventType.CONNECTION_OPEN)
    reader, second = await asyncio.open_connection("127.0.0.1", sensor.port(Protocol.MODBUS))
    assert await reader.read() == b""
    assert any(e.category == Category.RATE_LIMITED for e in sink.events)
    first.close()
    second.close()


async def test_global_connection_limit(start_sensor):
    sensor, sink = await start_sensor(max_connections=1, max_connections_per_ip=10)
    _, first = await asyncio.open_connection("127.0.0.1", sensor.port(Protocol.MODBUS))
    await wait_for_event(sink, EventType.CONNECTION_OPEN)
    reader, second = await asyncio.open_connection("127.0.0.1", sensor.port(Protocol.MODBUS))
    assert await reader.read() == b""
    first.close()
    second.close()


async def test_device_identification_over_the_wire(start_sensor):
    sensor, sink = await start_sensor()
    reader, writer = await asyncio.open_connection("127.0.0.1", sensor.port(Protocol.MODBUS))
    writer.write(bytes.fromhex("002a00000005012b0e0100"))
    await writer.drain()
    header = await reader.readexactly(7)
    transaction_id, _, length, _ = struct.unpack(">HHHB", header)
    body = await reader.readexactly(length - 1)
    assert transaction_id == 0x2A
    assert b"VRTU-500" in body
    writer.close()
    await wait_for_event(sink, EventType.CONNECTION_CLOSE)
    assert any(e.category == Category.FINGERPRINT for e in sink.events)
