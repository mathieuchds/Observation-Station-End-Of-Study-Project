"""Télécommande filaire du Sony via deux sorties isolées."""

from concurrent.futures import Future
from dataclasses import dataclass
from pathlib import Path
from threading import Condition, Event, Thread
from time import monotonic


FOCUS_GPIO = 17
SHUTTER_GPIO = 27
DEFAULT_CAMERA_SETTINGS = {"focus_lead_ms": 50}
SHUTTER_SECONDS = .3
MANUAL_SECONDS = 1.0
HOLD_TIMEOUT = 3.0


def validate_camera_settings(values):
    delay = values.get("focus_lead_ms")
    if values.keys() != DEFAULT_CAMERA_SETTINGS.keys() or type(delay) is not int or not 0 <= delay <= 10000:
        raise ValueError("Indiquer un délai avant déclenchement entre 0 et 10 000 ms.")
    return {"focus_lead_ms": delay}


@dataclass
class ButtonHold:
    token: str
    expires: float


class CameraRemote:
    def __init__(self, *, simulated=False, active_low=False):
        self.simulated = simulated
        self.active_low = active_low
        self._lines = None
        self._condition = Condition()
        self._stop = Event()
        self._worker = None
        self._available = simulated
        self._busy = False
        self._focus_lead_ms = DEFAULT_CAMERA_SETTINGS["focus_lead_ms"]
        self._hold = None
        self._status = "Télécommande simulée." if simulated else "Télécommande indisponible."

    def __enter__(self):
        if self.simulated:
            return self
        try:
            import gpiod
            from gpiod.line import Direction, Value

            for path in sorted(Path("/dev").glob("gpiochip*")):
                with gpiod.Chip(str(path)) as chip:
                    if chip.get_info().label == "pinctrl-rp1":
                        break
            else:
                raise RuntimeError("Contrôleur GPIO RP1 introuvable.")
            self._values = (Value.INACTIVE, Value.ACTIVE)
            self._lines = gpiod.request_lines(str(path), consumer="station-sony-alpha", config={
                (FOCUS_GPIO, SHUTTER_GPIO): gpiod.LineSettings(
                    direction=Direction.OUTPUT, active_low=self.active_low, output_value=Value.INACTIVE,
                ),
            })
            self._available = True
            self._status = "Télécommande prête."
        except (ImportError, OSError, RuntimeError) as exc:
            self._status = f"Télécommande indisponible : {exc}"
        return self

    def __exit__(self, exc_type, exc, traceback):
        self.cancel()
        if self._worker is not None:
            self._worker.join()
        if self._lines is not None:
            try:
                self._set_outputs()
            finally:
                self._lines.release()
                self._lines = None

    @property
    def snapshot(self):
        with self._condition:
            return {"available": self._available and not self._stop.is_set(),
                    "busy": self._busy, "status": self._status, "focus_lead_ms": self._focus_lead_ms}

    def update_settings(self, values, *, persist=None):
        clean = validate_camera_settings(values)
        with self._condition:
            if persist is not None:
                persist(clean)
            self._focus_lead_ms = clean["focus_lead_ms"]

    def cancel(self):
        """Interrompt la commande et désarme la télécommande jusqu’au redémarrage."""
        with self._condition:
            self._stop.set()
            self._condition.notify_all()
            if not self._busy:
                self._status = "Télécommande arrêtée."

    def manual(self, *, photo, token=None):
        return self._start(photo=photo, manual=True, token=token)

    def update_hold(self, token, *, release=False):
        with self._condition:
            hold = self._hold
            now = monotonic()
            if hold is None or hold.token != token or hold.expires <= now or self._stop.is_set():
                return False
            hold.expires = now if release else now + HOLD_TIMEOUT
            self._condition.notify_all()
            return True

    def take_photo(self, allowed=lambda: True):
        completion = Future()
        if self._start(photo=True, allowed=allowed, completion=completion):
            return completion
        return None

    def _start(self, *, photo, manual=False, token=None, allowed=lambda: True, completion=None):
        with self._condition:
            if not self._available or self._busy or self._stop.is_set() or not allowed():
                return False
            self._busy = True
            self._hold = ButtonHold(token, monotonic() + HOLD_TIMEOUT) if token is not None else None
            self._status = "Prise de vue en cours…" if photo else "Mise au point en cours…"
            lead = self._focus_lead_ms / 1000
            self._worker = Thread(target=self._run, args=(photo, manual, allowed, completion, lead),
                                  name="sony-alpha")
            self._worker.start()
            return True

    def _set_outputs(self, *, focus=False, shutter=False):
        if self._lines is not None:
            self._lines.set_values({FOCUS_GPIO: self._values[focus], SHUTTER_GPIO: self._values[shutter]})

    def _press(self, allowed, *, shutter=False):
        with self._condition:
            if self._stop.is_set() or not allowed():
                return False
            self._set_outputs(focus=True, shutter=shutter)
            return True

    def _wait_manual(self):
        minimum = monotonic() + MANUAL_SECONDS
        with self._condition:
            while not self._stop.is_set():
                deadline = max(minimum, self._hold.expires) if self._hold is not None else minimum
                remaining = deadline - monotonic()
                if remaining <= 0:
                    return False
                self._condition.wait(remaining)
            return True

    def _run(self, photo, manual, allowed, completion, lead):
        status = "Commande photo annulée." if photo else "Commande de mise au point annulée."
        failed = False
        completed = False
        try:
            if not self._press(allowed):
                return
            if photo:
                if self._stop.wait(lead) or not self._press(allowed, shutter=True):
                    return
            interrupted = self._wait_manual() if manual else self._stop.wait(SHUTTER_SECONDS)
            if interrupted:
                return
            completed = True
            status = "Ordre photo envoyé." if photo else "Ordre de mise au point envoyé."
            if self.simulated:
                status = "Simulation · " + status
        except (OSError, RuntimeError) as exc:
            status = f"Erreur de télécommande : {exc}"
            failed = True
        finally:
            try:
                self._set_outputs()
            except (OSError, RuntimeError) as exc:
                status = f"Retour au repos des GPIO non confirmé : {exc}"
                failed = True
            finally:
                with self._condition:
                    self._busy = False
                    self._hold = None
                    self._available = self._available and not failed
                    self._status = status
                if completion is not None:
                    completion.set_result(completed and not failed)
