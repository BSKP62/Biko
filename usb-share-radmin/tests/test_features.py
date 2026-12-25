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

class RoleTest(unittest.TestCase):
    def test_detect(self):
        from usbshare.role import detect_role as d
        self.assertEqual(d([], r"C:\x\USBShareRadmin-PC-Partage.exe"), "share")
        self.assertEqual(d([], "USBShareRadmin-PC-Technicien (1).exe"), "use")
        self.assertEqual(d([], "USBShareRadmin.exe"), "")
        self.assertEqual(d(["x", "--role=technicien"], "a.exe"), "use")
        self.assertEqual(d(["x", "--role=partage"], "a.exe"), "share")



class V12Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        os.environ["APPDATA"] = self.tmp
        os.environ["XDG_CONFIG_HOME"] = self.tmp

    def test_versions(self):
        from usbshare import updater
        self.assertEqual(updater.parse_version("USB Share Radmin 1.2.0"), (1, 2, 0))
        self.assertIsNone(updater.parse_version("USB Share Radmin (dernière version)"))
        self.assertTrue(updater.is_newer("1.10.0", "1.9.3"))
        self.assertFalse(updater.is_newer("1.2.0", "1.2.0"))
        self.assertFalse(updater.is_newer("", "1.2.0"))

    def test_history(self):
        from usbshare.history import History
        h = History(self.tmp)
        h.add("Connecté ici", "Valise diag", "Garage (26.1.2.3)", "")
        h.add("Déconnecté", "Valise diag", "Garage (26.1.2.3)")
        h2 = History(self.tmp)                       # relu depuis le disque
        self.assertEqual([e[1] for e in h2.entries], ["Connecté ici", "Déconnecté"])
        dest = os.path.join(self.tmp, "export.csv")
        h2.export(dest)
        with open(dest, encoding="utf-8-sig") as f:
            text = f.read()
        self.assertIn("date;evenement;appareil;pc;details", text)
        self.assertIn("Valise diag", text)
        h2.clear()
        self.assertEqual(History(self.tmp).entries, [])

    def test_release_message_roundtrip(self):
        import json
        import socket
        import time
        from usbshare.discovery import Discovery, DISCOVERY_PORT, MAGIC
        got = []
        d = Discovery(lambda: "Serveur", lambda: [], lambda p: None,
                      on_message=lambda k, m, ip: got.append((k, m, ip)))
        self.assertTrue(d.start())
        try:
            c = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self.addCleanup(c.close)
            c.sendto(json.dumps({"magic": MAGIC, "t": "release_request", "name": "Client",
                                 "busid": "2-3", "device": "Valise"}).encode(), ("127.0.0.1", DISCOVERY_PORT))
            c.sendto(json.dumps({"magic": MAGIC, "t": "evil"}).encode(), ("127.0.0.1", DISCOVERY_PORT))
            time.sleep(0.5)
        finally:
            d.stop()
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0][0], "release_request")
        self.assertEqual(got[0][1]["busid"], "2-3")
        with self.assertRaises(ValueError):
            d.send_message("127.0.0.1", "evil")

    def test_report(self):
        import zipfile
        from usbshare import backend, report
        from usbshare.history import LogFile
        LogFile().write("12:00:00 test")
        path = report.build(backend.ServerBackend(), backend.ClientBackend(), "extra", dest_dir=self.tmp)
        with zipfile.ZipFile(path) as z:
            names = z.namelist()
            self.assertIn("diagnostic.txt", names)
            self.assertIn("usbshare.log", names)
            self.assertIn("USB Share Radmin", z.read("diagnostic.txt").decode())



class NetworkAdapterTest(unittest.TestCase):
    def test_network_detected(self):
        from usbshare import devices as dv
        self.assertIs(dv.classify("0bda:8152", "Realtek USB FE Family Controller"), dv.NETWORK)
        self.assertIs(dv.classify("", "Realtek USB GbE Family Controller"), dv.NETWORK)
        self.assertIs(dv.classify("0bda:8153", "Périphérique USB"), dv.NETWORK)
        self.assertIs(dv.classify("0403:cc4d", "OpenPort 2.0 J2534"), dv.DIAG)
        self.assertIs(dv.classify("0403:6001", "USB Serial Converter"), dv.SERIAL)

if __name__ == "__main__":
    unittest.main()
