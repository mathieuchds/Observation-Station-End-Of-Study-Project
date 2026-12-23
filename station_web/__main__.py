"""Serveur HTTP de la station, accessible uniquement en boucle locale."""

import argparse
import json
import logging
import signal
from collections import deque
from contextlib import nullcontext
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from math import isfinite
from os import environ
from pathlib import Path
from threading import Thread

from servomotor_monitoring.__main__ import interrupt
from servomotor_monitoring.servo import ServoController
from station_controller.battery import ADS1115_ADDRESS

from .camera_remote import DEFAULT_CAMERA_SETTINGS, CameraRemote, validate_camera_settings
from .control import BATTERY_INTERVAL, DIRECTIONS, SimulatedController, Station, simulated_battery, validate_motion_settings
from .settings import SettingsFile
from .tracking import AutomaticTracker
from .vision import DEFAULT_SETTINGS, PHOTO_RADII, VisionEngine, validate_settings


STATIC = Path(__file__).with_name("static")
ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
}


class PanConsole(logging.Handler):
    def __init__(self):
        super().__init__()
        self.messages = deque(maxlen=150)
        self.setFormatter(logging.Formatter("%(asctime)s · %(message)s", datefmt="%H:%M:%S"))
        self.logger = logging.getLogger("servomotor_monitoring.pan")

    def __enter__(self):
        self.previous_level = self.logger.level
        self.logger.setLevel(logging.DEBUG)
        self.logger.addHandler(self)
        return self

    def __exit__(self, _exc_type, _exc, _traceback):
        self.logger.removeHandler(self)
        self.logger.setLevel(self.previous_level)
        self.close()

    def emit(self, record):
        self.messages.append(self.format(record))

    def snapshot(self):
        self.acquire()
        try:
            return list(self.messages)
        finally:
            self.release()


class LocalServer(ThreadingHTTPServer):
    daemon_threads = True
    station: Station
    vision: VisionEngine
    tracker: AutomaticTracker
    camera_remote: CameraRemote
    settings: SettingsFile
    pan_console: PanConsole
    control_mode: str
    allowed_hosts: set[str]

    def state(self):
        return {**self.station.snapshot, "control_mode": self.control_mode,
                "motion_settings": self.station.motion_settings, "vision": self.vision.snapshot,
                "camera_remote": self.camera_remote.snapshot}


class Handler(BaseHTTPRequestHandler):
    server: LocalServer
    timeout = 3

    def _send(self, status, content, content_type):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(content)

    def _json(self, status, payload):
        self._send(status, json.dumps(payload, ensure_ascii=False).encode(), "application/json; charset=utf-8")

    def _local_host(self):
        port = self.server.server_port
        allowed = {f"{host}:{port}" for host in self.server.allowed_hosts}
        return self.headers.get("Host", "").lower() in allowed

    def do_GET(self):
        if not self._local_host():
            self.send_error(403)
            return
        if self.path == "/api/state":
            self._json(200, self.server.state())
        elif self.path == "/api/pan-debug":
            self._json(200, {"gyro": self.server.station.pan_diagnostics(),
                             "lines": self.server.pan_console.snapshot()})
        elif self.path == "/video":
            if not self.server.vision.video_enabled:
                self.send_response(204)
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            seen = -1
            try:
                while self.server.vision.video_enabled:
                    frame, sequence = self.server.vision.wait_jpeg(seen)
                    if not self.server.vision.video_enabled:
                        return
                    if frame is None or sequence == seen:
                        if self.server.vision.stop_event.is_set():
                            return
                        continue
                    seen = sequence
                    self.wfile.write(
                        b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
                        + str(len(frame)).encode() + b"\r\n\r\n" + frame + b"\r\n"
                    )
            except (BrokenPipeError, ConnectionResetError, TimeoutError):
                return
        elif self.path in ASSETS:
            name, content_type = ASSETS[self.path]
            self._send(200, (STATIC / name).read_bytes(), content_type)
        else:
            self.send_error(404)

    def do_POST(self):
        origin = self.headers.get("Origin")
        if not self._local_host() or (origin is not None and origin != f'http://{self.headers["Host"]}'):
            self.send_error(403)
            return
        if self.path not in ("/api/move", "/api/reference-pan", "/api/reference-tilt", "/api/reset", "/api/position",
                             "/api/tilt-center", "/api/mode", "/api/vision-settings",
                             "/api/emergency-stop", "/api/motion-settings", "/api/focus", "/api/photo",
                             "/api/camera-hold", "/api/camera-settings", "/api/performance-mode"):
            self.send_error(404)
            return
        if self.headers.get_content_type() != "application/json":
            self._json(415, {"error": "Une commande JSON est requise."})
            return
        station = self.server.station
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 4096:
                raise ValueError
            payload = json.loads(self.rfile.read(length))
            if not isinstance(payload, dict):
                raise ValueError
            if self.path == "/api/emergency-stop":
                self.server.control_mode = "manual"
                self.server.tracker.set_enabled(False)
                self.server.camera_remote.cancel()
                accepted = station.emergency_stop()
            elif self.path in ("/api/focus", "/api/photo", "/api/camera-hold"):
                token = payload.get("token")
                if token is not None and (not isinstance(token, str) or not 1 <= len(token) <= 64):
                    raise ValueError("Identifiant d’appui invalide.")
                if self.path == "/api/camera-hold":
                    event = payload.get("event")
                    if token is None or event not in ("keep", "release"):
                        raise ValueError("Mise à jour d’appui invalide.")
                    accepted = self.server.camera_remote.update_hold(token, release=event == "release")
                else:
                    accepted = self.server.camera_remote.manual(photo=self.path == "/api/photo", token=token)
            elif self.path == "/api/camera-settings":
                self.server.camera_remote.update_settings(payload, persist=partial(self.server.settings.save, "camera"))
                accepted = True
            elif self.path == "/api/mode":
                mode = payload["mode"]
                if mode not in ("manual", "automatic"):
                    raise ValueError("Mode inconnu.")
                self.server.control_mode = mode
                self.server.tracker.set_enabled(mode == "automatic")
                accepted = True
            elif self.path == "/api/vision-settings":
                self.server.vision.update_settings(payload, persist=partial(self.server.settings.save, "vision"))
                accepted = True
            elif self.path == "/api/performance-mode":
                self.server.vision.set_performance_mode(
                    payload["enabled"], persist=partial(self.server.settings.save, "vision"),
                )
                accepted = True
            elif self.path == "/api/motion-settings":
                station.update_motion_settings(payload, persist=partial(self.server.settings.save, "motion"))
                accepted = True
            elif self.server.control_mode != "manual":
                self._json(409, self.server.state())
                return
            elif self.path == "/api/move":
                direction = payload["direction"]
                if not isinstance(direction, str) or direction not in DIRECTIONS:
                    raise ValueError("Direction invalide.")
                accepted = station.move(direction, payload.get("steps", 1))
            elif self.path == "/api/reference-pan":
                accepted = station.reference_pan(payload["angle"])
            elif self.path == "/api/reference-tilt":
                accepted = station.reference_tilt(payload["angle"])
            elif self.path == "/api/position":
                accepted = station.position(payload["axis"], payload["angle"])
            elif self.path == "/api/tilt-center":
                accepted = station.set_tilt_center(payload["angle"])
            else:
                accepted = station.reset_orientation()
        except (json.JSONDecodeError, KeyError, TypeError):
            self._json(400, {"error": "Commande invalide."})
            return
        except ValueError as exc:
            self._json(400, {"error": str(exc) or "Commande invalide."})
            return
        except OSError as exc:
            self._json(503, {"error": f"Impossible d’enregistrer les réglages : {exc}"})
            return
        self._json(200 if accepted else 409, self.server.state())

    def log_message(self, format, *args):
        if len(args) < 2 or args[1] not in ("200", "409"):
            super().log_message(format, *args)


def monitor_battery(station):
    while not station.halt.wait(BATTERY_INTERVAL):
        station.poll()


def main():
    parser = argparse.ArgumentParser(description="Interface locale de pilotage de la station.")
    parser.add_argument("--simulate", action="store_true", help="simuler la batterie et les moteurs")
    parser.add_argument("--no-battery-protection", action="store_true",
                        help="afficher la mesure batterie sans bloquer les mouvements sur défaut ADS ou seuil bas")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--pan-speed", type=float, help="vitesse cible PAN en degrés par seconde")
    parser.add_argument("--pan-neutral-us", type=int)
    parser.add_argument("--pca-address", type=lambda value: int(value, 0), default=0x40)
    parser.add_argument("--gyro-address", type=lambda value: int(value, 0), default=0x68)
    parser.add_argument("--camera", default="auto", help="auto, index caméra, chemin ou URL vidéo")
    parser.add_argument("--vision-model", default="yolo11n.pt", help="modèle YOLO PT ou NCNN")
    parser.add_argument("--no-vision", action="store_true", help="désactiver caméra et inférence")
    parser.add_argument("--remote-active-low", action="store_true",
                        help="activer les optocoupleurs Sony avec un niveau GPIO bas")
    parser.add_argument("--allowed-host", action="append", default=[], help=argparse.SUPPRESS)
    parser.add_argument("--tracking-deadband", type=float, default=.1, help="zone morte normalisée autour du centre")
    parser.add_argument("--tracking-gain", type=float, default=.75, help="gain angulaire du suivi entre 0 et 1")
    parser.add_argument("--invert-pan", action="store_true", help="inverser le sens du suivi PAN")
    parser.add_argument("--invert-tilt", action="store_true", help="inverser le sens du suivi TILT")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535 or (args.pan_speed is not None and
                                       (not isfinite(args.pan_speed) or args.pan_speed <= 0)):
        parser.error("Indiquer un port valide et une vitesse PAN finie et positive.")
    if args.pca_address == ADS1115_ADDRESS:
        parser.error(f"L’adresse {ADS1115_ADDRESS:#04x} est utilisée par l’ADS1115.")
    for signum in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(signum, interrupt)

    state_dir = Path(environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "station_web"
    settings_file = SettingsFile(state_dir / ("simulation-settings.json" if args.simulate else "settings.json"))
    options = {"battery_protection": not args.no_battery_protection}
    if args.simulate:
        controller_context = nullcontext(SimulatedController())
        options.update(simulated=True, read_battery=simulated_battery)
    else:
        options["tilt_center_file"] = state_dir / "tilt-center"
        try:
            controller_context = ServoController(address=args.pca_address, gyro_address=args.gyro_address,
                                                 pan_neutral_us=args.pan_neutral_us, gpio_pwm=True)
        except ValueError as exc:
            parser.error(str(exc))
    try:
        with (controller_context as controller,
              LocalServer(("127.0.0.1", args.port), Handler) as server,
              PanConsole() as pan_console,
              CameraRemote(simulated=args.simulate, active_low=args.remote_active_low) as camera_remote):
            if not args.simulate:
                controller.claim_bus()
                controller.check_outputs()
            station = server.station = Station(controller, **options)
            server.settings = settings_file
            server.pan_console = pan_console
            motion = settings_file.load("motion", station.motion_settings, validate_motion_settings)
            if args.pan_speed is not None:
                motion["pan_speed"] = args.pan_speed
            station.update_motion_settings(motion)
            server.allowed_hosts = {"localhost", "127.0.0.1", *args.allowed_host}
            server.camera_remote = camera_remote
            camera_remote.update_settings(settings_file.load("camera", DEFAULT_CAMERA_SETTINGS, validate_camera_settings))

            def auto_capture_enabled():
                return tracker.is_enabled() and station.fault is None

            def take_automatic_photo():
                if not camera_remote.snapshot["available"]:
                    return None
                with station.operation:
                    if not auto_capture_enabled():
                        return None
                    return camera_remote.take_photo(lambda: station.fault is None and not station.halt.is_set())

            def pause_tracking():
                remote = camera_remote.snapshot
                return remote["busy"] or (remote["available"] and vision.holding_for_capture())

            vision = server.vision = VisionEngine(
                args.camera, args.vision_model, enabled=not args.no_vision,
                take_photo=take_automatic_photo, auto_capture_enabled=auto_capture_enabled,
                settings=settings_file.load("vision", DEFAULT_SETTINGS, validate_settings, optional=PHOTO_RADII[1:]),
            )
            tracker = server.tracker = AutomaticTracker(
                station, vision, deadband=args.tracking_deadband,
                gain=args.tracking_gain,
                pan_sign=-1 if args.invert_pan else 1,
                tilt_sign=-1 if args.invert_tilt else 1,
                pause=pause_tracking,
            )
            server.control_mode = "manual"
            camera_remote.take_photo()
            vision.start()
            tracker.start()
            worker = Thread(target=monitor_battery, args=(station,))
            worker.start()
            if args.no_battery_protection:
                print("Protection batterie désactivée pour ce lancement.", flush=True)
            print(f"Station sur http://localhost:{args.port}", flush=True)
            try:
                server.serve_forever()
            finally:
                station.halt.set()
                camera_remote.cancel()
                tracker.close()
                vision.close()
                worker.join()
    except KeyboardInterrupt:
        return 0
    except (ImportError, OSError, RuntimeError, ValueError) as exc:
        parser.exit(1, f"Impossible de démarrer la station. {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
