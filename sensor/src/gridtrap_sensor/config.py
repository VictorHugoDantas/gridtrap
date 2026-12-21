from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _optional_port(value: str | None, default: int | None) -> int | None:
    if value is None:
        return default
    return int(value) if value.strip() else None


@dataclass(frozen=True)
class SensorConfig:
    host: str = "0.0.0.0"  # noqa: S104
    modbus_port: int | None = 5020
    iec104_port: int | None = 2404
    dnp3_port: int | None = 20000
    sensor_id: str = "sensor-local"
    log_path: Path | None = Path("data/events.jsonl")
    log_stdout: bool = True
    read_timeout: float = 30.0
    max_connections: int = 200
    max_connections_per_ip: int = 5
    max_requests_per_session: int = 1_000
    rate_per_second: float = 10.0
    rate_burst: int = 20
    scan_period: float = 1.0
    iec104_common_address: int = 1
    iec104_cyclic_period: float = 15.0
    dnp3_address: int = 10
    redis_url: str | None = None
    redis_stream: str = "gridtrap:events"
    redis_maxlen: int = 1_000_000

    @classmethod
    def from_env(cls) -> SensorConfig:
        env = os.environ.get
        log_path = env("GRIDTRAP_LOG_PATH", str(cls.log_path))
        return cls(
            host=env("GRIDTRAP_HOST", cls.host),
            modbus_port=_optional_port(env("GRIDTRAP_MODBUS_PORT"), cls.modbus_port),
            iec104_port=_optional_port(env("GRIDTRAP_IEC104_PORT"), cls.iec104_port),
            dnp3_port=_optional_port(env("GRIDTRAP_DNP3_PORT"), cls.dnp3_port),
            sensor_id=env("GRIDTRAP_SENSOR_ID", cls.sensor_id),
            log_path=Path(log_path) if log_path else None,
            log_stdout=env("GRIDTRAP_LOG_STDOUT", "1") == "1",
            read_timeout=float(env("GRIDTRAP_READ_TIMEOUT", str(cls.read_timeout))),
            max_connections=int(env("GRIDTRAP_MAX_CONNECTIONS", str(cls.max_connections))),
            max_connections_per_ip=int(
                env("GRIDTRAP_MAX_CONNECTIONS_PER_IP", str(cls.max_connections_per_ip))
            ),
            max_requests_per_session=int(
                env("GRIDTRAP_MAX_REQUESTS_PER_SESSION", str(cls.max_requests_per_session))
            ),
            rate_per_second=float(env("GRIDTRAP_RATE_PER_SECOND", str(cls.rate_per_second))),
            rate_burst=int(env("GRIDTRAP_RATE_BURST", str(cls.rate_burst))),
            scan_period=float(env("GRIDTRAP_SCAN_PERIOD", str(cls.scan_period))),
            iec104_common_address=int(
                env("GRIDTRAP_IEC104_COMMON_ADDRESS", str(cls.iec104_common_address))
            ),
            iec104_cyclic_period=float(
                env("GRIDTRAP_IEC104_CYCLIC_PERIOD", str(cls.iec104_cyclic_period))
            ),
            dnp3_address=int(env("GRIDTRAP_DNP3_ADDRESS", str(cls.dnp3_address))),
            redis_url=env("GRIDTRAP_REDIS_URL") or None,
            redis_stream=env("GRIDTRAP_REDIS_STREAM", cls.redis_stream),
            redis_maxlen=int(env("GRIDTRAP_REDIS_MAXLEN", str(cls.redis_maxlen))),
        )
