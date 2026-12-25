"""Préparer les deux installateurs x64 avant compilation Windows. Aucun lancement."""
import hashlib
from pathlib import Path
import urllib.request

PACKAGES = (
    ("dorssel/usbipd-win", "v5.3.0", "usbipd-win_5.3.0_x64.msi",
     "1c984914aec944de19b64eff232421439629699f8138e3ddc29301175bc6d938"),
    ("vadimgrn/usbip-win2", "v.0.9.8.1", "USBip-0.9.8.1-x64.exe",
     "38cad6d4432b52d5bb9409d9ad03b72fdffc4ada4cd3a48fbeca1a2752a8518a"),
)


def prepare():
    folder = Path(__file__).resolve().parent / "bundled"
    folder.mkdir(exist_ok=True)
    for repo, tag, filename, digest in PACKAGES:
        target = folder / filename
        if not target.is_file():
            url = f"https://github.com/{repo}/releases/download/{tag}/{filename}"
            with urllib.request.urlopen(url, timeout=100) as response:
                data = response.read()
        else:
            data = target.read_bytes()
        if hashlib.sha256(data).hexdigest() != digest:
            raise RuntimeError(f"Empreinte invalide pour {filename}. Compilation annulée.")
        if not target.is_file():
            target.write_bytes(data)
        print("OK", filename)
    for filename in ("SOURCES.txt", "LICENCE-usbipd-win.txt", "LICENCE-usbip-win2.txt"):
        if not (folder / filename).is_file():
            raise FileNotFoundError(filename)


if __name__ == "__main__":
    prepare()
