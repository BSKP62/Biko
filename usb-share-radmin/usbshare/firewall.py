"""Lecture des règles Windows effectives après configuration de l'accès USB/IP."""

import ipaddress
import json

from . import backend, netutil
from .backend import CommandError


READ_RULES_PS = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$names = @('usbipd', 'USB Share Radmin - USBIP', 'USB Share Radmin - Decouverte')
$profiles = @(Get-NetFirewallProfile -PolicyStore ActiveStore)
$rules = @(Get-NetFirewallRule -PolicyStore ActiveStore |
            Where-Object { $_.DisplayName -in $names })
$rows = @()
foreach ($r in $rules) {
    $row = @{name=[string]$r.DisplayName; enabled=([string]$r.Enabled -eq 'True')}
    if ($row.enabled -and $r.DisplayName -ne 'usbipd') {
        $p = $r | Get-NetFirewallPortFilter
        $a = $r | Get-NetFirewallAddressFilter
        $row.inbound = ([string]$r.Direction -eq 'Inbound')
        $row.allow = ([string]$r.Action -eq 'Allow')
        $row.protocol = [string]$p.Protocol
        $row.port = [string]$p.LocalPort
        $row.remote = @($a.RemoteAddress)
    }
    $rows += $row
}
$off = @($profiles | Where-Object { [string]$_.Enabled -ne 'True' })
ConvertTo-Json -InputObject @{active=($profiles.Count -gt 0 -and $off.Count -eq 0); rules=$rows} -Depth 6 -Compress
"""


def addresses(mode, allowed):
    if mode == "radmin":
        return ["26.0.0.0/8"]
    if mode != "list" or not allowed or not isinstance(allowed, (tuple, list)):
        raise CommandError("Ajoutez au moins un PC autorisé dans les paramètres.")
    if not all(isinstance(s, str) and netutil.is_radmin_ip(s) for s in allowed):
        raise CommandError("Utilisez uniquement les adresses IPv4 Radmin des PC autorisés (26.x.x.x).")
    return sorted(set(allowed))


def _networks(items):
    return {ipaddress.ip_network(s, strict=True) for s in items}


def _state():
    raw = backend.run_ok(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", READ_RULES_PS], timeout=60
    )
    try:
        state = json.loads(raw)
        if not isinstance(state, dict) or not isinstance(state.get("rules"), list):
            raise ValueError()
        return state
    except (ValueError, KeyError, TypeError) as e:
        raise CommandError("Impossible de lire les règles du pare-feu actif.") from e


def disable_general_rule():
    try:
        backend.run_ok(
            [
                "netsh",
                "advfirewall",
                "firewall",
                "set",
                "rule",
                "name=" + backend.USBIPD_FIREWALL_RULE,
                "new",
                "enable=no",
            ]
        )
    except CommandError:
        # L'administrateur peut déjà avoir supprimé cette règle. En cas de doute, arrêter.
        rules = _state()["rules"]
        if any(
            not isinstance(r, dict) or not isinstance(r.get("name"), str) or r["name"].lower() == "usbipd"
            for r in rules
        ):
            raise


def verify(discovery_port, expected):
    state = _state()
    try:
        if state["active"] is not True:
            raise CommandError(
                "Pare-feu Windows inactif sur au moins un profil. "
                "Impossible de garantir la restriction d’accès."
            )
        live = []
        for row in state["rules"]:
            if not isinstance(row["enabled"], bool):
                raise ValueError()
            if row["enabled"]:
                live.append(row)
        if any(r["name"].lower() == "usbipd" for r in live):
            raise CommandError("La règle générale usbipd est encore active. L’accès peut être trop large.")
        for label, proto, port, scope in (
            ("USBIP", "TCP", backend.USBIP_PORT, expected),
            ("Decouverte", "UDP", discovery_port, ["26.0.0.0/8"]),
        ):
            matches = [r for r in live if r["name"] == "USB Share Radmin - " + label]
            if len(matches) != 1:
                raise CommandError("Règle absente ou en double dans le pare-feu actif : " + label)
            rule = matches[0]
            protocol = {"6": "TCP", "17": "UDP"}.get(rule["protocol"], rule["protocol"])
            if (
                not rule["inbound"]
                or not rule["allow"]
                or protocol != proto
                or rule["port"] != str(port)
                or _networks(rule["remote"]) != _networks(scope)
            ):
                raise CommandError("Règle Windows différente du réglage demandé : " + label)
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        raise CommandError("Impossible de confirmer les règles du pare-feu Windows.") from e
