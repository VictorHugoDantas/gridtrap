from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

import asyncpg

from .activity import Activity, ActivityDigest, ObservedEvent, SessionSpan
from .assessment import Assessment

# Um classificador por banco: duas instâncias agrupariam as mesmas sessões em paralelo.
CLASSIFIER_LOCK_KEY = 0x47524944_00000006

# O lote é por origem, não por sessão: um limite global de sessões pararia o classificador
# quando milhares de origens aparecem no mesmo intervalo, porque nenhum grupo fecharia antes do
# corte. Só entram origens com algo a fechar (em silêncio, no teto de sessões ou de duração),
# cada uma com no máximo $3 sessões.
UNASSIGNED_SPANS_SQL = """
WITH spans AS (
    SELECT e.session_id,
           e.src_ip,
           min(e.observed_at) AS started,
           max(e.observed_at) AS ended,
           count(*) FILTER (WHERE e.event_type = 'request') AS requests,
           max(array_position(array['info', 'low', 'medium', 'high', 'critical'], e.severity))
               AS severity_rank
    FROM sensor_event e
    WHERE e.observed_at > $1
      AND NOT EXISTS (SELECT 1 FROM activity_session a WHERE a.session_id = e.session_id)
    GROUP BY e.session_id, e.src_ip
),
sources AS (
    SELECT src_ip, count(*) > $3 AS incomplete
    FROM spans
    GROUP BY src_ip
    HAVING max(ended) <= $2 OR count(*) >= $3 OR max(ended) - min(started) >= $4
    ORDER BY min(started)
    LIMIT $5
),
ranked AS (
    SELECT s.*, src.incomplete,
           row_number() OVER (PARTITION BY s.src_ip ORDER BY s.started, s.session_id) AS n
    FROM spans s
    JOIN sources src USING (src_ip)
)
SELECT session_id,
       host(src_ip) AS src_ip,
       started,
       ended,
       requests,
       (array['info', 'low', 'medium', 'high', 'critical'])[severity_rank] AS max_severity,
       incomplete
FROM ranked
WHERE n <= $3
ORDER BY src_ip, started
"""

SESSION_EVENTS_SQL = """
SELECT session_id, observed_at, protocol, event_type, category, details
FROM sensor_event
WHERE session_id = ANY($1::text[])
ORDER BY observed_at, id
LIMIT $2
"""

INSERT_ACTIVITY_SQL = """
INSERT INTO activity (
    src_ip, first_seen, last_seen, protocols, sessions, requests, max_severity, signature,
    digest, status, source, intent, sophistication, confidence, techniques, summary, model,
    classified_at
)
VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14, $15, $16, $17,
        CASE WHEN $10 = 'classified' THEN now() END)
RETURNING id
"""

INSERT_SESSIONS_SQL = """
INSERT INTO activity_session (session_id, activity_id)
SELECT unnest($1::text[]), $2
"""

CACHE_LOOKUP_SQL = """
UPDATE assessment_cache SET hits = hits + 1
WHERE signature = $1
RETURNING assessment, model
"""

CACHE_STORE_SQL = """
INSERT INTO assessment_cache (signature, assessment, model)
VALUES ($1, $2, $3)
ON CONFLICT (signature) DO NOTHING
"""

PENDING_SQL = """
SELECT id, digest
FROM activity
WHERE status = 'pending'
ORDER BY array_position(array['critical', 'high', 'medium', 'low', 'info'], max_severity),
         first_seen
LIMIT $1
"""

COMPLETE_SQL = """
UPDATE activity
SET status = 'classified', signature = $2, source = $3, intent = $4, sophistication = $5,
    confidence = $6, techniques = $7, summary = $8, model = $9, classified_at = now(),
    last_error = NULL
WHERE id = $1 AND status = 'pending'
"""

FAIL_SQL = """
UPDATE activity
SET attempts = attempts + 1,
    last_error = $2,
    status = CASE WHEN attempts + 1 >= $3 THEN 'failed' ELSE status END
WHERE id = $1 AND status = 'pending'
"""


@dataclass(frozen=True)
class Classification:
    assessment: Assessment
    source: str
    model: str | None = None


@dataclass(frozen=True)
class PendingActivity:
    id: int
    digest: ActivityDigest


async def _init_connection(conn: asyncpg.Connection) -> None:
    await conn.set_type_codec("jsonb", encoder=json.dumps, decoder=json.loads, schema="pg_catalog")


class ActivityStore:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self._pool = pool
        self._lock_conn: asyncpg.Connection | None = None

    @classmethod
    async def connect(cls, dsn: str, max_size: int = 3) -> ActivityStore:
        pool = await asyncpg.create_pool(dsn, min_size=1, max_size=max_size, init=_init_connection)
        return cls(pool)

    async def acquire_lock(self) -> bool:
        """Advisory lock de sessão, mantido numa conexão própria enquanto o processo vive."""
        if self._lock_conn is None:
            self._lock_conn = await self._pool.acquire()
        return bool(
            await self._lock_conn.fetchval("SELECT pg_try_advisory_lock($1)", CLASSIFIER_LOCK_KEY)
        )

    async def unassigned_spans(
        self,
        *,
        since: datetime,
        quiet_before: datetime,
        max_sessions: int,
        max_span: timedelta,
        sources: int,
    ) -> tuple[list[SessionSpan], frozenset[str]]:
        """Sessões sem atividade e os IPs que têm mais sessões além das devolvidas."""
        rows = await self._pool.fetch(
            UNASSIGNED_SPANS_SQL, since, quiet_before, max_sessions, max_span, sources
        )
        spans = []
        incomplete = set()
        for row in rows:
            data = dict(row)
            if data.pop("incomplete"):
                incomplete.add(data["src_ip"])
            spans.append(SessionSpan(**data))
        return spans, frozenset(incomplete)

    async def session_events(self, session_ids: list[str], limit: int) -> list[ObservedEvent]:
        rows = await self._pool.fetch(SESSION_EVENTS_SQL, session_ids, limit)
        return [ObservedEvent(**dict(row)) for row in rows]

    async def cached(self, signature: str) -> Classification | None:
        row = await self._pool.fetchrow(CACHE_LOOKUP_SQL, signature)
        if row is None:
            return None
        return Classification(Assessment.model_validate(row["assessment"]), "cache", row["model"])

    async def save_activity(
        self, activity: Activity, signature: str, classification: Classification | None
    ) -> int:
        fields: tuple[Any, ...] = ("pending", None, None, None, None, [], None, None)
        if classification is not None:
            a = classification.assessment
            fields = (
                "classified",
                classification.source,
                a.intent,
                a.sophistication,
                a.confidence,
                list(a.techniques),
                a.summary,
                classification.model,
            )
        async with self._pool.acquire() as conn, conn.transaction():
            activity_id = await conn.fetchval(
                INSERT_ACTIVITY_SQL,
                activity.src_ip,
                activity.first_seen,
                activity.last_seen,
                list(activity.protocols),
                len(activity.spans),
                activity.requests,
                activity.max_severity,
                signature,
                activity.digest.as_dict(),
                *fields,
            )
            await conn.execute(
                INSERT_SESSIONS_SQL, [span.session_id for span in activity.spans], activity_id
            )
        return activity_id

    async def pending(self, limit: int) -> list[PendingActivity]:
        rows = await self._pool.fetch(PENDING_SQL, limit)
        return [PendingActivity(row["id"], ActivityDigest.from_dict(row["digest"])) for row in rows]

    async def complete(
        self, activity_id: int, signature: str, classification: Classification
    ) -> None:
        a = classification.assessment
        await self._pool.execute(
            COMPLETE_SQL,
            activity_id,
            signature,
            classification.source,
            a.intent,
            a.sophistication,
            a.confidence,
            list(a.techniques),
            a.summary,
            classification.model,
        )

    async def remember(self, signature: str, assessment: Assessment, model: str) -> None:
        await self._pool.execute(
            CACHE_STORE_SQL, signature, assessment.model_dump(mode="json"), model
        )

    async def record_failure(self, activity_id: int, error: str, max_attempts: int) -> None:
        await self._pool.execute(FAIL_SQL, activity_id, error[:300], max_attempts)

    async def close(self) -> None:
        if self._lock_conn is not None:
            await self._pool.release(self._lock_conn)
            self._lock_conn = None
        await self._pool.close()
