from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, WebSocket
from fastapi.responses import JSONResponse
from pydantic import AwareDatetime

from . import queries
from .config import ApiConfig
from .live import LiveFeedHub, serve_live_client
from .pagination import EventCursor, InvalidCursor
from .queries import BoundingBox, EventFilter, TimeWindow
from .schemas import (
    AttackEventPage,
    Category,
    Protocol,
    SessionTimeline,
    Severity,
    SourceFeatureCollection,
    StatsSummary,
)

MAX_PAGE_SIZE = 500
MAX_SESSION_EVENTS = 1_000
MAX_MAP_FEATURES = 2_000
TOP_BUCKETS = 10

router = APIRouter()
api = APIRouter(prefix="/api/v1")


def app_config(request: Request) -> ApiConfig:
    return request.app.state.config


def db_pool(request: Request) -> asyncpg.Pool:
    return request.app.state.pool


def time_window(
    config: Annotated[ApiConfig, Depends(app_config)],
    since: Annotated[AwareDatetime | None, Query()] = None,
    until: Annotated[AwareDatetime | None, Query()] = None,
) -> TimeWindow:
    until = until or datetime.now(UTC)
    since = since or until - config.default_window
    if since >= until:
        raise HTTPException(422, "since deve ser anterior a until")
    if until - since > config.max_window:
        raise HTTPException(422, f"janela máxima é de {config.max_window.days} dias")
    return TimeWindow(since, until)


def bounding_box(
    bbox: Annotated[
        str | None,
        Query(max_length=128, description="oeste,sul,leste,norte em graus (WGS 84)"),
    ] = None,
) -> BoundingBox | None:
    if bbox is None:
        return None
    try:
        west, south, east, north = (float(part) for part in bbox.split(","))
    except ValueError as err:
        raise HTTPException(422, "bbox deve ter quatro números: oeste,sul,leste,norte") from err
    if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
        raise HTTPException(422, "bbox fora dos limites ou com cantos invertidos")
    # Um polígono GEOGRAPHY com mais de 180 graus de largura é ambíguo (o PostGIS liga os
    # vértices pelo arco mais curto). Nesse zoom o mapa mostra o mundo inteiro mesmo.
    if east - west > 180:
        return None
    return BoundingBox(west, south, east, north)


@router.get("/health", include_in_schema=False)
async def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/ready", include_in_schema=False)
async def ready(request: Request) -> JSONResponse:
    hub: LiveFeedHub = request.app.state.hub
    try:
        await request.app.state.pool.fetchval("SELECT 1")
        database = True
    except (OSError, asyncpg.PostgresError, asyncpg.InterfaceError):
        database = False
    body = {"database": database, "live_channel": hub.connected}
    return JSONResponse(body, status_code=200 if database and hub.connected else 503)


@api.get("/events", response_model=AttackEventPage)
async def list_events(
    request: Request,
    pool: Annotated[asyncpg.Pool, Depends(db_pool)],
    window: Annotated[TimeWindow, Depends(time_window)],
    cursor: Annotated[str | None, Query(max_length=128)] = None,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = 100,
    category: Category | None = None,
    severity: Severity | None = None,
    country_code: Annotated[str | None, Query(pattern=r"^[A-Z]{2}$")] = None,
    protocol: Protocol | None = None,
) -> AttackEventPage:
    try:
        after = EventCursor.decode(cursor) if cursor else None
    except InvalidCursor as err:
        raise HTTPException(422, str(err)) from err
    filters = EventFilter(category, severity, country_code, protocol)
    return await queries.list_events(pool, window, filters, after, limit, request.app.state.mask)


@api.get("/sessions/{session_id}", response_model=SessionTimeline)
async def session_timeline(
    request: Request,
    pool: Annotated[asyncpg.Pool, Depends(db_pool)],
    session_id: Annotated[str, Path(min_length=1, max_length=64, pattern=r"^[\w.-]+$")],
) -> SessionTimeline:
    timeline = await queries.session_timeline(
        pool, session_id, MAX_SESSION_EVENTS, request.app.state.mask
    )
    if timeline is None:
        raise HTTPException(404, "sessão não encontrada")
    return timeline


@api.get("/map/sources", response_model=SourceFeatureCollection)
async def attack_sources(
    pool: Annotated[asyncpg.Pool, Depends(db_pool)],
    window: Annotated[TimeWindow, Depends(time_window)],
    bbox: Annotated[BoundingBox | None, Depends(bounding_box)],
) -> SourceFeatureCollection:
    return await queries.attack_sources(pool, window, bbox, MAX_MAP_FEATURES)


@api.get("/stats/summary", response_model=StatsSummary)
async def stats_summary(
    pool: Annotated[asyncpg.Pool, Depends(db_pool)],
    window: Annotated[TimeWindow, Depends(time_window)],
) -> StatsSummary:
    return await queries.stats_summary(pool, window, TOP_BUCKETS)


@api.websocket("/live")
async def live_feed(websocket: WebSocket) -> None:
    state = websocket.app.state
    await serve_live_client(websocket, state.hub, state.config)
