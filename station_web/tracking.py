"""Boucle d'asservissement PAN/TILT pilotée par les erreurs YOLO."""

from math import isfinite
from threading import Event, Thread


class AutomaticTracker:
    def __init__(self, station, vision, *, deadband=.1, pan_gain=12, tilt_gain=8,
                 max_pan_step=None, max_tilt_step=None, pan_sign=1, tilt_sign=-1):
        steps = [step for step in (max_pan_step, max_tilt_step) if step is not None]
        values = (deadband, pan_gain, tilt_gain, *steps)
        if any(not isfinite(value) for value in values) or not 0 <= deadband < 1:
            raise ValueError("Paramètres de suivi automatique invalides.")
        if min(pan_gain, tilt_gain, *steps) <= 0:
            raise ValueError("Les gains et pas du suivi doivent être positifs.")
        if pan_sign not in (-1, 1) or tilt_sign not in (-1, 1):
            raise ValueError("Le sens des axes doit valoir -1 ou 1.")
        self.station = station
        self.vision = vision
        self.options = dict(deadband=deadband, pan_gain=pan_gain, tilt_gain=tilt_gain,
                            max_pan_step=max_pan_step, max_tilt_step=max_tilt_step,
                            pan_sign=pan_sign, tilt_sign=tilt_sign)
        self.stop_event = Event()
        self.enabled = Event()
        self.last_sequence = -1
        self.thread = Thread(target=self._run, name="automatic-tracking", daemon=True)

    def start(self):
        self.thread.start()

    def close(self):
        self.enabled.clear()
        self.stop_event.set()
        with self.vision.condition:
            self.vision.condition.notify_all()
        self.thread.join(timeout=5)

    def set_enabled(self, enabled):
        if enabled:
            self.enabled.set()
        else:
            self.enabled.clear()
        with self.vision.condition:
            self.vision.condition.notify_all()

    def is_enabled(self):
        return self.enabled.is_set() and not self.stop_event.is_set() and not self.station.halt.is_set()

    def _run(self):
        while not self.stop_event.is_set():
            with self.vision.condition:
                self.vision.condition.wait_for(
                    lambda: self.stop_event.is_set() or (
                        self.enabled.is_set()
                        and self.vision.snapshot.get("inference_sequence", -1) != self.last_sequence
                    ),
                    timeout=.5,
                )
                if self.stop_event.is_set():
                    return
                if not self.enabled.is_set():
                    continue
                sequence = self.vision.snapshot.get("inference_sequence", -1)
                target = self.vision.snapshot.get("target")
                self.last_sequence = sequence
            if target is None or not self.is_enabled():
                continue
            self.station.track(target["error_x"], target["error_y"], active=self.is_enabled, **self.options)
