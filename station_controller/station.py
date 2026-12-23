"""Cycle de fonctionnement de l’automate de la station."""

from collections.abc import Callable
from math import ceil, isfinite
from os import read
from select import select
from time import monotonic, sleep

from servomotor_monitoring.pan import PAN_LIMIT_DEG, PanResult
from servomotor_monitoring.servo import MAX_ANGLE, ZOOM_ORIGIN, Servo, ServoController

from .battery import BatteryStatus, check_battery


def _move_test_axis(controller: ServoController, servo: Servo, current: float | None,
                    origin: float, target: float, speed: float,
                    monitor: Callable[[], bool]) -> None:
    if current is None:
        controller.set_angle(servo, origin)
        current = origin
    distance = target - current
    steps = max(1, ceil(abs(distance) / 2.0))
    spacing = abs(distance) / steps / speed
    for index in range(1, steps + 1):
        deadline = monotonic() + spacing
        while monitor():
            remaining = deadline - monotonic()
            if remaining <= 0:
                break
            sleep(min(remaining, 0.05))
        else:
            return
        angle = target if index == steps else current + distance * index / steps
        controller.set_angle(servo, angle)


def park_after_low_battery(controller: ServoController, *, tilt_center: float | None = None) -> None:
    """Positionne les axes fixes, même si le zéro de PAN est indisponible."""
    if tilt_center is None:
        controller.center_tilt()
    else:
        controller.set_angle(Servo.TILT, tilt_center)
    if controller.zoom_available:
        controller.initialize_zoom()
    try:
        result = controller.set_angle(Servo.PAN, 0)
    except (OSError, RuntimeError) as exc:
        print(f"Retour de PAN impossible : {exc}", flush=True)
    else:
        if result is not PanResult.TERMINE:
            print(f"Retour de PAN incomplet ({result.name}).", flush=True)
    sleep(1.0)  # Laisser les servos positionnels atteindre leur consigne avant la coupure PWM.


def run_station(controller: ServoController, stdin_fd: int, *,
                interval: float = 5.0,
                motor_test: bool = False, center_tilt: bool = False, initial_positions: bool = False,
                init_zoom: bool = False,
                motor_speed: float | None = None,
                zoom_speed: float | None = None,
                battery_check: Callable[[], BatteryStatus] | None = None,
                startup_battery_check: Callable[[], BatteryStatus] | None = None) -> int:
    """Autorise les déplacements jusqu’à un défaut batterie ou à l’arrêt."""
    if not isfinite(interval) or interval <= 0:
        raise ValueError("L’intervalle de contrôle doit être fini et strictement positif.")
    for speed in (motor_speed, zoom_speed):
        if speed is not None and (not isfinite(speed) or speed <= 0):
            raise ValueError("Indiquez une vitesse finie et strictement positive.")

    controller.check_outputs()
    for servo in Servo:
        controller.stop(servo)
    if battery_check is None:
        battery_check = check_battery
        if startup_battery_check is None:
            startup_battery_check = lambda: check_battery(startup=True)
    status = (startup_battery_check or battery_check)()
    if status is not BatteryStatus.NORMAL:
        print(f"Défaut batterie ({status}) au démarrage. Déplacements bloqués.", flush=True)
        return 2
    next_check = monotonic() + interval

    positioning_only = center_tilt or init_zoom or initial_positions
    prompt = "0 <angle> pour ZOOM"
    if motor_test:
        prompt += ", 1 <angle> pour PAN, 2 pour TILT"
    pending = b""
    inputs = [stdin_fd]

    def monitor_battery() -> bool:
        nonlocal status, next_check
        if status is BatteryStatus.NORMAL and monotonic() >= next_check:
            status = battery_check()
            next_check = monotonic() + interval
        return status is BatteryStatus.NORMAL

    if initial_positions:
        result = controller.reset_positions(monitor=monitor_battery)
        if status is BatteryStatus.NORMAL:
            if result is not PanResult.TERMINE:
                raise RuntimeError(f"Retour au zéro de PAN interrompu ({result.name}).")
            print("Positions initiales commandées. Ctrl+C pour arrêter.", flush=True)
    elif center_tilt:
        controller.center_tilt()
        print(f"TILT à 90° — {controller.output_status(Servo.TILT)}. "
              "Ctrl+C pour arrêter.", flush=True)
    elif init_zoom:
        controller.initialize_zoom()
        print(f"ZOOM maintenu à {ZOOM_ORIGIN}°. Ctrl+C pour arrêter.", flush=True)
    else:
        print(f"Tapez {prompt}, puis Entrée.", flush=True)

    while status is BatteryStatus.NORMAL:
        readable, _, _ = select(inputs, [], [], max(0.0, next_check - monotonic()))
        if not monitor_battery():
            break
        if not readable:
            continue
        chunk = read(stdin_fd, 4096)
        if not chunk:
            if motor_test or positioning_only:
                return 0
            inputs.clear()
            continue
        lines = (pending + chunk).split(b"\n")
        pending = lines.pop()
        for line in lines:
            fields = line.split()
            if positioning_only or not fields:
                continue
            if not monitor_battery():
                break
            if fields[0] == b"0" or (motor_test and fields[0] == b"1"):
                servo = Servo.ZOOM if fields[0] == b"0" else Servo.PAN
                low, high = (0, MAX_ANGLE) if servo is Servo.ZOOM else (-PAN_LIMIT_DEG, PAN_LIMIT_DEG)
                try:
                    angle = float(fields[1]) if len(fields) == 2 else float("nan")
                except ValueError:
                    angle = float("nan")
                if not low <= angle <= high:
                    print(f"{servo.name} : tapez {fields[0].decode()} suivi d’un angle de {low:g} à {high:g}°.", flush=True)
                    continue
                if servo is Servo.ZOOM and not controller.zoom_available:
                    print("ZOOM indisponible sur le PCA9685.", flush=True)
                    continue
                if servo is Servo.PAN:
                    result = controller.set_angle(servo, angle, monitor=monitor_battery, pan_speed_dps=motor_speed)
                elif zoom_speed is not None:
                    _move_test_axis(controller, servo, servo.angle, ZOOM_ORIGIN, angle, zoom_speed, monitor_battery)
                else:
                    result = controller.set_angle(servo, angle)
                if status is not BatteryStatus.NORMAL:
                    break
                if servo is Servo.PAN:
                    print(f"PAN, cible {angle:g}° : {result.name}, position estimée {servo.angle:+.1f}°", flush=True)
                else:
                    print(f"ZOOM → {angle:g}°", flush=True)
                continue
            if not motor_test or fields != [b"2"]:
                continue
            if motor_speed is None:
                print("Relancez le test avec --speed pour commander TILT.", flush=True)
                continue
            current = Servo.TILT.angle
            origin = 90
            target = origin if current is not None and current >= 100 else 110
            _move_test_axis(controller, Servo.TILT, current, origin, target, motor_speed, monitor_battery)
            if status is not BatteryStatus.NORMAL:
                break
            print(f"TILT → {target}° (écart à l’origine {target - origin:+}°)", flush=True)

    print(f"Défaut batterie ({status}). Retour aux positions d’origine.", flush=True)
    park_after_low_battery(controller)
    print("Déplacements bloqués.", flush=True)
    return 2
