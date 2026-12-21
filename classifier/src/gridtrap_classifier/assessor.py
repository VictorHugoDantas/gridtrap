from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

import httpx
from pydantic import ValidationError

from .activity import ActivityDigest
from .assessment import LlmAssessment, assessment_schema
from .prompt import SYSTEM_PROMPT, build_user_message
from .rules import allowed_intents

# Teto da resposta: o JSON esperado cabe em ~200 tokens. Uma geração que passa disso está
# em laço e é cortada em vez de ocupar a GPU.
MAX_OUTPUT_TOKENS = 512


class AssessmentFailed(Exception):
    """A chamada terminou, mas não produziu uma avaliação utilizável. Conta como tentativa."""


class AssessorUnavailable(Exception):
    """O servidor do modelo não atendeu. A atividade espera o próximo ciclo sem gastar tentativa."""


@dataclass(frozen=True)
class AssessorResult:
    assessment: LlmAssessment
    model: str


class Assessor(Protocol):
    async def assess(self, digest: ActivityDigest) -> AssessorResult: ...


class OllamaAssessor:
    """Modelo local servido pelo Ollama, com saída restrita ao JSON Schema da avaliação."""

    def __init__(self, client: httpx.AsyncClient, model: str, context_tokens: int = 8192) -> None:
        self.client = client
        self.model = model
        self.context_tokens = context_tokens

    async def assess(self, digest: ActivityDigest) -> AssessorResult:
        intents = allowed_intents(digest)
        body = {
            "model": self.model,
            "stream": False,
            # Modelos com raciocínio gastariam a maior parte do tempo antes do JSON.
            "think": False,
            # A geração fica presa ao schema; as intenções já descartadas pela evidência nem
            # aparecem como opção.
            "format": assessment_schema(intents),
            "keep_alive": "15m",
            "options": {
                "temperature": 0,
                "num_ctx": self.context_tokens,
                "num_predict": MAX_OUTPUT_TOKENS,
            },
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": build_user_message(digest)},
            ],
        }
        try:
            response = await self.client.post("/api/chat", json=body)
        except httpx.TransportError as err:
            raise AssessorUnavailable(f"sem resposta do Ollama: {type(err).__name__}") from err
        # 404 é modelo ainda não baixado; 5xx, servidor sobrecarregado ou sem memória.
        if response.status_code == 404 or response.status_code >= 500:
            raise AssessorUnavailable(f"Ollama respondeu {response.status_code}")
        if response.status_code != 200:
            raise AssessmentFailed(f"Ollama respondeu {response.status_code}")

        data = _json(response)
        message = data.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, str):
            raise AssessmentFailed("resposta sem mensagem")
        if data.get("done_reason") == "length":
            raise AssessmentFailed(f"resposta cortada em {MAX_OUTPUT_TOKENS} tokens")
        try:
            assessment = LlmAssessment.model_validate_json(content)
        except ValidationError as err:
            raise AssessmentFailed(
                f"resposta fora do contrato: {err.error_count()} erro(s)"
            ) from err
        if assessment.intent not in intents:
            raise AssessmentFailed(f"intenção {assessment.intent} contradiz os passos")
        model = data.get("model")
        return AssessorResult(assessment, model if isinstance(model, str) else self.model)


def _json(response: httpx.Response) -> dict[str, Any]:
    try:
        data = response.json()
    except ValueError as err:
        raise AssessmentFailed("resposta do Ollama não é JSON") from err
    if not isinstance(data, dict):
        raise AssessmentFailed("resposta do Ollama não é um objeto")
    return data
