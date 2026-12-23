"""Essais d’asservissement PAN sans GPIO ni bus I²C."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, call, patch

from . import pan
from .servo import Direction, Servo, ServoController


class PanPositionTest(TestCase):
    def setUp(self):
        self.now = self.rate = 0.0
        self.enterContext(patch.object(pan, "monotonic", side_effect=lambda: self.now))
        self.enterContext(patch.object(pan, "sleep", side_effect=self.advance))
        self.enterContext(patch.object(Servo.PAN, "angle", None))
        folder = Path(self.enterContext(TemporaryDirectory()))
        gyro = Mock()
        gyro.calibrate.return_value = pan.GyroCalibration(0.0)
        gyro.rate.side_effect = lambda: self.rate
        self.guard = pan.PanGuard(gyro, folder / "pan.json")
        self.guard.reference(self.stop)
        self.controller = ServoController()
        self.enterContext(patch.object(self.controller, "_pan_guard", return_value=self.guard))
        self.enterContext(patch.object(self.controller, "_lock_bus"))
        self.enterContext(patch.object(self.controller, "_disable", side_effect=lambda _servo: self.stop()))
        self.enterContext(patch.object(self.controller, "_set_output", side_effect=self.drive))

    def advance(self, duration):
        self.now += duration

    def drive(self, _servo, fraction):
        self.rate = 240 * fraction

    def stop(self):
        self.rate = 0.0

    def test_aller_retour_et_persistance(self):
        self.assertIs(self.controller.set_angle(Servo.PAN, 90), pan.PanResult.TERMINE)
        self.assertLessEqual(abs(90 - Servo.PAN.angle), pan.TARGET_TOLERANCE_DEG)
        self.assertEqual(Servo.PAN.angle, self.guard.state().angle)
        self.assertIs(self.controller.set_angle(Servo.PAN, 0), pan.PanResult.TERMINE)
        self.assertLessEqual(abs(Servo.PAN.angle), pan.TARGET_TOLERANCE_DEG)
        self.assertEqual(self.rate, 0.0)

    def test_lectures_manquees_conservent_le_repere(self):
        missed = 0

        def rate():
            nonlocal missed
            if self.rate and missed < 2:
                missed += 1
                raise OSError("Lecture I²C manquée.")
            return self.rate

        self.guard.gyro.rate.side_effect = rate
        self.assertIs(self.controller.set_angle(Servo.PAN, 30), pan.PanResult.TERMINE)
        self.assertEqual(missed, 2)
        self.assertAlmostEqual(self.guard.state().angle, 30, delta=pan.TARGET_TOLERANCE_DEG)
        self.assertEqual(self.rate, 0)

    def test_coupure_prolongee_coupe_pwm_et_invalide_le_repere(self):
        def rate():
            if self.rate:
                raise OSError("Gyroscope déconnecté.")
            return 0

        self.guard.gyro.rate.side_effect = rate
        with self.assertRaisesRegex(OSError, "Gyroscope déconnecté"):
            self.controller.set_angle(Servo.PAN, 30)
        self.assertEqual(self.rate, 0)
        with self.assertRaisesRegex(RuntimeError, "pan-reference"):
            self.guard.state()
        invalid = json.loads(self.guard.state_file.read_text(encoding="utf-8"))
        self.assertIn("Gyroscope déconnecté", invalid["reason"])

    def test_echec_de_calibration_avant_depart_conserve_le_repere(self):
        self.controller.reference_pan(12)
        self.guard.gyro.calibrate.side_effect = OSError("Gyroscope indisponible.")
        with self.assertRaises(OSError):
            self.controller.set_angle(Servo.PAN, 30)
        self.assertEqual(self.guard.state().angle, 12)
        self.controller._set_output.assert_not_called()

    def test_jeu_pendant_la_calibration_est_integre_sans_refuser_le_depart(self):
        gyro = pan.MPU6050(Mock(), 0x68)
        with patch.object(gyro, "initialize"), patch.object(gyro, "rate", side_effect=[0] * 5 + [12] * 3 + [0] * 7):
            calibration = gyro.calibrate()
        self.assertAlmostEqual(calibration.drift, .72)
        self.guard.gyro.calibrate.return_value = calibration
        self.assertIs(self.controller.set_angle(Servo.PAN, 45), pan.PanResult.TERMINE)
        self.assertLessEqual(abs(self.guard.state().angle - 45), pan.TARGET_TOLERANCE_DEG)
        self.guard.run(1, .2, Mock(), self.stop, brake=self.stop, monitor=lambda: False)
        self.assertAlmostEqual(self.guard.state().angle, Servo.PAN.angle + .72)

    def test_demarrage_retarde_confirme_par_le_gyroscope(self):
        fraction = 0.0
        starts_at = None

        def drive(_servo, command):
            nonlocal fraction, starts_at
            fraction = command
            if command and starts_at is None:
                starts_at = self.now + 0.8

        def rate():
            return 240 * fraction if starts_at is not None and self.now >= starts_at else 0

        self.guard.gyro.rate.side_effect = rate
        with patch.object(self.controller, "_set_output", side_effect=drive):
            self.assertIs(self.controller.set_angle(Servo.PAN, 20), pan.PanResult.TERMINE)
        self.assertLessEqual(abs(20 - self.guard.state().angle), pan.TARGET_TOLERANCE_DEG)
        self.assertEqual(fraction, 0)

    def test_absence_de_demarrage_coupe_pwm_apres_le_delai(self):
        self.guard.gyro.rate.side_effect = None
        self.guard.gyro.rate.return_value = 0
        with self.assertRaisesRegex(RuntimeError, "après 1.5 s"):
            self.controller.set_angle(Servo.PAN, 20)
        self.assertEqual(self.rate, 0)
        with self.assertRaisesRegex(RuntimeError, "pan-reference"):
            self.guard.state()

    def test_reference_angle_signe_permet_retour_au_zero(self):
        self.controller.reference_pan(-20)
        self.assertEqual(Servo.PAN.angle, -20)
        self.assertEqual(self.controller.pan_position(), -20)
        self.controller._set_output.assert_not_called()
        self.assertIs(self.controller.set_angle(Servo.PAN, 0), pan.PanResult.TERMINE)
        self.assertLessEqual(abs(self.guard.state().angle), pan.TARGET_TOLERANCE_DEG)

    def test_reference_refuse_les_angles_invalides_sans_effacer_la_position(self):
        self.controller.reference_pan(360)
        for angle in (361, -361, float("nan"), float("inf")):
            with self.subTest(angle=angle), self.assertRaises(ValueError):
                self.controller.reference_pan(angle)
        self.assertEqual(self.controller.pan_position(), 360)
        result = self.controller.move(Servo.PAN, 20, Direction.HORAIRE)
        self.assertIs(result, pan.PanResult.LIMITE_HORAIRE)
        self.controller._set_output.assert_not_called()

    def test_signe_du_gyro_selon_le_montage(self):
        bus = Mock()
        bus.read_i2c_block_data.side_effect = [[0xFE, 0xB8], [0x01, 0x48]]
        gyro = pan.MPU6050(bus, 0x68)
        self.assertAlmostEqual(gyro.rate(), 10)
        self.assertAlmostEqual(gyro.rate(), -10)

    def test_ancienne_convention_demande_un_nouveau_referencement(self):
        old_state = {"angle": 30, "valid": True, "blocked": 0, "axis": "Z", "clockwise_sign": 1}
        self.guard.state_file.write_text(json.dumps(old_state), encoding="utf-8")
        with self.assertRaisesRegex(RuntimeError, "pan-reference"):
            self.guard.state()

    def test_sens_reellement_oppose_arrete_pan(self):
        with patch.object(self.controller, "_set_output", side_effect=lambda servo, drive: self.drive(servo, -drive)):
            with self.assertRaisesRegex(RuntimeError, "Sens PAN mesuré opposé"):
                self.controller.set_angle(Servo.PAN, 90)
        self.assertEqual(self.rate, 0.0)
        with self.assertRaisesRegex(RuntimeError, "pan-reference"):
            self.guard.state()

    def test_limite_avant_un_tour(self):
        self.assertIs(self.controller.set_angle(Servo.PAN, 360), pan.PanResult.LIMITE_HORAIRE)
        self.assertLess(self.guard.state().angle, 360)
        self.assertEqual(self.rate, 0.0)
        self.assertIs(self.controller.set_angle(Servo.PAN, -360), pan.PanResult.LIMITE_ANTIHORAIRE)
        self.assertGreater(self.guard.state().angle, -360)

    def test_commande_neutre_avant_coupure_pwm(self):
        events = []

        def drive(servo, fraction):
            events.append(fraction)
            self.drive(servo, fraction)

        def disable(_servo):
            events.append("off")
            self.stop()

        with patch.object(self.controller, "_set_output", side_effect=drive), \
             patch.object(self.controller, "_disable", side_effect=disable):
            self.assertIs(self.controller.set_angle(Servo.PAN, 50), pan.PanResult.TERMINE)
        self.assertEqual(events, ["off", 0, 0.20, 0, "off"])

    def test_petits_pas_pan_avec_le_pwm_du_test_temporise(self):
        def drive(servo, fraction):
            self.drive(servo, fraction if abs(fraction) >= 0.20 else 0)

        with patch.object(self.controller, "_set_output", side_effect=drive) as output:
            for target in (10, 20, 10, 0):
                with self.subTest(target=target):
                    self.assertIs(self.controller.set_angle(Servo.PAN, target), pan.PanResult.TERMINE)
                    self.assertLessEqual(abs(self.guard.state().angle - target), pan.TARGET_TOLERANCE_DEG)
                    self.assertEqual(self.rate, 0)
        commands = [entry.args[1] for entry in output.call_args_list if entry.args[1]]
        self.assertEqual(commands, [0.20, 0.20, -0.20, -0.20])

    def test_pan_regule_la_vitesse_aux_angles_positifs_et_negatifs(self):
        for target, speed in ((45, 70), (-45, 55)):
            with self.subTest(target=target, speed=speed):
                self.controller.reference_pan()
                self.controller._set_output.reset_mock()
                result = self.controller.set_angle(Servo.PAN, target, pan_speed_dps=speed)
                self.assertIs(result, pan.PanResult.TERMINE)
                self.assertLessEqual(abs(self.guard.state().angle - target), pan.TARGET_TOLERANCE_DEG)
                commands = [entry.args[1] for entry in self.controller._set_output.call_args_list if entry.args[1]]
                self.assertAlmostEqual(abs(commands[0]), 0.20)
                self.assertTrue(all(command * target > 0 for command in commands))
                self.assertAlmostEqual(max(map(abs, commands)) * 240, speed, delta=3)

    def test_consigne_de_vitesse_pan_utilise_toute_la_plage_calibree(self):
        result = self.controller.set_angle(Servo.PAN, 320, pan_speed_dps=1000)
        self.assertIs(result, pan.PanResult.TERMINE)
        commands = [entry.args[1] for entry in self.controller._set_output.call_args_list if entry.args[1]]
        self.assertEqual(max(commands), 1.0)
        for previous, current in zip(commands, commands[1:]):
            self.assertLessEqual(current - previous, 0.050001)

    def test_antihoraire_augmente_le_pwm_avant_confirmation_du_mouvement(self):
        def drive(servo, fraction):
            self.drive(servo, fraction if fraction <= -0.35 else 0)

        with patch.object(self.controller, "_set_output", side_effect=drive) as output:
            result = self.controller.set_angle(Servo.PAN, -45, pan_speed_dps=120)
        self.assertIs(result, pan.PanResult.TERMINE)
        self.assertLessEqual(abs(self.guard.state().angle + 45), pan.TARGET_TOLERANCE_DEG)
        commands = [entry.args[1] for entry in output.call_args_list if entry.args[1]]
        self.assertEqual(commands[:4], [-0.20, -0.25, -0.30, -0.35])

    def test_derive_persistante_au_neutre_invalide_la_position(self):
        rotating = False

        def drive(servo, fraction):
            nonlocal rotating
            self.drive(servo, fraction)
            if fraction:
                rotating = True
            elif rotating:
                self.rate = 10

        with patch.object(self.controller, "_set_output", side_effect=drive):
            with self.assertRaisesRegex(RuntimeError, "en mouvement au neutre"):
                self.controller.set_angle(Servo.PAN, 50)
        self.assertEqual(self.rate, 0.0)
        with self.assertRaisesRegex(RuntimeError, "pan-reference"):
            self.guard.state()

    def test_neutre_incorrect_arrete_avant_de_commander_un_sens(self):
        def drive(_servo, fraction):
            self.assertEqual(fraction, 0)
            self.rate = 79.1

        with patch.object(self.controller, "_set_output", side_effect=drive):
            with self.assertRaisesRegex(RuntimeError, "mouvement de PAN au neutre"):
                self.controller.set_angle(Servo.PAN, -45)
        self.assertEqual(self.rate, 0.0)

    def test_pic_isole_au_neutre_ne_declenche_pas_de_faux_mouvement(self):
        self.guard.gyro.rate.side_effect = lambda: 90.7 if 0.079 < self.now < 0.081 else self.rate
        self.assertIs(self.controller.set_angle(Servo.PAN, 45), pan.PanResult.TERMINE)
        self.assertLessEqual(abs(Servo.PAN.angle - 45), pan.TARGET_TOLERANCE_DEG)

    def test_reglage_du_neutre_pan(self):
        controller = ServoController(pan_neutral_us=1505)
        controller._configured = True
        controller._device = Mock()
        controller._device.read_i2c_block_data.return_value = [0, 0, 0x66, 0x01]
        controller._set_output(Servo.PAN, 0)
        controller._device.write_i2c_block_data.assert_called_once_with(0x40, 0x0A, [0, 0, 0x66, 0x01])

    def test_pwm_pan_distinct_dans_les_deux_sens_et_au_neutre(self):
        controller = ServoController()
        controller._configured = True
        controller._device = Mock()
        expected = [[0, 0, 0x82, 0x01], [0, 0, 0x64, 0x01], [0, 0, 0x47, 0x01]]
        controller._device.read_i2c_block_data.side_effect = expected
        for fraction in (-0.25, 0, 0.25):
            controller._set_output(Servo.PAN, fraction)
        self.assertEqual(controller._device.write_i2c_block_data.call_args_list, [
            call(0x40, 0x0A, pwm) for pwm in expected
        ])
        controller._device.read_i2c_block_data.side_effect = None
        controller._device.read_i2c_block_data.return_value = expected[-1]
        with self.assertRaisesRegex(RuntimeError, "n’a pas confirmé"):
            controller._set_output(Servo.PAN, -0.25)

    def test_positions_initiales_et_canal_tilt(self):
        monitor = Mock()
        with patch.object(self.controller, "set_angle", side_effect=[pan.PanResult.TERMINE, None, None]) as set_angle:
            self.assertIs(self.controller.reset_positions(monitor=monitor), pan.PanResult.TERMINE)
        self.assertEqual(set_angle.call_args_list, [
            call(Servo.PAN, 0, monitor=monitor), call(Servo.TILT, 90), call(Servo.ZOOM, 0),
        ])
        self.assertEqual(self.controller._channel_register(Servo.TILT), 0x36)

    def test_positions_initiales_stoppees_si_pan_echoue(self):
        with patch.object(self.controller, "set_angle", return_value=pan.PanResult.CIBLE_NON_ATTEINTE) as set_angle:
            self.assertIs(self.controller.reset_positions(), pan.PanResult.CIBLE_NON_ATTEINTE)
        set_angle.assert_called_once_with(Servo.PAN, 0, monitor=None)

    def test_interruption_invalide_la_position_et_stoppe_pan(self):
        def monitor():
            if self.rate:
                raise OSError("mesure indisponible")

        with self.assertRaises(OSError):
            self.controller.set_angle(Servo.PAN, 90, monitor=monitor)
        self.assertIsNone(Servo.PAN.angle)
        self.assertEqual(self.rate, 0.0)
        with self.assertRaises(RuntimeError):
            self.guard.state()

    def test_arret_batterie_conserve_position_pour_revenir_a_zero(self):
        result = self.controller.set_angle(Servo.PAN, 90, monitor=lambda: self.now < 0.5)
        self.assertIs(result, pan.PanResult.INTERROMPU)
        self.assertGreater(self.guard.state().angle, 10)
        self.assertEqual(self.rate, 0.0)
        self.assertIs(self.controller.set_angle(Servo.PAN, 0), pan.PanResult.TERMINE)
        self.assertLessEqual(abs(Servo.PAN.angle), pan.TARGET_TOLERANCE_DEG)

    def test_rotation_temporisee_sans_reference_ni_gyroscope(self):
        self.guard.invalidate()
        self.guard.gyro.reset_mock()
        with patch("servomotor_monitoring.servo.sleep") as wait:
            self.controller.run_pan_timed_untracked(20, Direction.ANTIHORAIRE, duration=0.5)
        self.controller._set_output.assert_called_once_with(Servo.PAN, -0.2)
        wait.assert_called_once_with(0.5)
        self.controller._disable.assert_called_once_with(Servo.PAN)
        self.assertEqual(self.guard.gyro.mock_calls, [])

    def test_rotation_temporisee_invalide_reference_et_coupe_sur_interruption(self):
        with patch("servomotor_monitoring.servo.sleep", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.controller.run_pan_timed_untracked(20, Direction.HORAIRE, duration=0.5)
        self.controller._disable.assert_called_once_with(Servo.PAN)
        with self.assertRaisesRegex(RuntimeError, "pan-reference"):
            self.guard.state()

    def test_banc_pan_largeurs_corrigees_a_vingt_pour_cent(self):
        controller = ServoController(pan_state_file=self.guard.state_file)
        controller._configured = True
        controller._device = Mock()
        registers = ([0, 0, 0x4D, 1], [0, 0, 0x7C, 1], [0, 0, 0x64, 1])
        controller._device.read_i2c_block_data.side_effect = registers
        with patch.object(controller, "_lock_bus"), patch("servomotor_monitoring.servo.sleep"):
            horaire = controller.run_pan_timed_untracked(20, Direction.HORAIRE, duration=0.5)
            antihoraire = controller.run_pan_timed_untracked(20, Direction.ANTIHORAIRE, duration=0.5)
            neutre = controller.run_pan_timed_untracked(0, Direction.HORAIRE, duration=0.5, hold_neutral=True)
        for measured, expected in zip((horaire, antihoraire, neutre), (1400, 1600, 1500)):
            self.assertAlmostEqual(measured, expected, delta=2.2)
        self.assertEqual(controller._device.write_i2c_block_data.call_args_list, [
            call(0x40, 0x0A, pwm) for pwm in registers
        ])

        write_pwm = controller._device.write_i2c_block_data
        controller._device.read_i2c_block_data.side_effect = lambda *_: write_pwm.call_args.args[2]

        def drive(_address, _register, pwm):
            self.rate = 2 * (0x164 - int.from_bytes(bytes(pwm[2:]), "little"))

        write_pwm.side_effect = drive
        with patch.object(controller, "_lock_bus"), patch.object(controller, "_pan_guard", return_value=self.guard):
            for target, drive_pwm in ((20, registers[0]), (-20, registers[1])):
                with self.subTest(target=target):
                    controller.reference_pan()
                    write_pwm.reset_mock()
                    self.assertIs(controller.set_angle(Servo.PAN, target), pan.PanResult.TERMINE)
                    self.assertEqual(write_pwm.call_args_list[1], call(0x40, 0x0A, drive_pwm))

    def test_centrage_tilt_garde_le_pwm_existant(self):
        controller = ServoController()
        controller._configured = True
        controller._device = Mock()
        controller.center_tilt()
        controller._device.write_i2c_block_data.assert_called_once_with(0x40, 0x36, [0, 0, 0x33, 1])

    def test_pan_tilt_gpio_sans_ecriture_pca(self):
        controller = ServoController(gpio_pwm=True, pan_neutral_us=1505)
        controller._device = Mock()
        pwm = Mock()
        controller.gpio_pwm = pwm
        with patch.object(controller, "_lock_bus"):
            controller._set_output(Servo.PAN, 0)
            controller.center_tilt()
            controller.stop(Servo.PAN)
        self.assertEqual(pwm.set_pulse.call_args_list[0], call(0, 1505))
        channel, width_us = pwm.set_pulse.call_args_list[1].args
        self.assertEqual(channel, 1)
        self.assertAlmostEqual(width_us, 1292, delta=2)
        pwm.stop.assert_called_once_with(0)
        self.assertEqual(controller._device.mock_calls, [])
