"""Essais de la géométrie du flux et du déclenchement photo."""

from concurrent.futures import Future
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, call, patch

from .vision import DEFAULT_SETTINGS, PHOTO_RADII, VisionEngine, validate_settings
from .settings import SettingsFile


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
        self.assertEqual(settings["photo_count"], 3)
        self.assertEqual(settings["photo_interval"], .5)
        for update in ({"photo_count": 0}, {"photo_interval": .1}, {"crop_percent": 31},
                       {"photo_radius": -1}, {"photo_radius": 101}, {"performance_mode": 1},
                       {"photo_radius_middle": 11}, {"photo_radius_inner": 7},
                       {"field_of_view": 180}):
            with self.subTest(update=update), self.assertRaises(ValueError):
                validate_settings({**DEFAULT_SETTINGS, **update})

    def test_trois_ordres_photo_dans_des_cercles_de_plus_en_plus_petits(self):
        shots = [Future() for _ in range(4)]
        photo = Mock(side_effect=shots)
        engine = VisionEngine(take_photo=photo)
        target = {"class_name": "Chat", "center_radius": 9}
        with patch("builtins.print"):
            engine._update_capture(target, DEFAULT_SETTINGS, 0)
            self.assertEqual(photo.call_count, 1)
            self.assertTrue(engine.holding_for_capture())
            shots[0].set_result(True)
            engine._update_capture(target, DEFAULT_SETTINGS, .4)
            self.assertFalse(engine.holding_for_capture())
            self.assertEqual(engine._capture_snapshot(DEFAULT_SETTINGS)["next_radius"], 6)
            engine._update_capture({**target, "center_radius": 5}, DEFAULT_SETTINGS, 1)
            engine._update_capture(target, DEFAULT_SETTINGS, 2)
            self.assertEqual(photo.call_count, 1)
            engine._update_capture({**target, "center_radius": 5}, DEFAULT_SETTINGS, 3)
            shots[1].set_result(True)
            engine._update_capture(target, DEFAULT_SETTINGS, 3.4)
            self.assertEqual(engine._capture_snapshot(DEFAULT_SETTINGS)["next_radius"], 3)
            engine._update_capture({**target, "center_radius": 2}, DEFAULT_SETTINGS, 5)
            shots[2].set_result(True)
            engine._update_capture(target, DEFAULT_SETTINGS, 5.4)
            self.assertEqual(photo.call_count, 3)
            self.assertIsNone(engine._capture_snapshot(DEFAULT_SETTINGS)["next_radius"])
            engine._update_capture(None, DEFAULT_SETTINGS, 6)
            engine._update_capture(target, DEFAULT_SETTINGS, 7)
            self.assertEqual(photo.call_count, 3)
            engine._update_capture(None, DEFAULT_SETTINGS, 8)
            engine._update_capture(None, DEFAULT_SETTINGS, 9)
            engine._update_capture(target, DEFAULT_SETTINGS, 10)
            self.assertEqual(photo.call_count, 3)
            engine._update_capture(target, DEFAULT_SETTINGS, 21)
            self.assertEqual(photo.call_count, 4)

    def test_meme_sujet_rearme_apres_l_intervalle_entre_series(self):
        first, second = Future(), Future()
        photo = Mock(side_effect=[first, second])
        engine = VisionEngine(take_photo=photo)
        settings = {**DEFAULT_SETTINGS, "photo_series_interval": 5}
        target = {"class_name": "Chat", "center_radius": 8}
        with patch("builtins.print"):
            engine._update_capture(target, settings, 0)
            first.set_result(True)
            engine._update_capture(target, settings, .5)
            engine._update_capture(target, settings, 5)
            self.assertEqual(photo.call_count, 1)
            engine._update_capture(target, settings, 5.5)
            self.assertEqual(photo.call_count, 2)

    def test_compteur_affiche_le_delai_quand_la_serie_est_terminee(self):
        completion = Future()
        engine = VisionEngine(take_photo=Mock(return_value=completion))
        target = {"class_name": "Chat", "center_radius": 0}
        with patch("builtins.print"):
            engine._update_capture(target, DEFAULT_SETTINGS, 0)
        completion.set_result(True)
        engine._update_capture(target, DEFAULT_SETTINGS, 1)
        with patch("station_web.vision.monotonic", return_value=6):
            progress = engine._capture_snapshot(DEFAULT_SETTINGS)
        self.assertEqual(progress["remaining"], 0)
        self.assertEqual(progress["series_wait_seconds"], 10)

    def test_declenchement_en_cours_survit_a_la_perte_de_cible(self):
        enabled = Mock(return_value=False)
        completion = Future()
        photo = Mock(side_effect=[None, completion])
        engine = VisionEngine(enabled=False, take_photo=photo, auto_capture_enabled=enabled)
        target = {"class_name": "Chat", "center_radius": 5}
        with patch("builtins.print"):
            for now in (0, .1):
                engine._update_capture(target, DEFAULT_SETTINGS, now)
            photo.assert_not_called()
            enabled.return_value = True
            for now in (.2, .3):
                engine._update_capture(target, DEFAULT_SETTINGS, now)
            engine._update_capture(None, DEFAULT_SETTINGS, .4)
            engine._update_capture(None, DEFAULT_SETTINGS, .5)
            self.assertEqual(photo.call_count, 2)
            self.assertTrue(engine.holding_for_capture())
            self.assertEqual(engine._photos_taken, 0)
            completion.set_result(True)
            engine._update_capture(None, DEFAULT_SETTINGS, .6)
            self.assertFalse(engine.holding_for_capture())
            self.assertEqual(engine._photos_taken, 1)
            self.assertEqual(engine._capture_snapshot(DEFAULT_SETTINGS)["next_radius"], 3)

    def test_un_declenchement_incomplet_ne_consomme_pas_de_palier(self):
        completion = Future()
        photo = Mock(return_value=completion)
        engine = VisionEngine(take_photo=photo)
        target = {"class_name": "Chat", "center_radius": 9}
        with patch("builtins.print"):
            engine._update_capture(target, DEFAULT_SETTINGS, 0)
            completion.set_result(False)
            engine._update_capture(target, DEFAULT_SETTINGS, .4)
        self.assertEqual(engine._photos_taken, 0)
        self.assertEqual(engine._capture_snapshot(DEFAULT_SETTINGS)["next_radius"], 10)
        self.assertFalse(engine.holding_for_capture())

    def test_declenchement_utilise_le_centre_de_la_detection_courante(self):
        engine = VisionEngine()
        engine._target_center = (130, 50)
        engine._target_class = 15
        detection = (95, 45, 105, 55, 100, .9, 15)
        _, center, _, target = engine._select([detection], 200, 100, DEFAULT_SETTINGS)
        self.assertEqual(center, (100, 50))
        self.assertEqual(target["center_radius"], 0)
        self.assertGreater(target["center_x"], 100)

    def test_rayon_circulaire_independant_du_ratio_et_bornes(self):
        engine = VisionEngine()
        for x, y, radius in ((100, 50, 0), (150, 50, 100), (100, 0, 100), (130, 10, 100)):
            with self.subTest(x=x, y=y):
                engine._target_center = None
                detection = (x - 5, y - 5, x + 5, y + 5, 100, .9, 15)
                target = engine._select([detection], 200, 100, DEFAULT_SETTINGS)[3]
                self.assertEqual(target["center_radius"], radius)

    def test_performance_coupe_le_flux_et_la_publication(self):
        engine = VisionEngine()
        engine.jpeg = b"old frame"
        engine.set_performance_mode(True)
        self.assertEqual(engine.wait_jpeg(-1), (None, 0))
        cv2 = Mock()
        engine._publish_annotated(cv2, FakeFrame(), [], None, None, DEFAULT_SETTINGS)
        engine._publish_status_frame(cv2, None, "Erreur caméra")
        cv2.assert_not_called()
        self.assertEqual(cv2.mock_calls, [])
        engine.set_performance_mode(False)
        self.assertTrue(engine.video_enabled)

    def test_masquer_les_annotations_preserve_le_suivi_et_la_photo(self):
        completion = Future()
        photo = Mock(return_value=completion)
        engine = VisionEngine(take_photo=photo)
        person = (90, 40, 110, 60, 400, .9, 0)
        animal = (0, 0, 20, 20, 400, .6, 15)
        selected = engine._select([person, animal], 200, 100, DEFAULT_SETTINGS)
        self.assertEqual(selected[3]["class_id"], 0)
        with patch("builtins.print"):
            engine._update_capture(selected[3], DEFAULT_SETTINGS, 0)
            engine._update_capture(selected[3], DEFAULT_SETTINGS, .1)
        engine.update_settings({**engine.settings, "show_photo_circle": False, "show_person_box": False})
        self.assertTrue(engine.holding_for_capture())
        self.assertFalse(completion.done())
        cv2 = Mock()
        cv2.imencode.return_value = (False, None)
        engine._publish_annotated(cv2, FakeFrame(), [person, animal], person, None, engine.settings)
        cv2.circle.assert_not_called()
        self.assertEqual(cv2.rectangle.call_count, 1)
        self.assertEqual(cv2.rectangle.call_args.args[1:3], ((0, 0), (20, 20)))

    def test_les_trois_cercles_ont_des_couleurs_et_rayons_distincts(self):
        engine = VisionEngine()
        cv2 = Mock()
        cv2.imencode.return_value = (False, None)
        settings = {**DEFAULT_SETTINGS, "photo_radius": 100, "photo_radius_middle": 30, "photo_radius_inner": 0}
        frame = FakeFrame()
        engine._publish_annotated(cv2, frame, [], None, None, settings)
        self.assertEqual(cv2.circle.call_args_list, [
            call(frame, (100, 50), 50, (245, 184, 110), 1),
            call(frame, (100, 50), 15, (91, 190, 248), 1),
            call(frame, (100, 50), 0, (158, 222, 125), 1),
        ])

    def test_reglages_sur_disque_et_anciens_fichiers(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "settings.json"
            settings = SettingsFile(path)
            settings.save("vision", {"photo_count": 5, "photo_radius": 2})
            loaded = SettingsFile(path).load("vision", DEFAULT_SETTINGS, validate_settings, optional=PHOTO_RADII[1:])
            self.assertEqual(loaded["photo_count"], 3)
            self.assertEqual([loaded[key] for key in PHOTO_RADII], [2, 1, 0])
            engine = VisionEngine(settings=loaded)
            engine.set_performance_mode(True, persist=lambda values: settings.save("vision", values))
            engine.update_settings({**engine.settings, "photo_radius": 70, "photo_radius_middle": 25,
                                    "photo_radius_inner": 7},
                                   persist=lambda values: settings.save("vision", values))
            loaded = SettingsFile(path).load("vision", DEFAULT_SETTINGS, validate_settings)
            self.assertTrue(loaded["performance_mode"])
            self.assertEqual([loaded[key] for key in PHOTO_RADII], [70, 25, 7])
