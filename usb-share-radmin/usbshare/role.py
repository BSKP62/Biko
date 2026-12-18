"""Rôle choisi par le lien de téléchargement (nom du .exe)."""
import os
import sys


def detect_role(argv=None, exe=None) -> str:
    """Rôle choisi par le lien téléchargé : "share" (PC qui partage), "use" (technicien) ou ""."""
    argv = sys.argv if argv is None else argv
    for a in argv[1:]:
        if a.startswith("--role="):
            v = a.split("=", 1)[1].lower()
            return "share" if v.startswith("partage") else "use" if v.startswith("tech") else ""
    name = os.path.basename(exe if exe is not None else sys.executable).lower()
    if "partage" in name:
        return "share"
    if "technicien" in name:
        return "use"
    return ""
