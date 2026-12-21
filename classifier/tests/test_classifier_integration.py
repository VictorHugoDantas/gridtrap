"""Ciclo completo contra PostGIS real. Os eventos entram pelo caminho de escrita do ingestor
(EventStore e migrações), então o teste também cobre o contrato entre os pacotes.
"""

import asyncio
import os
import uuid
from datetime import UTC, datetime, timedelta

import asyncpg
import pytest
from gridtrap_ingestor.contract import SensorEvent
from gridtrap_ingestor.geoip import Geolocation
from gridtrap_ingestor.store import EventRecord, EventStore, load_migrations

from gridtrap_classifier.activity import ActivityDigest
from gridtrap_classifier.assessment import LlmAssessment
from gridtrap_classifier.assessor import AssessmentFailed, AssessorResult, AssessorUnavailable
from gridtrap_classifier.classifier import ActivityClassifier, CallBudget, CycleReport
from gridtrap_classifier.config import ClassifierConfig
from gridtrap_classifier.prompt import PROMPT_VERSION
from gridtrap_classifier.store import ActivityStore

DATABASE_URL = os.environ.get("GRIDTRAP_TEST_DATABASE_URL")

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(DATABASE_URL is None, reason="GRIDTRAP_TEST_DATABASE_URL não definido"),
]

BASE = datetime(2030, 5, 20, 8, tzinfo=UTC)
NOW = BASE + timedelta(hours=3)
GEO = Geolocation()
MANIPULATION = LlmAssessment(
    intent="disruption",
    sophistication="medium",
    confidence="high",
    summary="Alterou o pickup da função 51 e depois abriu o disjuntor 52 pelo IEC 104.",
)


class ScriptedAssessor:
    def __init__(self, *outcomes):
        self.outcomes = list(outcomes)
        self.calls = []

    async def assess(self, digest):
        self.calls.append(digest)
        outcome = self.outcomes.pop(0) if len(self.outcomes) > 1 else self.outcomes[0]
        if isinstance(outcome, Exception):
            raise outcome
        return AssessorResult(outcome, "qwen3.5:4b")


def record(src_ip, session_id, offset_s, event_type, category, protocol="modbus", **details):
    severity = {
        "connection": "info",
        "read": "low",
        "fingerprint": "medium",
        "write": "high",
        "critical_command": "critical",
    }[category]
    event = SensorEvent.model_validate(
        {
            "schema_version": 1,
            "ts": (BASE + timedelta(seconds=offset_s)).isoformat(),
            "sensor_id": "sensor-test",
            "protocol": protocol,
            "session_id": session_id,
            "event_type": event_type,
            "category": category,
            "severity": severity,
            "src_ip": src_ip,
            "src_port": 40000,
            "details": details,
        }
    )
    return EventRecord(f"{uuid.uuid4().int % 10**12}-0", event, GEO)


def attack(src_ip, prefix, offset_s):
    """Leitura de ajuste, escrita no pickup 51 em Modbus e trip do disjuntor em IEC 104."""
    m, i = f"{prefix}-m", f"{prefix}-i"
    return [
        record(src_ip, m, offset_s, "connection_open", "connection"),
        record(
            src_ip,
            m,
            offset_s + 1,
            "request",
            "read",
            function_name="read_holding_registers",
            address=100,
        ),
        record(
            src_ip,
            m,
            offset_s + 2,
            "request",
            "write",
            function_name="write_single_register",
            address=100,
        ),
        record(src_ip, m, offset_s + 3, "connection_close", "connection", reason="client_closed"),
        record(src_ip, i, offset_s + 60, "connection_open", "connection", "iec104"),
        record(
            src_ip,
            i,
            offset_s + 61,
            "request",
            "critical_command",
            "iec104",
            function_name="C_DC_NA_1",
            ioa=3001,
            breaker_command="open",
        ),
        record(
            src_ip,
            i,
            offset_s + 62,
            "connection_close",
            "connection",
            "iec104",
            reason="client_closed",
        ),
    ]


SEED = [
    record("198.51.100.1", "scan", 0, "connection_open", "connection"),
    record("198.51.100.1", "scan", 1, "connection_close", "connection", reason="read_timeout"),
    *attack("203.0.113.10", "b", 100),
    *attack("192.0.2.77", "c", 4000),
    # Sessão recente: ainda pode crescer, não vira atividade.
    record("192.0.2.200", "live", 3 * 3600 - 30, "connection_open", "connection"),
]


def config(**overrides):
    return ClassifierConfig(database_url=DATABASE_URL, **overrides)


@pytest.fixture
async def store():
    events = await EventStore.connect(DATABASE_URL)
    try:
        await events.apply_migrations(load_migrations())
        conn = await asyncpg.connect(DATABASE_URL)
        try:
            await conn.execute(
                "TRUNCATE sensor_event, activity, activity_session, assessment_cache"
            )
        finally:
            await conn.close()
        await events.insert_batch(SEED)
    finally:
        await events.close()
    activity_store = await ActivityStore.connect(DATABASE_URL)
    yield activity_store
    await activity_store.close()


async def activities(store):
    rows = await store._pool.fetch(
        "SELECT a.*, array_agg(s.session_id ORDER BY s.session_id) AS session_ids "
        "FROM activity a JOIN activity_session s ON s.activity_id = a.id "
        "GROUP BY a.id ORDER BY a.first_seen"
    )
    return {str(row["src_ip"]): row for row in rows}


def classifier(store, assessor, **overrides):
    return ActivityClassifier(store, assessor, config(**overrides), clock=lambda: NOW)


async def test_rules_cache_and_model_split_the_work(store):
    assessor = ScriptedAssessor(MANIPULATION)
    report = await classifier(store, assessor).run_cycle()

    assert (report.activities, report.by_rules, report.pending) == (3, 1, 2)
    assert (report.assessed, report.by_cache) == (1, 1)
    assert len(assessor.calls) == 1

    rows = await activities(store)
    assert set(rows) == {"198.51.100.1", "203.0.113.10", "192.0.2.77"}
    scan = rows["198.51.100.1"]
    assert (scan["status"], scan["source"], scan["intent"]) == ("classified", "rules", "port_scan")

    first, second = rows["203.0.113.10"], rows["192.0.2.77"]
    assert first["session_ids"] == ["b-i", "b-m"]
    assert first["protocols"] == ["iec104", "modbus"]
    assert (first["requests"], first["sessions"], first["max_severity"]) == (3, 2, "critical")
    assert (first["source"], first["model"], first["intent"]) == (
        "llm",
        "qwen3.5:4b",
        "disruption",
    )
    assert first["signature"] == second["signature"]
    assert (second["source"], second["intent"]) == ("cache", "disruption")
    # As técnicas vêm dos passos, não do modelo: comando no disjuntor e escrita de ajuste.
    assert first["techniques"] == second["techniques"] == ["T0831", "T0836", "T0855"]

    digest = assessor.calls[0].as_dict()
    assert [s["target"] for s in digest["steps"]] == [
        "protection_settings",
        "protection_settings",
        "breaker_open",
    ]
    hits = await store._pool.fetchval("SELECT hits FROM assessment_cache")
    assert hits == 1


async def test_a_second_cycle_does_not_regroup_sessions(store):
    assessor = ScriptedAssessor(MANIPULATION)
    await classifier(store, assessor).run_cycle()
    report = await classifier(store, assessor).run_cycle()
    assert report.activities == 0
    assert len(assessor.calls) == 1


async def test_recent_cache_entry_skips_the_model_while_grouping(store):
    await classifier(store, ScriptedAssessor(MANIPULATION)).run_cycle()
    await store._pool.execute(
        "INSERT INTO sensor_event (stream_id, observed_at, sensor_id, protocol, session_id, "
        "event_type, category, severity, src_ip, src_port, details) "
        "SELECT stream_id || 'x', observed_at + interval '1 hour', sensor_id, protocol, "
        "replace(session_id, 'c-', 'd-'), event_type, category, severity, '192.0.2.99', "
        "src_port, details FROM sensor_event WHERE session_id LIKE 'c-%'"
    )
    later = ActivityClassifier(
        store, ScriptedAssessor(MANIPULATION), config(), clock=lambda: NOW + timedelta(hours=2)
    )
    report = await later.run_cycle()
    # A sessão "live" também fechou nesse meio-tempo e vira varredura pelas regras.
    assert (report.activities, report.by_rules, report.by_cache, report.pending) == (2, 1, 1, 0)


async def test_pending_activity_from_an_older_prompt_ignores_the_old_cache(store):
    await classifier(store, ScriptedAssessor(AssessorUnavailable("Ollama fora do ar"))).run_cycle()
    pending = await store._pool.fetch("SELECT id, digest FROM activity WHERE status = 'pending'")
    assert len(pending) == 2
    # Simula pendentes criadas na versão anterior do prompt, com a avaliação antiga no cache.
    old = ActivityDigest.from_dict(pending[0]["digest"]).signature("versao-anterior")
    await store._pool.execute("UPDATE activity SET signature = $1 WHERE status = 'pending'", old)
    await store._pool.execute(
        "INSERT INTO assessment_cache (signature, assessment, model) VALUES ($1, $2, 'antigo')",
        old,
        MANIPULATION.with_techniques(()).model_copy(update={"intent": "manipulation"}).model_dump(),
    )

    assessor = ScriptedAssessor(MANIPULATION)
    report = await classifier(store, assessor).run_cycle()

    assert (report.assessed, report.by_cache) == (1, 1)
    current = ActivityDigest.from_dict(pending[0]["digest"]).signature(PROMPT_VERSION)
    rows = await store._pool.fetch(
        "SELECT signature, intent, model FROM activity WHERE id = ANY($1)",
        [row["id"] for row in pending],
    )
    assert {(row["signature"], row["intent"], row["model"]) for row in rows} == {
        (current, "disruption", "qwen3.5:4b")
    }


async def test_cache_hit_takes_techniques_from_the_current_rules(store):
    await classifier(store, ScriptedAssessor(MANIPULATION)).run_cycle()
    # Avaliação guardada antes de uma regra de técnica mudar.
    await store._pool.execute(
        "UPDATE assessment_cache SET assessment = jsonb_set(assessment, '{techniques}', "
        "'[\"T0846\"]')"
    )
    await store._pool.execute(
        "INSERT INTO sensor_event (stream_id, observed_at, sensor_id, protocol, session_id, "
        "event_type, category, severity, src_ip, src_port, details) "
        "SELECT stream_id || 'x', observed_at + interval '1 hour', sensor_id, protocol, "
        "replace(session_id, 'c-', 'd-'), event_type, category, severity, '192.0.2.99', "
        "src_port, details FROM sensor_event WHERE session_id LIKE 'c-%'"
    )
    later = ActivityClassifier(
        store, ScriptedAssessor(MANIPULATION), config(), clock=lambda: NOW + timedelta(hours=2)
    )
    report = await later.run_cycle()

    assert report.by_cache == 1
    rows = await activities(store)
    copy = rows["192.0.2.99"]
    assert (copy["source"], copy["intent"]) == ("cache", "disruption")
    assert copy["techniques"] == ["T0831", "T0836", "T0855"]


async def test_failures_are_retried_then_marked_failed(store):
    assessor = ScriptedAssessor(AssessmentFailed("resposta fora do contrato: 1 erro(s)"))
    worker = classifier(store, assessor, max_attempts=2)
    await worker.run_cycle()
    rows = await activities(store)
    assert rows["203.0.113.10"]["status"] == "pending"
    assert rows["203.0.113.10"]["last_error"] == "resposta fora do contrato: 1 erro(s)"

    await worker.run_cycle()
    rows = await activities(store)
    assert {rows[ip]["status"] for ip in ("203.0.113.10", "192.0.2.77")} == {"failed"}


async def test_unavailable_model_leaves_activities_pending_without_counting_attempts(store):
    assessor = ScriptedAssessor(AssessorUnavailable("Ollama respondeu 503"))
    report = await classifier(store, assessor).run_cycle()
    assert (report.assessed, report.failed) == (0, 0)
    assert len(assessor.calls) == 1
    rows = await activities(store)
    assert rows["203.0.113.10"]["attempts"] == 0


async def test_without_budget_or_assessor_nothing_reaches_the_model(store):
    assessor = ScriptedAssessor(MANIPULATION)
    exhausted = CallBudget(0)
    worker = ActivityClassifier(store, assessor, config(), clock=lambda: NOW, budget=exhausted)
    report = await worker.run_cycle()
    assert report.pending == 2 and assessor.calls == []

    report = await classifier(store, None).run_cycle()
    rows = await activities(store)
    assert rows["203.0.113.10"]["status"] == "pending"


async def test_only_one_classifier_holds_the_lock(store):
    other = await ActivityStore.connect(DATABASE_URL)
    try:
        assert await store.acquire_lock()
        assert not await other.acquire_lock()
    finally:
        await other.close()


def test_call_budget_slides_over_one_hour():
    now = [0.0]
    budget = CallBudget(2, clock=lambda: now[0])
    budget.spend()
    budget.spend()
    assert budget.available() == 0
    now[0] = 3600.0
    assert budget.available() == 2


async def test_loop_survives_database_errors_and_stops_on_signal(store):
    stop = asyncio.Event()
    worker = classifier(store, None, cycle_s=0.01)
    cycles = []

    async def failing_cycle():
        cycles.append(1)
        if len(cycles) == 1:
            raise asyncpg.UndefinedTableError('relation "activity" does not exist')
        stop.set()
        return CycleReport(activities=1)

    worker.run_cycle = failing_cycle
    await asyncio.wait_for(worker.run(stop), timeout=5)
    assert len(cycles) == 2


async def replace_events(records):
    events = await EventStore.connect(DATABASE_URL)
    try:
        await events._pool.execute("TRUNCATE sensor_event")
        await events.insert_batch(records)
    finally:
        await events.close()


async def test_burst_of_sources_is_drained_in_source_batches(store):
    # Muitas origens no mesmo segundo: um lote limitado por sessões nunca fecharia nada.
    burst = [
        record(
            f"198.18.{i // 250}.{i % 250 + 1}",
            f"burst-{i}",
            i * 0.05,
            "connection_open",
            "connection",
        )
        for i in range(30)
    ]
    await replace_events(burst)
    worker = classifier(store, None, source_batch=12)
    reports = [await worker.run_cycle() for _ in range(3)]
    assert [r.activities for r in reports] == [12, 12, 6]
    assert all(r.by_rules == r.activities for r in reports)


async def test_long_chain_from_one_source_is_cut_at_max_sessions(store):
    chain = [
        record("198.18.9.9", f"chain-{i}", i * 30, "connection_open", "connection")
        for i in range(5)
    ]
    await replace_events(chain)
    worker = classifier(store, None, max_sessions_per_activity=2)
    reports = [await worker.run_cycle() for _ in range(4)]
    assert [r.activities for r in reports] == [1, 1, 1, 0]
    rows = await store._pool.fetch("SELECT sessions FROM activity ORDER BY first_seen")
    assert [row["sessions"] for row in rows] == [2, 2, 1]


async def test_slow_model_does_not_hold_the_cycle_past_its_length(store):
    elapsed = [0.0]

    class SlowAssessor(ScriptedAssessor):
        async def assess(self, digest):
            elapsed[0] += 90.0
            return await super().assess(digest)

    assessor = SlowAssessor(MANIPULATION)
    worker = ActivityClassifier(
        store, assessor, config(cycle_s=60.0), clock=lambda: NOW, monotonic=lambda: elapsed[0]
    )
    first = await worker.run_cycle()
    assert (first.assessed, len(assessor.calls)) == (1, 1)
    # A segunda atividade tem a mesma assinatura e sai do cache no ciclo seguinte.
    second = await worker.run_cycle()
    assert (second.assessed, second.by_cache, len(assessor.calls)) == (0, 1, 1)
