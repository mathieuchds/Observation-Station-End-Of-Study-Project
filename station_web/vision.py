"""Acquisition, inférence YOLO et flux MJPEG de la station."""

from __future__ import annotations

from math import hypot
from pathlib import Path
from struct import unpack_from
from sys import platform
from threading import Condition, Event, Lock, Thread
from time import monotonic


# ABI V4L2 Linux sur la Pi. OpenCV CAP_V4L2 attend une entrée vidéo
# simple plan, accessible via VIDIOC_G_INPUT.
VIDIOC_QUERYCAP = 0x80685600
VIDIOC_G_INPUT = 0x80045626
V4L2_CAP_VIDEO_CAPTURE = 0x00000001
V4L2_CAP_DEVICE_CAPS = 0x80000000


def _is_v4l2_capture(path):
    from fcntl import ioctl
    from os import O_NONBLOCK, O_RDONLY, close, open

    try:
        fd = open(path, O_RDONLY | O_NONBLOCK)
        try:
            capability = bytearray(104)
            ioctl(fd, VIDIOC_QUERYCAP, capability)
            capabilities, device_caps = unpack_from("=II", capability, 84)
            if capabilities & V4L2_CAP_DEVICE_CAPS:
                capabilities = device_caps
            if not capabilities & V4L2_CAP_VIDEO_CAPTURE:
                return False
            ioctl(fd, VIDIOC_G_INPUT, bytearray(4))
            return True
        finally:
            close(fd)
    except OSError:
        return False


SPECIES = {
    0: "Humain", 14: "Oiseau", 15: "Chat", 16: "Chien", 17: "Cheval",
    18: "Mouton", 19: "Vache", 20: "Éléphant", 21: "Ours", 22: "Zèbre",
    23: "Girafe",
}
COMMON_SPECIES = (14, 15, 16, 17, 18, 19)
PHOTO_REARM_FRAMES = 2
PHOTO_RINGS = (
    ("photo_radius", (245, 184, 110)),
    ("photo_radius_middle", (91, 190, 248)),
    ("photo_radius_inner", (158, 222, 125)),
)
PHOTO_RADII = tuple(key for key, _ in PHOTO_RINGS)
DISPLAY_SETTINGS = ("performance_mode", "show_photo_circle", "show_person_box")
DEFAULT_SETTINGS = {
    "classes": "14,15,16,17,18,19,20,21,22,23",
    "confidence": 0.25,
    "priority": "balanced",
    "moving_only": False,
    "yolo_fps": 5.0,
    "image_size": 320,
    "smooth": 0.45,
    "switch_margin": 0.15,
    "crop_percent": 8.0,
    "photo_count": 3,
    "photo_interval": 1.0,
    "photo_series_interval": 15.0,
    "photo_radius": 10,
    "photo_radius_middle": 6,
    "photo_radius_inner": 3,
    "performance_mode": False,
    "show_photo_circle": True,
    "show_person_box": True,
    "field_of_view": 60.0,
}


def validate_settings(values):
    if not isinstance(values, dict) or set(values) - set(DEFAULT_SETTINGS) or (
        set(DEFAULT_SETTINGS) - set(values) - {*PHOTO_RADII[1:], "photo_series_interval"}
    ):
        raise ValueError("Paramètres de vision incomplets ou inconnus.")
    try:
        classes = sorted({int(value) for value in values["classes"].split(",") if value.strip()})
    except (AttributeError, ValueError):
        raise ValueError("Sélection d'espèces invalide.") from None
    if not classes or any(value not in SPECIES for value in classes):
        raise ValueError("Sélectionner au moins une espèce autorisée.")
    confidence = values["confidence"]
    yolo_fps = values["yolo_fps"]
    image_size = values["image_size"]
    smooth = values["smooth"]
    switch_margin = values["switch_margin"]
    crop_percent = values["crop_percent"]
    photo_count = values["photo_count"]
    photo_interval = values["photo_interval"]
    series_interval = values.get("photo_series_interval", DEFAULT_SETTINGS["photo_series_interval"])
    photo_radius = values["photo_radius"]
    field_of_view = values["field_of_view"]
    if type(confidence) not in (int, float) or not 0.01 <= confidence <= 1:
        raise ValueError("Confiance invalide.")
    if type(yolo_fps) not in (int, float) or not 0.2 <= yolo_fps <= 30:
        raise ValueError("Cadence YOLO invalide.")
    if type(image_size) is not int or not 160 <= image_size <= 1280:
        raise ValueError("Taille d'inférence invalide.")
    if type(smooth) not in (int, float) or not 0.01 <= smooth <= 1:
        raise ValueError("Lissage invalide.")
    if type(switch_margin) not in (int, float) or not 0 <= switch_margin <= 2:
        raise ValueError("Marge de changement invalide.")
    if type(crop_percent) not in (int, float) or not 0 <= crop_percent <= 30:
        raise ValueError("Recadrage inférieur invalide.")
    if type(photo_count) is not int or not 1 <= photo_count <= 20:
        raise ValueError("Nombre de prises invalide.")
    if type(photo_interval) not in (int, float) or not 0.2 <= photo_interval <= 60:
        raise ValueError("Intervalle entre les prises invalide.")
    if type(series_interval) not in (int, float) or not 1 <= series_interval <= 3600:
        raise ValueError("Intervalle entre les séries invalide.")
    if type(photo_radius) not in (int, float) or not 0 <= photo_radius <= 100:
        raise ValueError("Rayon de déclenchement hors de la plage de 0 à 100 %.")
    middle_radius = values.get("photo_radius_middle", int(photo_radius * .6))
    radius_error = "Les rayons doivent être compris entre 0 et 100 %, du plus grand au plus petit."
    if type(middle_radius) not in (int, float) or not 0 <= middle_radius <= photo_radius:
        raise ValueError(radius_error)
    inner_radius = values.get("photo_radius_inner", min(int(photo_radius * .3), middle_radius))
    if type(inner_radius) not in (int, float) or not 0 <= inner_radius <= middle_radius:
        raise ValueError(radius_error)
    if any(type(values[key]) is not bool for key in DISPLAY_SETTINGS):
        raise ValueError("Option d’affichage invalide.")
    if type(field_of_view) not in (int, float) or not 1 <= field_of_view < 180:
        raise ValueError("Champ de vision horizontal invalide.")
    if values["priority"] not in ("balanced", "confidence", "closest"):
        raise ValueError("Priorité invalide.")
    if type(values["moving_only"]) is not bool:
        raise ValueError("Option de mouvement invalide.")
    return {
        **values,
        "classes": ",".join(map(str, classes)),
        "confidence": float(confidence),
        "yolo_fps": float(yolo_fps),
        "smooth": float(smooth),
        "switch_margin": float(switch_margin),
        "crop_percent": float(crop_percent),
        "photo_count": min(photo_count, len(PHOTO_RINGS)),
        "photo_interval": float(photo_interval),
        "photo_series_interval": float(series_interval),
        "photo_radius_middle": middle_radius,
        "photo_radius_inner": inner_radius,
        "field_of_view": float(field_of_view),
    }


class VisionEngine:
    """Produit le flux annoté et l'erreur normalisée de la cible choisie."""

    def __init__(self, source="auto", model="yolo11n.pt", enabled=True, *, take_photo=None,
                 auto_capture_enabled=lambda: True, settings=None):
        self.source = int(source) if str(source).isdecimal() else source
        self.model_path = model
        self.enabled = enabled
        self.take_photo = take_photo
        self.auto_capture_enabled = auto_capture_enabled
        self.stop_event = Event()
        self.condition = Condition()
        self.settings_lock = Lock()
        self.settings = dict(DEFAULT_SETTINGS if settings is None else settings)
        self.jpeg = None
        self.sequence = 0
        self.inference_sequence = 0
        self.thread = None
        self._target_center = None
        self._target_class = None
        self._last_target_box = None
        self._pending_photo = None
        self._last_photo_at = None
        self._next_photo_at = 0.0
        self._reset_capture()
        self.snapshot = {
            "enabled": enabled,
            "connected": False,
            "status": "Arrêtée" if not enabled else "Initialisation…",
            "target": None,
            "fps": None,
            "settings": dict(self.settings),
            "species": SPECIES,
            "common_species": COMMON_SPECIES,
            "inference_sequence": 0,
            "capture": self._capture_snapshot(self.settings),
        }

    def start(self):
        if not self.enabled:
            return
        self.thread = Thread(target=self._run, name="vision", daemon=True)
        self.thread.start()

    def close(self):
        self.stop_event.set()
        with self.condition:
            self.condition.notify_all()
        if self.thread is not None:
            self.thread.join(timeout=5)

    def update_settings(self, values, *, persist=None):
        if not isinstance(values, dict):
            raise ValueError("Paramètres de vision incomplets ou inconnus.")
        with self.settings_lock:
            optional = {key: self.settings[key] for key in (*DISPLAY_SETTINGS, *PHOTO_RADII, "photo_series_interval")}
            outer_changed = values.get("photo_radius", self.settings["photo_radius"]) != self.settings["photo_radius"]
            if outer_changed and all(key not in values for key in PHOTO_RADII[1:]):
                for key in PHOTO_RADII[1:]:
                    optional.pop(key)
            clean = validate_settings({**optional, **values})
            capture_changed = any(clean[key] != self.settings[key] for key in clean if key not in DISPLAY_SETTINGS)
            self._apply_settings(clean, persist)
            if capture_changed:
                self._target_center = None
                self._target_class = None
                self._last_target_box = None
                if self._pending_photo is None:
                    self._reset_capture()
            self.snapshot = {**self.snapshot, "settings": dict(clean), "status": "Paramètres appliqués."}

    def set_performance_mode(self, enabled, *, persist=None):
        if type(enabled) is not bool:
            raise ValueError("Mode performance invalide.")
        with self.settings_lock:
            self._apply_settings({**self.settings, "performance_mode": enabled}, persist)

    def _apply_settings(self, settings, persist):
        if persist is not None:
            persist(settings)
        stream_changed = settings["performance_mode"] != self.settings["performance_mode"]
        self.settings = settings
        self.snapshot = {**self.snapshot, "settings": dict(settings)}
        if stream_changed:
            with self.condition:
                self.jpeg = None
                self.condition.notify_all()

    @property
    def video_enabled(self):
        return self.enabled and not self.settings["performance_mode"]

    def _reset_capture(self):
        self._outside_frames = 0
        self._photos_taken = 0
        self._last_photo_radius = None
        self._capture_due = False
        self._capture_status = "En attente d'une cible centrée."

    def holding_for_capture(self):
        return self._capture_due or self._pending_photo is not None

    def _remaining_radii(self, settings):
        radii = dict.fromkeys(settings[key] for key in PHOTO_RADII)
        tighter = [radius for radius in radii if self._last_photo_radius is None or radius < self._last_photo_radius]
        return tighter[:max(0, settings["photo_count"] - self._photos_taken)]

    def _capture_snapshot(self, settings):
        radii = self._remaining_radii(settings)
        wait = 0.0
        if self._last_photo_at is not None and (not radii or not self._photos_taken):
            wait = max(0.0, max(self._last_photo_at + settings["photo_series_interval"], self._next_photo_at)
                       - monotonic())
        remaining = 0 if wait else len(radii)
        return {"status": self._capture_status, "remaining": remaining, "series_wait_seconds": wait,
                "series_active": bool(self._photos_taken or self._pending_photo is not None),
                "next_radius": radii[0] if self.take_photo is not None and radii else None}

    @staticmethod
    def _crop_frame(frame, percent):
        height = frame.shape[0]
        cut = round(height * percent / 100)
        if cut >= height - 2:
            raise ValueError("Recadrage inférieur trop grand pour le flux caméra.")
        return frame[:height - cut] if cut else frame

    def _update_capture(self, target, settings, now):
        if self._pending_photo is not None:
            completion, distance = self._pending_photo
            if not completion.done():
                return
            self._pending_photo = None
            self._next_photo_at = now + settings["photo_interval"]
            if completion.result():
                self._last_photo_at = now
                self._photos_taken += 1
                self._last_photo_radius = distance
                self._capture_status = f"Ordre photo {self._photos_taken} envoyé."
            else:
                self._capture_status = "Déclenchement non terminé."
        self._capture_due = False
        if self.take_photo is None or not self.auto_capture_enabled():
            self._reset_capture()
            return
        if target is None or target["center_radius"] > settings["photo_radius"]:
            self._outside_frames += 1
            if self._outside_frames >= PHOTO_REARM_FRAMES:
                self._reset_capture()
            return
        self._outside_frames = 0
        if self._last_photo_at is not None:
            next_series_at = self._last_photo_at + settings["photo_series_interval"]
            if self._photos_taken and now >= max(next_series_at, self._next_photo_at):
                self._reset_capture()
            if not self._photos_taken and now < next_series_at:
                self._capture_status = f"Prochaine série dans {next_series_at - now:.1f} s."
                return
        radii = self._remaining_radii(settings)
        if not radii:
            self._capture_status = f"Série terminée · {self._photos_taken} ordre(s) photo envoyé(s)."
            return
        radius = radii[0]
        distance = target["center_radius"]
        if distance > radius:
            self._capture_status = f"Centrage en cours · prochain rayon {radius:g} %."
            return
        if now < self._next_photo_at:
            return
        self._capture_due = True
        completion = self.take_photo()
        if completion is None:
            self._capture_status = "En attente de la télécommande ou de l’arrêt des moteurs."
            return
        self._pending_photo = (completion, distance)
        self._capture_status = f"Prise de vue {self._photos_taken + 1} en cours…"
        print(f"PHOTO {self._photos_taken + 1} | {target['class_name']} | "
              f"distance {distance:.2f} % dans le cercle de {radius:g} %", flush=True)

    def wait_jpeg(self, seen, timeout=2):
        with self.condition:
            self.condition.wait_for(
                lambda: self.stop_event.is_set() or not self.video_enabled or (
                    self.jpeg is not None and self.sequence != seen
                ),
                timeout=timeout,
            )
            return self.jpeg if self.video_enabled else None, self.sequence

    @staticmethod
    def _intersection(box, other):
        x1, y1 = max(box[0], other[0]), max(box[1], other[1])
        x2, y2 = min(box[2], other[2]), min(box[3], other[3])
        intersection = max(0, x2 - x1) * max(0, y2 - y1)
        area = max(1, (box[2] - box[0]) * (box[3] - box[1]))
        other_area = max(1, (other[2] - other[0]) * (other[3] - other[1]))
        return intersection / (area + other_area - intersection)

    def _select(self, detections, width, height, settings):
        if settings["moving_only"]:
            # TODO: reconnecter ici la confirmation de mouvement LK de l'UI v3.
            return None
        if not detections:
            self._target_center = self._target_class = self._last_target_box = None
            return None
        largest = max(max(1, item[4]) for item in detections)

        def rank(item):
            confidence, area = item[5], item[4]
            if settings["priority"] == "confidence":
                return confidence
            if settings["priority"] == "closest":
                return area / largest
            return 0.65 * confidence + 0.35 * (area / largest) ** 0.5

        best = max(detections, key=rank)
        if self._last_target_box is not None:
            old = max(detections, key=lambda item: self._intersection(item[:4], self._last_target_box))
            if self._intersection(old[:4], self._last_target_box) >= 0.25:
                if rank(best) <= rank(old) * (1 + settings["switch_margin"]):
                    best = old
        x1, y1, x2, y2, area, confidence, class_id = best
        detected_center = ((x1 + x2) / 2, (y1 + y2) / 2)
        center = detected_center
        if self._target_center is not None and self._target_class == class_id:
            factor = settings["smooth"]
            center = tuple(old + factor * (new - old) for old, new in zip(self._target_center, center))
        self._target_center = center
        self._target_class = class_id
        self._last_target_box = (x1, y1, x2, y2)
        return best, detected_center, rank(best), {
            "class_id": class_id,
            "class_name": SPECIES[class_id],
            "confidence": round(confidence, 3),
            "error_x": round((center[0] - width / 2) / (width / 2), 3),
            "error_y": round((center[1] - height / 2) / (height / 2), 3),
            "center_radius": 200 * hypot(detected_center[0] - width / 2, detected_center[1] - height / 2) / height,
            "center_x": round(center[0], 3),
            "center_y": round(center[1], 3),
            "frame_width": width,
            "frame_height": height,
            "field_of_view": settings["field_of_view"],
        }

    def _publish(self, cv2, frame):
        if not self.video_enabled:
            return
        ok, encoded = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 75])
        if ok:
            with self.condition:
                if not self.video_enabled:
                    return
                self.jpeg = encoded.tobytes()
                self.sequence += 1
                self.condition.notify_all()

    def _publish_status_frame(self, cv2, np, title, detail=""):
        """Publie un JPEG lisible même lorsqu'aucune image caméra n'arrive."""
        if not self.video_enabled:
            return
        frame = np.zeros((480, 768, 3), dtype=np.uint8)
        frame[:] = (23, 30, 35)
        cv2.putText(frame, title, (42, 210), cv2.FONT_HERSHEY_SIMPLEX, .9, (131, 191, 255), 2, cv2.LINE_AA)
        if detail:
            cv2.putText(frame, detail, (42, 250), cv2.FONT_HERSHEY_SIMPLEX, .55, (210, 220, 226), 1, cv2.LINE_AA)
        cv2.putText(frame, "La station retente automatiquement la connexion.", (42, 410),
                    cv2.FONT_HERSHEY_SIMPLEX, .5, (150, 165, 176), 1, cv2.LINE_AA)
        self._publish(cv2, frame)

    def _publish_annotated(self, cv2, frame, detections, selected, center, settings):
        if not self.video_enabled:
            return
        height, width = frame.shape[:2]
        for detection in detections:
            x1, y1, x2, y2, _, confidence, class_id = detection
            if class_id == 0 and not settings["show_person_box"]:
                continue
            is_selected = detection == selected
            color = (0, 255, 255) if is_selected else (180, 180, 180)
            cv2.rectangle(frame, (round(x1), round(y1)), (round(x2), round(y2)), color, 2 if is_selected else 1)
            cv2.putText(frame, f"{SPECIES[class_id]} {confidence:.0%}",
                        (round(x1), max(18, round(y1) - 5)), 0, .5, color, 1)
        camera_center = (width // 2, height // 2)
        cv2.drawMarker(frame, camera_center, (255, 255, 255), cv2.MARKER_CROSS, 18, 1)
        if settings["show_photo_circle"]:
            for key, color in PHOTO_RINGS:
                cv2.circle(frame, camera_center, round(height * settings[key] / 200), color, 1)
        if center is not None:
            point = tuple(map(round, center))
            cv2.arrowedLine(frame, camera_center, point, (0, 255, 255), 2, tipLength=.15)
            cv2.circle(frame, point, 6, (0, 0, 255), -1)
        self._publish(cv2, frame)

    def _open_capture(self, cv2):
        source = self.source
        if platform == "linux":
            if source == "auto":
                sources = sorted(
                    (path for path in Path("/dev").glob("video*") if path.name[5:].isdecimal()),
                    key=lambda path: int(path.name[5:]),
                )
            elif isinstance(source, int):
                sources = [Path(f"/dev/video{source}")]
            elif str(source).startswith("/dev/"):
                sources = [Path(source)]
            else:
                sources = None
            if sources is not None:
                for path in sources:
                    if self.stop_event.is_set():
                        break
                    if not _is_v4l2_capture(path):
                        continue
                    capture = cv2.VideoCapture(str(path), cv2.CAP_V4L2)
                    try:
                        if capture.isOpened():
                            capture.set(cv2.CAP_PROP_BUFFERSIZE, 1)
                            ok, frame = capture.read()
                            if ok and frame is not None:
                                return capture, frame
                    except Exception:
                        capture.release()
                        raise
                    capture.release()
                return None, None
        capture = cv2.VideoCapture(0 if source == "auto" else source)
        return capture, None

    def _run(self):
        try:
            import cv2
            import numpy as np
            from ultralytics import YOLO
        except (ImportError, OSError) as exc:
            self.snapshot = {**self.snapshot, "status": f"Vision indisponible : {exc}"}
            return
        try:
            model = YOLO(self.model_path, task="detect")
        except Exception as exc:
            self.snapshot = {**self.snapshot, "status": f"Modèle YOLO indisponible : {exc}"}
            self._publish_status_frame(cv2, np, "MODELE YOLO INDISPONIBLE", str(exc)[:90])
            return
        capture = None
        last_inference = 0.0
        last_frame = monotonic()
        displayed_detections = []
        displayed_selected = None
        displayed_center = None
        try:
            while not self.stop_event.is_set():
                if capture is None or not capture.isOpened():
                    if capture is not None:
                        capture.release()
                    capture, frame = self._open_capture(cv2)
                    if capture is None or not capture.isOpened():
                        status = "Aucun flux caméra accessible. Vérifier le branchement ou la source."
                        self._camera_unavailable(status)
                        self._publish_status_frame(cv2, np, "CAMERA INDISPONIBLE", f"Source : {self.source}")
                        self.stop_event.wait(2)
                        continue
                    if frame is None:
                        capture.set(cv2.CAP_PROP_BUFFERSIZE, 1)
                else:
                    frame = None
                if frame is None:
                    ok, frame = capture.read()
                    if not ok:
                        frame = None
                if frame is None:
                    capture.release()
                    capture = None
                    self._camera_unavailable("Lecture caméra interrompue, reconnexion…")
                    self._publish_status_frame(cv2, np, "FLUX VIDEO INTERROMPU", f"Source : {self.source}")
                    self.stop_event.wait(.5)
                    continue
                now = monotonic()
                with self.settings_lock:
                    settings = dict(self.settings)
                frame = self._crop_frame(frame, settings["crop_percent"])
                target = self.snapshot.get("target")
                exposing = self._pending_photo is not None and not self._pending_photo[0].done()
                if not exposing and now - last_inference >= 1 / settings["yolo_fps"]:
                    classes = [int(value) for value in settings["classes"].split(",")]
                    result = model.predict(frame, imgsz=settings["image_size"], conf=settings["confidence"],
                                           classes=classes, max_det=12, device="cpu", verbose=False)[0]
                    detections = []
                    if result.boxes is not None:
                        for row in result.boxes.data.cpu().numpy():
                            x1, y1, x2, y2, confidence, class_id = row
                            detections.append((float(x1), float(y1), float(x2), float(y2),
                                               float((x2 - x1) * (y2 - y1)), float(confidence), int(class_id)))
                    height, width = frame.shape[:2]
                    with self.settings_lock:
                        if all(settings[key] == self.settings[key] for key in settings if key not in DISPLAY_SETTINGS):
                            selected = self._select(detections, width, height, settings)
                            target = selected[3] if selected is not None else None
                            displayed_selected = selected[0] if selected is not None else None
                            displayed_center = selected[1] if selected is not None else None
                            displayed_detections = detections
                            self._update_capture(target, settings, monotonic())
                            last_inference = now
                            self.inference_sequence += 1
                elapsed = max(now - last_frame, 1e-6)
                last_frame = now
                with self.settings_lock:
                    self.snapshot = {
                        **self.snapshot,
                        "connected": True,
                        "status": "Cible détectée" if target else "Recherche de cible",
                        "target": target,
                        "fps": round(1 / elapsed, 1),
                        "inference_sequence": self.inference_sequence,
                        "capture": self._capture_snapshot(self.settings),
                    }
                with self.condition:
                    self.condition.notify_all()
                self._publish_annotated(cv2, frame, displayed_detections, displayed_selected,
                                        displayed_center, self.settings)
        except Exception as exc:
            self.snapshot = {**self.snapshot, "connected": False, "status": f"Erreur vision : {exc}", "target": None}
            self._publish_status_frame(cv2, np, "ERREUR VISION", str(exc)[:90])
        finally:
            if capture is not None:
                capture.release()

    def _camera_unavailable(self, status):
        with self.settings_lock:
            self._update_capture(None, self.settings, monotonic())
            self.snapshot = {**self.snapshot, "connected": False, "status": status, "target": None, "fps": None,
                             "capture": self._capture_snapshot(self.settings)}
