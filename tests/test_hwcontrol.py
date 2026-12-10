"""Tests for the hwcontrol helper's pure parsing/merging functions."""

import importlib.util
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
HELPER = REPO_ROOT / "config/quickshell/Scripts/system/hwcontrol.py"

spec = importlib.util.spec_from_file_location("hwcontrol", HELPER)
hwcontrol = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hwcontrol)


OPENRGB_SAMPLE = """\
0: ASRock Polychrome
  Type:           Motherboard
  Modes:          static [rainbow] "Wave Effect" direct
  Zones:          "ARGB Header" "RGB Header"
  LEDs:           LED1 LED2

1: Corsair Vengeance RGB
  Type:           RAM
  Modes:          DJ [static]
"""

# Real `openrgb --list-detailed` output on this machine (ENE DRAM):
# multi-word names are single-quoted, the active one bracketed.
ENE_SAMPLE = """\
0: ENE DRAM
  Type:           DRAM
  Modes:          Direct Off Static Breathing Flashing 'Spectrum Cycle' [Rainbow] 'Chase Fade' Chase 'Random Flicker'
  Zones:          DRAM
  LEDs:           'DRAM LED 1' 'DRAM LED 2'
"""


class ParseOpenRgbListTest(unittest.TestCase):
    def test_parses_devices_modes_and_active_mode(self):
        devices = hwcontrol.parse_openrgb_list(OPENRGB_SAMPLE)
        self.assertEqual(len(devices), 2)
        board = devices[0]
        self.assertEqual(board["index"], 0)
        self.assertEqual(board["name"], "ASRock Polychrome")
        self.assertEqual(board["type"], "Motherboard")
        self.assertEqual(
            board["modes"], ["static", "rainbow", "Wave Effect", "direct"]
        )
        self.assertEqual(board["active_mode"], "rainbow")
        self.assertEqual(board["zones"], ["ARGB Header", "RGB Header"])
        self.assertEqual(devices[1]["active_mode"], "static")

    def test_parses_single_quoted_multiword_modes(self):
        # Regression: 'Spectrum Cycle' was split into "'Spectrum" and
        # "Cycle'", so those modes could never be applied from the panel.
        devices = hwcontrol.parse_openrgb_list(ENE_SAMPLE)
        self.assertEqual(len(devices), 1)
        self.assertEqual(
            devices[0]["modes"],
            [
                "Direct",
                "Off",
                "Static",
                "Breathing",
                "Flashing",
                "Spectrum Cycle",
                "Rainbow",
                "Chase Fade",
                "Chase",
                "Random Flicker",
            ],
        )
        self.assertEqual(devices[0]["active_mode"], "Rainbow")
        self.assertEqual(devices[0]["zones"], ["DRAM"])

    def test_empty_output(self):
        self.assertEqual(hwcontrol.parse_openrgb_list(""), [])
        self.assertEqual(hwcontrol.parse_openrgb_list(None), [])


class MergeFanStatusTest(unittest.TestCase):
    def test_merges_devices_status_and_settings(self):
        devices = [
            {
                "uid": "u1",
                "name": "NCT6687",
                "info": {
                    "channels": {
                        "fan1": {
                            "label": "CPU Fan",
                            "speed_options": {"fixed_enabled": True},
                        },
                        "temp1": {"label": "CPU", "speed_options": None},
                        "fan2": {
                            "label": None,
                            "speed_options": {"fixed_enabled": False},
                        },
                    }
                },
            }
        ]
        statuses = [
            {
                "uid": "u1",
                "status_history": [
                    {"channels": [{"name": "fan1", "rpm": 900, "duty": 30.0}]},
                    {"channels": [{"name": "fan1", "rpm": 1200, "duty": 45.0}]},
                ],
            }
        ]
        settings = {"u1": [{"channel_name": "fan1", "speed_fixed": 60}]}
        fans = hwcontrol.merge_fan_status(devices, statuses, settings)
        self.assertEqual([fan["channel"] for fan in fans], ["fan1", "fan2"])
        fan = fans[0]
        self.assertEqual(fan["mode"], "manual")
        self.assertEqual(fan["speed_fixed"], 60)
        self.assertEqual(fan["rpm"], 1200)
        self.assertEqual(fan["duty"], 45.0)
        self.assertTrue(fan["controllable"])
        self.assertEqual(fans[1]["mode"], "default")
        self.assertEqual(fans[1]["label"], "fan2")
        self.assertFalse(fans[1]["controllable"])

    def test_tolerates_missing_pieces(self):
        self.assertEqual(hwcontrol.merge_fan_status(None, None, {}), [])


class ValidColorTest(unittest.TestCase):
    def test_accepts_six_hex_digits(self):
        self.assertTrue(hwcontrol.valid_color("FF00aa"))
        self.assertTrue(hwcontrol.valid_color("000000"))

    def test_rejects_anything_else(self):
        self.assertFalse(hwcontrol.valid_color("#FF0000"))
        self.assertFalse(hwcontrol.valid_color("FFF"))
        self.assertFalse(hwcontrol.valid_color("GGGGGG"))
        self.assertFalse(hwcontrol.valid_color(""))


if __name__ == "__main__":
    unittest.main()
