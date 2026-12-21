"""Contrato de entrada: o evento como o sensor publica no stream.

O stream é alimentado por uma máquina exposta à internet. Um sensor comprometido pode
publicar qualquer coisa, então todo campo é validado como entrada hostil.
"""

from __future__ import annotations

from ipaddress import IPv4Address, IPv6Address
from typing import Annotated, Any, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints, ValidationError

MAX_EVENT_BYTES = 16_384

Identifier = Annotated[str, StringConstraints(min_length=1, max_length=64, pattern=r"^[\w.-]+$")]


class SensorEvent(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal[1]
    ts: AwareDatetime
    sensor_id: Identifier
    protocol: Literal["modbus", "iec104", "dnp3"]
    session_id: Identifier
    event_type: Literal["connection_open", "request", "connection_close"]
    category: Literal[
        "connection",
        "fingerprint",
        "read",
        "write",
        "critical_command",
        "invalid_function",
        "malformed",
        "rate_limited",
    ]
    severity: Literal["info", "low", "medium", "high", "critical"]
    src_ip: IPv4Address | IPv6Address
    src_port: int = Field(ge=0, le=65535)
    details: dict[str, Any]


class ContractViolation(Exception):
    pass


def parse_event(raw: str | None) -> SensorEvent:
    if raw is None:
        raise ContractViolation("campo 'event' ausente")
    if len(raw.encode()) > MAX_EVENT_BYTES:
        raise ContractViolation(f"evento acima de {MAX_EVENT_BYTES} bytes")
    try:
        return SensorEvent.model_validate_json(raw)
    except ValidationError as err:
        raise ContractViolation(str(err)) from err
