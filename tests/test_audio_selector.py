import unittest
from pathlib import Path

QS = Path(__file__).resolve().parents[1] / "config" / "quickshell"
AUDIO = QS / "Core" / "Services" / "AudioService.qml"
QUICK = QS / "Modules" / "ControlCenter" / "Widgets" / "QuickSettings"
LIST = QUICK / "Components" / "AudioDeviceList.qml"
SETTINGS = QUICK / "QuickSettings.qml"


class AudioSelectorTests(unittest.TestCase):
    def test_service_exposes_devices_and_setters(self):
        text = AUDIO.read_text(encoding="utf-8")
        for name in ("sinks", "sources", "setDefaultSink", "setDefaultSource"):
            self.assertIn(name, text)
        self.assertIn("preferredDefaultAudioSink", text)
        self.assertIn("preferredDefaultAudioSource", text)

    def test_component_exists(self):
        self.assertTrue(LIST.is_file())

    def test_quick_settings_uses_list(self):
        text = SETTINGS.read_text(encoding="utf-8")
        self.assertEqual(text.count("AudioDeviceList {"), 2)
        self.assertIn("outputListOpen", text)
        self.assertIn("inputListOpen", text)

    def test_icons_exist(self):
        assets = QS / "assets"
        for icon in ("chevron-down", "bluetooth", "monitor", "volume", "microphone"):
            self.assertTrue((assets / (icon + ".svg")).is_file(), icon)


if __name__ == "__main__":
    unittest.main()
