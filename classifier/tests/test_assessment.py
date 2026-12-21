from typing import get_args

import pytest
from pydantic import ValidationError

from gridtrap_classifier.assessment import (
    ASSESSMENT_SCHEMA,
    MAX_SUMMARY,
    Assessment,
    Level,
    LlmAssessment,
    LlmIntent,
)

VALID = {
    "intent": "disruption",
    "sophistication": "high",
    "confidence": "medium",
    "summary": "Abriu o disjuntor 52 depois de ler o estado.",
}


def test_schema_enums_match_the_pydantic_model():
    props = ASSESSMENT_SCHEMA["properties"]
    assert props["intent"]["enum"] == list(get_args(LlmIntent))
    assert props["confidence"]["enum"] == list(get_args(Level))
    assert "techniques" not in props
    assert set(ASSESSMENT_SCHEMA["required"]) == set(LlmAssessment.model_fields)
    assert ASSESSMENT_SCHEMA["additionalProperties"] is False


def test_model_output_gets_techniques_from_the_steps():
    assessment = LlmAssessment.model_validate(VALID).with_techniques(("T0855", "T0831"))
    assert (assessment.intent, assessment.techniques) == ("disruption", ("T0855", "T0831"))


@pytest.mark.parametrize(
    "change",
    [
        {"intent": "port_scan"},
        {"intent": "benign"},
        {"techniques": ["T0855"]},
        {"summary": ""},
        {"summary": "x" * (MAX_SUMMARY + 1)},
        {"summary": "linha 1\nlinha 2"},
        {"summary": "texto\x1b[31m"},
        {"extra": "campo"},
    ],
)
def test_model_output_outside_the_contract_is_rejected(change):
    with pytest.raises(ValidationError):
        LlmAssessment.model_validate({**VALID, **change})


def test_rules_may_use_their_own_intents():
    rule = Assessment.model_validate({**VALID, "intent": "port_scan", "techniques": ["T0846"]})
    assert rule.intent == "port_scan"


@pytest.mark.parametrize(
    "techniques",
    [
        ["T9999"],
        ["T0855", "T0855"],
        ["T0846", "T0888", "T0861", "T0801", "T0855", "T0836", "T0831"],
    ],
)
def test_stored_techniques_stay_in_the_allow_list(techniques):
    with pytest.raises(ValidationError):
        Assessment.model_validate({**VALID, "techniques": techniques})
