"""Feed ao vivo: Redis Pub/Sub para os workers, WebSocket para os navegadores.

Cada worker do uvicorn é um processo separado, com seus próprios sockets. O ingestor publica
uma vez no canal; o Redis entrega a mensagem a todos os workers inscritos, e cada worker
repassa apenas aos clientes conectados nele. Nenhum worker precisa saber dos outros.

O canal é fire-and-forget. Um worker que estava reconectando ao Redis perde as mensagens
desse intervalo; o histórico confiável continua no PostGIS e chega pela API REST.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from collections.abc import Callable

from fastapi import WebSocket, WebSocketDisconnect
from redis.asyncio import Redis
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import ResponseError
from redis.exceptions import TimeoutError as RedisTimeoutError

from .config import ApiConfig
from .schemas import LiveEvent

log = logging.getLogger(__name__)

MAX_LIVE_MESSAGE_BYTES = 16_384
INITIAL_BACKOFF_S = 0.5
MAX_BACKOFF_S = 30.0

# Códigos de fechamento da RFC 6455 (seção 7.4.1).
CLOSE_UNSUPPORTED_DATA = 1003
CLOSE_POLICY_VIOLATION = 1008
CLOSE_TRY_AGAIN_LATER = 1013


def public_message(raw: bytes | str, mask: Callable[[object], str]) -> str | None:
    if len(raw) > MAX_LIVE_MESSAGE_BYTES:
        return None
    try:
        data = json.loads(raw)
        event = LiveEvent.model_validate({**data, "src_network": mask(data["src_ip"])})
    except (ValueError, KeyError, TypeError):
        return None
    return event.model_dump_json()


class LiveSubscriber:
    def __init__(self, queue_size: int) -> None:
        self.queue: asyncio.Queue[str] = asyncio.Queue(maxsize=queue_size)
        self.dropped = 0

    def offer(self, message: str) -> None:
        # Cliente lento não pode segurar o broadcast nem crescer sem limite. Num mapa ao vivo
        # o evento mais recente vale mais que o antigo, então sai o mais antigo da fila.
        if self.queue.full():
            self.queue.get_nowait()
            self.dropped += 1
        self.queue.put_nowait(message)


class LiveFeedHub:
    def __init__(self, redis: Redis, config: ApiConfig, mask: Callable[[object], str]) -> None:
        self._redis = redis
        self._config = config
        self._mask = mask
        self._subscribers: set[LiveSubscriber] = set()
        self.connected = False
        self.discarded = 0

    @property
    def subscriber_count(self) -> int:
        return len(self._subscribers)

    def subscribe(self) -> LiveSubscriber | None:
        if len(self._subscribers) >= self._config.max_live_clients:
            return None
        subscriber = LiveSubscriber(self._config.live_client_queue)
        self._subscribers.add(subscriber)
        return subscriber

    def unsubscribe(self, subscriber: LiveSubscriber) -> None:
        self._subscribers.discard(subscriber)

    def broadcast(self, raw: bytes | str) -> None:
        # A máscara e a serialização rodam uma vez por evento, não uma vez por cliente.
        message = public_message(raw, self._mask)
        if message is None:
            self.discarded += 1
            return
        for subscriber in self._subscribers:
            subscriber.offer(message)

    async def run(self) -> None:
        delay = INITIAL_BACKOFF_S
        while True:
            try:
                async with self._redis.pubsub(ignore_subscribe_messages=True) as pubsub:
                    await pubsub.subscribe(self._config.live_channel)
                    self.connected = True
                    delay = INITIAL_BACKOFF_S
                    log.info("inscrito no canal %s", self._config.live_channel)
                    async for message in pubsub.listen():
                        if message["type"] == "message":
                            self.broadcast(message["data"])
            except (RedisConnectionError, RedisTimeoutError, ResponseError) as err:
                log.warning("canal ao vivo indisponível (%s); nova tentativa em %.1fs", err, delay)
            finally:
                self.connected = False
            await asyncio.sleep(delay)
            delay = min(delay * 2, MAX_BACKOFF_S)


def origin_allowed(websocket: WebSocket, allowed: tuple[str, ...]) -> bool:
    # Navegador sempre envia Origin no handshake; é ele que impede outro site de abrir o
    # feed a partir da página da vítima. Cliente fora do navegador forja o cabeçalho à
    # vontade, então ausência de Origin não é tratada como ataque.
    origin = websocket.headers.get("origin")
    return origin is None or origin in allowed


async def serve_live_client(websocket: WebSocket, hub: LiveFeedHub, config: ApiConfig) -> None:
    if not origin_allowed(websocket, config.allowed_origins):
        # Fechar antes do accept recusa o próprio handshake (o uvicorn responde HTTP 403).
        await websocket.close(code=CLOSE_POLICY_VIOLATION)
        return
    await websocket.accept()
    subscriber = hub.subscribe()
    if subscriber is None:
        # Aceita antes de recusar: o navegador não expõe o status HTTP de um handshake negado,
        # só o close code, e é o 1013 que diz ao cliente para tentar de novo mais tarde.
        await websocket.close(code=CLOSE_TRY_AGAIN_LATER)
        return
    try:
        close_code = await _stream(websocket, subscriber, config.live_send_timeout_s)
        if close_code is not None:
            with contextlib.suppress(TimeoutError, WebSocketDisconnect, RuntimeError):
                await asyncio.wait_for(websocket.close(code=close_code), config.live_send_timeout_s)
    finally:
        hub.unsubscribe(subscriber)


async def _stream(websocket: WebSocket, subscriber: LiveSubscriber, limit: float) -> int | None:
    """Envia o feed até um dos lados encerrar. Retorna o código de fechamento a mandar ao
    cliente, ou None quando ele mesmo já desconectou."""
    pump = asyncio.create_task(_pump(websocket, subscriber, limit))
    watch = asyncio.create_task(_watch_inbound(websocket))
    try:
        done, _ = await asyncio.wait((pump, watch), return_when=asyncio.FIRST_COMPLETED)
    finally:
        pump.cancel()
        watch.cancel()
        await asyncio.gather(pump, watch, return_exceptions=True)
    if watch in done:
        return watch.result()
    try:
        pump.result()
    except TimeoutError:
        # Cliente que não lê enche o buffer TCP e trava o send; sem limite, a conexão
        # ficaria presa para sempre ocupando uma vaga do hub.
        return CLOSE_POLICY_VIOLATION
    except WebSocketDisconnect:
        pass
    return None


async def _pump(websocket: WebSocket, subscriber: LiveSubscriber, limit: float) -> None:
    while True:
        message = await subscriber.queue.get()
        await asyncio.wait_for(websocket.send_text(message), limit)


async def _watch_inbound(websocket: WebSocket) -> int | None:
    # Ler do socket é o que detecta o fechamento pelo cliente. O feed é só de saída: qualquer
    # dado recebido encerra a conexão.
    message = await websocket.receive()
    if message["type"] == "websocket.disconnect":
        return None
    return CLOSE_UNSUPPORTED_DATA
