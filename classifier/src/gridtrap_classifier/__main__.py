from __future__ import annotations

import asyncio
import contextlib
import logging
import signal

import httpx

from .assessor import OllamaAssessor
from .classifier import ActivityClassifier
from .config import ClassifierConfig
from .store import ActivityStore

log = logging.getLogger(__name__)


async def run(config: ClassifierConfig) -> None:
    store = await ActivityStore.connect(config.database_url)
    # Em CPU, um modelo de 4B leva dezenas de segundos por avaliação.
    client = (
        httpx.AsyncClient(base_url=config.ollama_url, timeout=httpx.Timeout(300.0, connect=5.0))
        if config.ollama_url
        else None
    )
    try:
        if not await store.acquire_lock():
            log.error("outro classificador já está ativo neste banco")
            return
        assessor = OllamaAssessor(client, config.model) if client else None
        if assessor is None:
            log.info("GRIDTRAP_OLLAMA_URL vazio: só regras e cache")
        classifier = ActivityClassifier(store, assessor, config)

        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            with contextlib.suppress(NotImplementedError):
                loop.add_signal_handler(sig, stop.set)
        await classifier.run(stop)
    finally:
        if client is not None:
            await client.aclose()
        await store.close()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(run(ClassifierConfig.from_env()))


if __name__ == "__main__":
    main()
