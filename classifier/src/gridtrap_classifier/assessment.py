"""Formato da avaliação de uma atividade, para as regras e para o modelo.

O modelo devolve só intenção, sofisticação, confiança e resumo (`LlmAssessment`). As técnicas
vêm dos passos (`rules.techniques_for`), como a severidade. A resposta do modelo é tratada
como entrada não confiável: o JSON Schema restringe a geração e o Pydantic valida de novo, com
limites que o schema não expressa (tamanho do resumo, caracteres de controle).
"""

from __future__ import annotations

from typing import Annotated, Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

LlmIntent = Literal[
    "identification",
    "enumeration",
    "manipulation",
    "disruption",
    "tool_testing",
    "unknown",
]
RuleIntent = Literal["port_scan", "non_ics_probe", "identification", "enumeration"]
Level = Literal["low", "medium", "high"]

# MITRE ATT&CK for ICS: só as técnicas que esta RTU consegue evidenciar.
Technique = Literal[
    "T0846",  # Remote System Discovery
    "T0888",  # Remote System Information Discovery
    "T0861",  # Point & Tag Identification
    "T0801",  # Monitor Process State
    "T0855",  # Unauthorized Command Message
    "T0836",  # Modify Parameter
    "T0831",  # Manipulation of Control
    "T0816",  # Device Restart/Shutdown
    "T0806",  # Brute Force I/O
    "T0814",  # Denial of Service
]

MAX_SUMMARY = 400
MAX_TECHNIQUES = 6

Summary = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=MAX_SUMMARY, pattern=r"^[^\x00-\x1f\x7f]+$"
    ),
]


class Assessment(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    intent: LlmIntent | RuleIntent
    sophistication: Level
    confidence: Level
    techniques: tuple[Technique, ...] = Field(max_length=MAX_TECHNIQUES)
    summary: Summary

    @field_validator("techniques")
    @classmethod
    def _unique(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(set(value)) != len(value):
            raise ValueError("técnica repetida")
        return value


class LlmAssessment(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    intent: LlmIntent
    sophistication: Level
    confidence: Level
    summary: Summary

    def with_techniques(self, techniques: tuple[Technique, ...]) -> Assessment:
        return Assessment(**self.model_dump(), techniques=techniques)


def _enum(literal: object) -> list[str]:
    return list(get_args(literal))


LLM_INTENTS: tuple[str, ...] = tuple(get_args(LlmIntent))


def assessment_schema(intents: tuple[str, ...] = LLM_INTENTS) -> dict[str, object]:
    """JSON Schema da resposta, com as intenções que a evidência ainda permite."""
    return {
        "type": "object",
        "properties": {
            "intent": {"type": "string", "enum": list(intents)},
            "sophistication": {"type": "string", "enum": _enum(Level)},
            "confidence": {"type": "string", "enum": _enum(Level)},
            "summary": {"type": "string"},
        },
        "required": ["intent", "sophistication", "confidence", "summary"],
        "additionalProperties": False,
    }


ASSESSMENT_SCHEMA = assessment_schema()
