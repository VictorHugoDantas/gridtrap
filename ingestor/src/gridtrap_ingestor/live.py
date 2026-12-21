"""Mensagem publicada no canal Pub/Sub de tempo real depois do commit no banco.

O canal é fire-and-forget por definição: quem não estiver inscrito naquele instante perde a
mensagem. O histórico confiável é o PostGIS; o canal só alimenta o mapa ao vivo.
"""

from __future__ import annotations

import json
from typing import Any

from .store import EventRecord

LIVE_SCHEMA_VERSION = 1
MAX_FUNCTION_NAME = 64


def live_payload(record: EventRecord) -> str:
    event, geo = record.event, record.geo
    function_name = event.details.get("function_name")
    if not isinstance(function_name, str) or len(function_name) > MAX_FUNCTION_NAME:
        function_name = None
    payload: dict[str, Any] = {
        "schema_version": LIVE_SCHEMA_VERSION,
        "id": record.stream_id,
        "observed_at": event.ts.isoformat(),
        "sensor_id": event.sensor_id,
        "protocol": event.protocol,
        "session_id": event.session_id,
        "event_type": event.event_type,
        "category": event.category,
        "severity": event.severity,
        "src_ip": str(event.src_ip),
        "country_code": geo.country_code,
        "city": geo.city,
        "asn": geo.asn,
        "as_org": geo.as_org,
        "longitude": geo.longitude,
        "latitude": geo.latitude,
        "function_name": function_name,
    }
    return json.dumps(payload, ensure_ascii=False)
