"""Contrôle du périphérique et des routes avant chaque partage Windows."""

import glob
import json
import re
from dataclasses import dataclass

from . import backend, devices
from .backend import CommandError

# Les identifiants PnP peuvent différer pour un périphérique composite (MI_XX).
# Remonter au parent pour distinguer deux exemplaires du même modèle.
NETWORK_PS = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$protected = @{}
foreach ($r in Get-NetRoute -PolicyStore ActiveStore) {
    if ($r.DestinationPrefix -match '^(0\.0\.0\.0/0|::/0|0\.0\.0\.0/1|128\.0\.0\.0/1|26\..*)$') {
        $protected[[string]$r.InterfaceIndex] = $true
    }
}
foreach ($ip in Get-NetIPAddress -AddressFamily IPv4) {
    if ($ip.IPAddress -like '26.*') { $protected[[string]$ip.InterfaceIndex] = $true }
}
$rows = @()
foreach ($a in Get-CimInstance -ClassName Win32_NetworkAdapter) {
    $id = [string]$a.PNPDeviceID
    if ($id -notmatch '^USB\\VID_') { continue }
    $parent = ''
    if ($id -match '&MI_') {
        try {
            $parent = [string](Get-PnpDeviceProperty -InstanceId $id -KeyName 'DEVPKEY_Device_Parent').Data
        } catch { $parent = '' }
    }
    $rows += @{id=$id; parent=$parent; protected=($null -eq $a.InterfaceIndex -or
                $protected.ContainsKey([string]$a.InterfaceIndex))}
}
ConvertTo-Json -InputObject @{cards=$rows} -Depth 4 -Compress
"""


@dataclass(frozen=True)
class Check:
    instance: str
    network: bool


def _model(instance):
    m = re.search(r"VID_([0-9A-F]{4})&PID_([0-9A-F]{4})", instance, re.I)
    return ":".join(m.groups()).lower() if m else ""


def _instance(server, dev):
    raw = backend.run_ok([server.tool, "state"])
    try:
        state = json.loads(raw[raw.index("{") :])
        ids = [row["InstanceId"].upper() for row in state["Devices"] if row.get("BusId") == dev.busid]
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        raise CommandError("État USB illisible. Actualisez la liste avant de réessayer.") from e
    if len(ids) != 1 or _model(ids[0]) != dev.vidpid.lower():
        raise CommandError("L’appareil a changé ou a disparu. Actualisez la liste.")
    return ids[0]


def evaluate(dev, instance, cards):
    """Privilégier l'identité exacte, refuser une association ambiguë."""
    if not isinstance(cards, list):
        raise CommandError("Inventaire des cartes réseau incomplet.")
    matching = []
    same_model = False
    uncertain = False
    for card in cards:
        if (
            not isinstance(card, dict)
            or not isinstance(card.get("id"), str)
            or not isinstance(card.get("protected"), bool)
        ):
            raise CommandError("État des cartes réseau incomplet.")
        key = card["id"].upper()
        if _model(key) != dev.vidpid.lower():
            continue
        same_model = True
        if "&MI_" in key:
            parent = card.get("parent")
            if not isinstance(parent, str) or _model(parent) != _model(key):
                uncertain = True
                continue
            key = parent.upper()
        if key == instance.upper():
            matching.append(card)
    if any(c["protected"] for c in matching):
        raise CommandError(
            "Partage bloqué. Cette carte porte une route Internet ou Radmin, "
            "ou son interface est indéterminée. Utilisez un adaptateur dédié au véhicule."
        )
    if uncertain or (not matching and (same_model or devices.network_hint(dev.vidpid, dev.description))):
        raise CommandError(
            "Impossible d’identifier la carte réseau avec certitude. Vérifiez le pilote "
            "Windows et branchez l’adaptateur dédié au véhicule, puis actualisez."
        )
    return Check(instance, bool(matching))


def inspect_device(server, dev):
    if not backend.IS_WINDOWS:
        has_net = re.fullmatch(r"\d+-[\d.]+", dev.busid) and glob.glob(
            "/sys/bus/usb/devices/" + dev.busid + ":*/net/*"
        )
        return Check(
            dev.vidpid + "@" + dev.busid, bool(has_net) or devices.network_hint(dev.vidpid, dev.description)
        )
    before = _instance(server, dev)
    raw = backend.run_ok(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", NETWORK_PS], timeout=30
    )
    try:
        cards = json.loads(raw)["cards"]
    except (ValueError, KeyError, TypeError) as e:
        raise CommandError("Windows n’a pas pu vérifier les cartes réseau. Partage annulé.") from e
    if _instance(server, dev) != before:
        raise CommandError("Le périphérique a changé pendant le contrôle. Partage annulé.")
    return evaluate(dev, before, cards)


def bind(server, dev, force=False, consent=None, *, diagnostic=False):
    """Appelé depuis les flux manuel, forcé et automatique, avant usbipd bind."""
    if diagnostic and devices.protected_hint(dev):
        raise CommandError("Mode diagnostic USB actif. Le téléphone et les cartes réseau restent sur ce PC.")
    current = inspect_device(server, dev)
    if diagnostic and current.network:
        raise CommandError("Mode diagnostic USB actif. Windows identifie cet appareil comme une carte réseau.")
    if consent is not None and current != consent:
        raise CommandError("Le périphérique a changé depuis la confirmation. Partage annulé.")
    if current.network and consent is None:
        return current
    return server.share(dev.busid, force)
