"""Rapport de dépannage : un .zip à envoyer en cas de problème."""

import os
import platform
import time
import zipfile

from . import __version__, backend, netutil
from .config import config_dir


def _desktop() -> str:
    for cand in (os.path.join(os.environ.get("USERPROFILE", ""), "Desktop"),
                 os.path.join(os.environ.get("USERPROFILE", ""), "Bureau"),
                 os.path.expanduser("~/Desktop"), os.path.expanduser("~")):
        if cand and os.path.isdir(cand):
            return cand
    return os.getcwd()


def _cmd(cmd) -> str:
    try:
        code, out = backend.run(cmd, timeout=20)
        return f"$ {' '.join(cmd)}\n(code {code})\n{out}\n"
    except Exception as e:  # noqa: BLE001
        return f"$ {' '.join(cmd)}\nERREUR : {e}\n"


def build(server, client, extra: str = "", dest_dir=None) -> str:
    dest_dir = dest_dir or _desktop()
    path = os.path.join(dest_dir, time.strftime("USBShareRadmin-rapport-%Y%m%d-%H%M%S.zip"))
    lines = [
        f"USB Share Radmin {__version__}",
        f"Date : {time.strftime('%Y-%m-%d %H:%M:%S')}",
        f"Système : {platform.platform()}",
        f"Administrateur : {backend.is_admin()}",
        f"IP Radmin : {netutil.get_radmin_ip()}",
        f"IP locales : {', '.join(netutil.local_ips())}",
        f"Serveur : {server.tool_status()}",
        f"Client : {client.tool_status()}",
        "", extra, "",
    ]
    if server.tool:
        if backend.IS_WINDOWS:
            for args in (["--version"], ["list"], ["state"]):
                lines.append(_cmd([server.tool] + args))
        else:
            lines.append(_cmd([server.tool, "list", "-l"]))
    if client.tool:
        lines.append(_cmd([client.tool, "port"]))
    if backend.IS_WINDOWS:
        for name in ("usbipd", "USB Share Radmin - USBIP", "USB Share Radmin - Decouverte"):
            lines.append(_cmd(["netsh", "advfirewall", "firewall", "show", "rule", f"name={name}"]))
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("diagnostic.txt", "\n".join(lines))
        folder = config_dir()
        for name in ("usbshare.log", "usbshare.log.1", "historique.csv", "config.json"):
            p = os.path.join(folder, name)
            if os.path.exists(p):
                z.write(p, name)
    return path
