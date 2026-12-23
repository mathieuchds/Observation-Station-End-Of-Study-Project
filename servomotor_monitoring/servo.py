"""Pilotage et lecture du signal PWM d'un PCA9685 dédié aux servos."""

from collections.abc import Callable
from dataclasses import dataclass, replace
from enum import Enum
from errno import ENXIO, EREMOTEIO
from fcntl import LOCK_EX, LOCK_NB, flock
from math import isfinite
from pathlib import Path
from time import sleep

from .gpio_pwm import GpioPwm
from .pan import MPU6050, PAN_LIMIT_DEG, TARGET_TOLERANCE_DEG, PanGuard, PanResult, PanState


class Servo(Enum):
    ZOOM = 0
    PAN = 1
    TILT = 12

    def __init__(self, _channel: int):
        self.angle: float | None = None


MAX_ANGLE = 180
GPIO_PWM_CHANNELS = {Servo.PAN: 0, Servo.TILT: 1}
ZOOM_ORIGIN = 0
# Reprendre la puissance du test temporisé validé dans les deux sens.
PAN_POSITION_POWER = 0.20
PAN_SPEED_GAIN = 0.003
PAN_SPEED_MAX_POWER_STEP = 0.05
PAN_SPEED_TOLERANCE_DPS = 3.0
PAN_POSITION_TIMEOUT = 8.0


class Direction(Enum):
    HORAIRE = 1
    ANTIHORAIRE = -1


@dataclass(frozen=True)
class Calibration:
    min_us: int = 1000
    neutral_us: int = 1500
    max_us: int = 2000
    inverted: bool = False


CALIBRATIONS = {
    Servo.ZOOM: Calibration(),
    Servo.PAN: Calibration(inverted=True),
    Servo.TILT: Calibration(),
}

MODE1 = 0x00
MODE2 = 0x01
LED0_ON_L = 0x06
PRE_SCALE = 0xFE
AUTO_INCREMENT = 0x20
SLEEP = 0x10
FULL_OUTPUT = 0x10
OSCILLATOR_HZ = 25_000_000
# Déduit des durées mesurées à l’oscilloscope sur le PCA9685 de la station.
MEASURED_OSCILLATOR_HZ = 28_990_000
PWM_STEPS = 4096
PWM_HZ = 50
PRESCALE = round(OSCILLATOR_HZ / (PWM_STEPS * PWM_HZ)) - 1


class ServoController:
    """Ouvre le bus à l'entrée du bloc with et coupe les PWM pilotés à sa sortie."""

    def __init__(self, bus: int = 1, address: int = 0x40, *, gyro_address: int = 0x68,
                 pan_state_file: Path | None = None, pan_neutral_us: int | None = None,
                 gpio_pwm: bool = False):
        if bus < 0:
            raise ValueError("Le numéro du bus I²C doit être positif ou nul.")
        if not 0x40 <= address <= 0x77 or address == 0x70:
            raise ValueError("L’adresse du PCA9685 doit être comprise entre 0x40 et 0x77, hors All Call 0x70.")
        if gyro_address not in (0x68, 0x69):
            raise ValueError("L’adresse du MPU6050 doit être 0x68 ou 0x69.")
        if gyro_address == address:
            raise ValueError("Le PCA9685 et le gyroscope doivent avoir des adresses I²C distinctes.")
        self.bus = bus
        self.address = address
        self.gyro_address = gyro_address
        pan_calibration = CALIBRATIONS[Servo.PAN]
        if pan_neutral_us is not None:
            if not pan_calibration.min_us < pan_neutral_us < pan_calibration.max_us:
                raise ValueError("Le neutre PAN doit être strictement entre les impulsions minimale et maximale.")
            pan_calibration = replace(pan_calibration, neutral_us=pan_neutral_us)
        self.pan_calibration = pan_calibration
        state_dir = Path.home() / ".local/state/servomotor_monitoring"
        pan_output = "gpio12" if gpio_pwm else f"{address:02x}"
        self.pan_state_file = pan_state_file or state_dir / f"pan-{bus}-{pan_output}.json"
        self.gpio_pwm = GpioPwm() if gpio_pwm else None
        self._gpio_active = set()
        self._device = None
        self._configured = False

    def __enter__(self):
        from smbus2 import SMBus

        if self._device is not None:
            raise RuntimeError("Ce contrôleur est déjà ouvert.")
        self._device = SMBus(self.bus)
        return self

    def __exit__(self, exc_type, exc, traceback):
        try:
            if self._configured or self._gpio_active:
                failure = None
                for servo in Servo:
                    if self.gpio_pwm is not None and servo not in self._gpio_active:
                        if servo is not Servo.ZOOM or not self._configured:
                            continue
                    try:
                        self._disable(servo)
                    except (OSError, RuntimeError) as error:
                        failure = error
                if failure is not None:
                    if exc is None:
                        raise failure
                    exc.add_note(f"Échec de la coupure PWM : {failure}")
        finally:
            self._configured = False
            self._gpio_active.clear()
            self._device.close()
            self._device = None

    def check(self) -> tuple[int, int]:
        """Lit MODE1 et PRE_SCALE pour vérifier la réponse de la carte."""
        return self._read(MODE1), self._read(PRE_SCALE)

    def group_addresses(self) -> dict[str, tuple[int, bool]]:
        """Lit les adresses de groupe sur 7 bits et leur état d’activation."""
        mode = self._read(MODE1)
        groups = ("SUBADR1", "SUBADR2", "SUBADR3", "ALLCALL")
        return {
            name: (self._read(0x02 + offset) >> 1, bool(mode & (0x08 >> offset)))
            for offset, name in enumerate(groups)
        }

    def check_outputs(self) -> None:
        if self.gpio_pwm is None:
            self.check()
        else:
            self.gpio_pwm.check()

    @property
    def zoom_available(self) -> bool:
        if self.gpio_pwm is None or self._configured:
            return True
        try:
            self.check()
        except OSError as exc:
            if exc.errno not in (ENXIO, EREMOTEIO):
                raise
            return False
        return True

    def status(self) -> dict[Servo, str]:
        """Lit les sorties programmées sur la carte, sans retour mécanique."""
        if self.gpio_pwm is not None:
            return {servo: self.output_status(servo) for servo in Servo}
        mode, prescale = self.check()
        return {servo: self._output_status(servo, mode, prescale) for servo in Servo}

    def output_status(self, servo: Servo) -> str:
        """Relit le PWM programmé pour un axe."""
        if self.gpio_pwm is not None:
            if servo in GPIO_PWM_CHANNELS:
                return self.gpio_pwm.status(GPIO_PWM_CHANNELS[servo])
            if not self.zoom_available:
                return "PCA9685 indisponible"
        return self._output_status(servo, *self.check())

    def _output_status(self, servo: Servo, mode: int, prescale: int) -> str:
        register = self._channel_register(servo)
        if mode & AUTO_INCREMENT:
            on_low, on_high, off_low, off_high = self._device.read_i2c_block_data(self.address, register, 4)
        else:
            on_low, on_high, off_low, off_high = (
                self._read(register + offset) for offset in range(4)
            )
        if mode & SLEEP or off_high & FULL_OUTPUT:
            return "PWM désactivé"
        if on_high & FULL_OUTPUT:
            return "sortie active en continu"
        on_tick = on_low | ((on_high & 0x0F) << 8)
        off_tick = off_low | ((off_high & 0x0F) << 8)
        ticks = (off_tick - on_tick) % PWM_STEPS
        width_us = ticks * (prescale + 1) * 1_000_000 / MEASURED_OSCILLATOR_HZ
        return f"impulsion programmée ≈ {width_us:.0f} µs"

    def move(self, servo: Servo, power: float, direction: Direction, *,
             duration: float = 0.5) -> PanResult | None:
        """Surveille PAN pendant duration secondes ou fixe la cible de ZOOM/TILT."""
        if not isinstance(servo, Servo) or not isinstance(direction, Direction):
            raise TypeError("Les arguments servo et direction doivent être des membres de leurs enums.")
        if not isfinite(power) or not 0 <= power <= 100:
            raise ValueError("La puissance doit être comprise entre 0 et 100 %.")
        if power == 0:
            self.stop(servo)
            return PanResult.TERMINE if servo is Servo.PAN else None

        fraction = direction.value * power / 100
        if servo is Servo.PAN:
            if not isfinite(duration) or duration <= 0:
                raise ValueError("La durée de rotation de PAN doit être finie et strictement positive.")
            self._lock_bus()
            servo.angle = None
            guard = self._pan_guard()
            result = guard.run(
                direction.value, duration,
                start=lambda: self._set_output(Servo.PAN, fraction),
                stop=lambda: self._disable(Servo.PAN),
                brake=lambda: self._set_output(Servo.PAN, 0),
            )
            servo.angle = guard.state().angle
            return result
        self.set_angle(servo, (1 + fraction) * MAX_ANGLE / 2)
        return None

    def reference_pan(self, angle: float = 0.0) -> None:
        """Enregistre l’angle signé actuel de PAN immobile, par rapport au repère."""
        if not isfinite(angle) or not -PAN_LIMIT_DEG <= angle <= PAN_LIMIT_DEG:
            raise ValueError(f"L’angle de PAN doit être dans la plage ±{PAN_LIMIT_DEG:g}°.")
        self._lock_bus()
        Servo.PAN.angle = None
        self._pan_guard().reference(lambda: self._disable(Servo.PAN), angle)
        Servo.PAN.angle = angle

    def run_pan_timed_untracked(self, power: float, direction: Direction, *, duration: float,
                              hold_neutral: bool = False) -> float | None:
        """Applique un PWM de banc, puis renvoie la largeur programmée en µs."""
        if not isinstance(direction, Direction):
            raise TypeError("La direction doit être un membre de Direction.")
        if not isfinite(power) or not 0 <= power <= 100:
            raise ValueError("La puissance doit être comprise entre 0 et 100 %.")
        if not isfinite(duration) or duration <= 0:
            raise ValueError("La durée de rotation de PAN doit être finie et strictement positive.")
        if hold_neutral and power != 0:
            raise ValueError("La commande du neutre exige une vitesse de 0 %.")
        if power == 0 and not hold_neutral:
            self.stop(Servo.PAN)
            return None

        self._lock_bus()
        self._pan_guard().invalidate()
        Servo.PAN.angle = None
        try:
            pulse_us = self._set_output(Servo.PAN, direction.value * power / 100)
            sleep(duration)
            return pulse_us
        finally:
            self._disable(Servo.PAN)

    def pan_position(self) -> float:
        """Renvoie la dernière position signée et validée, en degrés."""
        return self.pan_state().angle

    def pan_state(self) -> PanState:
        """Lit la position validée de PAN et le sens éventuellement bloqué."""
        Servo.PAN.angle = None
        state = self._pan_guard().state()
        Servo.PAN.angle = state.angle
        return state

    def _pan_guard(self) -> PanGuard:
        return PanGuard(MPU6050(self._device, self.gyro_address), self.pan_state_file)

    def gyro_identity(self) -> int:
        """Lit l’identité du gyroscope PAN sans modifier sa configuration."""
        return MPU6050(self._device, self.gyro_address).identity()

    def set_angle(self, servo: Servo, angle: float, *,
                  monitor: Callable[[], bool | None] | None = None,
                  pan_speed_dps: float | None = None) -> PanResult | None:
        """Commande un angle absolu, avec une vitesse cible facultative pour PAN."""
        if not isinstance(servo, Servo):
            raise TypeError("Le moteur doit être un membre de Servo.")
        if servo is Servo.PAN:
            if not isfinite(angle) or not -PAN_LIMIT_DEG <= angle <= PAN_LIMIT_DEG:
                raise ValueError(f"L’angle de PAN doit être dans la plage ±{PAN_LIMIT_DEG:g}°.")
            if pan_speed_dps is not None and (not isfinite(pan_speed_dps) or pan_speed_dps <= 0):
                raise ValueError("La vitesse de PAN doit être finie et strictement positive.")
            self._lock_bus()
            return self._position_pan(angle, monitor, pan_speed_dps)
        if not isfinite(angle) or not 0 <= angle <= MAX_ANGLE:
            raise ValueError(f"L’angle doit être compris entre 0° et {MAX_ANGLE}°.")
        servo.angle = None
        self._set_output(servo, 2 * angle / MAX_ANGLE - 1)
        servo.angle = angle
        return None

    def center_tilt(self) -> None:
        """Maintient TILT à sa consigne centrale pendant le montage du palonnier."""
        self.set_angle(Servo.TILT, 90)

    def initialize_zoom(self) -> None:
        """Place ZOOM à son origine mécanique."""
        self.set_angle(Servo.ZOOM, ZOOM_ORIGIN)

    def reset_positions(self, *, monitor: Callable[[], bool | None] | None = None) -> PanResult:
        """Ramène PAN à son zéro, puis place TILT et ZOOM à leur origine."""
        result = self.set_angle(Servo.PAN, 0, monitor=monitor)
        if result is PanResult.TERMINE:
            self.center_tilt()
            if self.zoom_available:
                self.initialize_zoom()
        return result

    def _position_pan(self, target: float, monitor: Callable[[], bool | None] | None,
                      speed_dps: float | None) -> PanResult:
        guard = self._pan_guard()
        position = self.pan_position()
        for _ in range(3):
            error = target - position
            if abs(error) <= TARGET_TOLERANCE_DEG:
                return PanResult.TERMINE
            direction = Direction.HORAIRE if error > 0 else Direction.ANTIHORAIRE
            Servo.PAN.angle = None
            power = PAN_POSITION_POWER
            pulse_us = None

            def drive() -> None:
                nonlocal pulse_us
                pulse_us = self._set_output(Servo.PAN, direction.value * power)

            def adjust_speed(forward_rate: float) -> None:
                nonlocal power
                speed_error = speed_dps - forward_rate
                if abs(speed_error) <= PAN_SPEED_TOLERANCE_DPS:
                    return
                step = max(-PAN_SPEED_MAX_POWER_STEP, min(PAN_SPEED_MAX_POWER_STEP, PAN_SPEED_GAIN * speed_error))
                next_power = round(min(1.0, max(PAN_POSITION_POWER, power + step)), 2)
                if next_power != power:
                    power = next_power
                    drive()

            try:
                result = guard.run(
                    direction.value, PAN_POSITION_TIMEOUT,
                    start=drive,
                    stop=lambda: self._disable(Servo.PAN),
                    brake=lambda: self._set_output(Servo.PAN, 0),
                    target=target, monitor=monitor,
                    adjust_speed=adjust_speed if speed_dps is not None else None,
                )
            except (OSError, RuntimeError) as exc:
                if pulse_us is not None:
                    exc.add_note(f"PAN {direction.name.lower()} vers {target:+g}° — "
                                 f"dernière impulsion de rotation confirmée : {pulse_us:.1f} µs.")
                raise
            position = guard.state().angle
            Servo.PAN.angle = position
            if result is not PanResult.CIBLE_NON_ATTEINTE:
                return result
        return PanResult.CIBLE_NON_ATTEINTE

    def _set_output(self, servo: Servo, fraction: float) -> float:
        calibration = self.pan_calibration if servo is Servo.PAN else CALIBRATIONS[servo]
        if calibration.inverted:
            fraction = -fraction
        limit = calibration.max_us if fraction >= 0 else calibration.min_us
        width_us = calibration.neutral_us + (limit - calibration.neutral_us) * abs(fraction)
        # Garder les impulsions existantes de ZOOM/TILT, déjà montés mécaniquement.
        timing_hz = MEASURED_OSCILLATOR_HZ if servo is Servo.PAN else OSCILLATOR_HZ
        ticks = round(width_us * timing_hz / ((PRESCALE + 1) * 1_000_000))

        if self.gpio_pwm is not None and servo in GPIO_PWM_CHANNELS:
            self._lock_bus()
            self._gpio_active.add(servo)
            if servo is Servo.TILT:
                width_us = ticks * (PRESCALE + 1) * 1_000_000 / MEASURED_OSCILLATOR_HZ
            return self.gpio_pwm.set_pulse(GPIO_PWM_CHANNELS[servo], width_us)

        if not self._configured:
            self._configure()
        register = self._channel_register(servo)
        pwm = [0, 0, ticks & 0xFF, ticks >> 8]
        self._device.write_i2c_block_data(self.address, register, pwm)
        if servo is Servo.PAN:
            programmed = self._device.read_i2c_block_data(self.address, register, 4)
            if programmed != pwm:
                raise RuntimeError(
                    f"Le PCA9685 n’a pas confirmé le PWM de PAN "
                    f"({width_us:.1f} µs demandés, registres lus {bytes(programmed).hex(' ')})."
                )
        return ticks * (PRESCALE + 1) * 1_000_000 / MEASURED_OSCILLATOR_HZ

    def stop(self, servo: Servo) -> None:
        """Coupe le PWM du canal sans modifier la fréquence du PCA9685."""
        self._lock_bus()
        if servo is Servo.ZOOM and not self.zoom_available:
            return
        self._disable(servo)

    @staticmethod
    def _channel_register(servo: Servo) -> int:
        return LED0_ON_L + 4 * servo.value

    def _read(self, register: int) -> int:
        if self._device is None:
            raise RuntimeError("Ouvrez le contrôleur avec with ServoController(...).")
        try:
            return self._device.read_byte_data(self.address, register)
        except OSError as exc:
            exc.add_note(f"PCA9685 à {self.address:#04x} — lecture du registre {register:#04x}.")
            raise

    def _write(self, register: int, value: int) -> None:
        try:
            self._device.write_byte_data(self.address, register, value)
        except OSError as exc:
            exc.add_note(f"PCA9685 à {self.address:#04x} — écriture du registre {register:#04x}.")
            raise

    def _disable(self, servo: Servo) -> None:
        if self.gpio_pwm is not None:
            if servo in GPIO_PWM_CHANNELS:
                self.gpio_pwm.stop(GPIO_PWM_CHANNELS[servo])
                self._gpio_active.discard(servo)
                return
        self._write(self._channel_register(servo) + 3, FULL_OUTPUT)

    def _lock_bus(self) -> None:
        if self._device is None:
            raise RuntimeError("Ouvrez le contrôleur avec with ServoController(...).")
        try:
            flock(self._device.fd, LOCK_EX | LOCK_NB)
        except BlockingIOError as exc:
            raise RuntimeError(f"Une commande est déjà en cours sur /dev/i2c-{self.bus}.") from exc

    def claim_bus(self) -> None:
        """Réserve le bus jusqu’à la fermeture du contrôleur sans modifier les sorties."""
        self._lock_bus()

    def _configure(self) -> None:
        self._lock_bus()
        self._configured = True
        pca_servos = tuple(Servo) if self.gpio_pwm is None else (Servo.ZOOM,)
        for servo in pca_servos:
            self._disable(servo)
        self._write(MODE1, AUTO_INCREMENT | SLEEP)
        self._write(PRE_SCALE, PRESCALE)
        self._write(MODE2, 0x04)  # Sorties totem-pole, mise à jour à la condition STOP.
        for servo in pca_servos:
            self._disable(servo)
        self._write(MODE1, AUTO_INCREMENT)
        sleep(0.0005)
