"""Sauvegarde des préférences (nom du PC, hôtes favoris, reconnexions automatiques)."""

import copy
import json
import os
import socket


def config_dir() -> str:
    return os.path.dirname(_config_path())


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
    "aliases": {},            # "vid:pid@busid" -> surnom donné au périphérique
    "auto_share": [],         # liste de "vid:pid" partagés automatiquement au branchement
    "access_mode": "radmin",  # "radmin" (tout le réseau Radmin) ou "list" (PC autorisés)
    "allowed_ips": [],        # IP autorisées si access_mode == "list"
    "minimize_to_tray": True,
    "notifications": True,
    "check_updates": True,
}


class Config:
    def __init__(self):
        self.path = _config_path()
        self.data = copy.deepcopy(DEFAULTS)
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                loaded = json.load(f)
            if isinstance(loaded, dict):
                self.data.update({k: v for k, v in loaded.items() if k in DEFAULTS})
        except (OSError, ValueError):
            pass
        # Une autorisation donnée à un modèle ne vaut pas pour tous ses exemplaires.
        from .devices import NETWORK_IDS
        rules = self.data["auto_share"]
        self.data["auto_share"] = [v.lower() for v in rules
                                   if isinstance(v, str) and v.lower() not in NETWORK_IDS] if isinstance(rules, list) else []
        # Une ancienne entrée sans identifiant de modèle ne doit jamais lancer une connexion.
        entries = self.data["auto_reconnect"]
        if not isinstance(entries, list):
            entries = []
        self.data["auto_reconnect"] = [
            e for e in entries if isinstance(e, dict)
            and all(isinstance(e.get(k), str) and e[k] for k in ("host", "busid", "vidpid"))
        ]
        self.skipped_reconnects = len(entries) - len(self.data["auto_reconnect"])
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
        previous = self.data.get(key)
        self.data[key] = value
        try:
            self.save()
        except OSError:
            self.data[key] = previous
            raise

    # -- helpers -------------------------------------------------------- #
    def add_favorite(self, host: str):
        if host not in self.data["favorites"]:
            self.data["favorites"].append(host)
            self.save()

    def remove_favorite(self, host: str):
        if host in self.data["favorites"]:
            self.data["favorites"].remove(host)
            self.save()

    def remember(self, host: str, busid: str, desc: str, vidpid: str):
        self.forget(host, busid, save=False)
        self.data["auto_reconnect"].append({"host": host, "busid": busid, "desc": desc, "vidpid": vidpid})
        self.save()

    def forget(self, host: str, busid: str, save: bool = True):
        self.data["auto_reconnect"] = [e for e in self.data["auto_reconnect"]
                                       if not (e["host"] == host and e["busid"] == busid)]
        if save:
            self.save()

    # -- surnoms ---------------------------------------------------------- #
    @staticmethod
    def alias_key(vidpid: str, busid: str) -> str:
        return f"{vidpid.lower()}@{busid}"

    def alias(self, vidpid: str, busid: str) -> str:
        return self.data["aliases"].get(self.alias_key(vidpid, busid), "")

    def set_alias(self, vidpid: str, busid: str, name: str):
        key = self.alias_key(vidpid, busid)
        if name:
            self.data["aliases"][key] = name[:50]
        else:
            self.data["aliases"].pop(key, None)
        self.save()

    def toggle_auto_share(self, vidpid: str) -> bool:
        vidpid = vidpid.lower()
        rules = self.data["auto_share"]
        if vidpid in rules:
            rules.remove(vidpid)
            on = False
        else:
            rules.append(vidpid)
            on = True
        self.save()
        return on
