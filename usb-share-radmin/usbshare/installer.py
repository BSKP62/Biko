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
