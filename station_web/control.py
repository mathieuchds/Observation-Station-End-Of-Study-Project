"""État et sécurités de la commande locale."""

from pathlib import Path
from sys import float_info
from tempfile import NamedTemporaryFile
from threading import Event, Lock
from time import monotonic
from math import isfinite

from servomotor_monitoring.pan import PAN_LIMIT_DEG, STOP_MARGIN_DEG, PanResult, PanState
from servomotor_monitoring.servo import MAX_ANGLE, Servo
from station_controller.battery import (
    ADS1115_CONFIG,
    CUTOFF_VOLTAGE,
    BatteryReading,
    BatteryStatus,
    read_battery_measurement,
)
from station_controller.station import park_after_low_battery
from .geometry import nearest_equivalent, tracking_target, wrap_angle


PAN_STEP = 10
TILT_STEP = 5
MAX_STEPS = 3
DEFAULT_TILT_CENTER = MAX_ANGLE / 2
TILT_LIMIT = 45
TILT_COMMAND_INTERVAL = 0.05
DEFAULT_TILT_SPEED = 90
FULL_VOLTAGE = 8.4
BATTERY_INTERVAL = 5
DIRECTIONS = {"left": (Servo.PAN, -1), "right": (Servo.PAN, 1),
              "up": (Servo.TILT, 1), "down": (Servo.TILT, -1)}
HARDWARE_ERRORS = (ImportError, OSError, RuntimeError)


def valid_angle(angle, low, high):
    return type(angle) in (float, int) and low <= angle <= high


def load_tilt_center(path):
    try:
        center = float(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return DEFAULT_TILT_CENTER
    if not valid_angle(center, TILT_LIMIT, MAX_ANGLE - TILT_LIMIT):
        raise ValueError("Centre TILT enregistré hors de la plage valide.")
    return center


def validate_motion_settings(values):
    if values.keys() != {"pan_speed", "tilt_speed"}:
        raise ValueError("Les deux réglages de vitesse sont requis.")
    if not valid_angle(values["pan_speed"], 0, float_info.max) or values["pan_speed"] == 0:
        raise ValueError("La vitesse PAN doit être finie et strictement positive.")
    if not valid_angle(values["tilt_speed"], 5, 180):
        raise ValueError("Indiquer une vitesse TILT comprise entre 5 et 180 °/s.")
    return dict(values)


class Station:
    def __init__(self, controller, *, simulated=False, read_battery=read_battery_measurement,
                 pan_speed=70, tilt_center_file=None, battery_protection=True):
        self.controller = controller
        self.simulated = simulated
        self.read_battery = read_battery
        self.battery_protection = battery_protection
        self.motion_settings = {
            "pan_speed": pan_speed, "tilt_speed": DEFAULT_TILT_SPEED,
        }
        self._motion_settings_lock = Lock()
        self.tilt_center_file = tilt_center_file
        self.tilt_center = DEFAULT_TILT_CENTER if tilt_center_file is None else load_tilt_center(tilt_center_file)
        self.halt = Event()
        self.operation = Lock()
        self.pan = None
        self.pan_target = None
        self.tilt = 0.0
        self.voltage = None
        self.battery_status = "unavailable"
        self.battery_due = 0.0
        self.healthy = False
        self.fault = None
        self.fault_handled = False
        self.busy = False
        self.message = "Station prête."
        self._read_pan()
        self.poll()

    def _read_pan(self):
        try:
            self.pan = self.controller.pan_state()
        except HARDWARE_ERRORS:
            self.pan = None
            self.pan_target = None
            return
        self.pan_target = self.pan.angle

    def _publish(self):
        limits = {}
        if self.pan is not None:
            if self.pan.blocked == -1 or self.pan.angle <= -PAN_LIMIT_DEG + STOP_MARGIN_DEG:
                limits["left"] = "Limite PAN antihoraire atteinte"
            if self.pan.blocked == 1 or self.pan.angle >= PAN_LIMIT_DEG - STOP_MARGIN_DEG:
                limits["right"] = "Limite PAN horaire atteinte"
        if self.tilt is not None:
            if self.tilt >= TILT_LIMIT:
                limits["up"] = "Limite haute de TILT atteinte"
            if self.tilt <= -TILT_LIMIT:
                limits["down"] = "Limite basse de TILT atteinte"

        percent = None
        if self.voltage is not None:
            fraction = (self.voltage - CUTOFF_VOLTAGE) / (FULL_VOLTAGE - CUTOFF_VOLTAGE)
            percent = round(100 * min(1, max(0, fraction)))
        self.snapshot = {
            "mode": "simulation" if self.simulated else "hardware",
            "battery": {
                "percent": percent, "voltage": self.voltage, "status": self.battery_status,
                "protection": self.battery_protection,
            },
            "pan": self.pan_target,
            "pan_measured": self.pan.angle if self.pan is not None else None,
            "tilt": self.tilt,
            "tilt_center": self.tilt_center,
            "tilt_real": None if self.tilt is None else self.tilt_center + self.tilt,
            "limits": limits,
            "busy": self.busy,
            "fault": self.fault,
            "message": self.message,
        }

    def _measure(self, *, force=False):
        if self.halt.is_set():
            return False
        if not force and monotonic() < self.battery_due:
            return self.fault is None
        try:
            reading = self.read_battery(prime=not self.healthy)
        except HARDWARE_ERRORS:
            self.voltage = None
            self.battery_status = "unavailable"
            if self.battery_protection:
                self.fault = self.fault or "Mesure de batterie indisponible."
        else:
            self.voltage = reading.pack_voltage
            if reading.status is BatteryStatus.ANORMAL:
                self.battery_status = "low"
                if self.battery_protection:
                    self.fault = self.fault or "Seuil batterie atteint."
            else:
                self.battery_status = "normal"
                if self.fault is None:
                    self.healthy = True
        self.battery_due = monotonic() + BATTERY_INTERVAL
        self._publish()
        return self.fault is None

    def _can_move(self, *, force=False):
        if self.battery_protection:
            return self._measure(force=force)
        return not self.halt.is_set() and self.fault is None

    def update_motion_settings(self, values, *, persist=None):
        clean = validate_motion_settings(values)
        with self._motion_settings_lock:
            if persist is not None:
                persist(clean)
            self.motion_settings = clean

    def pan_diagnostics(self):
        if self.simulated:
            return "Gyroscope simulé."
        if not self.operation.acquire(blocking=False):
            return "Bus réservé par une commande de la station."
        try:
            identity = self.controller.gyro_identity()
            return f"Gyroscope I²C {self.controller.gyro_address:#04x} · WHO_AM_I={identity:#04x}"
        except HARDWARE_ERRORS as exc:
            return f"Gyroscope I²C {self.controller.gyro_address:#04x} indisponible · {exc}"
        finally:
            self.operation.release()

    def _finish_fault(self):
        if self.fault is None or self.fault_handled:
            return
        self.fault_handled = True
        self.message = "Déplacements bloqués. Redémarrage requis après résolution du défaut."
        if not self.healthy:
            return
        if self.battery_status == "low" and not self.halt.is_set():
            try:
                park_after_low_battery(self.controller, tilt_center=self.tilt_center)
            except HARDWARE_ERRORS:
                self.message = "Retour à l’origine interrompu. Déplacements bloqués."
            finally:
                tilt = Servo.TILT.angle
                self.tilt = None if tilt is None else tilt - self.tilt_center
                self._read_pan()
        for servo in Servo:
            try:
                self.controller.stop(servo)
            except HARDWARE_ERRORS:
                self.message = "Défaut de coupure PWM. Déplacements bloqués."

    def poll(self):
        if not self.operation.acquire(blocking=False):
            return
        try:
            self._measure(force=True)
            self._finish_fault()
            self._publish()
        finally:
            self.operation.release()

    def emergency_stop(self):
        """Interrompt les mouvements, coupe les PWM et verrouille la station."""
        self.halt.set()
        with self.operation:
            self.fault = "Arrêt d’urgence activé."
            self.fault_handled = True
            self.healthy = False
            self.busy = False
            self.message = "PWM coupés. Redémarrer l’application pour réarmer la station."
            failures = []
            for servo in Servo:
                try:
                    self.controller.stop(servo)
                except HARDWARE_ERRORS as exc:
                    failures.append(str(exc))
            if failures:
                self.message = "Arrêt demandé, mais la coupure PWM n’a pas pu être confirmée."
            self._publish()
        return True

    def _command(self, action, *args):
        if not self.operation.acquire(blocking=False):
            return False
        try:
            self.busy = True
            self._publish()
            if self._can_move(force=True):
                action(*args)
                return True
            return False
        finally:
            try:
                self._finish_fault()
                self.busy = False
                self._publish()
            finally:
                self.operation.release()

    def move(self, direction, steps=1):
        if type(steps) is not int or not 1 <= steps <= MAX_STEPS:
            raise ValueError(f"Indiquer de 1 à {MAX_STEPS} appuis.")
        return self._command(self._move, direction, steps)

    def _move(self, direction, steps):
        if direction in self.snapshot["limits"]:
            self.message = self.snapshot["limits"][direction]
            return
        servo, sign = DIRECTIONS[direction]
        if servo is Servo.PAN:
            if self.pan is None:
                self.message = "PAN inconnu. Renseigner son angle actuel."
                return
            target = max(-PAN_LIMIT_DEG, min(PAN_LIMIT_DEG, self.pan_target + sign * steps * PAN_STEP))
            self._set_pan(target)
        elif self.tilt is None:
            self.message = "TILT inconnu. Utiliser Orientation de base pour le recentrer."
        else:
            self._set_tilt(max(-TILT_LIMIT, min(TILT_LIMIT, self.tilt + sign * steps * TILT_STEP)))

    def _set_tilt(self, target, *, center=None, monitor=lambda: True):
        if center is None:
            center = self.tilt_center
        destination = center + target
        try:
            if self.tilt is None:
                # Après un défaut, seule la nouvelle consigne est connue.
                angles = ((destination, 0),)
            else:
                start = self.tilt_center + self.tilt
                angles = self._tilt_angles(start, destination)
            for angle, delay in angles:
                if self.halt.wait(delay) or not monitor() or not self._can_move():
                    self.message = "Mouvement TILT interrompu."
                    return False
                self.controller.set_angle(Servo.TILT, angle)
                self.tilt = angle - self.tilt_center
        except HARDWARE_ERRORS as exc:
            self.tilt = None
            self.message = str(exc)
            return False
        self.tilt = target
        self.message = "Consigne TILT envoyée."
        return True

    def _tilt_angles(self, start, destination):
        speed = self.motion_settings["tilt_speed"]
        while abs(destination - start) > speed * TILT_COMMAND_INTERVAL:
            start += speed * TILT_COMMAND_INTERVAL * (1 if destination > start else -1)
            yield start, TILT_COMMAND_INTERVAL
        yield destination, abs(destination - start) / speed

    def position(self, axis, angle):
        if axis == "pan" and valid_angle(angle, -PAN_LIMIT_DEG, PAN_LIMIT_DEG):
            return self._command(self._set_pan, angle)
        if axis == "tilt" and valid_angle(angle, -TILT_LIMIT, TILT_LIMIT):
            return self._command(self._set_tilt, angle)
        raise ValueError("Indiquer une consigne PAN entre −360° et +360° ou TILT entre −45° et +45°.")

    def track(self, x, y, width, height, field_of_view, *, deadband=.1, gain=.75,
              pan_sign=1, tilt_sign=1, active=lambda: True):
        """Calcule en degrés réels puis commande PAN/TILT indépendamment."""
        return self._command(
            self._track, x, y, width, height, field_of_view,
            deadband, gain, pan_sign, tilt_sign, active,
        )

    def _track(self, x, y, width, height, field_of_view,
               deadband, gain, pan_sign, tilt_sign, active):
        corrections = []
        if self.pan is None or self.tilt is None:
            self.message = "Suivi impossible : position PAN ou TILT inconnue."
            return
        target = tracking_target(
            pan=wrap_angle(self.pan.angle), tilt=self.tilt,
            x=x, y=y, width=width, height=height, horizontal_fov=field_of_view,
            gain=gain, deadband=deadband, pan_sign=pan_sign, tilt_sign=tilt_sign,
        )
        if target.delta_pan and active():
            physical_pan = nearest_equivalent(
                target.pan, self.pan.angle, -PAN_LIMIT_DEG, PAN_LIMIT_DEG,
            )
            self._set_pan(physical_pan, monitor=active)
            corrections.append("PAN")
        if target.delta_tilt and target.tilt != self.tilt and active():
            self._set_tilt(target.tilt, monitor=active)
            corrections.append("TILT")
        if not corrections:
            self.message = "Cible centrée."
        elif active():
            self.message = f"Suivi automatique : correction {'/'.join(corrections)}."
            if target.tilt_clamped:
                self.message += " TILT limité mécaniquement ; correction PAN conservée."

    def set_tilt_center(self, center):
        if not valid_angle(center, TILT_LIMIT, MAX_ANGLE - TILT_LIMIT):
            raise ValueError("Indiquer un centre TILT réel entre 45° et 135°.")
        return self._command(self._change_tilt_center, center)

    def _change_tilt_center(self, center):
        if not self._set_tilt(0, center=center):
            return
        self.tilt_center = center
        self.message = f"TILT recentré à {center:g}° réels."
        self._save_tilt_center()

    def reference_tilt(self, angle):
        if not valid_angle(angle, -TILT_LIMIT, TILT_LIMIT):
            raise ValueError("Indiquer un angle TILT entre −45° et +45°.")
        return self._command(self._reference_tilt, angle)

    def _reference_tilt(self, angle):
        if self.tilt is None:
            self.message = "Consigne servo inconnue. Utiliser Orientation de base avant de référencer TILT."
            return
        center = self.tilt_center + self.tilt - angle
        if not valid_angle(center, TILT_LIMIT, MAX_ANGLE - TILT_LIMIT):
            self.message = "Angle incompatible avec un centre servo entre 45° et 135°."
            return
        self.tilt_center = center
        self.tilt = angle
        self.message = f"Angle actuel de TILT enregistré à {angle:+g}°."
        self._save_tilt_center()

    def _save_tilt_center(self):
        path = self.tilt_center_file
        if path is None:
            return
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as output:
                temporary = Path(output.name)
                try:
                    output.write(f"{self.tilt_center}\n")
                    output.flush()
                    temporary.replace(path)
                finally:
                    temporary.unlink(missing_ok=True)
        except OSError:
            self.message += " Centre non sauvegardé pour le prochain démarrage."

    def reference_pan(self, angle):
        if not valid_angle(angle, -PAN_LIMIT_DEG, PAN_LIMIT_DEG):
            raise ValueError("Indiquer un angle PAN entre −360° et +360°.")
        return self._command(self._reference_pan, angle)

    def _reference_pan(self, angle):
        try:
            self.controller.reference_pan(angle)
        except HARDWARE_ERRORS as exc:
            self.message = str(exc)
        else:
            self.message = f"Angle actuel de PAN enregistré à {angle:+g}°."
        finally:
            self._read_pan()

    def reset_orientation(self):
        return self._command(self._reset_orientation)

    def _reset_orientation(self):
        if not self._set_tilt(0):
            return
        if self.pan is None:
            self.message = "TILT recentré. Renseigner l’angle actuel de PAN avant de le ramener à zéro."
            return
        self._set_pan(0)
        self.message = "TILT recentré. " + self.message

    def _set_pan(self, target, *, monitor=lambda: True):
        if self.pan is None:
            self.message = "PAN inconnu. Renseigner son angle actuel."
            return
        direction = "right" if target > self.pan.angle else "left" if target < self.pan.angle else None
        if direction in self.snapshot["limits"]:
            self.message = self.snapshot["limits"][direction]
            return
        try:
            result = self.controller.set_angle(
                Servo.PAN, target, pan_speed_dps=self.motion_settings["pan_speed"],
                monitor=lambda: monitor() and self._can_move(),
            )
        except HARDWARE_ERRORS as exc:
            self._read_pan()
            self.message = str(exc)
            return
        self._read_pan()
        if result is PanResult.TERMINE and self.pan is not None:
            self.pan_target = target
        self.message = {
            PanResult.TERMINE: "Consigne PAN atteinte.",
            PanResult.LIMITE_HORAIRE: "Limite PAN horaire atteinte.",
            PanResult.LIMITE_ANTIHORAIRE: "Limite PAN antihoraire atteinte.",
            PanResult.CIBLE_NON_ATTEINTE: "PAN n’a pas atteint la consigne.",
            PanResult.INTERROMPU: "Mouvement PAN interrompu.",
        }[result]


class SimulatedController:
    """Simulation de l’interface matérielle, sans accès à I²C."""

    def __init__(self):
        self.pan = PanState(0.0, True)

    def pan_state(self):
        return self.pan

    def reference_pan(self, angle):
        self.pan = PanState(angle, True)

    def set_angle(self, servo, angle, *, monitor=None, pan_speed_dps=None):
        if servo is not Servo.PAN:
            servo.angle = angle
            return None
        if monitor is not None and not monitor():
            return PanResult.INTERROMPU
        limit = PAN_LIMIT_DEG - STOP_MARGIN_DEG
        if angle >= limit:
            self.pan = PanState(limit, True, 1)
            return PanResult.LIMITE_HORAIRE
        if angle <= -limit:
            self.pan = PanState(-limit, True, -1)
            return PanResult.LIMITE_ANTIHORAIRE
        self.pan = PanState(angle, True)
        return PanResult.TERMINE

    def stop(self, servo):
        pass


def simulated_battery(*, prime=False):
    return BatteryReading(raw=20_290, config=ADS1115_CONFIG)
