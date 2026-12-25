"""Tests des protections de la version 1.7.4, sans matériel ni droits administrateur."""

import hashlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from usbshare import backend, devices, firewall, guard, updater, discovery
from usbshare.config import Config
from usbshare.backend import CommandError, LocalDevice

A = r"USB\VID_0BDA&PID_8152\A"
B = r"USB\VID_0BDA&PID_8152\B"
DEV = LocalDevice("1-1", "0bda:8152", "Adaptateur ENET", "Not shared")


class AdapterTests(unittest.TestCase):
    def test_same_model_two_routes(self):
        cards = [{"id": A, "protected": True}, {"id": B, "protected": False}]
        self.assertTrue(guard.evaluate(DEV, B, cards).network)
        with self.assertRaises(CommandError):
            guard.evaluate(DEV, A, cards)

    def test_composite_parent(self):
        p = {"id": r"USB\VID_0BDA&PID_8152&MI_00\C", "parent": A, "protected": False}
        self.assertTrue(guard.evaluate(DEV, A, [p]).network)
        p["parent"] = ""
        with self.assertRaises(CommandError):
            guard.evaluate(DEV, A, [p])

    def test_mixed_interfaces(self):
        rows = [{"id": A, "protected": False}, {"id": A, "protected": True}]
        with self.assertRaises(CommandError):
            guard.evaluate(DEV, A, rows)

    def test_unknown_or_missing_interface(self):
        for cards in (None, [], [{"id": A}], [{"id": B, "protected": False}]):
            with self.subTest(cards=cards), self.assertRaises(CommandError):
                guard.evaluate(DEV, A, cards)

    def test_identified_by_windows_despite_generic_label(self):
        generic = LocalDevice("1-2", "1234:abcd", "USB Device", "Not shared")
        path = r"USB\VID_1234&PID_ABCD\C"
        self.assertTrue(guard.evaluate(generic, path, [{"id": path, "protected": False}]).network)
        with self.assertRaises(CommandError):
            guard.evaluate(generic, path, [{"id": path, "protected": True}])

    def test_network_overrides_diag(self):
        for text in ("ENET Diagnostic", "DoIP", "Adaptateur Ethernet", "RNDIS", "USB LAN", "Wi-Fi"):
            self.assertIs(devices.classify("0bda:8152", text), devices.NETWORK)
            self.assertTrue(devices.network_hint("9999:1234", text))

    def test_no_consent_reuse(self):
        server = Mock()
        with patch.object(
            guard, "inspect_device", side_effect=[guard.Check(A, True), guard.Check(B, True)]
        ):
            consent = guard.bind(server, DEV, True)
            with self.assertRaises(CommandError):
                guard.bind(server, DEV, True, consent)
        server.share.assert_not_called()

    def test_sudden_route_change(self):
        server = Mock()
        with patch.object(guard, "inspect_device", side_effect=CommandError("route Internet")):
            with self.assertRaises(CommandError):
                guard.bind(server, DEV, True, guard.Check(A, True))
        server.share.assert_not_called()

    def test_hotswap_during_check(self):
        def state(instance):
            return json.dumps({"Devices": [{"BusId": "1-1", "InstanceId": instance}]})

        with (
            patch.object(backend, "IS_WINDOWS", True),
            patch.object(
                backend,
                "run_ok",
                side_effect=[state(A), json.dumps({"cards": [{"id": A, "protected": False}]}), state(B)],
            ),
        ):
            with self.assertRaises(CommandError):
                guard.inspect_device(Mock(), DEV)

    def test_migrate_old_settings(self):
        with (
            tempfile.TemporaryDirectory() as d,
            patch.dict(os.environ, {"XDG_CONFIG_HOME": d, "APPDATA": d}),
        ):
            cfg = Config()
            Path(cfg.path).write_text(
                json.dumps({"auto_share": ["0BDA:8152", "0403:6001"], "network_ok": ["0bda:8152"]})
            )
            updated = Config()
            self.assertNotIn("network_ok", updated.data)
            self.assertEqual(updated["auto_share"], ["0403:6001"])

    def test_no_broadcast_without_vpn(self):
        d = discovery.Discovery(lambda: "Machine", lambda: [], lambda x: None)
        d._send = Mock()
        with patch.object(discovery.netutil, "get_radmin_ip", return_value=None):
            d.broadcast_announce()
            d.query_all()
        d._send.assert_not_called()


class FirewallTests(unittest.TestCase):
    def setUp(self):
        self.rows = [{"name": "usbipd", "enabled": False}]
        for name, proto, port, ip in (
            ("USBIP", "TCP", "3240", "26.1.2.3"),
            ("Decouverte", "UDP", "32401", "26.0.0.0/255.0.0.0"),
        ):
            self.rows.append(
                dict(
                    name="USB Share Radmin - " + name,
                    protocol=proto,
                    enabled=True,
                    remote=[ip],
                    port=port,
                    inbound=True,
                    allow=True,
                )
            )

    def verify(self, active=True):
        with patch.object(backend, "run_ok", return_value=json.dumps(dict(active=active, rules=self.rows))):
            firewall.verify(32401, ["26.1.2.3"])

    def test_effective_rules(self):
        self.verify()
        self.rows[1]["protocol"] = "6"
        self.verify()

    def test_reject_invalid_list(self):
        for ips in ([], ["pc"], ["26.0.0.0/8"], ["192.168.0.1"], ["::1"], ["999.1.1.1"]):
            with self.assertRaises(CommandError):
                firewall.addresses("list", ips)

    def test_duplicated_rule(self):
        self.rows.append(self.rows[1])
        with self.assertRaises(CommandError):
            self.verify()

    def test_genuine_scope(self):
        self.rows[1]["remote"] = ["26.0.0.0/8"]
        with self.assertRaises(CommandError):
            self.verify()

    def test_general_rule_still_active(self):
        self.rows[0]["enabled"] = True
        with self.assertRaises(CommandError):
            self.verify()

    def test_disabled_profile(self):
        with self.assertRaises(CommandError):
            self.verify(False)

    def test_netsh_failure_is_visible(self):
        server = backend.ServerBackend()
        with (
            patch.object(backend, "IS_WINDOWS", True),
            patch.object(backend, "run", return_value=(1, "refus")),
        ):
            with self.assertRaisesRegex(CommandError, "refus"):
                server.apply_access(32401, "list", ["26.1.1.1"])

    def test_default_already_deleted(self):
        with patch.object(
            backend, "run_ok", side_effect=[CommandError("absent"), json.dumps({"rules": []})]
        ):
            firewall.disable_general_rule()

    def test_default_does_not_restore_local_subnet(self):
        server = backend.ServerBackend()
        with (
            patch.object(backend, "IS_WINDOWS", True),
            patch.object(backend, "run", return_value=(0, "ok")) as run,
            patch.object(firewall, "verify") as verify,
        ):
            server.apply_access(32401, "radmin", [])
            args = [v.args[0] for v in run.call_args_list]
            self.assertTrue(any("enable=no" in cmd for cmd in args))
            self.assertFalse(any("enable=yes" in cmd for cmd in args))
            verify.assert_called_once_with(32401, ["26.0.0.0/8"])


class PortTests(unittest.TestCase):
    def test_error_or_partial_output_is_not_disconnect(self):
        client = backend.ClientBackend()
        client.tool = "usbip"
        for status, text in [(1, "erreur"), (0, "Port 01: device in use"), (0, "unexpected output")]:
            with (
                patch.object(backend, "IS_WINDOWS", True),
                patch.object(backend, "run", return_value=(status, text)),
            ):
                with self.assertRaises(CommandError):
                    client.imported()

    def test_empty_success_is_disconnect(self):
        client = backend.ClientBackend()
        client.tool = "usbip"
        with patch.object(backend, "IS_WINDOWS", True), patch.object(backend, "run", return_value=(0, "")):
            self.assertEqual(client.imported(), [])


class UpdateTests(unittest.TestCase):
    def test_wrong_digest_and_launch_error_preserve_current_exe(self):
        data = b"MZ" + b"0" * 1_000_000
        with tempfile.TemporaryDirectory() as d:
            exe = Path(d) / "app.exe"
            exe.write_bytes(b"old")
            for digest, error in [
                ("sha256:abc", RuntimeError),
                ("sha256:" + hashlib.sha256(data).hexdigest(), OSError),
            ]:
                response = io.BytesIO(data)
                response.headers = {}
                with (
                    patch.object(updater, "can_self_update", return_value=True),
                    patch.object(updater.sys, "executable", str(exe)),
                    patch.object(updater.urllib.request, "urlopen", return_value=response),
                    patch.object(updater.subprocess, "Popen", side_effect=OSError("échec")) as launch,
                ):
                    with self.assertRaises(error):
                        updater.install("https://github.com/example", digest)
                    if error is RuntimeError:
                        launch.assert_not_called()
                    else:
                        launch.assert_called_once()
                    self.assertEqual(exe.read_bytes(), b"old")
                    self.assertEqual(list(Path(d).iterdir()), [exe])


if __name__ == "__main__":
    unittest.main()
