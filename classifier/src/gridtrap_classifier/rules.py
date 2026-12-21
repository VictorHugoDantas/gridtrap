"""Regras determinísticas: as atividades que não precisam de modelo e as técnicas de todas.

Varredura de porta, tráfego que não é ICS e leitura pura cobrem a maior parte do que chega
a um honeypot exposto. Qualquer escrita, comando ou mistura com função inválida fica para o
modelo, que decide a intenção e escreve o resumo. As técnicas do MITRE ATT&CK for ICS saem
sempre dos passos: são evidência observada, não interpretação.
"""

from __future__ import annotations

from collections import Counter

from .activity import ActivityDigest, Step
from .assessment import LLM_INTENTS, MAX_TECHNIQUES, Assessment, Technique

PASSIVE = frozenset({"connection", "rate_limited"})
READ_ONLY = frozenset({"fingerprint", "read"})
SMALL_REPEATS = frozenset({"1", "2-3"})
MAX_IDENTIFICATION_STEPS = 3
COMMANDS = frozenset({"write", "critical_command"})
CONTROL_TARGETS = frozenset({"breaker", "breaker_open", "breaker_close", "recloser", "lockout"})
PROCESS_TARGETS = frozenset({"measurements", "status_points", "output_status"})
RESTART_FUNCTIONS = frozenset({"cold_restart", "warm_restart", "c_rp_na_1"})
# Comandos de controle num mesmo protocolo a partir dos quais a repetição deixa de ser operação
# e vira força bruta. A contagem é por protocolo: abrir o disjuntor uma vez por Modbus, IEC 104
# e DNP3 é uma manobra coordenada, não insistência.
BRUTE_FORCE_COMMANDS = 4


def allowed_intents(digest: ActivityDigest) -> tuple[str, ...]:
    """Intenções que o modelo ainda pode escolher depois do que os passos já provam.

    Operar disjuntor, religador ou bloqueio, ou reiniciar o equipamento, é interrupção pela
    própria definição. Escrever ajuste sem comandar controle é alteração, a menos que seja
    parte de uma varredura de ferramenta.
    """
    techniques = techniques_for(digest)
    if "T0816" in techniques or "T0831" in techniques:
        return ("disruption",)
    if "T0836" in techniques:
        return ("manipulation", "tool_testing")
    return LLM_INTENTS


def techniques_for(digest: ActivityDigest) -> tuple[Technique, ...]:
    """Técnicas evidenciadas pelos passos, da mais grave para a menos grave."""
    steps = digest.steps
    active = [step for step in steps if step.category not in PASSIVE]
    reads = [step for step in active if step.category == "read"]
    commands = [step for step in active if step.category in COMMANDS]
    controls = [step for step in commands if step.target in CONTROL_TARGETS]

    found: list[Technique] = []
    if any(step.function in RESTART_FUNCTIONS for step in commands):
        found.append("T0816")
    per_protocol = Counter[str]()
    for step in controls:
        per_protocol[step.protocol] += _repeats(step)
    if any(count >= BRUTE_FORCE_COMMANDS for count in per_protocol.values()):
        found.append("T0806")
    if controls:
        found.append("T0831")
    if any(step.target == "protection_settings" and step.category == "write" for step in active):
        found.append("T0836")
    if commands:
        found.append("T0855")
    if any(step.category == "rate_limited" for step in steps):
        found.append("T0814")
    if any(step.category == "fingerprint" for step in active):
        found.append("T0888")
    if len(reads) > MAX_IDENTIFICATION_STEPS or any(_large(step) for step in reads):
        found.append("T0861")
    if any(step.target in PROCESS_TARGETS and _large(step) for step in reads):
        found.append("T0801")
    if not active or any(step.category in ("malformed", "invalid_function") for step in active):
        found.append("T0846")
    return tuple(found[:MAX_TECHNIQUES])


def classify_by_rules(digest: ActivityDigest) -> Assessment | None:
    active = [step for step in digest.steps if step.category not in PASSIVE]
    categories = {step.category for step in active}
    techniques = techniques_for(digest)

    if not active:
        return Assessment(
            intent="port_scan",
            sophistication="low",
            confidence="high",
            techniques=techniques,
            summary="Conexões abertas e encerradas sem nenhuma requisição de protocolo: "
            "varredura de portas.",
        )
    if categories == {"malformed"}:
        return Assessment(
            intent="non_ics_probe",
            sophistication="low",
            confidence="high",
            techniques=techniques,
            summary="Só enviou bytes que não formam um quadro do protocolo da porta, como "
            "HTTP ou TLS: varredura genérica, sem conhecimento de automação.",
        )
    if categories <= READ_ONLY:
        small = len(active) <= MAX_IDENTIFICATION_STEPS and all(
            step.repeat in SMALL_REPEATS for step in active
        )
        if categories == {"fingerprint"} or small:
            return Assessment(
                intent="identification",
                sophistication="low",
                confidence="high",
                techniques=techniques,
                summary="Leu a identificação do equipamento e no máximo alguns pontos, sem alterar "
                "nada: coleta de inventário típica de buscadores de dispositivos.",
            )
        return Assessment(
            intent="enumeration",
            sophistication="medium",
            confidence="medium",
            techniques=techniques,
            summary="Percorreu medições e estados da RTU repetidas vezes, sem escrita nem "
            "comando: mapeamento dos pontos do alimentador.",
        )
    return None


def _large(step: Step) -> bool:
    return step.repeat not in SMALL_REPEATS


def _repeats(step: Step) -> int:
    """Limite inferior da faixa de repetição do passo."""
    return int(step.repeat.lstrip(">").split("-")[0])
