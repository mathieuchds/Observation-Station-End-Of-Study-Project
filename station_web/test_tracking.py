"""Essais de la boucle automatique sans caméra ni périphérique I²C."""

from math import hypot
from threading import Condition, Event
from time import sleep
from unittest import TestCase
from unittest.mock import patch

from servomotor_monitoring.servo import Servo

from .control import SimulatedController, Station, simulated_battery
from .tracking import AutomaticTracker


def target(x, y=50):
    return {
        "center_x": x, "center_y": y, "frame_width": 100, "frame_height": 100,
        "field_of_view": 60,
    }


class FakeVision:
    def __init__(self):
        self.condition = Condition()
        self.snapshot = {"inference_sequence": 0, "target": None}

    def publish(self, sequence, detected, *, radius=None):
        with self.condition:
            self.snapshot = {"inference_sequence": sequence, "target": detected, "capture": {"next_radius": radius}}
            self.condition.notify_all()


class TrackingTest(TestCase):
    def setUp(self):
        self.tilt_patch = patch.object(Servo.TILT, "angle", None)
        self.tilt_patch.start()
        self.addCleanup(self.tilt_patch.stop)
        self.station = Station(SimulatedController(), simulated=True, read_battery=simulated_battery)

    def test_station_applique_la_consigne_angulaire(self):
        self.station.track(75, 50, 100, 100, 60)
        self.assertAlmostEqual(self.station.snapshot["pan"], 11.25)
        self.assertEqual(self.station.snapshot["tilt"], 0)
        self.station.track(50, 50, 100, 100, 60)
        self.assertEqual(self.station.snapshot["message"], "Cible centrée.")

    def test_arret_urgence_coupe_tous_les_servos_et_verrouille(self):
        with patch.object(self.station.controller, "stop") as stop:
            self.station.emergency_stop()
            self.assertEqual({call.args[0] for call in stop.call_args_list}, set(Servo))
        self.assertTrue(self.station.halt.is_set())
        self.assertEqual(self.station.snapshot["fault"], "Arrêt d’urgence activé.")
        self.assertFalse(self.station.move("right"))

    def test_une_commande_par_inference_et_arret_en_manuel(self):
        vision = FakeVision()
        tracker = AutomaticTracker(self.station, vision)
        tracker.start()
        self.addCleanup(tracker.close)
        tracker.set_enabled(True)
        vision.publish(1, target(75))
        for _ in range(50):
            if self.station.snapshot["pan"] == 11.25:
                break
            sleep(.01)
        self.assertEqual(self.station.snapshot["pan"], 11.25)
        sleep(.05)
        self.assertEqual(self.station.snapshot["pan"], 11.25)
        tracker.set_enabled(False)
        vision.publish(2, target(100))
        sleep(.05)
        self.assertEqual(self.station.snapshot["pan"], 11.25)

    def test_la_prise_de_vue_suspend_puis_libere_le_suivi(self):
        vision = FakeVision()
        photo = Event()
        photo.set()
        tracker = AutomaticTracker(self.station, vision, pause=photo.is_set)
        tracker.start()
        self.addCleanup(tracker.close)
        tracker.set_enabled(True)
        vision.publish(1, target(75))
        for _ in range(50):
            if tracker.last_sequence == 1:
                break
            sleep(.01)
        self.assertEqual(tracker.last_sequence, 1)
        self.assertEqual(self.station.snapshot["pan"], 0)
        photo.clear()
        vision.publish(2, target(75))
        for _ in range(50):
            if self.station.snapshot["pan"] == 11.25:
                break
            sleep(.01)
        self.assertEqual(self.station.snapshot["pan"], 11.25)

    def test_le_suivi_corrige_aussi_dans_la_zone_morte_pour_le_prochain_cercle(self):
        vision = FakeVision()
        correction = Event()
        tracker = AutomaticTracker(self.station, vision)
        tracker.start()
        self.addCleanup(tracker.close)
        tracker.set_enabled(True)
        with patch.object(self.station, "track", side_effect=lambda *args, **kwargs: correction.set()) as track:
            vision.publish(1, target(54), radius=3)
            self.assertTrue(correction.wait(1))
            self.assertAlmostEqual(track.call_args.kwargs["deadband"], .03 * 100 / hypot(100, 100))
