"""Formato público das respostas. Cada modelo é uma lista de campos permitidos: o que não
estiver declarado aqui não sai da API, mesmo que exista no banco ou no canal ao vivo.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints

Category = Literal[
    "connection",
    "fingerprint",
    "read",
    "write",
    "critical_command",
    "invalid_function",
    "malformed",
    "rate_limited",
]
Severity = Literal["info", "low", "medium", "high", "critical"]
Protocol = Literal["modbus", "iec104", "dnp3"]
Intent = Literal[
    "port_scan",
    "non_ics_probe",
    "identification",
    "enumeration",
    "manipulation",
    "disruption",
    "tool_testing",
    "unknown",
]
Level = Literal["low", "medium", "high"]
SessionId = Annotated[str, StringConstraints(min_length=1, max_length=64, pattern=r"^[\w.-]+$")]
FunctionName = Annotated[str, StringConstraints(max_length=64)]


class PublicModel(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)


class AttackEvent(PublicModel):
    id: int
    observed_at: datetime
    sensor_id: str
    protocol: str
    session_id: str
    event_type: str
    category: Category
    severity: Severity
    src_network: str
    country_code: str | None
    city: str | None
    asn: int | None
    as_org: str | None
    longitude: float | None
    latitude: float | None
    function_name: str | None


class AttackEventPage(PublicModel):
    items: list[AttackEvent]
    next_cursor: str | None


class SessionEvent(PublicModel):
    id: int
    observed_at: datetime
    event_type: str
    category: Category
    severity: Severity
    details: dict[str, Any]


class ActivityAssessment(PublicModel):
    """Avaliação da atividade a que a sessão pertence. `summary` pode vir do modelo de
    linguagem a partir de dados do atacante: o cliente deve tratá-lo como texto puro.
    """

    status: Literal["pending", "classified", "failed"]
    source: Literal["rules", "cache", "llm"] | None
    intent: Intent | None
    sophistication: Level | None
    confidence: Level | None
    techniques: list[str]
    summary: str | None
    model: str | None
    sessions: int
    requests: int
    protocols: list[str]
    max_severity: Severity
    first_seen: datetime
    last_seen: datetime
    classified_at: datetime | None


class SessionTimeline(PublicModel):
    session_id: str
    sensor_id: str
    protocol: str
    src_network: str
    country_code: str | None
    asn: int | None
    as_org: str | None
    first_seen: datetime
    last_seen: datetime
    events: list[SessionEvent]
    truncated: bool
    activity: ActivityAssessment | None


class PointGeometry(PublicModel):
    type: Literal["Point"] = "Point"
    coordinates: tuple[float, float]


class SourceProperties(PublicModel):
    events: int
    sources: int
    country_code: str | None
    city: str | None
    max_severity: Severity
    last_seen: datetime


class SourceFeature(PublicModel):
    type: Literal["Feature"] = "Feature"
    geometry: PointGeometry
    properties: SourceProperties


class SourceFeatureCollection(PublicModel):
    type: Literal["FeatureCollection"] = "FeatureCollection"
    features: list[SourceFeature]


class CountBucket(PublicModel):
    key: str
    events: int


class AsnBucket(PublicModel):
    asn: int
    as_org: str | None
    events: int


class ActivityBucket(PublicModel):
    key: str
    activities: int


class StatsSummary(PublicModel):
    since: datetime
    until: datetime
    events: int
    sources: int
    sessions: int
    by_category: list[CountBucket]
    by_severity: list[CountBucket]
    by_protocol: list[CountBucket]
    by_intent: list[ActivityBucket]
    top_countries: list[CountBucket]
    top_asns: list[AsnBucket]


class LiveEvent(PublicModel):
    """Mensagem enviada aos clientes WebSocket. `id` é o ID do Redis Stream, não o do banco:
    o evento é publicado depois do commit, mas o ID serial não volta para o ingestor no lote.
    """

    schema_version: Literal[1]
    id: str
    observed_at: datetime
    sensor_id: str
    protocol: str
    session_id: str
    event_type: str
    category: Category
    severity: Severity
    src_network: str
    country_code: str | None
    city: str | None
    asn: int | None
    as_org: str | None
    longitude: float | None
    latitude: float | None
    function_name: FunctionName | None
