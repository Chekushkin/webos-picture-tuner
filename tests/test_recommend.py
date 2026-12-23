import json
import unittest

from tuner import recommend, schema

FILM = {"filmMaker", "expert1", "expert2", "hdrFilmMaker", "hdrCinema", "dolbyHdrCinema", "dolbyHdrCinemaBright"}


class ProfilesTest(unittest.TestCase):
    """The file itself: profiles/lg-oled.json."""
    @classmethod
    def setUpClass(cls):
        cls.all = recommend.load_profiles()

    def test_every_model_since_2019(self):
        self.assertEqual({p["year"] for p in self.all.values()}, set(range(2019, 2027)))
        for year in range(2019, 2027):
            self.assertTrue(any(k.startswith("C") for k, p in self.all.items() if p["year"] == year), year)

    def test_modes_exist_and_motion_smoothing_is_off_everywhere(self):
        known = set(sum(schema.PICTURE_MODES.values(), []))
        for key, p in self.all.items():
            with self.subTest(key):
                self.assertLessEqual(set(p["modes"]), known)
                self.assertFalse(set(p["modes"]) & set(p["without"]))
                self.assertLessEqual(FILM - set(p["without"]), set(p["modes"]))
                self.assertEqual({v["truMotionMode"] for v in p["modes"].values()}, {"off"})
                self.assertTrue(p["sources"])

    def test_advice_is_a_value_the_model_has(self):
        for key, p in self.all.items():
            picture, _ = schema.for_model(p)
            for mode, values in p["modes"].items():
                for k, v in values.items():
                    if picture[k][0] == "enum":
                        self.assertIn(v, picture[k][1], (key, mode, k))

    def test_options_are_known(self):
        for p in self.all.values():
            for k, options in p["options"].items():
                self.assertLessEqual(set(options), set(schema.PICTURE[k][1]))

    def test_sdr_brightness_is_left_to_the_room(self):
        for p in self.all.values():
            for mode in schema.PICTURE_MODES["sdr"]:
                self.assertNotIn("backlight", p["modes"].get(mode, {}))

    def test_vivid_keeps_its_colors(self):
        self.assertEqual(set(self.all["C2"]["modes"]["vivid"]), {
            "truMotionMode", "noiseReduction", "mpegNoiseReduction", "smoothGradation", "superResolution"})
        self.assertEqual(self.all["C9"]["modes"]["vivid"], {"truMotionMode": "off"})

    def test_values_from_the_guides(self):
        def value(model, mode, key): return self.all[model]["modes"][mode].get(key)
        for model, mode, key, expected in [
            ("C2", "filmMaker", "gamma", "high2"), ("C2", "expert1", "gamma", "medium"),
            ("C2", "hdrGame", "hdrDynamicToneMapping", "HGIG"), ("C2", "dolbyHdrCinema", "backlight", 100),
            ("C2", "expert1", "peakBrightness", "off"), ("B2", "filmMaker", "gamma", "high1"),
            ("C4", "filmMaker", "peakBrightness", "off"), ("C4", "expert1", "peakBrightness", "high"),
            ("G4", "filmMaker", "peakBrightness", "high"), ("C4", "filmMaker", "colorTemperature", "-50"),
            ("C5", "filmMaker", "colorTemperature", "-40"), ("C5", "filmMaker", "contrast", "85"),
            ("G6", "filmMaker", "contrast", "95"), ("G6", "expert1", "peakBrightness", "off"),
            ("B4", "filmMaker", "sharpness", None), ("B6", "filmMaker", "contrast", None),
            ("CX", "hdrGame", "hdrDynamicToneMapping", "HGIG"), ("CX", "filmMaker", "contrast", None),
            ("C1", "expert2", "contrast", "85"),
        ]:
            self.assertEqual(value(model, mode, key), expected, (model, mode, key))

    def test_the_first_guide_named_is_the_model_s_own(self):
        self.assertIn("LG G3", self.all["G3"]["sources"][0]["name"])
        self.assertIn("LG C3", self.all["G3"]["sources"][1]["name"])

    def test_no_unused_source_or_block(self):
        text = recommend.PROFILES.read_text(encoding="utf-8")
        raw = json.loads(text)
        for name in [*raw["sources"], *raw["blocks"]]:
            self.assertGreater(text.count(f'"{name}"'), 1, name)


class IdentifyTest(unittest.TestCase):
    def test_what_the_tv_says(self):
        profiles = recommend.load_profiles()
        for name, board, expected in [
            ("OLED65C24LA", "HE_DTV_W22O_AFABATAA", ("C2", True)),
            ("OLED55CXPUA", None, ("CX", True)),
            ("OLED42LX3Q6LA", None, ("Flex", True)),
            ("OLED65C6P", "HE_DTV_W16O_AFABABAA", (None, False)),   # a C6 of 2016
            ("OLED65C6P", None, ("C6", False)),                      # of 2016 or 2026
            ("OLED65C6PUA", "HE_DTV_W26G_AFABATAA", ("C6", True)),
            (None, "HE_DTV_W22O_AFABATAA", ("C2", False)),
            (None, "HE_DTV_W24G_AFABATAA", ("C4", False)),
            (None, "HE_DTV_W24O_AFABATAA", ("G4", False)),
            (None, "HE_DTV_W22H_AFADATAA", (None, False)),          # LCD TVs have it too
            (None, "HE_DTV_W18O_AFABABAA", (None, False)),
            ("65QNED90", "HE_DTV_W22O_AFABATAA", ("C2", False)),
            (None, None, (None, False)),
        ]:
            with self.subTest(name=name, board=board):
                self.assertEqual(recommend.identify(profiles, {"modelName": name, "board": board}), expected)


class DifferencesTest(unittest.TestCase):
    def setUp(self):
        self.profile = recommend.load_profiles()["C2"]

    def test_numbers_and_text_are_equal(self):
        picture = {"pictureMode": "dolbyHdrCinema", **self.profile["modes"]["dolbyHdrCinema"]}
        picture.update(backlight="100", contrast=100)
        self.assertEqual(recommend.differences(self.profile, picture), {})

    def test_differences(self):
        picture = {"pictureMode": "filmMaker", "sharpness": "10", "contrast": "85", "backlight": 45}
        self.assertEqual(recommend.differences(self.profile, picture), {"sharpness": "0"})

    def test_no_advice(self):
        self.assertEqual(recommend.differences(self.profile, {"pictureMode": "sports"}), {})
        self.assertEqual(recommend.differences(None, {"pictureMode": "filmMaker", "sharpness": "10"}), {})

    def test_the_other_gamma_2_2(self):
        self.assertEqual(recommend.differences(self.profile, {"pictureMode": "expert1", "gamma": "mediumHavingLevel"}), {})
        self.assertEqual(recommend.differences(self.profile, {"pictureMode": "filmMaker", "gamma": "mediumHavingLevel"}),
                         {"gamma": "high2"})


if __name__ == "__main__":
    unittest.main()
