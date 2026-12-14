import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from usbshare import devices  # noqa: E402


class DeviceTypeTests(unittest.TestCase):
    def test_classify(self):
        c = devices.classify
        self.assertIs(c("0403:6001", "Delphi : DS150E VCI"), devices.DIAG)
        self.assertIs(c("", "Ross-Tech HEX-V2"), devices.DIAG)
        self.assertIs(c("0403:cc4d", "Device"), devices.DIAG)
        self.assertIs(c("0403:6001", "FT232R USB UART"), devices.SERIAL)
        self.assertIs(c("1a86:7523", "Périphérique USB"), devices.SERIAL)
        self.assertIs(c("0781:5581", "USB Mass Storage Device"), devices.STORAGE)
        self.assertIs(c("04f9:0068", "Brother HL-L2350DW"), devices.PRINTER)
        self.assertIs(c("04f2:b604", "Integrated Camera"), devices.CAMERA)
        self.assertTrue(devices.CAMERA.realtime)
        self.assertIs(c("0529:0001", "HASP HL"), devices.LICENSE)
        self.assertIs(c("2341:0043", "Arduino Uno"), devices.MCU)
        self.assertIs(c("1234:5678", "Canvas device"), devices.OTHER)   # « vas » ne doit pas matcher
        self.assertIs(c("1234:5678", "Fingerprint sensor"), devices.HID)


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        os.environ["APPDATA"] = self.tmp
        os.environ["XDG_CONFIG_HOME"] = self.tmp

    def test_alias_and_auto_share(self):
        from usbshare.config import Config
        cfg = Config()
        cfg.set_alias("0403:6001", "1-2", "Valise atelier")
        self.assertTrue(cfg.toggle_auto_share("0403:6001"))
        cfg2 = Config()
        self.assertEqual(cfg2.alias("0403:6001", "1-2"), "Valise atelier")
        self.assertEqual(cfg2["auto_share"], ["0403:6001"])
        self.assertFalse(cfg2.toggle_auto_share("0403:6001"))
        cfg2.set_alias("0403:6001", "1-2", "")
        self.assertEqual(Config().alias("0403:6001", "1-2"), "")

    def test_defaults_not_shared(self):
        from usbshare.config import DEFAULTS, Config
        Config().set_alias("aaaa:bbbb", "1-1", "x")
        self.assertEqual(DEFAULTS["aliases"], {})


if __name__ == "__main__":
    unittest.main()
