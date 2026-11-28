"""Suivi du déplacement signé de PAN et arrêt logiciel sur limite."""

import json
import os
from collections import deque
from dataclasses import asdict, dataclass
from enum import Enum
from math import isfinite
from pathlib import Path
from statistics import median
from struct import unpack
from tempfile import NamedTemporaryFile
from time import monotonic, sleep


PAN_LIMIT_DEG = 360.0
STOP_MARGIN_DEG = 15.0
STOP_DELAY_S = 0.06
SAMPLE_INTERVAL_S = 0.02
MAX_SAMPLE_GAP_S = 0.10
SETTLE_TIME_S = 0.20
SETTLE_TIMEOUT_S = 0.70
NEUTRAL_CHECK_S = 0.20
NEUTRAL_DRIFT_TOLERANCE_DEG = 1.0
STOPPED_RATE_DPS = 5.0
MIN_MOVEMENT_DEG = 0.5
START_CONFIRMATION_TIMEOUT_S = 1.5
START_POWER_HOLD_S = 0.25
SPEED_UPDATE_INTERVAL_S = 0.10
TARGET_TOLERANCE_DEG = 3.0


class PanResult(Enum):
    TERMINE = "TERMINE"
    INTERROMPU = "INTERROMPU"
    CIBLE_NON_ATTEINTE = "CIBLE_NON_ATTEINTE"
    LIMITE_HORAIRE = "LIMITE_HORAIRE"
    LIMITE_ANTIHORAIRE = "LIMITE_ANTIHORAIRE"


@dataclass(frozen=True)
class PanState:
    angle: float
    valid: bool
    blocked: int = 0
    axis: str | None = None
    clockwise_sign: int | None = None


class MPU6050:
    # Monter le capteur sur la partie tournante, avec cet axe parallèle à PAN.
    AXIS = "Z"
    CLOCKWISE_SIGN = -1
    GYRO_REGISTER = {"X": 0x43, "Y": 0x45, "Z": 0x47}
    GYRO_SCALE = 32.8  # LSB/(°/s) pour la plage de ±1000 °/s.
    MODELS = {0x68: "MPU-6050", 0x70: "MPU-6500"}

    def __init__(self, bus, address: int):
        self.bus = bus
        self.address = address

    def identity(self) -> int:
        return self._transfer("lecture de WHO_AM_I", self.bus.read_byte_data, 0x75)

    def initialize(self) -> None:
        identity = self.identity()
        if identity not in self.MODELS:
            raise RuntimeError(f"Gyroscope non reconnu (WHO_AM_I={identity:#04x}).")
        self._transfer("réveil", self.bus.write_byte_data, 0x6B, 0x01)  # Horloge PLL.
        self._transfer("configuration du filtre", self.bus.write_byte_data, 0x1A, 0x03)
        self._transfer("configuration du gyroscope", self.bus.write_byte_data, 0x1B, 0x10)  # ±1000 °/s.
        sleep(0.10)
        config = self._transfer("lecture de la plage du gyroscope", self.bus.read_byte_data, 0x1B)
        if config & 0x18 != 0x10:
            raise RuntimeError(f"Plage du gyroscope incorrecte (GYRO_CONFIG={config:#04x}, attendu ±1000 °/s).")

    def calibrate(self) -> float:
        self.initialize()
        samples = []
        for _ in range(15):
            samples.append(self.rate())
            sleep(SAMPLE_INTERVAL_S)
        if max(samples) - min(samples) > 3 or max(map(abs, samples)) > 15:
            raise RuntimeError("MPU6050 instable pendant la calibration. Immobilisez l’axe PAN.")
        return sum(samples) / len(samples)

    def rate(self) -> float:
        data = self._transfer("lecture des axes", self.bus.read_i2c_block_data, self.GYRO_REGISTER[self.AXIS], 2)
        rate = self.CLOCKWISE_SIGN * int.from_bytes(bytes(data), "big", signed=True) / self.GYRO_SCALE
        if abs(rate) >= 990:
            raise RuntimeError("Saturation du gyroscope. Position de PAN incertaine.")
        return rate

    def rates(self) -> tuple[float, float, float]:
        """Lit les trois axes bruts, sans appliquer le signe de correction de PAN."""
        data = self._transfer("lecture des axes", self.bus.read_i2c_block_data, self.GYRO_REGISTER["X"], 6)
        x, y, z = unpack(">hhh", bytes(data))
        return x / self.GYRO_SCALE, y / self.GYRO_SCALE, z / self.GYRO_SCALE

    def _transfer(self, step, operation, register, *args):
        try:
            return operation(self.address, register, *args)
        except OSError as exc:
            exc.add_note(f"Gyroscope à {self.address:#04x} — {step}, registre {register:#04x}.")
            raise


class PanGuard:
    def __init__(self, gyro: MPU6050, state_file: Path):
        self.gyro = gyro
        self.state_file = state_file

    def state(self) -> PanState:
        try:
            state = PanState(**json.loads(self.state_file.read_text(encoding="utf-8")))
            if (state.valid is not True or type(state.angle) not in (float, int)
                    or not isfinite(state.angle) or abs(state.angle) > PAN_LIMIT_DEG
                    or type(state.blocked) is not int or state.blocked not in (-1, 0, 1)
                    or state.axis != MPU6050.AXIS or state.clockwise_sign != MPU6050.CLOCKWISE_SIGN):
                raise ValueError
        except (FileNotFoundError, TypeError, ValueError) as exc:
            raise RuntimeError(
                "Position de PAN inconnue. Lancez pan-reference <angle_actuel> avec l’angle signé "
                "par rapport au repère, ou pan-reference si PAN est au repère."
            ) from exc
        return state

    def _save(self, state: PanState) -> None:
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.state_file.parent, delete=False) as temp:
            temporary_path = Path(temp.name)
            try:
                json.dump({
                    **asdict(state), "axis": MPU6050.AXIS, "clockwise_sign": MPU6050.CLOCKWISE_SIGN,
                }, temp)
                temp.flush()
                os.fsync(temp.fileno())
                os.replace(temporary_path, self.state_file)
                directory = os.open(self.state_file.parent, os.O_RDONLY | os.O_DIRECTORY)
                try:
                    os.fsync(directory)
                finally:
                    os.close(directory)
            finally:
                temporary_path.unlink(missing_ok=True)

    def invalidate(self) -> None:
        self._save(PanState(0.0, False))

    def reference(self, stop, angle: float = 0.0) -> None:
        self.invalidate()
        stop()
        self.gyro.calibrate()
        self._save(PanState(angle, True))

    def run(self, direction: int, duration: float, start, stop, *, brake,
            target: float | None = None, monitor=None, adjust_speed=None) -> PanResult:
        state = self.state()
        limit = PanResult.LIMITE_HORAIRE if direction > 0 else PanResult.LIMITE_ANTIHORAIRE
        if state.blocked == direction or direction * state.angle >= PAN_LIMIT_DEG - STOP_MARGIN_DEG:
            return limit

        stop()
        bias = self.gyro.calibrate()
        if monitor is not None and monitor() is False:
            return PanResult.INTERROMPU
        self._save(PanState(state.angle, False, state.blocked))
        angle = state.angle
        rate = 0.0
        last = 0.0

        def sample(filter_window: deque[float] | None = None) -> float:
            nonlocal angle, rate, last
            raw_rate = self.gyro.rate() - bias
            next_rate = raw_rate
            if filter_window is not None:
                filter_window.append(raw_rate)
                next_rate = median(filter_window)
            now = monotonic()
            elapsed = now - last
            if elapsed > MAX_SAMPLE_GAP_S:
                raise RuntimeError("Mesure du gyroscope trop tardive. Position de PAN incertaine.")
            angle += (rate + next_rate) * elapsed / 2
            rate, last = next_rate, now
            if abs(angle) > PAN_LIMIT_DEG:
                raise RuntimeError(f"Limite PAN dépassée (angle estimé {angle:+.1f}°). Position invalidée.")
            return raw_rate

        result = PanResult.TERMINE
        try:
            last = monotonic()
            brake()
            neutral_until = last + NEUTRAL_CHECK_S
            window = deque([0.0, 0.0], maxlen=3)
            neutral_rates = []
            while last < neutral_until:
                sleep(SAMPLE_INTERVAL_S)
                neutral_rates.append(sample(window))
            drift = angle - state.angle
            if median(map(abs, neutral_rates)) > STOPPED_RATE_DPS or abs(drift) > NEUTRAL_DRIFT_TOLERANCE_DEG:
                peak = max(neutral_rates, key=abs)
                raise RuntimeError(
                    f"Le gyroscope détecte un mouvement de PAN au neutre "
                    f"(médiane {median(neutral_rates):+.1f}°/s, pic {peak:+.1f}°/s, dérive {drift:+.2f}°). "
                    "Position invalidée."
                )
            if monitor is not None and monitor() is False:
                self._save(PanState(angle, True, state.blocked))
                return PanResult.INTERROMPU
            start()
            started_at = monotonic()
            last_speed_update = started_at
            deadline = started_at + duration
            while True:
                sleep(min(SAMPLE_INTERVAL_S, max(0.0, deadline - monotonic())))
                sample()
                if monitor is not None and monitor() is False:
                    result = PanResult.INTERROMPU
                    break
                progress = direction * (angle - state.angle)
                if progress < -2:
                    raise RuntimeError(
                        f"Sens PAN mesuré opposé à la commande (axe {MPU6050.AXIS}, "
                        f"signe {MPU6050.CLOCKWISE_SIGN:+d}). Position invalidée."
                    )
                if last >= started_at + START_CONFIRMATION_TIMEOUT_S and progress < MIN_MOVEMENT_DEG:
                    raise RuntimeError(
                        f"Le gyroscope ne confirme pas le démarrage de PAN après {last - started_at:.1f} s "
                        f"(déplacement signé {angle - state.angle:+.2f}°). Position invalidée."
                    )
                remaining = PAN_LIMIT_DEG - direction * angle
                if remaining <= STOP_MARGIN_DEG + max(0.0, direction * rate) * STOP_DELAY_S:
                    result = limit
                    break
                if target is not None:
                    error = direction * (target - angle)
                    if error <= max(TARGET_TOLERANCE_DEG / 2, max(0.0, direction * rate) * STOP_DELAY_S):
                        break
                if monotonic() >= deadline:
                    break
                if (adjust_speed is not None
                        and (progress >= MIN_MOVEMENT_DEG or last - started_at >= START_POWER_HOLD_S)
                        and last - last_speed_update >= SPEED_UPDATE_INTERVAL_S):
                    adjust_speed(direction * rate)
                    last_speed_update = last

            brake()
            quiet_since = monotonic()
            settle_deadline = quiet_since + SETTLE_TIMEOUT_S
            while True:
                sleep(SAMPLE_INTERVAL_S)
                sample()
                if result is PanResult.TERMINE and monitor is not None and monitor() is False:
                    result = PanResult.INTERROMPU
                if abs(rate) > STOPPED_RATE_DPS:
                    quiet_since = last
                elif last - quiet_since >= SETTLE_TIME_S:
                    break
                if last >= settle_deadline:
                    raise RuntimeError(
                        f"PAN reste en mouvement au neutre ({rate:+.1f}°/s, angle {angle:+.1f}°). "
                        "Vérifiez la calibration du neutre. Position invalidée."
                    )
        finally:
            stop()

        if result is not PanResult.INTERROMPU and direction * (angle - state.angle) < MIN_MOVEMENT_DEG:
            raise RuntimeError("Le MPU6050 ne confirme pas le mouvement de PAN.")
        at_limit = result is limit or direction * angle >= PAN_LIMIT_DEG - STOP_MARGIN_DEG
        if at_limit and result is PanResult.TERMINE:
            result = limit
        self._save(PanState(angle, True, direction if at_limit else 0))
        if result is PanResult.TERMINE and target is not None and abs(target - angle) > TARGET_TOLERANCE_DEG:
            return PanResult.CIBLE_NON_ATTEINTE
        return result
