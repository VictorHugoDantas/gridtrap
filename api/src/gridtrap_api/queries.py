"""Consultas de leitura no PostGIS.

SQL escrito à mão e parametrizado: o asyncpg envia os valores separados do texto da
consulta (protocolo estendido), então nenhum filtro vindo do cliente é interpolado no SQL.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

import asyncpg

from .pagination import EventCursor
from .schemas import (
    ActivityAssessment,
    ActivityBucket,
    AsnBucket,
    AttackEvent,
    AttackEventPage,
    CountBucket,
    PointGeometry,
    SessionEvent,
    SessionTimeline,
    SourceFeature,
    SourceFeatureCollection,
    SourceProperties,
    StatsSummary,
)

IpMask = Callable[[object], str]
SEVERITY_BY_RANK = ("info", "low", "medium", "high", "critical")


@dataclass(frozen=True)
class TimeWindow:
    since: datetime
    until: datetime


@dataclass(frozen=True)
class BoundingBox:
    west: float
    south: float
    east: float
    north: float


@dataclass(frozen=True)
class EventFilter:
    category: str | None = None
    severity: str | None = None
    country_code: str | None = None
    protocol: str | None = None


# (observed_at, id) < ($1, $2) é comparação de linha: casa com o índice
# (observed_at DESC, id DESC) e desempata eventos com o mesmo timestamp. Na primeira página
# o cursor é (until, 0), que equivale a observed_at < until.
LIST_EVENTS_SQL = """
SELECT id, observed_at, sensor_id, protocol, session_id, event_type, category, severity,
       src_ip, country_code, city, asn, as_org,
       ST_X(location::geometry) AS longitude,
       ST_Y(location::geometry) AS latitude,
       left(details->>'function_name', 64) AS function_name
FROM sensor_event
WHERE (observed_at, id) < ($1, $2)
  AND observed_at >= $3
  AND ($4::text IS NULL OR category = $4)
  AND ($5::text IS NULL OR severity = $5)
  AND ($6::text IS NULL OR country_code = $6)
  AND ($7::text IS NULL OR protocol = $7)
ORDER BY observed_at DESC, id DESC
LIMIT $8
"""

SESSION_TIMELINE_SQL = """
SELECT id, observed_at, sensor_id, protocol, event_type, category, severity,
       src_ip, country_code, asn, as_org, details
FROM sensor_event
WHERE session_id = $1
ORDER BY observed_at, id
LIMIT $2
"""

SESSION_ACTIVITY_SQL = """
SELECT a.status, a.source, a.intent, a.sophistication, a.confidence, a.techniques, a.summary,
       a.model, a.sessions, a.requests, a.protocols, a.max_severity, a.first_seen, a.last_seen,
       a.classified_at
FROM activity_session s
JOIN activity a ON a.id = s.activity_id
WHERE s.session_id = $1
"""

# O GeoLite2 devolve o centroide da cidade, então eventos da mesma cidade caem no mesmo
# ponto. Agrupar por coordenada vira uma feature por cidade em vez de uma por evento.
SOURCES_SELECT = """
SELECT ST_X(location::geometry) AS longitude,
       ST_Y(location::geometry) AS latitude,
       count(*) AS events,
       count(DISTINCT src_ip) AS sources,
       min(country_code) AS country_code,
       min(city) AS city,
       max(CASE severity
             WHEN 'info' THEN 0 WHEN 'low' THEN 1 WHEN 'medium' THEN 2
             WHEN 'high' THEN 3 ELSE 4
           END) AS severity_rank,
       max(observed_at) AS last_seen
FROM sensor_event
WHERE observed_at >= $1 AND observed_at < $2 AND location IS NOT NULL
"""

SOURCES_GROUP = """
GROUP BY 1, 2
ORDER BY events DESC
LIMIT $3
"""

# Em GEOGRAPHY as arestas do envelope são arcos de círculo máximo, não linhas de latitude
# constante. Para uma janela de mapa a diferença perto das bordas norte e sul é aceitável e
# o filtro usa o índice GIST de `location`.
SOURCES_SQL = SOURCES_SELECT + SOURCES_GROUP
SOURCES_IN_BBOX_SQL = (
    SOURCES_SELECT
    + "  AND ST_Intersects(location, ST_MakeEnvelope($4, $5, $6, $7, 4326)::geography)\n"
    + SOURCES_GROUP
)

SUMMARY_TOTALS_SQL = """
SELECT count(*) AS events,
       count(DISTINCT src_ip) AS sources,
       count(DISTINCT session_id) AS sessions
FROM sensor_event
WHERE observed_at >= $1 AND observed_at < $2
"""

SUMMARY_BY_CATEGORY_SQL = """
SELECT category AS key, count(*) AS events
FROM sensor_event
WHERE observed_at >= $1 AND observed_at < $2
GROUP BY category
ORDER BY events DESC, key
"""

SUMMARY_BY_SEVERITY_SQL = """
SELECT severity AS key, count(*) AS events
FROM sensor_event
WHERE observed_at >= $1 AND observed_at < $2
GROUP BY severity
ORDER BY events DESC, key
"""

SUMMARY_BY_PROTOCOL_SQL = """
SELECT protocol AS key, count(*) AS events
FROM sensor_event
WHERE observed_at >= $1 AND observed_at < $2
GROUP BY protocol
ORDER BY events DESC, key
"""

# Conta atividades, não eventos: uma varredura com mil leituras pesa o mesmo que uma sessão.
SUMMARY_BY_INTENT_SQL = """
SELECT intent AS key, count(*) AS activities
FROM activity
WHERE status = 'classified' AND last_seen >= $1 AND last_seen < $2
GROUP BY intent
ORDER BY activities DESC, key
"""

SUMMARY_TOP_COUNTRIES_SQL = """
SELECT country_code AS key, count(*) AS events
FROM sensor_event
WHERE observed_at >= $1 AND observed_at < $2 AND country_code IS NOT NULL
GROUP BY country_code
ORDER BY events DESC, key
LIMIT $3
"""

SUMMARY_TOP_ASNS_SQL = """
SELECT asn, min(as_org) AS as_org, count(*) AS events
FROM sensor_event
WHERE observed_at >= $1 AND observed_at < $2 AND asn IS NOT NULL
GROUP BY asn
ORDER BY events DESC, asn
LIMIT $3
"""


async def list_events(
    pool: asyncpg.Pool,
    window: TimeWindow,
    filters: EventFilter,
    cursor: EventCursor | None,
    limit: int,
    mask: IpMask,
) -> AttackEventPage:
    after = cursor or EventCursor(window.until, 0)
    rows = await pool.fetch(
        LIST_EVENTS_SQL,
        after.observed_at,
        after.id,
        window.since,
        filters.category,
        filters.severity,
        filters.country_code,
        filters.protocol,
        limit + 1,
    )
    page = rows[:limit]
    items = [AttackEvent(**_without_ip(row), src_network=mask(row["src_ip"])) for row in page]
    next_cursor = None
    if len(rows) > limit:
        last = page[-1]
        next_cursor = EventCursor(last["observed_at"], last["id"]).encode()
    return AttackEventPage(items=items, next_cursor=next_cursor)


async def session_timeline(
    pool: asyncpg.Pool, session_id: str, limit: int, mask: IpMask
) -> SessionTimeline | None:
    rows = await pool.fetch(SESSION_TIMELINE_SQL, session_id, limit + 1)
    if not rows:
        return None
    activity = await pool.fetchrow(SESSION_ACTIVITY_SQL, session_id)
    page = rows[:limit]
    first = page[0]
    return SessionTimeline(
        session_id=session_id,
        sensor_id=first["sensor_id"],
        protocol=first["protocol"],
        src_network=mask(first["src_ip"]),
        country_code=first["country_code"],
        asn=first["asn"],
        as_org=first["as_org"],
        first_seen=first["observed_at"],
        last_seen=page[-1]["observed_at"],
        events=[SessionEvent(**dict(row)) for row in page],
        truncated=len(rows) > limit,
        activity=None if activity is None else ActivityAssessment(**dict(activity)),
    )


async def attack_sources(
    pool: asyncpg.Pool, window: TimeWindow, bbox: BoundingBox | None, limit: int
) -> SourceFeatureCollection:
    if bbox is None:
        rows = await pool.fetch(SOURCES_SQL, window.since, window.until, limit)
    else:
        rows = await pool.fetch(
            SOURCES_IN_BBOX_SQL,
            window.since,
            window.until,
            limit,
            bbox.west,
            bbox.south,
            bbox.east,
            bbox.north,
        )
    features = [
        SourceFeature(
            geometry=PointGeometry(coordinates=(row["longitude"], row["latitude"])),
            properties=SourceProperties(
                events=row["events"],
                sources=row["sources"],
                country_code=row["country_code"],
                city=row["city"],
                max_severity=SEVERITY_BY_RANK[row["severity_rank"]],
                last_seen=row["last_seen"],
            ),
        )
        for row in rows
    ]
    return SourceFeatureCollection(features=features)


async def stats_summary(pool: asyncpg.Pool, window: TimeWindow, top: int) -> StatsSummary:
    bounds = (window.since, window.until)
    async with pool.acquire() as conn:
        # Sete consultas, um snapshot: sem REPEATABLE READ um evento inserido entre elas
        # faria os totais não baterem com a soma das categorias.
        async with conn.transaction(isolation="repeatable_read", readonly=True):
            totals = await conn.fetchrow(SUMMARY_TOTALS_SQL, *bounds)
            by_category = await conn.fetch(SUMMARY_BY_CATEGORY_SQL, *bounds)
            by_severity = await conn.fetch(SUMMARY_BY_SEVERITY_SQL, *bounds)
            by_protocol = await conn.fetch(SUMMARY_BY_PROTOCOL_SQL, *bounds)
            by_intent = await conn.fetch(SUMMARY_BY_INTENT_SQL, *bounds)
            countries = await conn.fetch(SUMMARY_TOP_COUNTRIES_SQL, *bounds, top)
            asns = await conn.fetch(SUMMARY_TOP_ASNS_SQL, *bounds, top)
    return StatsSummary(
        since=window.since,
        until=window.until,
        events=totals["events"],
        sources=totals["sources"],
        sessions=totals["sessions"],
        by_category=[CountBucket(**dict(row)) for row in by_category],
        by_severity=[CountBucket(**dict(row)) for row in by_severity],
        by_protocol=[CountBucket(**dict(row)) for row in by_protocol],
        by_intent=[ActivityBucket(**dict(row)) for row in by_intent],
        top_countries=[CountBucket(**dict(row)) for row in countries],
        top_asns=[AsnBucket(**dict(row)) for row in asns],
    )


def _without_ip(row: asyncpg.Record) -> dict[str, object]:
    data = dict(row)
    del data["src_ip"]
    return data
