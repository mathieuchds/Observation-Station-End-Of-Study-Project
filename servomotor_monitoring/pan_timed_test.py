"""Test de rotation temporisée de PAN."""

import argparse
import signal
from math import isfinite

from .__main__ import interrupt, report_error
from .servo import Direction, ServoController


def main() -> int:
    parser = argparse.ArgumentParser(description="Faire tourner PAN pendant une durée donnée, sans suivi d’angle.")
    parser.add_argument("sens", choices=(0, 1), type=int, help="0 = antihoraire, 1 = horaire")
    parser.add_argument("duree", type=float, help="durée de rotation en secondes")
    parser.add_argument("vitesse", type=float, help="consigne de vitesse de 0 à 100 %%")
    parser.add_argument("--pca-address", type=lambda value: int(value, 0), default=0x40)
    parser.add_argument("--gyro-address", type=lambda value: int(value, 0), default=0x68, help=argparse.SUPPRESS)
    parser.add_argument("--pan-neutral-us", type=int, help="impulsion neutre de PAN en µs")
    parser.add_argument("--neutral", action="store_true", help="envoyer le neutre au lieu de couper le PWM à 0 %%")
    args = parser.parse_args()
    if not isfinite(args.duree) or args.duree <= 0:
        parser.error("La durée doit être finie et strictement positive.")
    if not isfinite(args.vitesse) or not 0 <= args.vitesse <= 100:
        parser.error("La vitesse doit être comprise entre 0 et 100 %.")
    if args.neutral and args.vitesse != 0:
        parser.error("--neutral exige une vitesse de 0 %.")

    direction = Direction.ANTIHORAIRE if args.sens == 0 else Direction.HORAIRE
    for signum in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(signum, interrupt)
    try:
        with ServoController(address=args.pca_address, gyro_address=args.gyro_address,
                             pan_neutral_us=args.pan_neutral_us, gpio_pwm=True) as controller:
            pulse_us = controller.run_pan_timed_untracked(
                args.vitesse, direction, duration=args.duree, hold_neutral=args.neutral,
            )
        if pulse_us is not None:
            print(f"PAN sur GPIO12, impulsion programmée de {pulse_us:.1f} µs.", flush=True)
        print("PAN : PWM coupé.", flush=True)
        return 0
    except KeyboardInterrupt as exc:
        report_error(exc, "Test PAN interrompu.")
        return 130
    except (ImportError, OSError, RuntimeError, ValueError) as exc:
        report_error(exc, f"Test PAN impossible — {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
