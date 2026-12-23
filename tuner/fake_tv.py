"""A pretend TV for `--demo` and the tests. It keeps values per input and mode, like the real one."""
import asyncio
import copy

from .tv import GET_SETTINGS, TV

FACTORY = {
    "backlight": 80, "contrast": "85", "brightness": "50", "color": "55", "tint": "0", "sharpness": "10",
    "colorTemperature": "0", "gamma": "medium", "colorGamut": "auto", "dynamicContrast": "medium",
    "dynamicColor": "off", "peakBrightness": "off", "hdrDynamicToneMapping": "on", "truMotionMode": "cinemaClear",
    "realCinema": "on", "noiseReduction": "low", "mpegNoiseReduction": "low", "smoothGradation": "low",
    "superResolution": "low", "motionEyeCare": "off", "energySaving": "min",
}
INPUTS = [
    {"id": "HDMI_1", "label": "Game Console", "port": 1, "appId": "com.webos.app.hdmi1",
     "subList": [{"id": "SIMPLINK", "osdName": "Game Console"}]},
    {"id": "HDMI_2", "label": "Sound Bar", "port": 2, "appId": "com.webos.app.hdmi2",
     "subList": [{"id": "SIMPLINK", "osdName": "Sound Bar"}, {"id": "URCU", "connectedInput": "ARC"}]},
    {"id": "HDMI_3", "label": "Streaming Box", "port": 3, "appId": "com.webos.app.hdmi3",
     "subList": [{"id": "SIMPLINK", "osdName": "Streaming Box"}]},
]


class PyLGTVCmdError(Exception):
    """Named as the library's error: TV tells them apart by name, so it need not import the library."""


class TryAgainLater(Exception):
    """As the websockets library reports a connection the TV closed."""
    __module__ = "websockets.exceptions"


class FakeClient:
    def __init__(self, mode="filmMaker", app="com.webos.app.hdmi3", board="HE_DTV_W22O_AFABATAA"):
        self.on, self.power, self.connected, self.paired = True, "Active", False, True
        self.mode, self.current, self.sound = mode, app, "standard"
        self.values = {}
        self.refused = set()        # keys this "model" lacks
        self.ignored = set()        # keys the TV accepts but does not change
        self.hang = self.fail_next = False
        self.connects = self.busy = 0  # busy: how many times to close the connection at once, as in standby
        self.board = board
        self.manifest = {"signed": {}}

    def slot(self):
        return self.values.setdefault((self.current, self.mode), copy.copy(FACTORY))

    async def _step(self):
        if self.hang:
            await asyncio.sleep(3600)
        if self.fail_next:
            self.fail_next = self.connected = False
            raise ConnectionResetError("dropped")
        await asyncio.sleep(0)

    def is_registered(self): return self.paired
    def is_connected(self): return self.connected

    async def connect(self):
        self.connects += 1
        if self.busy:
            self.busy -= 1
            raise TryAgainLater("received 1008 (policy violation) Try Again Later (EWS)")
        self.connected = True

    async def disconnect(self): self.connected = False

    async def get_power_state(self):
        await self._step()
        return {"state": self.power}

    async def get_system_settings(self, category, keys):
        await self._step()
        if category == "sound":
            return {"settings": {"soundMode": self.sound}}
        if (self.refused | {"truMotionMode"}) & set(keys):  # TruMotion: only through request(), as on an LG C2
            raise PyLGTVCmdError("Some keys are not allowed")
        known = {**self.slot(), "pictureMode": self.mode}
        return {"settings": {k: known[k] for k in keys}}

    async def request(self, uri, payload):
        await self._step()
        keys = payload["keys"]
        if uri != GET_SETTINGS or not payload.get("current_app") or self.refused & set(keys):
            raise PyLGTVCmdError("There is no matched result from DB")
        return {"settings": {k: self.slot()[k] for k in keys}}

    async def get_picture_settings(self, keys):
        return (await self.get_system_settings("picture", keys))["settings"]

    async def get_current_app(self): return self.current
    async def get_sound_output(self): return "external_arc"
    async def get_inputs(self): return INPUTS
    async def get_system_info(self): raise PyLGTVCmdError("401 insufficient permissions")
    async def get_software_info(self):
        return {"product_name": "DEMO", "model_name": self.board, "major_ver": "0", "minor_ver": "0"}

    async def set_settings(self, category, settings, current_app=None):
        await self._step()
        if category == "sound":
            if "soundMode" not in self.ignored:
                self.sound = settings["soundMode"]
            return
        settings = dict(settings)
        self.mode = settings.pop("pictureMode", self.mode)
        taken = {k: v for k, v in settings.items() if k not in self.ignored
                 and (k != "truMotionMode" or current_app)}
        if taken:
            self.slot().update(taken)

    async def power_off(self): self.on = self.connected = False
    async def turn_screen_off(self): self.power = "Screen Off"
    async def turn_screen_on(self): self.power = "Active"


def fake_tv(client=None):
    """A TV object that talks to a FakeClient; the client is at .fake."""
    client = client or FakeClient()

    async def make(ip, key_file):
        return client

    async def reachable(ip):
        return client.on

    def wake(mac):
        client.on, client.power = True, "Active"

    tv = TV("192.0.2.1", "00:00:00:00:00:01", None, make_client=make, reachable=reachable, wake=wake)
    tv.fake = client
    return tv
