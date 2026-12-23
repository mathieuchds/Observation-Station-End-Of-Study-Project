"""Boucle d'asservissement PAN/TILT pilotée par les erreurs YOLO."""

from math import hypot, isfinite
from threading import Event, Thread


class AutomaticTracker:
    def __init__(self, station, vision, *, deadband=.1, gain=.75, pan_sign=1, tilt_sign=1,
                 pause=lambda: False):
        values = (deadband, gain)
        if any(not isfinite(value) for value in values) or not 0 <= deadband < 1:
            raise ValueError("Paramètres de suivi automatique invalides.")
        if not 0 < gain <= 1:
            raise ValueError("Le gain du suivi doit être compris entre 0 et 1.")
        if pan_sign not in (-1, 1) or tilt_sign not in (-1, 1):
            raise ValueError("Le sens des axes doit valoir -1 ou 1.")
        self.station = station
        self.vision = vision
        self.pause = pause
        self.options = dict(deadband=deadband, gain=gain, pan_sign=pan_sign, tilt_sign=tilt_sign)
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

    def can_track(self):
        return self.is_enabled() and not self.pause()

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
                snapshot = self.vision.snapshot
                sequence = snapshot.get("inference_sequence", -1)
                if sequence == self.last_sequence:
                    continue
                target = snapshot.get("target")
                self.last_sequence = sequence
            if target is None or not self.can_track():
                continue
            width, height = target["frame_width"], target["frame_height"]
            options = self.options.copy()
            radius = snapshot.get("capture", {}).get("next_radius")
            if radius is not None:
                # La diagonale de la zone morte doit rester dans le cercle visé.
                options["deadband"] = min(options["deadband"], radius / 100 * height / hypot(width, height))
            self.station.track(
                target["center_x"], target["center_y"], width, height,
                target["field_of_view"], active=self.can_track, **options,
            )
