"""APCI do IEC 60870-5-104: enquadramento, números de sequência e janela k/w.

Formato do APDU: 0x68, comprimento (4 a 253) e quatro octetos de controle, seguidos da ASDU
nos quadros I. O bit menos significativo do primeiro octeto de controle define o formato:
0 = I (numerado), 01 = S (só confirmação), 11 = U (controle de enlace).
"""

from __future__ import annotations

import struct
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from enum import IntEnum, StrEnum

START_BYTE = 0x68
HEADER_SIZE = 2
CONTROL_SIZE = 4
MAX_APDU_LENGTH = 253
SEQUENCE_MODULO = 1 << 15

# Parâmetros padrão da norma (seção 5.5): k quadros I sem confirmação no máximo, confirmação
# depois de w recebidos, t1 para a confirmação chegar antes de fechar a conexão.
K_UNACKED_LIMIT = 12
W_ACK_THRESHOLD = 8
T1_ACK_TIMEOUT_S = 15.0


class FrameFormat(StrEnum):
    I = "I"  # noqa: E741
    S = "S"
    U = "U"


class UFunction(IntEnum):
    STARTDT_ACT = 0x07
    STARTDT_CON = 0x0B
    STOPDT_ACT = 0x13
    STOPDT_CON = 0x23
    TESTFR_ACT = 0x43
    TESTFR_CON = 0x83


class ApciError(Exception):
    pass


@dataclass(frozen=True)
class Apdu:
    format: FrameFormat
    send_seq: int = 0
    recv_seq: int = 0
    u_function: UFunction | None = None
    asdu: bytes = b""


def parse_length(header: bytes) -> int:
    if len(header) != HEADER_SIZE:
        raise ApciError("cabeçalho APCI incompleto")
    if header[0] != START_BYTE:
        raise ApciError(f"byte inicial 0x{header[0]:02x}, esperado 0x68")
    length = header[1]
    if not CONTROL_SIZE <= length <= MAX_APDU_LENGTH:
        raise ApciError(f"comprimento APDU {length} fora de 4..253")
    return length


def parse_apdu(body: bytes) -> Apdu:
    if len(body) < CONTROL_SIZE:
        raise ApciError("campo de controle incompleto")
    c1, c2, c3, c4 = body[:CONTROL_SIZE]

    if c1 & 0x01 == 0:
        if c3 & 0x01:
            raise ApciError("bit 0 do terceiro octeto deve ser zero no quadro I")
        if len(body) == CONTROL_SIZE:
            raise ApciError("quadro I sem ASDU")
        send_seq, recv_seq = struct.unpack("<HH", body[:CONTROL_SIZE])
        return Apdu(FrameFormat.I, send_seq >> 1, recv_seq >> 1, asdu=body[CONTROL_SIZE:])

    if len(body) != CONTROL_SIZE:
        raise ApciError("quadro S ou U com dados além do controle")

    if c1 & 0x03 == 0x01:
        if c1 != 0x01 or c2 != 0 or c3 & 0x01:
            raise ApciError("quadro S com bits reservados preenchidos")
        return Apdu(FrameFormat.S, recv_seq=struct.unpack("<H", body[2:4])[0] >> 1)

    if c2 or c3 or c4:
        raise ApciError("quadro U com octetos 2 a 4 diferentes de zero")
    try:
        function = UFunction(c1)
    except ValueError as err:
        # Mais de um bit de função ao mesmo tempo também cai aqui.
        raise ApciError(f"função U 0x{c1:02x} inválida") from err
    return Apdu(FrameFormat.U, u_function=function)


def build_i_frame(send_seq: int, recv_seq: int, asdu: bytes) -> bytes:
    return (
        bytes([START_BYTE, CONTROL_SIZE + len(asdu)])
        + struct.pack("<HH", send_seq << 1, recv_seq << 1)
        + asdu
    )


def build_s_frame(recv_seq: int) -> bytes:
    return bytes([START_BYTE, CONTROL_SIZE, 0x01, 0x00]) + struct.pack("<H", recv_seq << 1)


def build_u_frame(function: UFunction) -> bytes:
    return bytes([START_BYTE, CONTROL_SIZE, function, 0, 0, 0])


class ApciWindow:
    """Contadores V(S) e V(R) de uma conexão e a fila de ASDUs a enviar.

    A estação controlada não pode ter mais de k quadros I sem confirmação. O que passa disso
    espera na fila até o cliente confirmar com N(R), num quadro I ou S.
    """

    def __init__(
        self,
        clock: Callable[[], float] = time.monotonic,
        k: int = K_UNACKED_LIMIT,
        w: int = W_ACK_THRESHOLD,
    ) -> None:
        self.send_seq = 0
        self.recv_seq = 0
        self.k = k
        self.w = w
        self._clock = clock
        self._oldest_unacked = 0
        self._sent_at: deque[float] = deque()
        self._received_unacked = 0
        self._queue: deque[bytes] = deque()

    @property
    def queued(self) -> int:
        return len(self._queue)

    @property
    def unacked(self) -> int:
        return len(self._sent_at)

    def receive(self, send_seq: int) -> bool:
        if send_seq != self.recv_seq:
            return False
        self.recv_seq = (self.recv_seq + 1) % SEQUENCE_MODULO
        self._received_unacked += 1
        return True

    def acknowledge(self, recv_seq: int) -> bool:
        outstanding = (self.send_seq - self._oldest_unacked) % SEQUENCE_MODULO
        confirmed = (recv_seq - self._oldest_unacked) % SEQUENCE_MODULO
        if confirmed > outstanding:
            return False
        for _ in range(confirmed):
            self._sent_at.popleft()
        self._oldest_unacked = recv_seq
        return True

    def enqueue(self, asdu: bytes) -> None:
        self._queue.append(asdu)

    def discard_queue(self) -> None:
        self._queue.clear()

    def take_frames(self) -> bytes:
        frames = []
        while self._queue and len(self._sent_at) < self.k:
            frames.append(build_i_frame(self.send_seq, self.recv_seq, self._queue.popleft()))
            self._sent_at.append(self._clock())
            self.send_seq = (self.send_seq + 1) % SEQUENCE_MODULO
        if frames:
            # Todo quadro I carrega N(R), então confirma o que chegou até aqui.
            self._received_unacked = 0
        return b"".join(frames)

    def take_ack(self, force: bool = False) -> bytes:
        if self._received_unacked and (force or self._received_unacked >= self.w):
            self._received_unacked = 0
            return build_s_frame(self.recv_seq)
        return b""

    def ack_overdue(self, limit: float = T1_ACK_TIMEOUT_S) -> bool:
        return bool(self._sent_at) and self._clock() - self._sent_at[0] >= limit
