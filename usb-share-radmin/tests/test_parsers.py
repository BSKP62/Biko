import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from usbshare import backend, netutil  # noqa: E402

USBIPD_LIST = """Connected:
BUSID  VID:PID    DEVICE                                                        STATE
1-1    046d:c52b  Logitech USB Input Device, USB Input Device                   Not shared
2-3    0781:5581  USB Mass Storage Device                                       Shared
2-4    04f2:b604  Integrated Camera                                             Attached
3-2    1532:0084  Razer DeathAdder V2, USB Input Device                         Shared (forced)

Persisted:
GUID                                  DEVICE
3f1d6d6c-8c1b-4f6b-9d5a-1d9a1a6ef0a1  USB Serial Device (COM3)
"""

LINUX_LOCAL = """ - busid 1-1.2 (046d:c52b)
   Logitech, Inc. : Unifying Receiver (046d:c52b)

 - busid 2-1 (0781:5581)
   SanDisk Corp. : Ultra (0781:5581)
"""

REMOTE_LIST = """Exportable USB devices
======================
 - 26.12.34.56
        2-3: SanDisk Corp. : Ultra (0781:5581)
           : USB\\VID_0781&PID_5581\\4C530001
           : (Defined at Interface level) (00/00/00)
           :  0 - Mass Storage / SCSI / Bulk-Only (08/06/50)

        1-1: Logitech, Inc. : Unifying Receiver (046d:c52b)
           : /sys/devices/pci0000:00/0000:00:14.0/usb1/1-1
"""

PORT_LIST = """Imported USB devices
====================
Port 00: <Port in Use> at High Speed(480Mbps)
       SanDisk Corp. : Ultra (0781:5581)
       3-1 -> usbip://26.12.34.56:3240/2-3
           -> remote bus/dev 002/003
Port 01: <Port in Use> at Full Speed(12Mbps)
       Logitech, Inc. : Unifying Receiver (046d:c52b)
       3-2 -> usbip://26.99.1.2:3240/1-1
"""


class ParserTests(unittest.TestCase):
    def test_usbipd_list(self):
        devs = backend.parse_usbipd_list(USBIPD_LIST)
        self.assertEqual([d.busid for d in devs], ["1-1", "2-3", "2-4", "3-2"])
        self.assertEqual(devs[0].description, "Logitech USB Input Device, USB Input Device")
        self.assertEqual([d.shared for d in devs], [False, True, True, True])
        self.assertEqual(devs[3].state, "Shared (forced)")

    def test_linux_local(self):
        devs = backend.parse_linux_local_list(LINUX_LOCAL, shared_busids={"2-1"})
        self.assertEqual([(d.busid, d.vidpid) for d in devs], [("1-1.2", "046d:c52b"), ("2-1", "0781:5581")])
        self.assertEqual(devs[0].description, "Logitech, Inc. : Unifying Receiver")
        self.assertFalse(devs[0].shared)
        self.assertTrue(devs[1].shared)

    def test_remote_list(self):
        devs = backend.parse_remote_list(REMOTE_LIST)
        self.assertEqual([d.busid for d in devs], ["2-3", "1-1"])
        self.assertEqual(devs[0].description, "SanDisk Corp. : Ultra")
        self.assertEqual(devs[0].vidpid, "0781:5581")

    def test_remote_list_usbip_win2(self):
        # sortie réelle de usbip-win2 0.9.x (userspace/usbip/list.cpp : "{:^11}: {}")
        text = ("Exportable USB devices\n"
                "======================\n"
                "    1-1    : Realtek Semiconductor Corp. : RTL8152 Fast Ethernet Adapter (0bda:8152)\n"
                "           : USB\\VID_0BDA&PID_8152\\000001\n"
                "           : (Defined at Interface level) (00/00/00)\n"
                "           :  0 - Vendor Specific Class/?/? (ff/ff/00)\n"
                "\n"
                "   10-12   : unknown vendor : unknown product (0403:cc4d)\n"
                "           : USB\\VID_0403&PID_CC4D\\A1\n"
                "           : (Defined at Interface level) (00/00/00)\n\n")
        devs = backend.parse_remote_list(text)
        self.assertEqual([d.busid for d in devs], ["1-1", "10-12"])
        self.assertEqual(devs[0].vidpid, "0bda:8152")
        self.assertIn("RTL8152", devs[0].description)
        self.assertEqual(devs[1].vidpid, "0403:cc4d")

    def test_port_list_usbip_win2(self):
        text = ("Imported USB devices\n"
                "====================\n"
                "Port 01: device in use at High Speed(480Mbps)\n"
                "         Realtek Semiconductor Corp. : RTL8152 Fast Ethernet Adapter (0bda:8152)\n"
                "           -> usbip://26.147.38.86:3240/1-1\n"
                "           -> remote bus/dev: 001/001\n"
                "           -> serial: \n"
                "           -> mode: \n")
        items = backend.parse_port_list(text)
        self.assertEqual(len(items), 1)
        self.assertEqual((items[0].port, items[0].host, items[0].busid), ("1", "26.147.38.86", "1-1"))
        self.assertIn("RTL8152", items[0].description)

    def test_port_list(self):
        items = backend.parse_port_list(PORT_LIST)
        self.assertEqual(len(items), 2)
        self.assertEqual((items[0].port, items[0].host, items[0].busid), ("0", "26.12.34.56", "2-3"))
        self.assertEqual(items[1].description, "Logitech, Inc. : Unifying Receiver (046d:c52b)")
        self.assertEqual((items[1].port, items[1].host, items[1].busid), ("1", "26.99.1.2", "1-1"))

    def test_usbipd_state(self):
        text = """{
  "Devices": [
    {"BusId": "2-3", "ClientIPAddress": "26.12.34.56", "Description": "Valise", "IsForced": false},
    {"BusId": "1-1", "ClientIPAddress": null, "Description": "Souris"},
    {"BusId": null, "Description": "Persisted"}
  ]
}"""
        self.assertEqual(backend.parse_usbipd_state(text), {"2-3": "26.12.34.56"})
        self.assertEqual(backend.parse_usbipd_state('{"Devices": []}'), {})
        self.assertEqual(backend.parse_usbipd_state("erreur"), {})

    def test_empty_outputs(self):
        self.assertEqual(backend.parse_usbipd_list(""), [])
        self.assertEqual(backend.parse_remote_list("usbip: error: failed to open"), [])
        self.assertEqual(backend.parse_port_list("Imported USB devices\n===="), [])

    def test_netutil(self):
        self.assertTrue(netutil.is_radmin_ip("26.1.2.3"))
        self.assertFalse(netutil.is_radmin_ip("192.168.1.10"))
        self.assertTrue(netutil.valid_host("26.12.34.56"))
        self.assertTrue(netutil.valid_host("mon-pc"))
        self.assertFalse(netutil.valid_host("26.1.2.3; rm -rf"))
        self.assertFalse(netutil.valid_host(""))


class QualityTests(unittest.TestCase):
    def test_levels(self):
        r = netutil.rate_quality
        self.assertEqual(r([], 5).level, 0)
        self.assertEqual(r([20, 22, 21, 25, 23], 5).label, "Excellente")
        self.assertEqual(r([50, 55, 52, 51, 60], 5).label, "Bonne")
        self.assertEqual(r([90, 95, 92, 91, 99], 5).label, "Moyenne")
        self.assertEqual(r([20, 25, 60, 22, 21], 5).label, "Moyenne")      # variation 40 ms
        self.assertEqual(r([20, 22, 21, 25], 5).label, "Mauvaise")         # 1 perte sur 5
        self.assertEqual(r([200, 210, 190, 205, 195], 5).label, "Mauvaise")
        q = r([30, 32, 31], 4)
        self.assertEqual(q.loss_pct, 25.0)
        self.assertIn("31 ms", q.detail)

    def test_measure_local(self):
        import socket as s
        srv = s.socket(); srv.bind(("127.0.0.1", 0)); srv.listen(10)
        port = srv.getsockname()[1]
        q = netutil.measure_quality("127.0.0.1", port, attempts=3, pause=0)
        srv.close()
        # le seuil exact dépend de la machine (CI chargée) : on vérifie juste mesure + 0 perte
        self.assertGreaterEqual(q.level, 1, q)
        self.assertEqual(q.loss_pct, 0, q)
        self.assertLess(q.median_ms, 1000, q)
        self.assertEqual(netutil.measure_quality("127.0.0.1", port, attempts=2, timeout=0.5, pause=0).level, 0)


class DiscoveryTests(unittest.TestCase):
    def test_announce_roundtrip(self):
        import json
        from usbshare.discovery import Discovery, MAGIC
        d = Discovery(lambda: "PC-Test", lambda: [{"busid": "2-3", "desc": "Clé USB"}], lambda p: None)
        d.announce_enabled = True
        msg = json.loads(d._payload("announce"))
        self.assertEqual(msg["magic"], MAGIC)
        self.assertEqual(msg["devices"], [{"busid": "2-3", "desc": "Clé USB"}])
        d.announce_enabled = False
        self.assertEqual(json.loads(d._payload("announce"))["devices"], [])


if __name__ == "__main__":
    unittest.main()
