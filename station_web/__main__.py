"""Serveur HTTP de la station, accessible uniquement en boucle locale."""

import argparse
import json
import signal
from contextlib import nullcontext
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from math import isfinite
from pathlib import Path
from threading import Thread

from servomotor_monitoring.__main__ import interrupt
from servomotor_monitoring.servo import ServoController
from station_controller.battery import ADS1115_ADDRESS

from .control import BATTERY_INTERVAL, DIRECTIONS, SimulatedController, Station, simulated_battery


STATIC = Path(__file__).with_name("static")
ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
}


class LocalServer(ThreadingHTTPServer):
    daemon_threads = False
    station: Station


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
        allowed = {f"localhost:{port}", f"127.0.0.1:{port}"}
        return self.headers.get("Host", "").lower() in allowed

    def do_GET(self):
        if not self._local_host():
            self.send_error(403)
            return
        if self.path == "/api/state":
            self._json(200, self.server.station.snapshot)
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
        if self.path not in ("/api/move", "/api/reference-pan", "/api/reset", "/api/position", "/api/tilt-center"):
            self.send_error(404)
            return
        if self.headers.get_content_type() != "application/json":
            self._json(415, {"error": "Une commande JSON est requise."})
            return
        station = self.server.station
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 256:
                raise ValueError
            payload = json.loads(self.rfile.read(length))
            if not isinstance(payload, dict):
                raise ValueError
            if self.path == "/api/move":
                direction = payload["direction"]
                if not isinstance(direction, str) or direction not in DIRECTIONS:
                    raise ValueError("Direction invalide.")
                accepted = station.move(direction, payload.get("steps", 1))
            elif self.path == "/api/reference-pan":
                accepted = station.reference_pan(payload["angle"])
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
        self._json(200 if accepted else 409, station.snapshot)

    def log_message(self, format, *args):
        if len(args) < 2 or args[1] not in ("200", "409"):
            super().log_message(format, *args)


def monitor_battery(station):
    while not station.halt.wait(BATTERY_INTERVAL):
        station.poll()


def main():
    parser = argparse.ArgumentParser(description="Interface locale de pilotage de la station.")
    parser.add_argument("--simulate", action="store_true", help="simuler la batterie et les moteurs")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--pan-speed", type=float, default=70, help="vitesse cible PAN en degrés par seconde")
    parser.add_argument("--pan-neutral-us", type=int)
    parser.add_argument("--pca-address", type=lambda value: int(value, 0), default=0x40)
    parser.add_argument("--gyro-address", type=lambda value: int(value, 0), default=0x68)
    args = parser.parse_args()
    if not 1 <= args.port <= 65535 or not isfinite(args.pan_speed) or args.pan_speed <= 0:
        parser.error("Indiquer un port valide et une vitesse PAN finie et positive.")
    if args.pca_address == ADS1115_ADDRESS:
        parser.error(f"L’adresse {ADS1115_ADDRESS:#04x} est utilisée par l’ADS1115.")
    for signum in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(signum, interrupt)

    options = {"pan_speed": args.pan_speed}
    if args.simulate:
        controller_context = nullcontext(SimulatedController())
        options.update(simulated=True, read_battery=simulated_battery)
    else:
        options["tilt_center_file"] = Path.home() / ".local/state/station_web/tilt-center"
        try:
            controller_context = ServoController(address=args.pca_address, gyro_address=args.gyro_address,
                                                 pan_neutral_us=args.pan_neutral_us)
        except ValueError as exc:
            parser.error(str(exc))
    try:
        with controller_context as controller, LocalServer(("127.0.0.1", args.port), Handler) as server:
            if not args.simulate:
                controller.claim_bus()
            station = server.station = Station(controller, **options)
            worker = Thread(target=monitor_battery, args=(station,))
            worker.start()
            print(f"Station sur http://localhost:{args.port}", flush=True)
            try:
                server.serve_forever()
            finally:
                station.halt.set()
                worker.join()
    except KeyboardInterrupt:
        return 0
    except (ImportError, OSError, RuntimeError, ValueError) as exc:
        parser.exit(1, f"Impossible de démarrer la station. {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
