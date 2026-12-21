from __future__ import annotations

import asyncio
import logging
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime

import asyncpg

from .activity import ActivityDigest, SessionAggregator, closed_groups
from .assessor import AssessmentFailed, Assessor, AssessorUnavailable
from .config import ClassifierConfig
from .prompt import PROMPT_VERSION
from .rules import classify_by_rules, techniques_for
from .store import ActivityStore, Classification

log = logging.getLogger(__name__)

HOUR_S = 3600.0


class CallBudget:
    """Janela deslizante de chamadas ao modelo. Reinicia com o processo."""

    def __init__(self, per_hour: int, clock: Callable[[], float] = time.monotonic) -> None:
        self.per_hour = per_hour
        self._clock = clock
        self._calls: deque[float] = deque()

    def available(self) -> int:
        now = self._clock()
        while self._calls and now - self._calls[0] >= HOUR_S:
            self._calls.popleft()
        return max(self.per_hour - len(self._calls), 0)

    def spend(self) -> None:
        self._calls.append(self._clock())


@dataclass
class CycleReport:
    activities: int = 0
    by_rules: int = 0
    by_cache: int = 0
    pending: int = 0
    assessed: int = 0
    failed: int = 0


class ActivityClassifier:
    def __init__(
        self,
        store: ActivityStore,
        assessor: Assessor | None,
        config: ClassifierConfig,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        budget: CallBudget | None = None,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self.store = store
        self.assessor = assessor
        self.config = config
        self.clock = clock
        self.budget = budget or CallBudget(config.llm_calls_per_hour)
        self.monotonic = monotonic
        self.aggregator = SessionAggregator()

    async def run_cycle(self) -> CycleReport:
        report = CycleReport()
        await self._group(report)
        if self.assessor is not None:
            await self._assess_pending(report)
        return report

    async def _group(self, report: CycleReport) -> None:
        now = self.clock()
        config = self.config
        spans, incomplete = await self.store.unassigned_spans(
            since=now - config.lookback,
            quiet_before=now - config.idle_gap,
            max_sessions=config.max_sessions_per_activity,
            max_span=config.max_span,
            sources=config.source_batch,
        )
        groups = closed_groups(
            spans,
            config.idle_gap,
            config.max_span,
            now,
            max_sessions=config.max_sessions_per_activity,
            incomplete=incomplete,
        )
        for group in groups:
            events = await self.store.session_events(
                [span.session_id for span in group], self.config.max_events_per_activity
            )
            activity = self.aggregator.aggregate(group, events)
            signature = activity.digest.signature(PROMPT_VERSION)
            classification = None
            assessment = classify_by_rules(activity.digest)
            if assessment is not None:
                classification = Classification(assessment, "rules")
                report.by_rules += 1
            else:
                classification = await self._cached(signature, activity.digest)
                if classification is not None:
                    report.by_cache += 1
                else:
                    report.pending += 1
            await self.store.save_activity(activity, signature, classification)
            report.activities += 1

    async def _assess_pending(self, report: CycleReport) -> None:
        available = min(self.budget.available(), self.config.llm_batch)
        if available == 0:
            return
        # Em CPU uma avaliação leva dezenas de segundos. Depois de um ciclo de duração, nenhuma
        # chamada nova começa, para não atrasar o agrupamento e as regras do próximo ciclo.
        deadline = self.monotonic() + self.config.cycle_s
        for pending in await self.store.pending(available):
            if self.monotonic() >= deadline:
                break
            # A assinatura é recalculada: uma pendente criada antes de mudar o prompt não pode
            # reaproveitar nem alimentar o cache da versão anterior.
            signature = pending.digest.signature(PROMPT_VERSION)
            # Outra atividade do mesmo lote pode ter gravado a mesma assinatura agora há pouco.
            cached = await self._cached(signature, pending.digest)
            if cached is not None:
                await self.store.complete(pending.id, signature, cached)
                report.by_cache += 1
                continue
            self.budget.spend()
            try:
                result = await self.assessor.assess(pending.digest)
            except AssessmentFailed as err:
                log.warning("atividade %d sem avaliação: %s", pending.id, err)
                await self.store.record_failure(pending.id, str(err), self.config.max_attempts)
                report.failed += 1
                continue
            except AssessorUnavailable as err:
                log.warning("modelo indisponível, avaliação adiada: %s", err)
                return
            assessment = result.assessment.with_techniques(techniques_for(pending.digest))
            await self.store.remember(signature, assessment, result.model)
            await self.store.complete(
                pending.id, signature, Classification(assessment, "llm", result.model)
            )
            report.assessed += 1

    async def _cached(self, signature: str, digest: ActivityDigest) -> Classification | None:
        cached = await self.store.cached(signature)
        if cached is None:
            return None
        # O cache guarda o que o modelo decidiu. As técnicas são fatos dos passos e saem das
        # regras atuais, para que uma regra corrigida valha também para avaliações antigas.
        techniques = techniques_for(digest)
        return replace(
            cached, assessment=cached.assessment.model_copy(update={"techniques": techniques})
        )

    async def run(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            try:
                report = await self.run_cycle()
            except (asyncpg.PostgresError, OSError) as err:
                # Inclui tabela ausente antes de o ingestor aplicar as migrações.
                log.warning("ciclo interrompido pelo banco: %s", err)
                report = CycleReport()
            if report.activities or report.assessed or report.failed:
                log.info(
                    "ciclo: %d atividades (%d regras, %d cache, %d pendentes), "
                    "%d avaliadas, %d falhas",
                    report.activities,
                    report.by_rules,
                    report.by_cache,
                    report.pending,
                    report.assessed,
                    report.failed,
                )
            try:
                await asyncio.wait_for(stop.wait(), timeout=self.config.cycle_s)
            except TimeoutError:
                continue
