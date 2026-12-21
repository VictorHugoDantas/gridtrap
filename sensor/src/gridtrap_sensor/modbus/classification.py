from __future__ import annotations

from typing import Any

from ..events import MAX_LOGGED_VALUES, Category, Severity, raw_hex
from ..substation import COIL_BREAKER, CRITICAL_COILS
from .handler import Transaction
from .protocol import (
    COIL_WRITE_FUNCTIONS,
    IDENTIFICATION_FUNCTIONS,
    READ_FUNCTIONS,
    WRITE_FUNCTIONS,
    FunctionCode,
    function_name,
)


def classify(tx: Transaction) -> tuple[Category, Severity]:
    fc = tx.request.function_code
    if fc in IDENTIFICATION_FUNCTIONS:
        # Varredura genérica não pergunta fabricante; quem pergunta procura alvo OT.
        return Category.FINGERPRINT, Severity.MEDIUM
    if fc in READ_FUNCTIONS:
        return Category.READ, Severity.LOW
    if fc in WRITE_FUNCTIONS:
        if touches_critical_coil(tx):
            return Category.CRITICAL_COMMAND, Severity.CRITICAL
        return Category.WRITE, Severity.HIGH
    return Category.INVALID_FUNCTION, Severity.MEDIUM


def touches_critical_coil(tx: Transaction) -> bool:
    req = tx.request
    if req.function_code not in COIL_WRITE_FUNCTIONS:
        return False
    return any(req.address <= coil < req.address + req.quantity for coil in CRITICAL_COILS)


def transaction_details(tx: Transaction, unit_id: int, raw: bytes) -> dict[str, Any]:
    req = tx.request
    details: dict[str, Any] = {
        "unit_id": unit_id,
        "function_code": req.function_code,
        "function_name": function_name(req.function_code),
        "raw_hex": raw_hex(raw),
    }
    if req.function_code in READ_FUNCTIONS | WRITE_FUNCTIONS:
        details["address"] = req.address
        details["quantity"] = req.quantity
    if req.values:
        details["values"] = list(req.values[:MAX_LOGGED_VALUES])
    if req.extra:
        details["extra"] = req.extra
    if tx.exception is not None:
        details["exception"] = tx.exception.name.lower()
        details["exception_detail"] = tx.detail
    elif (
        req.function_code == FunctionCode.WRITE_SINGLE_COIL
        and req.address == COIL_BREAKER
        and req.values
    ):
        details["breaker_command"] = "close" if req.values[0] else "open"
    return details
