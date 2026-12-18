"""Essais de la géométrie du flux et du déclenchement photo."""

from unittest import TestCase
from unittest.mock import patch

from .vision import DEFAULT_SETTINGS, VisionEngine, validate_settings


class FakeFrame:
    shape = (100, 200, 3)

    def __getitem__(self, key):
        return key


class VisionTest(TestCase):
    def test_recadrage_retire_huit_pour_cent_en_bas(self):
        vertical = VisionEngine._crop_frame(FakeFrame(), 8)
        self.assertEqual((vertical.start, vertical.stop), (None, 92))

    def test_centre_calcule_sur_image_recadree(self):
        engine = VisionEngine(enabled=False)
        detection = (40.0, 36.0, 60.0, 56.0, 400.0, .8, 15)
        selected = engine._select([detection], 100, 92, DEFAULT_SETTINGS)
        self.assertEqual(selected[3]["error_x"], 0)
        self.assertEqual(selected[3]["error_y"], 0)

    def test_parametres_photo_valides(self):
        settings = validate_settings({**DEFAULT_SETTINGS, "photo_count": 5, "photo_interval": .5})
        self.assertEqual(settings["photo_count"], 5)
        self.assertEqual(settings["photo_interval"], .5)
        for update in ({"photo_count": 0}, {"photo_interval": .1}, {"crop_percent": 31},
                       {"field_of_view": 180}):
            with self.subTest(update=update), self.assertRaises(ValueError):
                validate_settings({**DEFAULT_SETTINGS, **update})

    def test_trois_ordres_photo_espaces_et_rearmement(self):
        engine = VisionEngine(enabled=False)
        target = {"class_name": "Chat", "confidence": .8, "error_x": .02, "error_y": -.03}
        settings = dict(DEFAULT_SETTINGS)
        with patch("builtins.print") as output:
            engine._update_capture(target, settings, 0)
            engine._update_capture(target, settings, .1)
            engine._update_capture(target, settings, .5)
            engine._update_capture(target, settings, 1.1)
            engine._update_capture(target, settings, 2.1)
            engine._update_capture(target, settings, 3.1)
            self.assertEqual(output.call_count, 3)
            engine._update_capture(None, settings, 3.2)
            engine._update_capture(target, settings, 3.3)
            engine._update_capture(target, settings, 3.4)
            self.assertEqual(output.call_count, 4)
