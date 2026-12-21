"""Cursor de paginação keyset: a posição é (observed_at, id) do último item entregue.

Com OFFSET, a página N custa varrer N x limite linhas e desloca itens quando chegam eventos
novos (que é o caso normal aqui). Com keyset, cada página é uma busca no índice
(observed_at DESC, id DESC) a partir do cursor.
"""

from __future__ import annotations

import base64
import binascii
from dataclasses import dataclass
from datetime import datetime


class InvalidCursor(ValueError):
    pass


@dataclass(frozen=True)
class EventCursor:
    observed_at: datetime
    id: int

    def encode(self) -> str:
        raw = f"{self.observed_at.isoformat()}|{self.id}".encode()
        return base64.urlsafe_b64encode(raw).decode().rstrip("=")

    @classmethod
    def decode(cls, token: str) -> EventCursor:
        if len(token) > 128:
            raise InvalidCursor("cursor longo demais")
        try:
            raw = base64.urlsafe_b64decode(token + "=" * (-len(token) % 4)).decode()
            timestamp, _, identifier = raw.partition("|")
            observed_at = datetime.fromisoformat(timestamp)
            event_id = int(identifier)
        except (binascii.Error, UnicodeDecodeError, ValueError) as err:
            raise InvalidCursor("cursor inválido") from err
        if observed_at.tzinfo is None or event_id < 1:
            raise InvalidCursor("cursor inválido")
        return cls(observed_at, event_id)
