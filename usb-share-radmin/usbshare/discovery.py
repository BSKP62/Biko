"""Découverte automatique des PC qui partagent des USB sur le réseau Radmin VPN.

Petit protocole JSON sur UDP :
  - un serveur qui partage diffuse régulièrement une « annonce » (broadcast
    26.255.255.255 sur Radmin) ;
  - un client peut aussi envoyer une « requête » directement à une IP, le
    serveur lui répond par une annonce (utile si les broadcasts sont bloqués).
"""

import json
import re
import socket
import threading
import time
from dataclasses import dataclass, field

from . import netutil

DISCOVERY_PORT = 32401
MAGIC = "usbshare-radmin/1"
ANNOUNCE_INTERVAL = 5.0
PEER_TIMEOUT = 20.0
MAX_DEVICES = 12
# Messages applicatifs autorisés entre PC (en plus de query/announce)
APP_MESSAGES = {"release_request", "release_reply"}


@dataclass
class Peer:
    ip: str
    name: str
    devices: list = field(default_factory=list)   # [{"busid":..., "desc":...}]
    last_seen: float = 0.0
    sharing: bool = True


class Discovery:
    def __init__(self, get_name, get_shared_devices, on_peer, log=print, on_message=None):
        """
        get_name()           -> nom de ce PC
        get_shared_devices() -> liste de dict {"busid", "desc"} actuellement partagés
        on_peer(Peer)        -> appelé (depuis un thread) à chaque annonce reçue
        on_message(kind, msg, ip) -> appelé pour les messages applicatifs (APP_MESSAGES)
        """
        self.on_message = on_message
        self.get_name = get_name
        self.get_shared_devices = get_shared_devices
        self.on_peer = on_peer
        self.log = log
        self.announce_enabled = False
        self._sock = None
        self._stop = threading.Event()
        self._own_ips = set()

    # ------------------------------------------------------------------ #
    def start(self):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        try:
            s.bind(("", DISCOVERY_PORT))
        except OSError as e:
            self.log(f"Découverte : port UDP {DISCOVERY_PORT} indisponible ({e}). "
                     "Découverte automatique désactivée, utilisez l'IP manuelle.")
            s.close()
            return False
        s.settimeout(1.0)
        self._sock = s
        self._own_ips = set(netutil.local_ips())
        threading.Thread(target=self._recv_loop, daemon=True).start()
        threading.Thread(target=self._announce_loop, daemon=True).start()
        return True

    def stop(self):
        self._stop.set()
        if self._sock:
            try:
                self._sock.close()
            except OSError:
                pass

    # ------------------------------------------------------------------ #
    def _payload(self, kind: str) -> bytes:
        msg = {"magic": MAGIC, "t": kind}
        if kind == "announce":
            devs = []
            if self.announce_enabled:
                for d in self.get_shared_devices()[:MAX_DEVICES]:
                    item = {"busid": d["busid"], "desc": d["desc"][:50]}
                    for key, size in (("alias", 40), ("vidpid", 9), ("user", 45)):
                        if d.get(key):
                            item[key] = str(d[key])[:size]
                    devs.append(item)
            msg.update(name=self.get_name()[:40], devices=devs,
                       sharing=self.announce_enabled)
        return json.dumps(msg, ensure_ascii=False).encode("utf-8")

    def _send(self, data: bytes, addr: str, port: int = DISCOVERY_PORT):
        if not self._sock:
            return
        try:
            self._sock.sendto(data, (addr, port))
        except OSError:
            pass

    def broadcast_announce(self):
        if netutil.get_radmin_ip():
            self._send(self._payload("announce"), netutil.RADMIN_BROADCAST)

    def send_message(self, host: str, kind: str, **fields):
        """Envoie un message applicatif (ex. demande de libération) à `host`."""
        if kind not in APP_MESSAGES:
            raise ValueError(kind)
        msg = {"magic": MAGIC, "t": kind, "name": self.get_name()[:40]}
        msg.update({k: (str(v)[:80] if isinstance(v, str) else v) for k, v in fields.items()})
        self._send(json.dumps(msg, ensure_ascii=False).encode("utf-8"), host)

    def query(self, host: str):
        """Demande directement à `host` ce qu'il partage."""
        self._send(self._payload("query"), host)

    def query_all(self):
        if netutil.get_radmin_ip():
            self._send(self._payload("query"), netutil.RADMIN_BROADCAST)

    # ------------------------------------------------------------------ #
    def _announce_loop(self):
        while not self._stop.is_set():
            if self.announce_enabled:
                self.broadcast_announce()
            self._stop.wait(ANNOUNCE_INTERVAL)

    def _recv_loop(self):
        refresh_own = 0.0
        while not self._stop.is_set():
            try:
                data, (ip, src_port) = self._sock.recvfrom(8192)
            except socket.timeout:
                continue
            except OSError:
                if self._stop.is_set():
                    return
                time.sleep(0.5)
                continue
            if time.time() > refresh_own:
                self._own_ips = set(netutil.local_ips())
                refresh_own = time.time() + 30
            if ip in self._own_ips:
                continue
            try:
                msg = json.loads(data.decode("utf-8"))
            except (UnicodeDecodeError, ValueError):
                continue
            if not isinstance(msg, dict) or msg.get("magic") != MAGIC:
                continue
            kind = msg.get("t")
            if not isinstance(kind, str):
                continue
            if kind == "query":
                if self.announce_enabled:
                    self._send(self._payload("announce"), ip, src_port)
            elif kind == "announce":
                values = msg.get("devices")
                if not isinstance(values, list):
                    continue
                devices = []
                for item in values[:MAX_DEVICES]:
                    if not isinstance(item, dict):
                        continue
                    key = item.get("busid")
                    if not isinstance(key, str) or not re.fullmatch(r"\d+-\d+(?:\.\d+)*", key):
                        continue
                    devices.append({k: str(item[k])[:80] for k in ("busid", "alias", "desc", "vidpid", "user")
                                    if k in item})
                peer = Peer(ip=ip, name=str(msg.get("name", ip))[:40],
                            devices=devices, last_seen=time.time(),
                            sharing=bool(msg.get("sharing", True)))
                try:
                    self.on_peer(peer)
                except Exception:
                    pass
            elif kind in APP_MESSAGES and self.on_message:
                try:
                    self.on_message(kind, msg, ip)
                except Exception:
                    pass
