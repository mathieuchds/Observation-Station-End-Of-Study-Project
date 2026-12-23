"""PWM matériel RP1 de la Raspberry Pi 5 via l’interface Linux."""

from os import W_OK, access
from pathlib import Path
from time import monotonic, sleep


PWM_PERIOD_NS = 20_000_000
RP1_PWM0 = "1f00098000.pwm"


class GpioPwm:
    def __init__(self, sysfs: Path = Path("/sys/class/pwm")):
        self.sysfs = sysfs

    def check(self) -> Path:
        for chip in self.sysfs.glob("pwmchip*"):
            if (chip / "device").resolve().name == RP1_PWM0:
                if int((chip / "npwm").read_text()) >= 2:
                    return chip
        raise RuntimeError("PWM RP1 introuvable. Activer l’overlay pwm-2chan pour GPIO12 et GPIO13.")

    def set_pulse(self, channel: int, width_us: float) -> float:
        chip = self.check()
        pwm = chip / f"pwm{channel}"
        if not pwm.is_dir():
            (chip / "export").write_text(str(channel))
        deadline = monotonic() + 1
        while not access(pwm / "enable", W_OK) or not access(pwm / "duty_cycle", W_OK):
            if monotonic() >= deadline:
                raise PermissionError(f"Accès en écriture au PWM {channel} indisponible sur {chip}.")
            sleep(0.01)

        period = pwm / "period"
        duty = pwm / "duty_cycle"
        enable = pwm / "enable"
        previous_period = int(period.read_text())
        if previous_period != PWM_PERIOD_NS:
            if previous_period:
                enable.write_text("0")
                duty.write_text("0")
            period.write_text(str(PWM_PERIOD_NS))
        requested = round(width_us * 1000)
        duty.write_text(str(requested))
        if enable.read_text().strip() != "1":
            enable.write_text("1")
        if int(duty.read_text()) != requested or enable.read_text().strip() != "1":
            raise RuntimeError(f"Le PWM GPIO {channel} n’a pas confirmé l’impulsion demandée.")
        return requested / 1000

    def stop(self, channel: int) -> None:
        pwm = self.check() / f"pwm{channel}"
        if pwm.is_dir() and int((pwm / "period").read_text()) > 0:
            try:
                (pwm / "duty_cycle").write_text("0")
            finally:
                (pwm / "enable").write_text("0")

    def status(self, channel: int) -> str:
        pwm = self.check() / f"pwm{channel}"
        if not pwm.is_dir() or (pwm / "enable").read_text().strip() != "1":
            return "PWM désactivé"
        width_us = int((pwm / "duty_cycle").read_text()) / 1000
        return f"impulsion programmée ≈ {width_us:.0f} µs"
