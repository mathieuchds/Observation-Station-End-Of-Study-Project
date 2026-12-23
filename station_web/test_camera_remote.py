"""Essais des contacts de télécommande sans appareil photo."""

from unittest import TestCase
from unittest.mock import Mock, call, patch

from .camera_remote import CameraRemote


class CameraRemoteTest(TestCase):
    def test_delai_focus_configurable_et_focus_maintenu_pendant_le_declenchement(self):
        with CameraRemote(simulated=True) as remote, \
             patch.object(remote._stop, "wait", return_value=False) as wait, \
             patch.object(remote, "_set_outputs") as outputs:
            persist = Mock()
            remote.update_settings({"focus_lead_ms": 850}, persist=persist)
            self.assertTrue(remote.take_photo().result(timeout=1))
            persist.assert_called_once_with({"focus_lead_ms": 850})
            self.assertEqual(wait.call_args_list, [call(.85), call(.3)])
            self.assertEqual(outputs.call_args_list, [
                call(focus=True, shutter=False), call(focus=True, shutter=True), call(),
            ])

    def test_focus_et_photo_liberent_les_contacts(self):
        with CameraRemote(simulated=True) as remote, \
             patch.object(remote._stop, "wait", return_value=False) as wait, \
             patch.object(remote, "_wait_manual", return_value=False), \
             patch.object(remote, "_set_outputs") as outputs:
            self.assertTrue(remote.manual(photo=False))
            remote._worker.join(1)
            self.assertEqual(outputs.call_args_list, [call(focus=True, shutter=False), call()])
            outputs.reset_mock()
            completion = remote.take_photo()
            self.assertTrue(completion.result(timeout=1))
            self.assertEqual(wait.call_args_list, [call(.05), call(.3)])
            self.assertEqual(outputs.call_args_list, [call(focus=True, shutter=False),
                                                      call(focus=True, shutter=True), call()])
            self.assertFalse(remote.snapshot["busy"])

    def test_annulation_avant_obturateur_libere_le_focus(self):
        with CameraRemote(simulated=True) as remote, \
             patch.object(remote._stop, "wait", return_value=False), \
             patch.object(remote, "_set_outputs") as outputs:
            allowed = iter((True, True, False))
            completion = remote.take_photo(lambda: next(allowed))
            self.assertFalse(completion.result(timeout=1))
            self.assertEqual(outputs.call_args_list, [call(focus=True, shutter=False), call()])
            self.assertIn("annulée", remote.snapshot["status"])

    def test_erreur_obturateur_libere_les_contacts(self):
        with CameraRemote(simulated=True) as remote, \
             patch.object(remote._stop, "wait", return_value=False), \
             patch.object(remote, "_set_outputs", side_effect=[None, OSError("GPIO"), None]) as outputs:
            completion = remote.take_photo()
            self.assertFalse(completion.result(timeout=1))
            self.assertEqual(outputs.call_args_list[-1], call())
            self.assertFalse(remote.snapshot["available"])

    def test_clic_bref_maintient_le_signal_pendant_la_duree_minimale(self):
        with CameraRemote(simulated=True) as remote, \
             patch("station_web.camera_remote.MANUAL_SECONDS", .12):
            self.assertTrue(remote.manual(photo=False, token="clic"))
            self.assertTrue(remote.update_hold("clic", release=True))
            remote._worker.join(.03)
            self.assertTrue(remote.snapshot["busy"])
            remote._worker.join(1)
            self.assertFalse(remote.snapshot["busy"])

    def test_maintien_depasse_la_duree_minimale_et_sarrete_au_relachement(self):
        with CameraRemote(simulated=True) as remote, \
             patch("station_web.camera_remote.MANUAL_SECONDS", .05):
            self.assertTrue(remote.manual(photo=False, token="appui"))
            remote._worker.join(.1)
            self.assertTrue(remote.snapshot["busy"])
            self.assertFalse(remote.update_hold("autre", release=True))
            self.assertTrue(remote.update_hold("appui", release=True))
            remote._worker.join(.5)
            self.assertFalse(remote.snapshot["busy"])

    def test_maintien_expire_sans_renouvellement(self):
        with CameraRemote(simulated=True) as remote, \
             patch("station_web.camera_remote.MANUAL_SECONDS", .05), \
             patch("station_web.camera_remote.HOLD_TIMEOUT", .15):
            self.assertTrue(remote.manual(photo=False, token="perdu"))
            remote._worker.join(.5)
            self.assertFalse(remote.snapshot["busy"])
            self.assertFalse(remote.update_hold("perdu"))
