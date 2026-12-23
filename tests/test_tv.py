import tempfile
import time
import unittest

from tuner import tv as tvmod
from tuner.fake_tv import FakeClient, PyLGTVCmdError, fake_tv
from tuner.tv import NotPaired, Offline, describe, input_key


class TVTest(unittest.TestCase):
    def setUp(self):
        self.tv = fake_tv()
        self.addCleanup(self.tv.close)

    def test_state_has_everything_over_one_connection(self):
        s = self.tv.state()
        self.tv.state()
        self.assertTrue(s["online"])
        self.assertEqual(s["picture"]["pictureMode"], "filmMaker")
        self.assertEqual(s["picture"]["truMotionMode"], "cinemaClear")
        self.assertEqual(s["now"]["input"], {"port": 3, "name": "Streaming Box"})
        self.assertEqual(s["now"]["arcDevice"], "Sound Bar")
        self.assertEqual(self.tv.fake.connects, 1)

    def test_off_and_standby_are_offline(self):
        self.tv.fake.power = "Active Standby"
        self.assertEqual(self.tv.state(), {"online": False})
        self.tv.fake.on = False
        self.tv.run(self.tv._drop())
        self.assertEqual(self.tv.state(), {"online": False})
        with self.assertRaises(Offline):
            self.tv.set_picture({"contrast": "85"})

    def test_screen_off_is_still_online(self):
        self.tv.screen(False)
        self.assertEqual(self.tv.state()["power"], "Screen Off")

    def test_dropped_connection_is_opened_again(self):
        self.tv.state()
        self.tv.fake.fail_next = True
        self.assertTrue(self.tv.state()["online"])
        self.assertEqual(self.tv.fake.connects, 2)

    def test_turning_on_does_not_wait_for_a_stuck_read(self):
        import threading
        self.tv.fake.hang = True
        old, tvmod.REQUEST_TIMEOUT = tvmod.REQUEST_TIMEOUT, 0.5
        self.addCleanup(setattr, tvmod, "REQUEST_TIMEOUT", old)
        reader = threading.Thread(target=self.tv.state)
        reader.start()
        start = time.monotonic()
        self.tv.turn_on()
        self.assertLess(time.monotonic() - start, 0.2)
        reader.join()

    def test_a_silent_tv_is_offline(self):
        self.tv.fake.hang = True
        old, tvmod.REQUEST_TIMEOUT = tvmod.REQUEST_TIMEOUT, 0.1
        self.addCleanup(setattr, tvmod, "REQUEST_TIMEOUT", old)
        self.assertEqual(self.tv.state(), {"online": False})

    def test_a_model_without_some_settings_still_shows_the_rest(self):
        self.tv.fake.refused = {"truMotionMode", "peakBrightness"}
        picture = self.tv.state()["picture"]
        self.assertNotIn("truMotionMode", picture)
        self.assertEqual(picture["contrast"], "85")

    def test_not_paired(self):
        self.tv.fake.paired = False
        with self.assertRaises(NotPaired):
            self.tv.state()

    def test_trumotion_is_tied_to_the_current_app(self):
        self.tv.set_picture({"truMotionMode": "off", "sharpness": "0"})
        picture = self.tv.picture()
        self.assertEqual((picture["truMotionMode"], picture["sharpness"]), ("off", "0"))

    def test_standby_is_off_not_an_error(self):
        self.tv.fake.busy = 1
        self.assertEqual(self.tv.state(), {"online": False})
        self.assertTrue(self.tv.state()["online"])

    def test_about_without_permission_to_read_the_model(self):
        self.assertEqual(self.tv.about(), {"model": "DEMO", "modelName": None, "board": "HE_DTV_W22O_AFABATAA",
                                           "firmware": "0.0"})

    def test_about_without_permission_to_read_the_firmware(self):
        async def refused(): raise PyLGTVCmdError("401 insufficient permissions")
        async def system(): return {"modelName": "OLED65G39LA"}
        self.tv.fake.get_software_info, self.tv.fake.get_system_info = refused, system
        self.assertEqual(self.tv.about(), {"model": "OLED65G39LA", "modelName": "OLED65G39LA", "board": None,
                                           "firmware": None})

    def test_about_does_not_hide_another_error(self):
        async def failed(): raise PyLGTVCmdError("500 Application error")
        self.tv.fake.get_software_info = failed
        with self.assertRaises(PyLGTVCmdError):
            self.tv.about()

    def pair(self, refuses, key=None):
        """Pairs the library's client with a pretend TV; returns the manifests it sent and those of the next start."""
        class PyLGTVPairException(Exception):
            pass
        sent = []

        async def go(path):
            client = await tvmod.real_client("192.0.2.1", path)
            client.client_key = key

            async def connect():
                sent.append(client.registration_msg()["payload"]["manifest"])
                if refuses(sent[-1]):
                    raise PyLGTVPairException("Unable to pair")
                client.client_key = "key"
            client.connect = connect
            try:
                await tvmod.connect_new(client, "192.0.2.1")
            except PyLGTVPairException:
                pass
            return (await tvmod.real_client("192.0.2.1", path)).manifest
        with tempfile.TemporaryDirectory() as folder:
            return sent, self.tv.run(go(folder + "/keys.sqlite"))

    def test_pairing_keeps_the_signature_where_the_tv_takes_it(self):
        sent, later = self.pair(lambda manifest: False)
        self.assertEqual(["signed" in m for m in sent], [True])
        self.assertIn("signed", later)

    def test_pairing_without_the_signature_after_a_refusal(self):
        from bscpylgtv.manifest import MANIFEST
        sent, later = self.pair(lambda manifest: "signed" in manifest)
        self.assertEqual(["signed" in m for m in sent], [True, False])
        self.assertFalse({"signed", "signatures"} & set(sent[1]))
        self.assertEqual(set(sent[1]["permissions"]), {*MANIFEST["permissions"], *MANIFEST["signed"]["permissions"]})
        self.assertEqual(later, sent[1])
        self.assertIn("signed", MANIFEST)  # the library's own copy stays as it was

    def test_a_declined_request_leaves_no_mark(self):
        sent, later = self.pair(lambda manifest: True)
        self.assertEqual(len(sent), 2)
        self.assertIn("signed", later)

    def test_a_paired_tv_is_never_asked_without_the_signature(self):
        sent, later = self.pair(lambda manifest: True, key="key")
        self.assertEqual(["signed" in m for m in sent], [True])

    def test_turn_off(self):
        self.tv.turn_off()
        self.assertEqual(self.tv.state(), {"online": False})
        self.tv.turn_on()
        self.assertTrue(self.tv.state()["online"])


class PureTest(unittest.TestCase):
    def test_input_key(self):
        self.assertEqual(input_key("com.webos.app.hdmi1"), "hdmi1")
        self.assertEqual(input_key("netflix"), "netflix")
        self.assertEqual(input_key(None), "unknown")

    def test_describe_without_inputs(self):
        self.assertIsNone(describe("netflix", "tv_speaker", [])["input"])

    def test_wake_needs_a_mac(self):
        with self.assertRaises(ValueError):
            tvmod.wake(None)
