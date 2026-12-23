"""Essais de l’interface de commande sans périphériques I²C."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from servomotor_monitoring.servo import Servo
from station_controller.battery import ADS1115_CONFIG, BatteryReading

from .control import SimulatedController, Station, simulated_battery


class WebStationTest(TestCase):
    def setUp(self):
        self.enterContext(patch.object(Servo.TILT, "angle", None))
        self.controller = SimulatedController()

    def test_orientation_et_limites_dans_les_deux_sens(self):
        station = Station(self.controller, simulated=True, read_battery=simulated_battery)
        self.assertEqual(station.snapshot["battery"]["percent"], 67)
        for _ in range(35):
            station.move("right")
        self.assertEqual(station.snapshot["pan"], 345)
        self.assertIn("right", station.snapshot["limits"])
        self.assertNotIn("left", station.snapshot["limits"])
        station.move("left")
        self.assertEqual(station.snapshot["pan"], 335)
        for _ in range(10):
            station.move("up")
        self.assertEqual(station.snapshot["tilt"], 45)
        self.assertEqual(Servo.TILT.angle, 135)
        self.assertIn("up", station.snapshot["limits"])
        station.move("down")
        self.assertEqual(station.snapshot["tilt"], 40)
        for _ in range(18):
            station.move("down")
        self.assertEqual(station.snapshot["tilt"], -45)
        self.assertEqual(Servo.TILT.angle, 45)
        self.assertIn("down", station.snapshot["limits"])

    def test_positions_numeriques_et_pas_groupes(self):
        station = Station(self.controller, read_battery=simulated_battery)
        station.position("pan", -22.5)
        station.position("tilt", 12.5)
        station.move("up", steps=3)
        station.move("right", steps=2)
        self.assertEqual(station.snapshot["pan"], -2.5)
        self.assertEqual(station.snapshot["tilt"], 27.5)
        for axis, angle in (("tilt", 46), ("pan", -361), ("pan", True), ("zoom", 0)):
            with self.assertRaises(ValueError):
                station.position(axis, angle)
        with self.assertRaises(ValueError):
            station.move("up", steps=4)

    def test_centre_tilt_persistant_et_limites_reelles(self):
        directory = Path(self.enterContext(TemporaryDirectory()))
        path = directory / "tilt-center"
        station = Station(self.controller, read_battery=simulated_battery, tilt_center_file=path)
        for center, edge, expected in ((45, -45, 0), (135, 45, 180)):
            station.set_tilt_center(center)
            self.assertEqual(Servo.TILT.angle, center)
            self.assertEqual(station.snapshot["tilt"], 0)
            station.position("tilt", edge)
            self.assertEqual(Servo.TILT.angle, expected)
            station.reset_orientation()
            self.assertEqual(Servo.TILT.angle, center)
        with self.assertRaises(ValueError):
            station.set_tilt_center(136)
        new_station = Station(self.controller, read_battery=simulated_battery, tilt_center_file=path)
        self.assertEqual(new_station.snapshot["tilt_center"], 135)

    def test_reference_tilt_corrige_le_zero_sans_commander_le_pwm(self):
        path = Path(self.enterContext(TemporaryDirectory())) / "tilt-center"
        station = Station(self.controller, read_battery=simulated_battery, tilt_center_file=path)
        station.position("tilt", 5)
        with patch.object(self.controller, "set_angle") as command:
            self.assertTrue(station.reference_tilt(0))
            command.assert_not_called()
        self.assertEqual(station.snapshot["tilt"], 0)
        self.assertEqual(station.snapshot["tilt_real"], 95)
        self.assertEqual(float(path.read_text()), 95)
        station.position("tilt", 5)
        self.assertEqual(Servo.TILT.angle, 100)

    def test_reference_pan_ne_commande_aucun_mouvement(self):
        station = Station(self.controller, read_battery=simulated_battery)
        with patch.object(self.controller, "set_angle") as set_angle:
            station.reference_pan(-70.5)
            set_angle.assert_not_called()
        self.assertEqual(station.snapshot["pan"], -70.5)
        station.move("right")
        self.assertEqual(station.snapshot["pan"], -60.5)
        for angle in (True, 361, -361, float("nan"), "10"):
            with self.subTest(angle=angle), self.assertRaises(ValueError):
                station.reference_pan(angle)

    def test_orientation_de_base_combine_pan_et_tilt(self):
        station = Station(self.controller, read_battery=simulated_battery)
        station.reference_pan(350)
        station.move("up")
        station.reset_orientation()
        self.assertEqual(station.snapshot["pan"], 0)
        self.assertEqual(station.snapshot["tilt"], 0)
        self.assertEqual(Servo.TILT.angle, 90)

    def test_orientation_de_base_recentre_tilt_si_pan_inconnu(self):
        with patch.object(self.controller, "pan_state", side_effect=RuntimeError):
            station = Station(self.controller, read_battery=simulated_battery)
            station.move("up")
            station.reset_orientation()
            self.assertIsNone(station.snapshot["pan"])
            self.assertEqual(Servo.TILT.angle, 90)
            self.assertIn("angle actuel de PAN", station.snapshot["message"])

    def test_defaut_initial_bloque_sans_commander_les_moteurs(self):
        reading = BatteryReading(17_000, ADS1115_CONFIG)
        with patch.object(self.controller, "set_angle") as set_angle:
            station = Station(self.controller, read_battery=lambda **_: reading)
            station.move("up")
            station.reset_orientation()
            set_angle.assert_not_called()
        self.assertIsNotNone(station.snapshot["fault"])

    def test_seuil_en_service_retourne_une_fois_et_verrouille(self):
        low = BatteryReading(17_000, ADS1115_CONFIG)
        read_battery = Mock(side_effect=[simulated_battery(), low, simulated_battery()])
        with patch("station_web.control.park_after_low_battery") as park:
            station = Station(self.controller, read_battery=read_battery)
            station.poll()
            station.move("up")
        park.assert_called_once_with(self.controller, tilt_center=90)
        self.assertIsNotNone(station.snapshot["fault"])

    def test_batterie_non_bloquante_affiche_les_defauts_sans_arreter_les_moteurs(self):
        low = BatteryReading(17_000, ADS1115_CONFIG)
        read_battery = Mock(side_effect=[OSError("ADS absent"), low, simulated_battery()])
        with patch("station_web.control.park_after_low_battery") as park:
            with patch.object(self.controller, "stop", wraps=self.controller.stop) as stop:
                station = Station(self.controller, read_battery=read_battery, battery_protection=False)
                self.assertEqual(station.snapshot["battery"]["status"], "unavailable")
                self.assertFalse(station.snapshot["battery"]["protection"])
                self.assertTrue(station.move("up"))
                station.poll()
                self.assertEqual(station.snapshot["battery"]["status"], "low")
                self.assertEqual(station.snapshot["battery"]["percent"], 0)
                self.assertTrue(station.move("right"))
                station.poll()
                self.assertEqual(station.snapshot["battery"]["status"], "normal")
                self.assertIsNone(station.snapshot["fault"])
                park.assert_not_called()
                stop.assert_not_called()
                self.assertTrue(station.emergency_stop())
                self.assertEqual(stop.call_count, len(Servo))
                self.assertFalse(station.move("up"))

    def test_pan_inconnu_ne_bloque_pas_tilt(self):
        with patch.object(self.controller, "pan_state", side_effect=RuntimeError):
            station = Station(self.controller, read_battery=simulated_battery)
            station.move("left")
            self.assertIsNone(station.snapshot["pan"])
            station.move("up")
            self.assertEqual(station.snapshot["tilt"], 5)

    def test_vitesses_appliquees_aux_commandes_et_validation_du_reglage(self):
        station = Station(self.controller, read_battery=simulated_battery)
        settings = {**station.motion_settings, "pan_speed": 35, "tilt_speed": 20}
        station.update_motion_settings(settings)
        with self.assertRaises(ValueError):
            station.update_motion_settings({**settings, "tilt_speed": 0})
        self.assertEqual(station.motion_settings, settings)

        with patch.object(station.halt, "wait", return_value=False) as wait:
            with patch.object(self.controller, "set_angle", wraps=self.controller.set_angle) as command:
                self.assertTrue(station.position("tilt", 2.5))
                self.assertEqual([call.args for call in command.call_args_list],
                                 [(Servo.TILT, 91), (Servo.TILT, 92), (Servo.TILT, 92.5)])
                self.assertAlmostEqual(sum(call.args[0] for call in wait.call_args_list), .125)
                self.assertTrue(station.move("right"))
                self.assertEqual(command.call_args.kwargs["pan_speed_dps"], 35)

    def test_interruption_tilt_conserve_la_derniere_consigne(self):
        station = Station(self.controller, read_battery=simulated_battery)
        with patch.object(station.halt, "wait", side_effect=[False, True]):
            station.position("tilt", 10)
        self.assertEqual(station.snapshot["tilt"], 4.5)
        self.assertEqual(Servo.TILT.angle, 94.5)
