"""Acquisition, inférence YOLO et flux MJPEG de la station."""

from __future__ import annotations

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
PHOTO_CENTER_TOLERANCE = 0.10
PHOTO_CENTER_CONFIRMATIONS = 2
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
    "field_of_view": 60.0,
}


def validate_settings(values):
    if not isinstance(values, dict) or set(values) != set(DEFAULT_SETTINGS):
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
        "photo_interval": float(photo_interval),
        "field_of_view": float(field_of_view),
    }


class VisionEngine:
    """Produit le flux annoté et l'erreur normalisée de la cible choisie."""

    def __init__(self, source="auto", model="yolo11n.pt", enabled=True):
        self.source = int(source) if str(source).isdecimal() else source
        self.model_path = model
        self.enabled = enabled
        self.stop_event = Event()
        self.condition = Condition()
        self.settings_lock = Lock()
        self.settings = dict(DEFAULT_SETTINGS)
        self.jpeg = None
        self.sequence = 0
        self.inference_sequence = 0
        self.thread = None
        self._target_center = None
        self._target_class = None
        self._last_target_box = None
        self._centered_confirmations = 0
        self._photo_armed = True
        self._photo_remaining = 0
        self._next_photo_at = 0.0
        self._capture_status = "En attente d'une cible centrée."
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
            "capture": {"status": self._capture_status, "remaining": 0},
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

    def update_settings(self, values):
        clean = validate_settings(values)
        with self.settings_lock:
            self.settings = clean
            self._target_center = None
            self._target_class = None
            self._last_target_box = None
            self._reset_capture()
            self.snapshot = {**self.snapshot, "settings": dict(clean), "status": "Paramètres appliqués."}

    def _reset_capture(self):
        self._centered_confirmations = 0
        self._photo_armed = True
        self._photo_remaining = 0
        self._next_photo_at = 0.0
        self._capture_status = "En attente d'une cible centrée."

    @staticmethod
    def _crop_frame(frame, percent):
        height = frame.shape[0]
        cut = round(height * percent / 100)
        if cut >= height - 2:
            raise ValueError("Recadrage inférieur trop grand pour le flux caméra.")
        return frame[:height - cut] if cut else frame

    def _update_capture(self, target, settings, now):
        centered = target is not None and abs(target["error_x"]) <= PHOTO_CENTER_TOLERANCE \
            and abs(target["error_y"]) <= PHOTO_CENTER_TOLERANCE
        if not centered:
            self._centered_confirmations = 0
            self._photo_armed = True
            self._photo_remaining = 0
            self._capture_status = "En attente d'une cible centrée."
            return
        self._centered_confirmations += 1
        if self._photo_armed and self._centered_confirmations >= PHOTO_CENTER_CONFIRMATIONS:
            self._photo_armed = False
            self._photo_remaining = settings["photo_count"]
            self._next_photo_at = now
        if self._photo_remaining and now >= self._next_photo_at:
            number = settings["photo_count"] - self._photo_remaining + 1
            print(
                f"PHOTO {number}/{settings['photo_count']} | {target['class_name']} | "
                f"confiance {target['confidence']:.0%} | centrée ({target['error_x']:+.3f}, {target['error_y']:+.3f})",
                flush=True,
            )
            self._photo_remaining -= 1
            self._next_photo_at = now + settings["photo_interval"]
            self._capture_status = f"Ordre photo {number}/{settings['photo_count']} envoyé."
        elif self._photo_remaining:
            self._capture_status = f"Série photo en cours · {self._photo_remaining} restante(s)."
        else:
            self._capture_status = "Série photo terminée · éloigner la cible du centre pour réarmer."

    def wait_jpeg(self, seen, timeout=2):
        with self.condition:
            self.condition.wait_for(
                lambda: self.stop_event.is_set() or (self.jpeg is not None and self.sequence != seen),
                timeout=timeout,
            )
            return self.jpeg, self.sequence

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
        center = ((x1 + x2) / 2, (y1 + y2) / 2)
        if self._target_center is not None and self._target_class == class_id:
            factor = settings["smooth"]
            center = tuple(old + factor * (new - old) for old, new in zip(self._target_center, center))
        self._target_center = center
        self._target_class = class_id
        self._last_target_box = (x1, y1, x2, y2)
        return best, center, rank(best), {
            "class_id": class_id,
            "class_name": SPECIES[class_id],
            "confidence": round(confidence, 3),
            "error_x": round((center[0] - width / 2) / (width / 2), 3),
            "error_y": round((center[1] - height / 2) / (height / 2), 3),
            "center_x": round(center[0], 3),
            "center_y": round(center[1], 3),
            "frame_width": width,
            "frame_height": height,
            "field_of_view": settings["field_of_view"],
        }

    def _publish(self, cv2, frame):
        ok, encoded = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 75])
        if ok:
            with self.condition:
                self.jpeg = encoded.tobytes()
                self.sequence += 1
                self.condition.notify_all()

    def _publish_status_frame(self, cv2, np, title, detail=""):
        """Publie un JPEG lisible même lorsqu'aucune image caméra n'arrive."""
        frame = np.zeros((480, 768, 3), dtype=np.uint8)
        frame[:] = (23, 30, 35)
        cv2.putText(frame, title, (42, 210), cv2.FONT_HERSHEY_SIMPLEX, .9, (131, 191, 255), 2, cv2.LINE_AA)
        if detail:
            cv2.putText(frame, detail, (42, 250), cv2.FONT_HERSHEY_SIMPLEX, .55, (210, 220, 226), 1, cv2.LINE_AA)
        cv2.putText(frame, "La station retente automatiquement la connexion.", (42, 410),
                    cv2.FONT_HERSHEY_SIMPLEX, .5, (150, 165, 176), 1, cv2.LINE_AA)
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
                        self.snapshot = {**self.snapshot, "connected": False, "status": status, "target": None, "fps": None}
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
                    self.snapshot = {**self.snapshot, "connected": False, "status": "Lecture caméra interrompue, reconnexion…", "target": None, "fps": None}
                    self._publish_status_frame(cv2, np, "FLUX VIDEO INTERROMPU", f"Source : {self.source}")
                    self.stop_event.wait(.5)
                    continue
                now = monotonic()
                with self.settings_lock:
                    settings = dict(self.settings)
                frame = self._crop_frame(frame, settings["crop_percent"])
                target = self.snapshot.get("target")
                if now - last_inference >= 1 / settings["yolo_fps"]:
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
                    selected = self._select(detections, width, height, settings)
                    if selected is not None:
                        _, center, _, target = selected
                        displayed_selected = selected[0]
                        displayed_center = center
                    else:
                        target = None
                        displayed_selected = None
                        displayed_center = None
                    displayed_detections = detections
                    self._update_capture(target, settings, now)
                    last_inference = now
                    self.inference_sequence += 1
                height, width = frame.shape[:2]
                for detection in displayed_detections:
                    x1, y1, x2, y2, _, confidence, class_id = detection
                    is_selected = detection == displayed_selected
                    color = (0, 255, 255) if is_selected else (180, 180, 180)
                    cv2.rectangle(frame, (round(x1), round(y1)), (round(x2), round(y2)), color, 2 if is_selected else 1)
                    cv2.putText(frame, f"{SPECIES[class_id]} {confidence:.0%}",
                                (round(x1), max(18, round(y1) - 5)), 0, .5, color, 1)
                camera_center = (width // 2, height // 2)
                cv2.drawMarker(frame, camera_center, (255, 255, 255), cv2.MARKER_CROSS, 18, 1)
                if displayed_center is not None:
                    point = tuple(map(round, displayed_center))
                    cv2.arrowedLine(frame, camera_center, point, (0, 255, 255), 2, tipLength=.15)
                    cv2.circle(frame, point, 6, (0, 0, 255), -1)
                elapsed = max(now - last_frame, 1e-6)
                last_frame = now
                self.snapshot = {
                    **self.snapshot,
                    "connected": True,
                    "status": "Cible détectée" if target else "Recherche de cible",
                    "target": target,
                    "fps": round(1 / elapsed, 1),
                    "settings": settings,
                    "inference_sequence": self.inference_sequence,
                    "capture": {"status": self._capture_status, "remaining": self._photo_remaining},
                }
                with self.condition:
                    self.condition.notify_all()
                self._publish(cv2, frame)
        except Exception as exc:
            self.snapshot = {**self.snapshot, "connected": False, "status": f"Erreur vision : {exc}", "target": None}
            self._publish_status_frame(cv2, np, "ERREUR VISION", str(exc)[:90])
        finally:
            if capture is not None:
                capture.release()
