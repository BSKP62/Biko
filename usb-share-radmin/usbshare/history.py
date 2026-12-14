"""Historique d'utilisation (qui a utilisé quel appareil, quand) + journal sur disque."""

import csv
import os
import threading
import time

from .config import config_dir

MAX_MEMORY = 500
LOG_MAX_BYTES = 1_000_000


class History:
    FIELDS = ("date", "evenement", "appareil", "pc", "details")

    def __init__(self, folder=None):
        folder = folder or config_dir()
        self.path = os.path.join(folder, "historique.csv")
        self.entries = []
        self._lock = threading.Lock()
        try:
            with open(self.path, "r", encoding="utf-8-sig", newline="") as f:
                rows = list(csv.DictReader(f, delimiter=";"))
            self.entries = [tuple(r.get(k, "") for k in self.FIELDS) for r in rows][-MAX_MEMORY:]
        except (OSError, csv.Error):
            pass

    def add(self, event: str, device: str = "", pc: str = "", details: str = ""):
        row = (time.strftime("%Y-%m-%d %H:%M:%S"), event, device, pc, details)
        with self._lock:
            self.entries.append(row)
            del self.entries[:-MAX_MEMORY]
            new = not os.path.exists(self.path)
            try:
                with open(self.path, "a", encoding="utf-8-sig" if new else "utf-8", newline="") as f:
                    w = csv.writer(f, delimiter=";")
                    if new:
                        w.writerow(self.FIELDS)
                    w.writerow(row)
            except OSError:
                pass
        return row

    def export(self, dest: str):
        with self._lock:
            rows = list(self.entries)
        with open(dest, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f, delimiter=";")    # « ; » : ouvre directement dans Excel (FR)
            w.writerow(self.FIELDS)
            w.writerows(rows)

    def clear(self):
        with self._lock:
            self.entries = []
            try:
                os.remove(self.path)
            except OSError:
                pass


class LogFile:
    """Journal texte avec rotation simple (usbshare.log -> usbshare.log.1)."""

    def __init__(self, folder=None):
        self.path = os.path.join(folder or config_dir(), "usbshare.log")
        self._lock = threading.Lock()

    def write(self, line: str):
        with self._lock:
            try:
                if os.path.exists(self.path) and os.path.getsize(self.path) > LOG_MAX_BYTES:
                    os.replace(self.path, self.path + ".1")
                with open(self.path, "a", encoding="utf-8") as f:
                    f.write(time.strftime("%Y-%m-%d ") + line.rstrip() + "\n")
            except OSError:
                pass
