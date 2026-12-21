"""Atividade: sessões de um mesmo IP próximas no tempo, resumidas num digest canônico.

O digest é a única coisa que o modelo vê e também a chave do cache. Ele só contém valores de
vocabulário fechado (protocolo, categoria, alvo, faixa de repetição), nomes de função
validados por expressão regular e prefixos hexadecimais. Nenhum texto livre vindo do evento
chega ao prompt.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

PROTOCOLS = ("modbus", "iec104", "dnp3")
CATEGORIES = (
    "connection",
    "fingerprint",
    "read",
    "write",
    "critical_command",
    "invalid_function",
    "malformed",
    "rate_limited",
)
SEVERITY_RANK = {"info": 0, "low": 1, "medium": 2, "high": 3, "critical": 4}

MAX_STEPS = 48
MAX_PAYLOAD_PREFIXES = 3
PAYLOAD_PREFIX_HEX = 32
MAX_CLOSE_REASONS = 6

_TOKEN = re.compile(r"^[A-Za-z0-9_]{1,48}$")
_HEX = re.compile(r"^[0-9a-f]+$")
_DNP3_OBJECT = re.compile(r"^g(\d{1,3})v\d{1,3}\b")

# Faixas de docs/mapa-de-registradores.md.
MODBUS_COILS = {0: "breaker", 1: "recloser", 2: "lockout"}
IEC104_RANGES = (
    (0, 0, "station"),
    (1001, 1007, "status_points"),
    (2001, 2011, "measurements"),
    (3001, 3001, "breaker"),
    (3002, 3002, "recloser"),
    (3003, 3003, "lockout"),
    (4001, 4005, "protection_settings"),
)
DNP3_GROUPS = {
    0: "device_attributes",
    1: "status_points",
    10: "output_status",
    12: "controls",
    30: "measurements",
    40: "protection_settings",
    41: "protection_settings",
    50: "clock",
    52: "time_delay",
    60: "class_data",
    80: "internal_indications",
}


@dataclass(frozen=True)
class SessionSpan:
    session_id: str
    src_ip: str
    started: datetime
    ended: datetime
    requests: int
    max_severity: str


@dataclass(frozen=True)
class ObservedEvent:
    session_id: str
    observed_at: datetime
    protocol: str
    event_type: str
    category: str
    details: Mapping[str, Any]


@dataclass(frozen=True)
class Step:
    protocol: str
    category: str
    function: str
    target: str
    repeat: str

    def as_dict(self) -> dict[str, str]:
        return {
            "protocol": self.protocol,
            "category": self.category,
            "function": self.function,
            "target": self.target,
            "repeat": self.repeat,
        }


@dataclass(frozen=True)
class ActivityDigest:
    protocols: tuple[str, ...]
    sessions: str
    duration: str
    steps: tuple[Step, ...]
    truncated: bool
    close_reasons: tuple[str, ...]
    payload_prefixes: tuple[str, ...]

    def as_dict(self) -> dict[str, Any]:
        return {
            "protocols": list(self.protocols),
            "sessions": self.sessions,
            "duration": self.duration,
            "steps": [step.as_dict() for step in self.steps],
            "truncated": self.truncated,
            "close_reasons": list(self.close_reasons),
            "payload_prefixes": list(self.payload_prefixes),
        }

    def canonical_json(self) -> str:
        return json.dumps(self.as_dict(), sort_keys=True, separators=(",", ":"), ensure_ascii=True)

    def signature(self, prompt_version: str) -> str:
        payload = f"{prompt_version}\n{self.canonical_json()}".encode()
        return hashlib.sha256(payload).hexdigest()

    @property
    def categories(self) -> frozenset[str]:
        return frozenset(step.category for step in self.steps)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> ActivityDigest:
        return cls(
            protocols=tuple(data["protocols"]),
            sessions=data["sessions"],
            duration=data["duration"],
            steps=tuple(Step(**step) for step in data["steps"]),
            truncated=data["truncated"],
            close_reasons=tuple(data["close_reasons"]),
            payload_prefixes=tuple(data["payload_prefixes"]),
        )


@dataclass(frozen=True)
class Activity:
    src_ip: str
    spans: tuple[SessionSpan, ...]
    digest: ActivityDigest

    @property
    def protocols(self) -> tuple[str, ...]:
        return self.digest.protocols

    @property
    def first_seen(self) -> datetime:
        return min(span.started for span in self.spans)

    @property
    def last_seen(self) -> datetime:
        return max(span.ended for span in self.spans)

    @property
    def requests(self) -> int:
        return sum(span.requests for span in self.spans)

    @property
    def max_severity(self) -> str:
        return max((span.max_severity for span in self.spans), key=SEVERITY_RANK.__getitem__)


def closed_groups(
    spans: Iterable[SessionSpan],
    idle_gap: timedelta,
    max_span: timedelta,
    horizon: datetime,
    *,
    max_sessions: int,
    incomplete: frozenset[str] = frozenset(),
) -> list[tuple[SessionSpan, ...]]:
    """Agrupa sessões por IP e devolve só os grupos que não podem mais crescer.

    Um grupo termina quando a próxima sessão começa mais de `idle_gap` depois do fim do
    grupo, ou quando ele passaria de `max_span` ou de `max_sessions`. O último grupo de cada
    IP só está fechado se atingiu `max_sessions` ou se terminou antes de `horizon - idle_gap`.
    Para os IPs em `incomplete` nem todas as sessões foram lidas, então o horizonte não vale.
    """
    by_ip: dict[str, list[SessionSpan]] = defaultdict(list)
    for span in spans:
        by_ip[span.src_ip].append(span)

    closed: list[tuple[SessionSpan, ...]] = []
    for ip, ip_spans in by_ip.items():
        ip_spans.sort(key=lambda span: span.started)
        current: list[SessionSpan] = []
        current_end = current_start = None
        for span in ip_spans:
            if current and (
                span.started - current_end > idle_gap
                or span.ended - current_start > max_span
                or len(current) >= max_sessions
            ):
                closed.append(tuple(current))
                current = []
            if not current:
                current_start, current_end = span.started, span.ended
            current.append(span)
            current_end = max(current_end, span.ended)
        if current and (
            len(current) >= max_sessions
            or (ip not in incomplete and current_end + idle_gap <= horizon)
        ):
            closed.append(tuple(current))
    return closed


class SessionAggregator:
    """Reduz os eventos de um grupo de sessões ao digest enviado ao modelo."""

    def aggregate(self, spans: tuple[SessionSpan, ...], events: list[ObservedEvent]) -> Activity:
        steps: list[Step] = []
        run_key: tuple[str, str, str, str] | None = None
        run_length = 0
        close_reasons: set[str] = set()
        payloads: list[str] = []
        protocols: set[str] = set()

        def flush() -> None:
            if run_key is not None:
                steps.append(Step(*run_key, repeat=repeat_bucket(run_length)))

        for event in events:
            protocol = event.protocol if event.protocol in PROTOCOLS else "unrecognized"
            protocols.add(protocol)
            if event.event_type == "connection_close":
                reason = _token(event.details.get("reason"))
                if reason != "none" and len(close_reasons) < MAX_CLOSE_REASONS:
                    close_reasons.add(reason)
                continue
            if event.event_type != "request":
                continue
            category = event.category if event.category in CATEGORIES else "unrecognized"
            key = (
                protocol,
                category,
                _token(event.details.get("function_name")),
                target(protocol, event.details),
            )
            if key == run_key:
                run_length += 1
            else:
                flush()
                run_key, run_length = key, 1
            if category in ("malformed", "invalid_function"):
                prefix = _payload_prefix(event.details.get("raw_hex"))
                if prefix and prefix not in payloads and len(payloads) < MAX_PAYLOAD_PREFIXES:
                    payloads.append(prefix)
        flush()

        duration = max(span.ended for span in spans) - min(span.started for span in spans)
        digest = ActivityDigest(
            protocols=tuple(sorted(protocols)),
            sessions=repeat_bucket(len(spans)),
            duration=duration_bucket(duration),
            steps=tuple(steps[:MAX_STEPS]),
            truncated=len(steps) > MAX_STEPS,
            close_reasons=tuple(sorted(close_reasons)),
            payload_prefixes=tuple(payloads),
        )
        return Activity(spans[0].src_ip, spans, digest)


def repeat_bucket(count: int) -> str:
    if count <= 1:
        return "1"
    if count <= 3:
        return "2-3"
    if count <= 10:
        return "4-10"
    if count <= 100:
        return "11-100"
    return ">100"


def duration_bucket(duration: timedelta) -> str:
    seconds = duration.total_seconds()
    if seconds < 10:
        return "<10s"
    if seconds < 300:
        return "10s-5min"
    if seconds < 3600:
        return "5min-1h"
    return ">1h"


def target(protocol: str, details: Mapping[str, Any]) -> str:
    """Ponto da RTU atingido pela requisição, em vocabulário fechado."""
    command = details.get("breaker_command")
    if command in ("open", "close"):
        return f"breaker_{command}"
    if protocol == "modbus":
        return _modbus_target(details)
    if protocol == "iec104":
        ioa = _integer(details.get("ioa"))
        if ioa is None:
            return "none"
        for low, high, name in IEC104_RANGES:
            if low <= ioa <= high:
                return name
        return "unmapped"
    if protocol == "dnp3":
        return _dnp3_target(details)
    return "none"


def _modbus_target(details: Mapping[str, Any]) -> str:
    function = _token(details.get("function_name"))
    address = _integer(details.get("address"))
    if address is None:
        return "device_identification" if "identification" in function else "none"
    if "coil" in function:
        return MODBUS_COILS.get(address, "spare_coils")
    if "discrete" in function:
        return "status_points"
    if "register" in function:
        if address < 100:
            return "measurements"
        if address < 200:
            return "protection_settings"
    return "unmapped"


def _dnp3_target(details: Mapping[str, Any]) -> str:
    objects = details.get("objects")
    if not isinstance(objects, list):
        return "none"
    names: set[str] = set()
    for label in objects[:16]:
        match = _DNP3_OBJECT.match(label) if isinstance(label, str) else None
        if match:
            names.add(DNP3_GROUPS.get(int(match.group(1)), "unmapped"))
    if not names:
        return "none"
    return "+".join(sorted(names)[:3])


def _token(value: object) -> str:
    if value is None:
        return "none"
    if isinstance(value, str) and _TOKEN.match(value):
        return value.lower()
    return "unrecognized"


def _integer(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def _payload_prefix(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    prefix = value[:PAYLOAD_PREFIX_HEX].lower()
    if not prefix or len(prefix) % 2 or not _HEX.match(prefix):
        return None
    return prefix
