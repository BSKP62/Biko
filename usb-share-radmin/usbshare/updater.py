"""Vérification et installation des mises à jour (publiées sur GitHub).

La vérification interroge uniquement l'API publique de GitHub, sans envoyer
aucune information personnelle (en-tête User-Agent générique).
"""

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.request

from . import __version__

RELEASE_API = "https://api.github.com/repos/BSKP62/Biko/releases/tags/usb-share-radmin-latest"
RELEASE_PAGE = "https://github.com/BSKP62/Biko/releases/tag/usb-share-radmin-latest"
USER_AGENT = "USBShareRadmin-updater"


def parse_version(text: str):
    m = re.search(r"(\d+)\.(\d+)\.(\d+)", text or "")
    return tuple(int(x) for x in m.groups()) if m else None


def is_newer(remote: str, local: str = __version__) -> bool:
    r, l_ = parse_version(remote), parse_version(local)
    return bool(r and l_ and r > l_)


def check(timeout: float = 8.0):
    """Retourne {"version", "url", "notes"} si une version plus récente existe, sinon None."""
    req = urllib.request.Request(RELEASE_API, headers={"User-Agent": USER_AGENT,
                                                       "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = json.loads(r.read().decode("utf-8"))
    version = parse_version(data.get("name", "")) and ".".join(
        str(x) for x in parse_version(data.get("name", "")))
    if not version or not is_newer(version):
        return None
    asset = next((a for a in data.get("assets", []) if a.get("name") == "USBShareRadmin.exe"), {})
    url = asset.get("browser_download_url")
    digest = asset.get("digest") or ""
    if (url != "https://github.com/BSKP62/Biko/releases/download/usb-share-radmin-latest/USBShareRadmin.exe"
            or not re.fullmatch(r"sha256:[0-9a-f]{64}", digest)):
        url = None  # Une publication non vérifiable ne peut pas être installée automatiquement.
    return {"version": version, "url": url, "digest": digest, "notes": data.get("body", "")}


def can_self_update() -> bool:
    return getattr(sys, "frozen", False) and os.name == "nt"


def cleanup_old():
    """Supprime l'ancien .exe laissé par une mise à jour précédente."""
    if can_self_update():
        try:
            os.remove(sys.executable + ".old")
        except OSError:
            pass


def install(url: str, digest: str, progress=None):
    """Vérifier l’empreinte de la publication avant de remplacer le logiciel."""
    if not can_self_update():
        raise RuntimeError("Mise à jour automatique disponible seulement avec le .exe Windows.")
    exe = sys.executable
    old = exe + ".old"
    fd, tmp = tempfile.mkstemp(suffix=".exe", dir=os.path.dirname(exe))
    os.close(fd)
    try:
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=60) as r, open(tmp, "wb") as f:
            total = int(r.headers.get("Content-Length") or 0)
            done, sha = 0, hashlib.sha256()
            while chunk := r.read(256 * 1024):
                f.write(chunk)
                sha.update(chunk)
                done += len(chunk)
                if progress and total:
                    progress(done * 100 // total)
        if "sha256:" + sha.hexdigest() != digest or done < 1_000_000:
            raise RuntimeError("Empreinte de la mise à jour non conforme. Version actuelle conservée.")
        os.replace(exe, old)
        try:
            os.replace(tmp, exe)
            subprocess.Popen([exe] + sys.argv[1:], close_fds=True)
        except OSError:
            os.replace(old, exe)
            raise
    finally:
        if os.path.isfile(tmp):
            os.remove(tmp)
