from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import timedelta


@dataclass(frozen=True)
class ClassifierConfig:
    database_url: str
    # Vazio: só regras e cache, e as atividades ambíguas ficam pendentes.
    ollama_url: str = ""
    model: str = "qwen3.5:4b"
    cycle_s: float = 60.0
    idle_gap: timedelta = timedelta(minutes=15)
    max_span: timedelta = timedelta(hours=6)
    lookback: timedelta = timedelta(days=7)
    source_batch: int = 100
    max_sessions_per_activity: int = 500
    max_events_per_activity: int = 5_000
    llm_calls_per_hour: int = 60
    llm_batch: int = 10
    max_attempts: int = 3

    @classmethod
    def from_env(cls) -> ClassifierConfig:
        env = os.environ.get
        return cls(
            database_url=os.environ["GRIDTRAP_DATABASE_URL"],
            ollama_url=env("GRIDTRAP_OLLAMA_URL", cls.ollama_url),
            model=env("GRIDTRAP_CLASSIFIER_MODEL", cls.model),
            cycle_s=float(env("GRIDTRAP_CLASSIFIER_CYCLE_S", str(cls.cycle_s))),
            idle_gap=timedelta(
                seconds=float(
                    env("GRIDTRAP_ACTIVITY_IDLE_GAP_S", str(cls.idle_gap.total_seconds()))
                )
            ),
            llm_calls_per_hour=int(env("GRIDTRAP_LLM_CALLS_PER_HOUR", str(cls.llm_calls_per_hour))),
        )
