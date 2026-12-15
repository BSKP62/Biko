"""Installation automatique d'usbipd-win (outil de partage USB, côté PC qui partage).

Étapes : dernière version officielle sur GitHub -> téléchargement du .msi ->
vérification de la signature numérique Windows -> installation silencieuse.
Aucune information personnelle n'est envoyée (User-Agent générique).
"""

import json
import os
import platform
import tempfile
import urllib.request

from .backend import IS_WINDOWS, CommandError, run

USBIPD_LATEST_API = "https://api.github.com/repos/dorssel/usbipd-win/releases/latest"
USER_AGENT = "USBShareRadmin-installer"
MSI_OK_CODES = {0, 1641, 3010}   # 1641 / 3010 = succès, redémarrage demandé


def _arch_suffix() -> str:
    return "arm64.msi" if platform.machine().lower() in ("arm64", "aarch64") else "x64.msi"


def latest_usbipd_msi(timeout: float = 15.0):
    """(version, nom, url) du .msi officiel le plus récent pour cette architecture."""
    req = urllib.request.Request(USBIPD_LATEST_API, headers={
        "User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = json.loads(r.read().decode("utf-8"))
    suffix = _arch_suffix()
    for asset in data.get("assets", []):
        name = str(asset.get("name", ""))
        if name.lower().endswith(suffix):
            return data.get("tag_name", ""), name, asset["browser_download_url"]
    raise CommandError(f"Aucun installeur « {suffix} » trouvé dans la dernière version d'usbipd-win.")


def _download(url: str, dest: str, progress=None):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=60) as r, open(dest, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        while True:
            chunk = r.read(256 * 1024)
            if not chunk:
                break
            f.write(chunk)
            done += len(chunk)
            if progress and total:
                progress(min(99, done * 100 // total))


def check_signature(path: str) -> str:
    """Vérifie la signature Authenticode du fichier. Retourne le signataire, sinon CommandError."""
    ps = ("$s = Get-AuthenticodeSignature -LiteralPath $env:USBSHARE_FILE; "
          "Write-Output $s.Status; Write-Output $s.SignerCertificate.Subject")
    env_backup = os.environ.get("USBSHARE_FILE")
    os.environ["USBSHARE_FILE"] = path
    try:
        code, out = run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], timeout=60)
    finally:
        if env_backup is None:
            os.environ.pop("USBSHARE_FILE", None)
        else:
            os.environ["USBSHARE_FILE"] = env_backup
    lines = [line.strip() for line in out.splitlines() if line.strip()]
    status = lines[0] if lines else ""
    signer = lines[1] if len(lines) > 1 else ""
    if code != 0 or status != "Valid":
        raise CommandError(f"Signature numérique invalide ({status or 'inconnue'}) : installation annulée.")
    return signer


def install_usbipd(progress=None, log=None) -> str:
    """Télécharge, vérifie et installe usbipd-win. Retourne un résumé. Windows + admin requis."""
    if not IS_WINDOWS:
        raise CommandError("Installation automatique disponible uniquement sous Windows.\n"
                           "Sous Linux : sudo apt install linux-tools-generic hwdata")
    say = log or (lambda m: None)
    try:
        version, name, url = latest_usbipd_msi()
    except CommandError:
        raise
    except Exception as e:  # noqa: BLE001  (réseau, JSON…)
        raise CommandError(f"Impossible de contacter GitHub pour trouver usbipd-win : {e}")
    say(f"usbipd-win {version} : téléchargement de {name}…")
    folder = tempfile.mkdtemp(prefix="usbshare-")
    msi = os.path.join(folder, name)
    try:
        try:
            _download(url, msi, progress)
        except Exception as e:  # noqa: BLE001
            raise CommandError(f"Téléchargement impossible : {e}")
        if os.path.getsize(msi) < 500_000:
            raise CommandError("Fichier téléchargé trop petit : installation annulée.")
        signer = check_signature(msi)
        say(f"Signature vérifiée : {signer}")
        say("Installation en cours (environ 1 minute)…")
        log_path = os.path.join(folder, "install.log")
        code, out = run(["msiexec", "/i", msi, "/qn", "/norestart", "/l*v", log_path], timeout=600)
        if code not in MSI_OK_CODES:
            detail = ""
            try:
                with open(log_path, "r", encoding="utf-16", errors="replace") as f:
                    tail = f.read()[-1500:]
                detail = "\n" + tail
            except OSError:
                pass
            raise CommandError(f"L'installation a échoué (code {code}).{detail}")
        reboot = " Un redémarrage est recommandé." if code in (1641, 3010) else ""
        if progress:
            progress(100)
        return f"usbipd-win {version} installé.{reboot}"
    finally:
        for p in (msi, os.path.join(folder, "install.log")):
            try:
                os.remove(p)
            except OSError:
                pass
        try:
            os.rmdir(folder)
        except OSError:
            pass
