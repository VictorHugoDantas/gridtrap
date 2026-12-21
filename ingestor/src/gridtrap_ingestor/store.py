from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from importlib import resources
from typing import Any

import asyncpg

from .contract import SensorEvent
from .geoip import Geolocation

log = logging.getLogger(__name__)

# Chave arbitrária e fixa: serializa migrações entre ingestores que sobem ao mesmo tempo.
MIGRATION_LOCK_KEY = 0x47524454

INSERT_EVENT_SQL = """
INSERT INTO sensor_event (
    stream_id, observed_at, sensor_id, protocol, session_id, event_type, category, severity,
    src_ip, src_port, country_code, city, asn, as_org, accuracy_radius_km, location, details
) VALUES (
    $1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14, $15,
    ST_SetSRID(ST_MakePoint($16, $17), 4326)::geography,
    $18
)
ON CONFLICT (stream_id) DO NOTHING
"""


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    sql: str


def load_migrations() -> list[Migration]:
    migrations = []
    for entry in resources.files(__package__).joinpath("migrations").iterdir():
        if entry.name.endswith(".sql"):
            version, _, name = entry.name.removesuffix(".sql").partition("_")
            migrations.append(Migration(int(version), name, entry.read_text(encoding="utf-8")))
    return sorted(migrations, key=lambda m: m.version)


@dataclass(frozen=True)
class EventRecord:
    stream_id: str
    event: SensorEvent
    geo: Geolocation

    def as_params(self) -> tuple[Any, ...]:
        event, geo = self.event, self.geo
        return (
            self.stream_id,
            event.ts,
            event.sensor_id,
            event.protocol,
            event.session_id,
            event.event_type,
            event.category,
            event.severity,
            event.src_ip,
            event.src_port,
            geo.country_code,
            geo.city,
            geo.asn,
            geo.as_org,
            geo.accuracy_radius_km,
            # ST_MakePoint recebe (x, y) = (longitude, latitude). Inverter põe o ponto
            # em outro lugar do planeta sem nenhum erro.
            geo.longitude,
            geo.latitude,
            event.details,
        )


async def _init_connection(conn: asyncpg.Connection) -> None:
    await conn.set_type_codec("jsonb", encoder=json.dumps, decoder=json.loads, schema="pg_catalog")


class EventStore:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self._pool = pool

    @classmethod
    async def connect(cls, dsn: str, max_size: int = 4) -> EventStore:
        pool = await asyncpg.create_pool(dsn, min_size=1, max_size=max_size, init=_init_connection)
        return cls(pool)

    async def apply_migrations(self, migrations: list[Migration]) -> None:
        async with self._pool.acquire() as conn, conn.transaction():
            await conn.execute("SELECT pg_advisory_xact_lock($1)", MIGRATION_LOCK_KEY)
            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS schema_migration (
                    version    INTEGER PRIMARY KEY,
                    name       TEXT        NOT NULL,
                    applied_at TIMESTAMPTZ NOT NULL DEFAULT now()
                )
                """
            )
            applied = {
                row["version"] for row in await conn.fetch("SELECT version FROM schema_migration")
            }
            for migration in migrations:
                if migration.version in applied:
                    continue
                await conn.execute(migration.sql)
                await conn.execute(
                    "INSERT INTO schema_migration (version, name) VALUES ($1, $2)",
                    migration.version,
                    migration.name,
                )
                log.info("migração %04d_%s aplicada", migration.version, migration.name)

    async def insert_batch(self, records: list[EventRecord]) -> None:
        async with self._pool.acquire() as conn, conn.transaction():
            await conn.executemany(INSERT_EVENT_SQL, [r.as_params() for r in records])

    async def insert_one(self, record: EventRecord) -> None:
        async with self._pool.acquire() as conn:
            await conn.execute(INSERT_EVENT_SQL, *record.as_params())

    async def close(self) -> None:
        await self._pool.close()
