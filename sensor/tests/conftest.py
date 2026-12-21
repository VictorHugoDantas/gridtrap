import asyncio
import dataclasses
import random

import pytest

from gridtrap_sensor.config import SensorConfig
from gridtrap_sensor.events import Event
from gridtrap_sensor.rtu import RtuSensor
from gridtrap_sensor.substation import SubstationDatastore

PEAK_HOUR_EPOCH = 22 * 3600  # 19h em Brasília (UTC-3)


class RecordingSink:
    def __init__(self) -> None:
        self.events: list[Event] = []

    async def emit(self, event: Event) -> None:
        self.events.append(event)

    async def close(self) -> None:
        return None


@pytest.fixture
def datastore() -> SubstationDatastore:
    return SubstationDatastore(rng=random.Random(42), clock=lambda: PEAK_HOUR_EPOCH)


BASE_CONFIG = SensorConfig(
    host="127.0.0.1",
    modbus_port=0,
    iec104_port=0,
    dnp3_port=0,
    log_path=None,
    log_stdout=False,
    read_timeout=2,
    iec104_cyclic_period=0.3,
)


@pytest.fixture
async def start_sensor():
    sensors = []

    async def start(**overrides):
        sink = RecordingSink()
        sensor = RtuSensor(dataclasses.replace(BASE_CONFIG, **overrides), sink)
        await sensor.start()
        sensors.append(sensor)
        return sensor, sink

    yield start
    for sensor in sensors:
        await sensor.stop()


async def wait_for_event(sink, event_type, limit=2.0):
    async with asyncio.timeout(limit):
        while True:
            for event in sink.events:
                if event.event_type == event_type:
                    return event
            await asyncio.sleep(0.01)
