"""Installation automatique des outils USB/IP, inclus dans le .exe.

- usbipd-win  : pour PARTAGER ses USB (PC où le câble est branché)
- usbip-win2  : pour UTILISER un USB distant (PC du technicien)

Les installeurs officiels sont embarqués dans USBShareRadmin.exe (dossier « bundled »).
S'ils sont absents (version de développement), la dernière version officielle est
téléchargée depuis GitHub. Dans tous les cas, la signature numérique Windows est
vérifiée avant l'installation silencieuse. Aucune information personnelle n'est envoyée.

Licences : usbipd-win et usbip-win2 sont des logiciels libres (GPL-3.0), redistribués
sans modification. Sources : https://github.com/dorssel/usbipd-win
et https://github.com/vadimgrn/usbip-win2
"""

import glob
import json
import os
import platform
import re
import shutil
import sys
import tempfile
import urllib.request

from .backend import IS_WINDOWS, CommandError, run

USER_AGENT = "USBShareRadmin-installer"
MSI_OK_CODES = {0, 1641, 3010}   # 1641 / 3010 = succès, redémarrage demandé

TOOLS = {
    "usbipd": {"label": "usbipd-win", "repo": "dorssel/usbipd-win", "ext": ".msi",
               "role": "partager vos USB"},
    "usbip-win2": {"label": "usbip-win2", "repo": "vadimgrn/usbip-win2", "ext": ".exe",
                   "role": "utiliser un USB distant"},
}


def _arch() -> str:
    return "arm64" if platform.machine().lower() in ("arm64", "aarch64") else "x64"


def bundled_dir() -> str:
    base = getattr(sys, "_MEIPASS", None) or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, "bundled")


def find_bundled(tool: str):
    """Chemin de l'installeur embarqué pour cette architecture, ou None."""
    t = TOOLS[tool]
    pattern = os.path.join(bundled_dir(), f"*{_arch()}{t['ext']}")
    for path in sorted(glob.glob(pattern)):
        if os.path.basename(path).lower().startswith(t["label"].split("-")[0].lower()):
            return path
    return None


def _version_of(name: str) -> str:
    m = re.search(r"(\d+\.\d+\.\d+(?:\.\d+)?)", name)
    return m.group(1) if m else ""


def latest_asset(tool: str, timeout: float = 15.0):
    """(version, nom, url) de l'installeur officiel le plus récent pour cette architecture."""
    t = TOOLS[tool]
    req = urllib.request.Request(f"https://api.github.com/repos/{t['repo']}/releases/latest", headers={
        "User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = json.loads(r.read().decode("utf-8"))
    suffix = f"{_arch()}{t['ext']}"
    for asset in data.get("assets", []):
        name = str(asset.get("name", ""))
        if name.lower().endswith(suffix):
            return data.get("tag_name", "").lstrip("v"), name, asset["browser_download_url"]
    raise CommandError(f"Aucun installeur « {suffix} » trouvé pour {t['label']}.")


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


def _winverifytrust(path: str) -> int:
    """Vérifie la signature Authenticode avec l'API Windows WinVerifyTrust. 0 = signature valide."""
    import ctypes
    from ctypes import wintypes

    class GUID(ctypes.Structure):
        _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD),
                    ("Data3", wintypes.WORD), ("Data4", ctypes.c_ubyte * 8)]

    class WINTRUST_FILE_INFO(ctypes.Structure):
        _fields_ = [("cbStruct", wintypes.DWORD), ("pcwszFilePath", wintypes.LPCWSTR),
                    ("hFile", wintypes.HANDLE), ("pgKnownSubject", ctypes.POINTER(GUID))]

    class WINTRUST_DATA(ctypes.Structure):
        _fields_ = [("cbStruct", wintypes.DWORD), ("pPolicyCallbackData", ctypes.c_void_p),
                    ("pSIPClientData", ctypes.c_void_p), ("dwUIChoice", wintypes.DWORD),
                    ("fdwRevocationChecks", wintypes.DWORD), ("dwUnionChoice", wintypes.DWORD),
                    ("pFile", ctypes.POINTER(WINTRUST_FILE_INFO)), ("dwStateAction", wintypes.DWORD),
                    ("hWVTStateData", wintypes.HANDLE), ("pwszURLReference", wintypes.LPWSTR),
                    ("dwProvFlags", wintypes.DWORD), ("dwUIContext", wintypes.DWORD),
                    ("pSignatureSettings", ctypes.c_void_p)]

    WTD_UI_NONE, WTD_REVOKE_NONE, WTD_CHOICE_FILE = 2, 0, 1
    WTD_STATEACTION_VERIFY, WTD_STATEACTION_CLOSE = 1, 2
    action = GUID(0x00AAC56B, 0xCD44, 0x11D0,
                  (ctypes.c_ubyte * 8)(0x8C, 0xC2, 0x00, 0xC0, 0x4F, 0xC2, 0x95, 0xEE))
    finfo = WINTRUST_FILE_INFO(ctypes.sizeof(WINTRUST_FILE_INFO), path, None, None)
    data = WINTRUST_DATA()
    data.cbStruct = ctypes.sizeof(WINTRUST_DATA)
    data.dwUIChoice = WTD_UI_NONE
    data.fdwRevocationChecks = WTD_REVOKE_NONE
    data.dwUnionChoice = WTD_CHOICE_FILE
    data.pFile = ctypes.pointer(finfo)
    data.dwStateAction = WTD_STATEACTION_VERIFY
    fn = ctypes.windll.wintrust.WinVerifyTrust
    fn.argtypes = [wintypes.HWND, ctypes.POINTER(GUID), ctypes.c_void_p]
    fn.restype = ctypes.c_long
    result = fn(None, ctypes.byref(action), ctypes.byref(data))
    data.dwStateAction = WTD_STATEACTION_CLOSE
    fn(None, ctypes.byref(action), ctypes.byref(data))
    return result & 0xFFFFFFFF


def _signer_name(path: str) -> str:
    """Nom du signataire (informatif, via PowerShell ; vide en cas d'échec)."""
    env = {k: v for k, v in os.environ.items() if k.upper() != "PSMODULEPATH"}
    env["USBSHARE_FILE"] = path
    try:
        code, out = run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                         "(Get-AuthenticodeSignature -LiteralPath $env:USBSHARE_FILE)"
                         ".SignerCertificate.Subject"], timeout=60, env=env)
    except CommandError:
        return ""
    line = out.strip().splitlines()[0] if code == 0 and out.strip() else ""
    return line if line.startswith("CN=") or "CN=" in line else ""


def check_signature(path: str) -> str:
    """Vérifie que le fichier porte une signature numérique valide. Retourne le signataire."""
    result = _winverifytrust(path)
    if result != 0:
        raise CommandError(f"Signature numérique invalide (code 0x{result:08X}) : installation annulée.")
    return _signer_name(path) or "signature Windows valide"


def install(tool: str, progress=None, log=None) -> str:
    """Installe `tool` ("usbipd" ou "usbip-win2"). Retourne un résumé. Windows + admin requis."""
    if not IS_WINDOWS:
        raise CommandError("Installation automatique disponible uniquement sous Windows.\n"
                           "Sous Linux : sudo apt install linux-tools-generic hwdata")
    t = TOOLS[tool]
    say = log or (lambda m: None)
    folder = tempfile.mkdtemp(prefix="usbshare-")
    log_path = os.path.join(folder, "install.log")
    try:
        bundled = find_bundled(tool)
        if bundled:
            name = os.path.basename(bundled)
            version = _version_of(name)
            target = os.path.join(folder, name)
            shutil.copyfile(bundled, target)
            say(f"{t['label']} {version} : installeur inclus dans le logiciel.")
            if progress:
                progress(30)
        else:
            try:
                version, name, url = latest_asset(tool)
            except CommandError:
                raise
            except Exception as e:  # noqa: BLE001  (réseau, JSON…)
                raise CommandError(f"Impossible de contacter GitHub pour trouver {t['label']} : {e}")
            say(f"{t['label']} {version} : téléchargement de {name}…")
            target = os.path.join(folder, name)
            try:
                _download(url, target, progress)
            except Exception as e:  # noqa: BLE001
                raise CommandError(f"Téléchargement impossible : {e}")
        if os.path.getsize(target) < 500_000:
            raise CommandError("Installeur trop petit (fichier abîmé) : installation annulée.")
        signer = check_signature(target)
        say(f"Signature vérifiée : {signer}")
        say("Installation en cours (environ 1 minute)…")
        if t["ext"] == ".msi":
            code, _ = run(["msiexec", "/i", target, "/qn", "/norestart", "/l*v", log_path], timeout=600)
            ok, reboot = code in MSI_OK_CODES, code in (1641, 3010)
        else:   # installeur Inno Setup (usbip-win2)
            code, _ = run([target, "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART",
                           f"/LOG={log_path}"], timeout=600)
            ok, reboot = code == 0, True   # pilote installé : redémarrage conseillé
        if not ok:
            detail = ""
            for enc in ("utf-16", "utf-8"):
                try:
                    with open(log_path, "r", encoding=enc, errors="replace") as f:
                        detail = "\n" + f.read()[-1500:]
                    break
                except (OSError, UnicodeError):
                    continue
            raise CommandError(f"L'installation de {t['label']} a échoué (code {code}).{detail}")
        if progress:
            progress(100)
        return f"{t['label']} {version} installé." + (" Un redémarrage du PC est recommandé." if reboot else "")
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def install_usbipd(progress=None, log=None) -> str:
    return install("usbipd", progress, log)


def install_usbip_win2(progress=None, log=None) -> str:
    return install("usbip-win2", progress, log)
