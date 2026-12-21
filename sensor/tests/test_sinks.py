import asyncio
import io
import json

from gridtrap_sensor import sinks
from gridtrap_sensor.events import Category, Event, EventType, Severity
from gridtrap_sensor.sinks import FanoutSink, JsonlWriter, QueuedSink


def make_event(n: int) -> Event:
    return Event(
        session_id=f"s{n}",
        src_ip="198.51.100.7",
        src_port=40000 + n,
        event_type=EventType.CONNECTION_OPEN,
        category=Category.CONNECTION,
        severity=Severity.INFO,
        sensor_id="test",
    )


class StalledWriter:
    def __init__(self) -> None:
        self.release = asyncio.Event()
        self.batches: list[list[str]] = []

    async def write_batch(self, lines: list[str]) -> None:
        await self.release.wait()
        self.batches.append(lines)


async def test_jsonl_writes_one_event_per_line():
    stream = io.StringIO()
    sink = QueuedSink(JsonlWriter(stream))
    for n in range(3):
        await sink.emit(make_event(n))
    await sink.close()
    lines = stream.getvalue().splitlines()
    assert [json.loads(line)["session_id"] for line in lines] == ["s0", "s1", "s2"]
    assert json.loads(lines[0])["schema_version"] == 1


async def test_queue_full_drops_instead_of_blocking():
    stream = io.StringIO()
    sink = QueuedSink(JsonlWriter(stream), max_pending=2)
    for n in range(5):
        await sink.emit(make_event(n))
    await sink.close()
    assert sink.dropped == 3
    assert len(stream.getvalue().splitlines()) == 2


async def test_stalled_destination_never_blocks_emit(monkeypatch):
    monkeypatch.setattr(sinks, "CLOSE_DRAIN_TIMEOUT_S", 0.1)
    writer = StalledWriter()
    sink = QueuedSink(writer, max_pending=10)
    async with asyncio.timeout(1):
        for n in range(100):
            await sink.emit(make_event(n))
    assert sink.dropped == 90
    await sink.close()
    assert writer.batches == []


async def test_drained_batch_is_delivered_after_destination_recovers():
    writer = StalledWriter()
    sink = QueuedSink(writer)
    for n in range(3):
        await sink.emit(make_event(n))
    await asyncio.sleep(0)
    writer.release.set()
    await sink.close()
    assert sum(len(batch) for batch in writer.batches) == 3


async def test_fanout_delivers_to_every_sink():
    first, second = io.StringIO(), io.StringIO()
    sink = FanoutSink(QueuedSink(JsonlWriter(first)), QueuedSink(JsonlWriter(second)))
    await sink.emit(make_event(1))
    await sink.close()
    assert first.getvalue() == second.getvalue() != ""
