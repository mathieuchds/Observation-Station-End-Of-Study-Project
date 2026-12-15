"""Essais du centrage automatique sans caméra ni périphérique I²C."""

from threading import Condition
from time import sleep
from unittest import TestCase
from unittest.mock import patch

from servomotor_monitoring.servo import Servo

from .control import SimulatedController, Station, simulated_battery
from .tracking import AutomaticTracker


class FakeVision:
    def __init__(self):
        self.condition = Condition()
        self.snapshot = {"inference_sequence": 0, "target": None}

    def publish(self, sequence, target):
        with self.condition:
            self.snapshot = {"inference_sequence": sequence, "target": target}
            self.condition.notify_all()


class TrackingTest(TestCase):
    def setUp(self):
        self.tilt_patch = patch.object(Servo.TILT, "angle", None)
        self.tilt_patch.start()
        self.addCleanup(self.tilt_patch.stop)
        self.station = Station(SimulatedController(), simulated=True, read_battery=simulated_battery)

    def test_correction_proportionnelle_et_zone_morte(self):
        self.station.track(.5, .5)
        self.assertEqual(self.station.snapshot["pan"], 6)
        self.assertEqual(self.station.snapshot["tilt"], -4)
        self.station.track(.05, -.05)
        self.assertEqual(self.station.snapshot["pan"], 6)
        self.assertEqual(self.station.snapshot["tilt"], -4)
        self.assertEqual(self.station.snapshot["message"], "Cible centrée.")

    def test_corrections_bornees_et_sens_inverses(self):
        self.station.track(1, -1, pan_gain=50, tilt_gain=50, pan_sign=-1, tilt_sign=1)
        self.assertEqual(self.station.snapshot["pan"], -8)
        self.assertEqual(self.station.snapshot["tilt"], -5)

    def test_arret_urgence_coupe_tous_les_servos_et_verrouille(self):
        with patch.object(self.station.controller, "stop") as stop:
            self.station.emergency_stop()
            self.assertEqual({call.args[0] for call in stop.call_args_list}, set(Servo))
        self.assertTrue(self.station.halt.is_set())
        self.assertEqual(self.station.snapshot["fault"], "Arrêt d’urgence activé.")
        pan = self.station.snapshot["pan"]
        self.assertFalse(self.station.move("right"))
        self.assertEqual(self.station.snapshot["pan"], pan)

    def test_une_commande_par_inference_et_arret_en_manuel(self):
        vision = FakeVision()
        tracker = AutomaticTracker(self.station, vision)
        tracker.start()
        self.addCleanup(tracker.close)
        tracker.set_enabled(True)
        vision.publish(1, {"error_x": .5, "error_y": 0})
        for _ in range(50):
            if self.station.snapshot["pan"] == 6:
                break
            sleep(.01)
        self.assertEqual(self.station.snapshot["pan"], 6)
        sleep(.05)
        self.assertEqual(self.station.snapshot["pan"], 6)
        settings = {**self.station.motion_settings, "max_pan_step": 10, "max_tilt_step": 7}
        self.station.update_motion_settings(settings)
        vision.publish(2, {"error_x": 1, "error_y": 1})
        for _ in range(50):
            if not self.station.snapshot["busy"] and self.station.snapshot["tilt"] == -7:
                break
            sleep(.01)
        self.assertEqual(self.station.snapshot["pan"], 16)
        self.assertEqual(self.station.snapshot["tilt"], -7)
        tracker.set_enabled(False)
        vision.publish(3, {"error_x": .5, "error_y": 0})
        sleep(.05)
        self.assertEqual(self.station.snapshot["pan"], 16)
