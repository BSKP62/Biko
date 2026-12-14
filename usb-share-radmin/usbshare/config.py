"""Sauvegarde des préférences (nom du PC, hôtes favoris, reconnexions automatiques)."""

import json
import os
import socket


def _config_path() -> str:
    if os.name == "nt":
        base = os.environ.get("APPDATA") or os.path.expanduser("~")
        folder = os.path.join(base, "USBShareRadmin")
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
        folder = os.path.join(base, "usbshare-radmin")
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, "config.json")


DEFAULTS = {
    "name": "",
    "announce": True,
    "favorites": [],          # liste d'IP / noms d'hôtes
    "auto_reconnect": [],     # liste de {"host":..., "busid":..., "desc":...}
}


class Config:
    def __init__(self):
        self.path = _config_path()
        self.data = dict(DEFAULTS)
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                loaded = json.load(f)
            if isinstance(loaded, dict):
                self.data.update({k: v for k, v in loaded.items() if k in DEFAULTS})
        except (OSError, ValueError):
            pass
        if not self.data["name"]:
            self.data["name"] = socket.gethostname()

    def save(self):
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.data, f, indent=2, ensure_ascii=False)
        os.replace(tmp, self.path)

    def __getitem__(self, key):
        return self.data[key]

    def __setitem__(self, key, value):
        self.data[key] = value
        self.save()

    # -- helpers -------------------------------------------------------- #
    def add_favorite(self, host: str):
        if host not in self.data["favorites"]:
            self.data["favorites"].append(host)
            self.save()

    def remove_favorite(self, host: str):
        if host in self.data["favorites"]:
            self.data["favorites"].remove(host)
            self.save()

    def remember(self, host: str, busid: str, desc: str):
        self.forget(host, busid, save=False)
        self.data["auto_reconnect"].append({"host": host, "busid": busid, "desc": desc})
        self.save()

    def forget(self, host: str, busid: str, save: bool = True):
        self.data["auto_reconnect"] = [e for e in self.data["auto_reconnect"]
                                       if not (e["host"] == host and e["busid"] == busid)]
        if save:
            self.save()
