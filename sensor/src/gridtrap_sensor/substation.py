"""Datastore da RTU simulada: alimentador de 13,8 kV com disjuntor 52, proteção 50/51/51N,
religador 79 e relé de bloqueio 86 (numeração ANSI/IEEE C37.2).

Mapa de endereços em docs/mapa-de-registradores.md.
"""

from __future__ import annotations

import asyncio
import math
import random
import time
from collections.abc import Callable
from dataclasses import dataclass
from enum import IntEnum

from .modbus.protocol import ExceptionCode, ModbusError

COIL_BREAKER = 0
COIL_RECLOSER_ENABLED = 1
COIL_LOCKOUT = 2

DI_BREAKER_CLOSED = 0
DI_SPRING_CHARGED = 1
DI_TRIP_50_51 = 2
DI_REMOTE_MODE = 3
DI_PANEL_DOOR_OPEN = 4

REG_V_AB, REG_V_BC, REG_V_CA = 0, 1, 2
REG_I_A, REG_I_B, REG_I_C = 3, 4, 5
REG_P_KW = 6
REG_Q_KVAR = 7
REG_PF = 8
REG_FREQ = 9
REG_BREAKER_STATUS = 10
REG_OIL_TEMP = 11

MEASUREMENT_END = 100
SETPOINT_51_PICKUP = 100
SETPOINT_51_TIME_DIAL = 101
SETPOINT_50_PICKUP = 102
SETPOINT_51N_PICKUP = 103
SETPOINT_79_SHOTS = 104

CRITICAL_COILS = frozenset({COIL_BREAKER, COIL_LOCKOUT})
SETPOINTS = (
    SETPOINT_51_PICKUP,
    SETPOINT_51_TIME_DIAL,
    SETPOINT_50_PICKUP,
    SETPOINT_51N_PICKUP,
    SETPOINT_79_SHOTS,
)


class Analog(IntEnum):
    """Medições em unidade de engenharia, na ordem usada pelos pontos IEC 104 e DNP3."""

    V_AB = 0
    V_BC = 1
    V_CA = 2
    I_A = 3
    I_B = 4
    I_C = 5
    P_KW = 6
    Q_KVAR = 7
    PF = 8
    FREQ_HZ = 9
    OIL_TEMP_C = 10


NOMINAL_VOLTAGE_V = 13_800
NOMINAL_LOAD_A = 210.0
NOMINAL_FREQ_HZ = 60.0
NOMINAL_PF = 0.965
AMBIENT_TEMP_C = 30.0
OIL_RISE_AT_NOMINAL_C = 28.0
# Constante térmica do óleo de trafo de distribuição: da ordem de horas.
OIL_TIME_CONSTANT_S = 3 * 3600
SCAN_PERIOD_S = 1.0
# Horário de Brasília, sem horário de verão desde 2019. A curva de carga é em hora local.
SITE_UTC_OFFSET_S = -3 * 3600
PF_MIN, PF_MAX = 0.90, 0.99


@dataclass(frozen=True)
class MeanReversion:
    """Parâmetros de Ornstein-Uhlenbeck: theta em 1/s, sigma em unidade/sqrt(s)."""

    theta: float
    sigma: float

    @property
    def stationary_std(self) -> float:
        return self.sigma / math.sqrt(2 * self.theta)


VOLTAGE_DYNAMICS = MeanReversion(theta=0.5, sigma=0.0015)
PHASE_SHARE_DYNAMICS = MeanReversion(theta=0.2, sigma=0.004)
LOAD_DYNAMICS = MeanReversion(theta=0.02, sigma=0.004)
PF_DYNAMICS = MeanReversion(theta=0.1, sigma=0.002)
FREQUENCY_DYNAMICS = MeanReversion(theta=1.0, sigma=0.008)


@dataclass(frozen=True)
class DeviceIdentity:
    vendor_name: str = "Voltara Automation"
    product_code: str = "VRTU-500"
    revision: str = "3.2.1"
    vendor_url: str = "http://voltara-automation.example"
    product_name: str = "Voltara RTU 500 Feeder Controller"
    model_name: str = "VRTU-500-F4"
    application_name: str = "SE-ALIM-04 13.8kV"

    def objects(self) -> dict[int, str]:
        return {
            0x00: self.vendor_name,
            0x01: self.product_code,
            0x02: self.revision,
            0x03: self.vendor_url,
            0x04: self.product_name,
            0x05: self.model_name,
            0x06: self.application_name,
        }


def daily_load_profile(local_seconds: float) -> float:
    """Carga em pu: vale de madrugada, pico às 19h locais (perfil residencial típico)."""
    hour = (local_seconds % 86_400) / 3_600
    return 0.75 + 0.25 * math.sin((hour - 13) * math.pi / 12)


def _to_u16(value: float) -> int:
    return max(0, min(0xFFFF, round(value)))


class SubstationDatastore:
    COIL_COUNT = 16
    DISCRETE_COUNT = 16
    HOLDING_COUNT = 200
    INPUT_COUNT = 100

    def __init__(
        self,
        identity: DeviceIdentity | None = None,
        rng: random.Random | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.identity = identity or DeviceIdentity()
        self._rng = rng or random.Random()  # noqa: S311
        self._clock = clock
        self.coils = [False] * self.COIL_COUNT
        self.coils[COIL_BREAKER] = True
        self.coils[COIL_RECLOSER_ENABLED] = True
        self.setpoints = [0] * (self.HOLDING_COUNT - MEASUREMENT_END)
        self.setpoints[SETPOINT_51_PICKUP - MEASUREMENT_END] = 420
        self.setpoints[SETPOINT_51_TIME_DIAL - MEASUREMENT_END] = 25
        self.setpoints[SETPOINT_50_PICKUP - MEASUREMENT_END] = 2400
        self.setpoints[SETPOINT_51N_PICKUP - MEASUREMENT_END] = 60
        self.setpoints[SETPOINT_79_SHOTS - MEASUREMENT_END] = 3

        # Estado inicial sorteado da distribuição estacionária: um sensor recém-iniciado
        # não pode responder valores exatamente nominais (13800 V, 210,0 A).
        self._voltage_pu = [self._stationary(1.0, VOLTAGE_DYNAMICS) for _ in range(3)]
        self._phase_share = [self._stationary(1.0, PHASE_SHARE_DYNAMICS) for _ in range(3)]
        self._load_pu = self._stationary(self._load_mean(), LOAD_DYNAMICS)
        self._power_factor = min(PF_MAX, max(PF_MIN, self._stationary(NOMINAL_PF, PF_DYNAMICS)))
        self._frequency_hz = self._stationary(NOMINAL_FREQ_HZ, FREQUENCY_DYNAMICS)
        self._oil_temp_c = AMBIENT_TEMP_C + OIL_RISE_AT_NOMINAL_C * self._load_pu**2
        self._analog: list[float] = []
        self._measurements: list[int] = []
        self._render()

    @property
    def breaker_closed(self) -> bool:
        return self.coils[COIL_BREAKER] and not self.coils[COIL_LOCKOUT]

    def _load_mean(self) -> float:
        return daily_load_profile(self._clock() + SITE_UTC_OFFSET_S)

    def _stationary(self, mean: float, dynamics: MeanReversion) -> float:
        return self._rng.gauss(mean, dynamics.stationary_std)

    def _mean_reverting(self, x: float, mean: float, dynamics: MeanReversion, dt: float) -> float:
        # Euler-Maruyama. Ruído branco independente a cada leitura denuncia simulação;
        # o termo de reversão mantém a correlação temporal de uma grandeza física.
        drift = dynamics.theta * (mean - x) * dt
        return x + drift + dynamics.sigma * math.sqrt(dt) * self._rng.gauss(0.0, 1.0)

    def advance(self, dt: float) -> None:
        self._voltage_pu = [
            self._mean_reverting(v, 1.0, VOLTAGE_DYNAMICS, dt) for v in self._voltage_pu
        ]
        self._phase_share = [
            self._mean_reverting(s, 1.0, PHASE_SHARE_DYNAMICS, dt) for s in self._phase_share
        ]
        self._load_pu = self._mean_reverting(self._load_pu, self._load_mean(), LOAD_DYNAMICS, dt)
        self._power_factor = min(
            PF_MAX,
            max(PF_MIN, self._mean_reverting(self._power_factor, NOMINAL_PF, PF_DYNAMICS, dt)),
        )
        self._frequency_hz = self._mean_reverting(
            self._frequency_hz, NOMINAL_FREQ_HZ, FREQUENCY_DYNAMICS, dt
        )
        load = self._load_pu if self.breaker_closed else 0.0
        target_oil_c = AMBIENT_TEMP_C + OIL_RISE_AT_NOMINAL_C * load**2
        self._oil_temp_c += (target_oil_c - self._oil_temp_c) * min(1.0, dt / OIL_TIME_CONSTANT_S)
        self._render()

    async def run_scan_cycle(self, period: float = SCAN_PERIOD_S) -> None:
        loop = asyncio.get_running_loop()
        last = loop.time()
        while True:
            await asyncio.sleep(period)
            now = loop.time()
            self.advance(now - last)
            last = now

    def _render(self) -> None:
        line_voltages = [NOMINAL_VOLTAGE_V * v for v in self._voltage_pu]
        currents = [0.0, 0.0, 0.0]
        active_kw = reactive_kvar = power_factor = 0.0
        # TP no barramento: tensão permanece com o disjuntor aberto; corrente não.
        if self.breaker_closed:
            currents = [NOMINAL_LOAD_A * self._load_pu * s for s in self._phase_share]
            apparent_kva = math.sqrt(3) * (sum(line_voltages) / 3) * (sum(currents) / 3) / 1000
            power_factor = self._power_factor
            active_kw = apparent_kva * power_factor
            reactive_kvar = apparent_kva * math.sin(math.acos(power_factor))
        self._analog = [
            *line_voltages,
            *currents,
            active_kw,
            reactive_kvar,
            power_factor,
            self._frequency_hz,
            self._oil_temp_c,
        ]

        regs = [0] * MEASUREMENT_END
        regs[REG_V_AB : REG_V_CA + 1] = [_to_u16(v) for v in line_voltages]
        if self.breaker_closed:
            regs[REG_I_A : REG_I_C + 1] = [_to_u16(i * 10) for i in currents]
            regs[REG_P_KW] = _to_u16(active_kw)
            regs[REG_Q_KVAR] = _to_u16(reactive_kvar)
            regs[REG_PF] = _to_u16(power_factor * 1000)
        regs[REG_FREQ] = _to_u16(self._frequency_hz * 100)
        regs[REG_BREAKER_STATUS] = int(self.breaker_closed)
        regs[REG_OIL_TEMP] = _to_u16(self._oil_temp_c * 10)
        self._measurements = regs

    def analog_values(self) -> list[float]:
        return list(self._analog)

    def setpoint(self, address: int) -> int:
        return self.setpoints[address - MEASUREMENT_END]

    def discrete_inputs(self) -> list[bool]:
        bits = [False] * self.DISCRETE_COUNT
        bits[DI_BREAKER_CLOSED] = self.breaker_closed
        bits[DI_SPRING_CHARGED] = True
        bits[DI_REMOTE_MODE] = True
        return bits

    @staticmethod
    def _check_range(address: int, quantity: int, size: int) -> None:
        if address + quantity > size:
            raise ModbusError(
                ExceptionCode.ILLEGAL_DATA_ADDRESS,
                f"{address}+{quantity} passa do limite {size}",
            )

    def read_coils(self, address: int, quantity: int) -> list[bool]:
        self._check_range(address, quantity, self.COIL_COUNT)
        return self.coils[address : address + quantity]

    def read_discrete_inputs(self, address: int, quantity: int) -> list[bool]:
        self._check_range(address, quantity, self.DISCRETE_COUNT)
        return self.discrete_inputs()[address : address + quantity]

    def read_input_registers(self, address: int, quantity: int) -> list[int]:
        self._check_range(address, quantity, self.INPUT_COUNT)
        return self._measurements[address : address + quantity]

    def read_holding_registers(self, address: int, quantity: int) -> list[int]:
        self._check_range(address, quantity, self.HOLDING_COUNT)
        return (self._measurements + self.setpoints)[address : address + quantity]

    def write_coils(self, address: int, values: tuple[int, ...]) -> None:
        self._check_range(address, len(values), self.COIL_COUNT)
        for offset, value in enumerate(values):
            self.coils[address + offset] = bool(value)
        # Manobra de disjuntor reflete na corrente imediatamente, sem esperar o próximo scan.
        self._render()

    def write_registers(self, address: int, values: tuple[int, ...]) -> None:
        self._check_range(address, len(values), self.HOLDING_COUNT)
        if address < MEASUREMENT_END:
            raise ModbusError(
                ExceptionCode.ILLEGAL_DATA_ADDRESS, "escrita em registrador de medição"
            )
        for offset, value in enumerate(values):
            self.setpoints[address - MEASUREMENT_END + offset] = value
