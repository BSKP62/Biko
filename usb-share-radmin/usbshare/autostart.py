"""Démarrage automatique avec Windows via le Planificateur de tâches.

Une tâche « à l'ouverture de session » avec les privilèges les plus élevés permet
de lancer le logiciel en administrateur sans fenêtre UAC à chaque démarrage.
"""

import os
import sys

from .backend import IS_WINDOWS, CommandError, run, run_ok

TASK_NAME = "USB Share Radmin"


def _command() -> str:
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --tray'
    pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    if not os.path.isfile(pyw):
        pyw = sys.executable
    script = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "run.py")
    return f'"{pyw}" "{script}" --tray'


def supported() -> bool:
    return IS_WINDOWS


def is_enabled() -> bool:
    if not IS_WINDOWS:
        return False
    try:
        code, _ = run(["schtasks", "/query", "/tn", TASK_NAME])
    except CommandError:
        return False
    return code == 0


def enable():
    if not IS_WINDOWS:
        raise CommandError("Démarrage automatique disponible uniquement sous Windows.")
    return run_ok(["schtasks", "/create", "/tn", TASK_NAME, "/tr", _command(),
                   "/sc", "onlogon", "/rl", "highest", "/f"])


def disable():
    if not IS_WINDOWS:
        return ""
    return run_ok(["schtasks", "/delete", "/tn", TASK_NAME, "/f"])
