"""Essais unitaires de conversion image vers PAN/TILT."""

from math import cos, radians
from unittest import TestCase

from .geometry import nearest_equivalent, tracking_target, vertical_fov, wrap_angle


class GeometryTest(TestCase):
    def calculate(self, x=50, y=50, **values):
        return tracking_target(
            pan=values.pop("pan", 0), tilt=values.pop("tilt", 0),
            x=x, y=y, width=100, height=100, horizontal_fov=60,
            gain=.75, deadband=0, **values,
        )

    def test_animal_au_centre_correction_nulle(self):
        result = self.calculate()
        self.assertEqual((result.delta_pan, result.delta_tilt), (0, 0))
        self.assertEqual((result.pan, result.tilt), (0, 0))

    def test_droite_gauche_haut_bas(self):
        self.assertAlmostEqual(self.calculate(x=100).delta_pan, 22.5)
        self.assertAlmostEqual(self.calculate(x=0).delta_pan, -22.5)
        self.assertAlmostEqual(self.calculate(y=0).delta_tilt, 22.5)
        self.assertAlmostEqual(self.calculate(y=100).delta_tilt, -22.5)

    def test_wrap_moins_90_et_270_sont_equivalents(self):
        self.assertEqual(wrap_angle(270), -90)
        self.assertEqual(wrap_angle(-90), -90)
        self.assertEqual(wrap_angle(181), -179)
        self.assertEqual(nearest_equivalent(-80, 270), 280)

    def test_tilt_clampe_sans_modifier_pan(self):
        result = self.calculate(x=100, y=0, tilt=44)
        self.assertEqual(result.tilt, 45)
        self.assertTrue(result.tilt_clamped)
        self.assertAlmostEqual(result.delta_pan, 22.5 / cos(radians(44)))

    def test_tilt_proche_de_90_utilise_cosinus_minimal(self):
        for tilt in (-89, 89):
            with self.subTest(tilt=tilt):
                result = self.calculate(x=100, tilt=tilt)
                self.assertAlmostEqual(result.delta_pan, 112.5)

    def test_fov_vertical_est_deduit_du_ratio(self):
        self.assertAlmostEqual(vertical_fov(60, 100, 100), 60)
        self.assertLess(vertical_fov(60, 160, 90), 60)
