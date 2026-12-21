from __future__ import annotations

import asyncio
import contextlib

from .config import SensorConfig
from .dnp3.outstation import DNP3Outstation
from .dnp3.session import DNP3SessionHandler
from .events import Protocol
from .iec104.session import IEC104SessionHandler
from .iec104.station import ControlledStation
from .listener import ConnectionGate, ProtocolListener, SessionHandler
from .modbus.session import ModbusSessionHandler
from .ratelimit import TokenBucketLimiter
from .sinks import EventSink
from .substation import SubstationDatastore


class RtuSensor:
    """A RTU emulada: um datastore, um ciclo de varredura e um listener por protocolo.

    Os três protocolos leem e comandam o mesmo equipamento. Um disjuntor aberto por DNP3
    aparece aberto no Modbus e gera mudança espontânea no IEC 104.
    """

    def __init__(
        self,
        config: SensorConfig,
        sink: EventSink,
        datastore: SubstationDatastore | None = None,
    ) -> None:
        self.config = config
        self.datastore = datastore or SubstationDatastore()
        gate = ConnectionGate(config.max_connections, config.max_connections_per_ip)
        limiter = TokenBucketLimiter(config.rate_per_second, config.rate_burst)
        handlers: list[tuple[int | None, SessionHandler]] = [
            (config.modbus_port, ModbusSessionHandler(self.datastore)),
            (
                config.iec104_port,
                IEC104SessionHandler(
                    ControlledStation(self.datastore, config.iec104_common_address),
                    config.iec104_cyclic_period,
                ),
            ),
            (
                config.dnp3_port,
                DNP3SessionHandler(DNP3Outstation(self.datastore, config.dnp3_address)),
            ),
        ]
        self.listeners: dict[Protocol, ProtocolListener] = {
            handler.protocol: ProtocolListener(handler, port, config, sink, gate, limiter)
            for port, handler in handlers
            if port is not None
        }
        self._scan_task: asyncio.Task[None] | None = None

    def port(self, protocol: Protocol) -> int:
        return self.listeners[protocol].port

    async def start(self) -> None:
        for listener in self.listeners.values():
            await listener.start()
        self._scan_task = asyncio.create_task(
            self.datastore.run_scan_cycle(self.config.scan_period)
        )

    async def stop(self) -> None:
        if self._scan_task is not None:
            self._scan_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._scan_task
        for listener in self.listeners.values():
            await listener.stop()
