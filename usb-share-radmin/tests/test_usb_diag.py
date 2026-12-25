"""Diagnostic USB, téléphone en partage de connexion et Wi-Fi simulés."""

import json
import unittest
from unittest.mock import Mock, patch

from usbshare import backend, devices, guard
from usbshare.backend import CommandError, LocalDevice

CABLE = LocalDevice("1-2", "0403:cc4d", "OpenPort J2534", "Not shared")
MOBILE = LocalDevice("1-3", "1234:0001", "Apple Mobile Device Ethernet", "Not shared")
GENERIC = LocalDevice("1-4", "1234:0002", "USB Composite Device", "Not shared")
WIFI = LocalDevice("1-5", "1234:0003", "Wi-Fi USB", "Not shared")


class DiagnosticTests(unittest.TestCase):
    def test_phone_before_diag(self):
        for rows in ([MOBILE, CABLE], [WIFI, GENERIC, CABLE], [CABLE, MOBILE, WIFI]):
            self.assertIs(devices.diagnostic_candidate(rows), CABLE)

    def test_no_guess_among_several_cables(self):
        other = LocalDevice("1-6", "1111:0000", "OBD ELM327", "Not shared")
        self.assertIsNone(devices.diagnostic_candidate([CABLE, MOBILE, other]))

    def test_no_guess_on_generic_serial(self):
        serial = LocalDevice("1-6", "0403:6001", "USB Serial Port (COM8)", "Not shared")
        self.assertIsNone(devices.diagnostic_candidate([MOBILE, serial, WIFI, GENERIC]))

    def test_protected_labels_override_diag(self):
        for name in ("iPhone", "Android diagnostic", "Samsung Mobile USB", "MTP USB Device",
                     "USB tethering", "RNDIS", "Wi-Fi", "Carte réseau", "Apple Mobile Device"):
            device = LocalDevice("1-2", CABLE.vidpid, name, "Not shared")
            self.assertTrue(devices.protected_hint(device), name)
            self.assertIsNone(devices.diagnostic_candidate([device]), name)
            server = Mock()
            with patch.object(guard, "inspect_device") as scan, self.assertRaises(CommandError):
                guard.bind(server, device, True, guard.Check("old", False), diagnostic=True)
            server.share.assert_not_called()
            scan.assert_not_called()

    def test_no_network_even_after_consent(self):
        server = Mock()
        result = guard.Check("unknown", True)
        with patch.object(guard, "inspect_device", return_value=result):
            for force in (False, True):
                for consent in (None, result):
                    with self.assertRaises(CommandError):
                        guard.bind(server, GENERIC, force, consent, diagnostic=True)
        server.share.assert_not_called()

    def test_dedicated_card_manual_only_outside_diagnostic(self):
        server = Mock()
        result = guard.Check("dedicated", True)
        with patch.object(guard, "inspect_device", return_value=result):
            check = guard.bind(server, GENERIC, diagnostic=False)
            self.assertEqual(check, result)
            server.share.assert_not_called()
            guard.bind(server, GENERIC, consent=check, diagnostic=False)
        server.share.assert_called_once_with(GENERIC.busid, False)

    def _windows_bind(self, server, device, instance, cards, diagnostic=True):
        state = json.dumps({"Devices": [{"BusId": device.busid, "InstanceId": instance}]})
        with patch.object(backend, "IS_WINDOWS", True), patch.object(
            backend, "run_ok", side_effect=[state, json.dumps({"cards": cards}), state]
        ):
            guard.bind(server, device, force=True, diagnostic=diagnostic)

    def test_other_network_connections_do_not_block_cable(self):
        server = Mock(tool="usbipd")
        cards = [
            dict(id=r"USB\VID_1234&PID_0001&MI_00\X", parent=r"USB\VID_1234&PID_0001\PHONE", protected=True),
            dict(id=r"USB\VID_1234&PID_0003\WIFI", protected=True),
        ]
        self._windows_bind(server, CABLE, r"USB\VID_0403&PID_CC4D\CABLE", cards)
        server.share.assert_called_once_with(CABLE.busid, True)

    def test_windows_identifies_hidden_mobile_interface(self):
        instance = r"USB\VID_1234&PID_0002\MOBILE"
        for protected, mode in ((False, True), (True, True), (True, False)):
            cards = [dict(id=r"USB\VID_1234&PID_0002&MI_02\X", parent=instance, protected=protected)]
            server = Mock(tool="usbipd")
            with self.assertRaises(CommandError):
                self._windows_bind(server, GENERIC, instance, cards, mode)
            server.share.assert_not_called()

    def test_changed_device_before_inspection(self):
        server = Mock(tool="usbipd")
        with self.assertRaises(CommandError):
            self._windows_bind(server, CABLE, r"USB\VID_1234&PID_0001\PHONE", [])
        server.share.assert_not_called()


if __name__ == "__main__":
    unittest.main()
