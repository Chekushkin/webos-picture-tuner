import asyncio
import contextlib
import io
import os
import tempfile
import unittest
from unittest import mock

from tuner import config, setup
from tuner.fake_tv import FakeClient, TryAgainLater, fake_tv
from tuner.tv import real_client


class SetupTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = mock.patch.dict(os.environ, {"TUNER_DATA": tmp.name})
        env.start()
        self.addCleanup(env.stop)
        for name in ("TV_IP", "TV_MAC", "PORT"):
            os.environ.pop(name, None)
        self.client = FakeClient()

    def go(self, *args, every=False, name=None, found=("192.0.2.7",), mac="aa:bb:cc:00:11:22", answers=True):
        async def make(ip, key_file):
            return self.client

        async def reach(ip):
            return answers
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = setup.setup(*args, every=every, name=name, search=lambda: list(found), mac_of=lambda ip: mac, make_client=make, answers=reach)
        return code, out.getvalue()

    def test_waits_for_a_busy_tv(self):
        with mock.patch.object(setup, "BUSY_PAUSE", 0):
            self.client.busy = 2
            self.assertEqual(self.go()[0], 0)
            self.client.busy = 99
            code, text = self.go()
        self.assertEqual(code, 2)
        self.assertIn("standby or busy", text)

    def pair_when_busy_after_the_refusal(self, accepts):
        """The TV refuses the signature, is busy once, and then shows the request. Returns what was sent to it and
        the client of the next start."""
        class PyLGTVPairException(Exception):
            pass
        sent = []

        async def go():
            key_file = config.data_dir() / "keys.sqlite"
            client = await real_client("192.0.2.7", key_file)

            async def connect():
                sent.append("signed" if "signed" in client.manifest else "unsigned")
                if len(sent) == 2:
                    raise TryAgainLater("received 1008 (policy violation) Try Again Later (EWS)")
                if sent[-1] == "signed" or not accepts:
                    raise PyLGTVPairException("Unable to pair")
                client.client_key = "key"
                await client.storage.set_key("192.0.2.7", "key")

            async def make(ip, key_file):
                return client

            async def about(client):
                return {"model": "DEMO"}
            client.connect = connect
            with mock.patch.object(setup, "BUSY_PAUSE", 0), mock.patch.object(setup.TV, "_about", about), \
                    contextlib.redirect_stdout(io.StringIO()):
                try:
                    await setup.pair("192.0.2.7", key_file, make)
                except PyLGTVPairException:
                    pass
            return await real_client("192.0.2.7", key_file)
        return sent, asyncio.run(go())

    def test_busy_between_the_refusal_and_the_request(self):
        sent, later = self.pair_when_busy_after_the_refusal(accepts=True)
        self.assertEqual(sent, ["signed", "unsigned", "unsigned"])
        self.assertTrue(later.is_registered())
        self.assertNotIn("signed", later.manifest)

    def test_declined_after_a_busy_tv_is_not_asked_again(self):
        sent, later = self.pair_when_busy_after_the_refusal(accepts=False)
        self.assertEqual(sent, ["signed", "unsigned", "unsigned"])
        self.assertFalse(later.is_registered())
        self.assertIn("signed", later.manifest)

    def test_finds_pairs_and_saves(self):
        self.client.paired = False

        async def accept():
            self.client.paired = self.client.connected = True
        self.client.connect = accept
        code, text = self.go()
        self.assertEqual(code, 0)
        self.assertIn("ACCEPT", text)
        self.assertEqual(config.load()["tvs"][0]["mac"], "aa:bb:cc:00:11:22")

    def test_none_and_several(self):
        self.assertEqual(self.go(found=())[0], 2)
        code, text = self.go(found=("192.0.2.7", "192.0.2.8"))
        self.assertEqual(code, 2)
        self.assertIn("192.0.2.8", text)

    def test_one_more_and_all(self):
        self.assertEqual(self.go(name="Living room")[0], 0)
        code, text = self.go("192.0.2.8", name="Bedroom", mac="aa:bb:cc:00:11:33")
        self.assertEqual(code, 0)
        self.assertIn("2 TVs: Living room, Bedroom", text)
        self.assertEqual(self.go(found=("192.0.2.8", "192.0.2.9"), every=True, mac=None)[0], 0)
        self.assertEqual([tv["ip"] for tv in config.load()["tvs"]], ["192.0.2.7", "192.0.2.8", "192.0.2.9"])
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual((setup.remove("192.0.2.9"), setup.remove("192.0.2.9")), (0, 2))

    def test_off(self):
        self.assertEqual(self.go("192.0.2.9", answers=False)[0], 2)

    def test_refused_or_ignored_saves_nothing(self):
        async def refuse():
            raise RuntimeError("Unable to pair")

        async def ignore():
            await asyncio.sleep(60)
        self.client.connect = refuse
        self.assertEqual(self.go()[0], 2)
        self.client.connect = ignore
        with mock.patch.object(setup, "PAIR_SECONDS", 0.05):
            self.assertEqual(self.go()[0], 2)
        with self.assertRaises(config.ConfigError):
            config.load()

    def test_without_mac(self):
        code, text = self.go(mac=None)
        self.assertEqual(code, 0)
        self.assertIn("--mac", text)

    def test_mac_tables(self):
        linux = "192.0.2.70  0x1 0x2 aa:bb:cc:00:00:01 * eth0\n192.0.2.7  0x1 0x2 aa:bb:cc:00:00:02 * eth0"
        self.assertEqual(setup.mac_from_table(linux, "192.0.2.7"), "aa:bb:cc:00:00:02")
        self.assertEqual(setup.mac_from_table("? (192.0.2.7) at aa:bb:cc:0:0:2 on en0", "192.0.2.7"), "aa:bb:cc:00:00:02")
        self.assertIsNone(setup.mac_from_table("192.0.2.7 0x1 0x0 00:00:00:00:00:00 * eth0", "192.0.2.7"))

    def test_check(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            one = {"ip": "192.0.2.1", "mac": None, "name": "Bedroom"}
            self.assertEqual(setup.check([(one, fake_tv())]), 0)
            client = FakeClient()
            client.on = False
            self.assertEqual(setup.check([(one, fake_tv()), (one, fake_tv(client))]), 1)
        self.assertIn("DEMO", out.getvalue())


class FindTest(unittest.TestCase):
    def test_scan_keeps_only_lg_tvs(self):
        asked = []

        async def answers(ip):
            asked.append(ip)
            return ip in ("192.0.2.7", "192.0.2.9")

        async def lg(ip):
            return ip == "192.0.2.9"
        self.assertEqual(asyncio.run(setup.scan("192.0.2.50", answers, lg)), ["192.0.2.9"])
        self.assertEqual(len(asked), 253)
        self.assertNotIn("192.0.2.50", asked)

    def test_another_program_on_the_port_is_not_a_tv(self):
        async def run():
            server = await asyncio.start_server(lambda r, w: w.close(), "127.0.0.1", 0)
            async with server:
                return await setup.is_lg("127.0.0.1", server.sockets[0].getsockname()[1])
        self.assertFalse(asyncio.run(run()))

    def test_scans_only_when_the_quick_search_finds_nothing(self):
        async def scan(address):
            return ["192.0.2.9"]
        with mock.patch.object(setup, "scan", scan), mock.patch.object(setup, "own_address", lambda: "192.0.2.50"):
            with mock.patch.object(setup, "discover", lambda: ["192.0.2.7"]):
                self.assertEqual(setup.find(), ["192.0.2.7"])
            with mock.patch.object(setup, "discover", lambda: []):
                self.assertEqual(setup.find(), ["192.0.2.9"])
            with mock.patch.object(setup, "discover", lambda: []), mock.patch.object(setup, "own_address", lambda: None):
                self.assertEqual(setup.find(), [])
