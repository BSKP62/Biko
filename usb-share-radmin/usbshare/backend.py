"""Pilotage des outils USB/IP.

Côté serveur (PC qui partage ses USB) :
  - Windows : usbipd-win  (https://github.com/dorssel/usbipd-win)
  - Linux   : usbip / usbipd (paquet linux-tools / usbip)

Côté client (PC qui utilise un USB distant) :
  - Windows : usbip-win2  (https://github.com/vadimgrn/usbip-win2)
  - Linux   : usbip + module vhci-hcd

Toutes les communications passent par TCP 3240, ce qui fonctionne directement
à travers Radmin VPN (réseau local virtuel 26.x.x.x).
"""

import glob
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass

IS_WINDOWS = os.name == "nt"
USBIP_PORT = 3240

URL_USBIPD_WIN = "https://github.com/dorssel/usbipd-win/releases"
URL_USBIP_WIN2 = "https://github.com/vadimgrn/usbip-win2/releases"
URL_RADMIN = "https://www.radmin-vpn.com/"


class CommandError(Exception):
    pass


# --------------------------------------------------------------------------- #
#  Exécution de commandes
# --------------------------------------------------------------------------- #

def _decode(data: bytes) -> str:
    if not data:
        return ""
    for enc in ("utf-8", "cp850", "cp1252"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def run(cmd, timeout: float = 30.0, env=None):
    """Exécute une commande, retourne (code_retour, sortie_combinée)."""
    kwargs = {"env": env} if env is not None else {}
    if IS_WINDOWS:
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    try:
        proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              stdin=subprocess.DEVNULL, timeout=timeout, **kwargs)
    except FileNotFoundError:
        raise CommandError(f"Programme introuvable : {cmd[0]}")
    except subprocess.TimeoutExpired:
        raise CommandError(f"Délai dépassé ({int(timeout)} s) : {' '.join(cmd)}")
    out = _decode(proc.stdout) + _decode(proc.stderr)
    return proc.returncode, out.strip()


def run_quiet(cmd):
    """Exécute une commande facultative ; ignore les erreurs (outil absent, etc.)."""
    try:
        return run(cmd, timeout=15)
    except CommandError as e:
        return 1, str(e)


def run_ok(cmd, timeout: float = 30.0) -> str:
    code, out = run(cmd, timeout)
    if code != 0:
        raise CommandError(out or f"Échec de la commande (code {code}) : {' '.join(cmd)}")
    return out


def is_admin() -> bool:
    if IS_WINDOWS:
        try:
            import ctypes
            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        except Exception:
            return False
    return hasattr(os, "geteuid") and os.geteuid() == 0


def relaunch_as_admin() -> bool:
    """Relance l'application avec les droits administrateur (UAC). Windows seulement."""
    if not IS_WINDOWS:
        return False
    import ctypes
    if getattr(sys, "frozen", False):
        exe, params = sys.executable, subprocess.list2cmdline(sys.argv[1:])
    else:
        exe = sys.executable
        params = subprocess.list2cmdline(["-m", "usbshare"] + sys.argv[1:])
    cwd = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    ret = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, params, cwd, 1)
    return ret > 32


def _which(names, extra_paths=()):
    for name in names:
        path = shutil.which(name)
        if path:
            return path
    for pattern in extra_paths:
        for path in sorted(glob.glob(pattern), reverse=True):
            if os.path.isfile(path):
                return path
    return None


def find_usbipd_win():
    pf = os.environ.get("ProgramFiles", r"C:\Program Files")
    return _which(["usbipd"], [os.path.join(pf, "usbipd-win", "usbipd.exe")])


def find_usbip():
    if IS_WINDOWS:
        pf = os.environ.get("ProgramFiles", r"C:\Program Files")
        return _which(["usbip"], [os.path.join(pf, "USBip", "usbip.exe"),
                                  os.path.join(pf, "usbip-win2", "usbip.exe")])
    return _which(["usbip"], ["/usr/sbin/usbip", "/usr/bin/usbip",
                              "/usr/lib/linux-tools/*/usbip"])


def find_linux_usbipd():
    return _which(["usbipd"], ["/usr/sbin/usbipd", "/usr/lib/linux-tools/*/usbipd"])


# --------------------------------------------------------------------------- #
#  Modèles
# --------------------------------------------------------------------------- #

@dataclass
class LocalDevice:
    busid: str
    vidpid: str
    description: str
    state: str          # texte brut affiché (« Shared », « Not shared », ...)

    @property
    def shared(self) -> bool:
        s = self.state.lower()
        return s.startswith("shared") or s.startswith("attached") or s == "partagé"


@dataclass
class RemoteDevice:
    busid: str
    description: str
    vidpid: str = ""


@dataclass
class ImportedDevice:
    port: str
    description: str
    host: str
    busid: str


# --------------------------------------------------------------------------- #
#  Analyse des sorties
# --------------------------------------------------------------------------- #

_BUSID = r"\d+-[\d.]+"
_VIDPID = r"[0-9a-fA-F]{4}:[0-9a-fA-F]{4}"

_RE_USBIPD_ROW = re.compile(
    rf"^\s*({_BUSID})\s+({_VIDPID})\s+(.+?)\s{{2,}}(\S.*?)\s*$")


def parse_usbipd_list(text: str):
    """Analyse la sortie de `usbipd list` (usbipd-win). Seule la section « Connected »."""
    devices = []
    section = None
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.endswith(":") and " " not in stripped[:-1]:
            section = stripped[:-1].lower()
            continue
        if section not in (None, "connected"):
            continue
        m = _RE_USBIPD_ROW.match(line)
        if m:
            devices.append(LocalDevice(m.group(1), m.group(2).lower(),
                                       m.group(3).strip(), m.group(4).strip()))
    return devices


_RE_LINUX_LOCAL_HEAD = re.compile(rf"^\s*-\s*busid\s+({_BUSID})\s*\(({_VIDPID})\)")


def parse_linux_local_list(text: str, shared_busids=()):
    """Analyse la sortie de `usbip list -l` (Linux)."""
    devices = []
    current = None
    for line in text.splitlines():
        m = _RE_LINUX_LOCAL_HEAD.match(line)
        if m:
            busid = m.group(1)
            current = LocalDevice(busid, m.group(2).lower(), "",
                                  "Shared" if busid in shared_busids else "Not shared")
            devices.append(current)
            continue
        if current is not None and not current.description and line.strip():
            desc = re.sub(rf"\s*\({_VIDPID}\)\s*$", "", line.strip())
            current.description = desc
    for d in devices:
        if not d.description:
            d.description = "Périphérique USB"
    return devices


# usbip-win2 centre le busid sur 11 colonnes : "    1-1    : Realtek… (0bda:8152)"
_RE_REMOTE_ROW = re.compile(rf"^\s*({_BUSID})\s*:\s*(.*?)\s*$")


def parse_remote_list(text: str):
    """Analyse la sortie de `usbip list -r <hôte>` (Linux et usbip-win2)."""
    devices = []
    for line in text.splitlines():
        m = _RE_REMOTE_ROW.match(line)
        if not m:
            continue
        desc = m.group(2)
        vm = re.search(rf"\(({_VIDPID})\)\s*$", desc)
        vidpid = vm.group(1).lower() if vm else ""
        if vm:
            desc = desc[:vm.start()].strip()
        devices.append(RemoteDevice(m.group(1), desc or "Périphérique USB", vidpid))
    return devices


_RE_PORT = re.compile(r"^\s*Port\s+(\d+)\s*:", re.IGNORECASE)
_RE_URL = re.compile(r"usbip://([^/\s]+)/(\S+)")


def parse_port_list(text: str):
    """Analyse la sortie de `usbip port` (périphériques importés)."""
    result = []
    current = None
    for line in text.splitlines():
        m = _RE_PORT.match(line)
        if m:
            current = ImportedDevice(str(int(m.group(1))), "", "", "")
            result.append(current)
            continue
        if current is None:
            continue
        u = _RE_URL.search(line)
        if u:
            hostport = u.group(1)
            host = hostport.rsplit(":", 1)[0] if hostport.count(":") == 1 else hostport
            current.host = host.strip("[]")
            current.busid = u.group(2)
        elif not current.description and line.strip() and "->" not in line:
            current.description = line.strip()
    return result


def _get(d: dict, *names, default=None):
    """Lecture d'une clé JSON sans tenir compte de la casse."""
    low = {k.lower(): v for k, v in d.items()}
    for n in names:
        if n.lower() in low:
            return low[n.lower()]
    return default


def parse_usbipd_state(text: str) -> dict:
    """Analyse `usbipd state` (JSON) -> {busid: ip_du_client} pour les périphériques utilisés."""
    import json
    try:
        data = json.loads(text[text.index("{"):]) if "{" in text else {}
    except ValueError:
        return {}
    users = {}
    for dev in _get(data, "Devices", default=[]) or []:
        if not isinstance(dev, dict):
            continue
        busid = _get(dev, "BusId")
        ip = _get(dev, "ClientIPAddress", "ClientIpAddress")
        if busid and ip:
            users[str(busid)] = str(ip).replace("::ffff:", "")
    return users


USBIPD_FIREWALL_RULE = "usbipd"   # règle créée par l'installeur d'usbipd-win (TCP 3240, LocalSubnet)


# --------------------------------------------------------------------------- #
#  Serveur : partager ses périphériques
# --------------------------------------------------------------------------- #

class ServerBackend:
    def __init__(self):
        self.refresh_tools()

    def refresh_tools(self):
        if IS_WINDOWS:
            self.tool = find_usbipd_win()
        else:
            self.tool = find_usbip()
            self.daemon = find_linux_usbipd()

    def available(self) -> bool:
        return self.tool is not None

    def tool_status(self) -> str:
        name = "usbipd-win" if IS_WINDOWS else "usbip (linux-tools)"
        if self.tool:
            return f"{name} : trouvé ({self.tool})"
        hint = URL_USBIPD_WIN if IS_WINDOWS else "sudo apt install linux-tools-generic hwdata  (ou paquet « usbip »)"
        return f"{name} : NON INSTALLÉ  ->  {hint}"

    def _require(self):
        if not self.tool:
            raise CommandError("L'outil serveur USB/IP n'est pas installé. Voir l'onglet Diagnostic.")

    def list_devices(self):
        self._require()
        if IS_WINDOWS:
            return parse_usbipd_list(run_ok([self.tool, "list"]))
        shared = set()
        drv = "/sys/bus/usb/drivers/usbip-host"
        if os.path.isdir(drv):
            shared = {n for n in os.listdir(drv) if re.fullmatch(_BUSID, n)}
        return parse_linux_local_list(run_ok([self.tool, "list", "-l"]), shared)

    def ensure_running(self):
        """Linux : charge le module et démarre le démon usbipd si nécessaire."""
        if IS_WINDOWS:
            return  # usbipd-win tourne comme service Windows
        run_quiet(["modprobe", "usbip-host"])
        code, _ = run_quiet(["pgrep", "-x", "usbipd"])
        if code != 0:
            if not self.daemon:
                raise CommandError("Démon usbipd introuvable (paquet linux-tools / usbip).")
            run_ok([self.daemon, "-D"])

    def share(self, busid: str, force: bool = False):
        self._require()
        if IS_WINDOWS:
            cmd = [self.tool, "bind", "--busid", busid]
            if force:
                cmd.append("--force")
            return run_ok(cmd)
        self.ensure_running()
        return run_ok([self.tool, "bind", "-b", busid])

    def users(self) -> dict:
        """{busid: IP du PC distant} pour les périphériques actuellement utilisés à distance."""
        if not self.tool:
            return {}
        if IS_WINDOWS:
            code, out = run([self.tool, "state"])
            return parse_usbipd_state(out) if code == 0 else {}
        return {}

    def release(self, busid: str):
        """Déconnecte le PC distant qui utilise ce périphérique (le partage reste actif)."""
        self._require()
        if IS_WINDOWS:
            return run_ok([self.tool, "detach", "--busid", busid])
        run_ok([self.tool, "unbind", "-b", busid])
        return run_ok([self.tool, "bind", "-b", busid])

    def apply_access(self, discovery_port: int, mode: str, allowed_ips):
        """Applique le contrôle d'accès dans le pare-feu Windows.

        mode "radmin" : tout le réseau Radmin peut se connecter (règle usbipd d'origine active).
        mode "list"   : seules les IP `allowed_ips` peuvent se connecter ; la règle d'origine
                        d'usbipd-win (qui autorise tout le sous-réseau local) est désactivée.
        """
        if not IS_WINDOWS:
            raise CommandError("Le contrôle d'accès automatique n'est disponible que sous Windows.")
        if mode == "list":
            if not allowed_ips:
                raise CommandError("Ajoutez au moins un PC autorisé.")
            out = self.open_firewall(discovery_port, allowed_ips)
            run_quiet(["netsh", "advfirewall", "firewall", "set", "rule",
                       f"name={USBIPD_FIREWALL_RULE}", "new", "enable=no"])
        else:
            out = self.open_firewall(discovery_port)
            run_quiet(["netsh", "advfirewall", "firewall", "set", "rule",
                       f"name={USBIPD_FIREWALL_RULE}", "new", "enable=yes"])
        return out

    def unshare(self, busid: str):
        self._require()
        if IS_WINDOWS:
            return run_ok([self.tool, "unbind", "--busid", busid])
        return run_ok([self.tool, "unbind", "-b", busid])

    def open_firewall(self, discovery_port: int, allowed_ips=None):
        """Autorise USB/IP (TCP 3240) depuis le réseau Radmin, ou seulement depuis `allowed_ips`.

        La découverte (UDP) reste ouverte à tout le réseau Radmin, pour être trouvé.
        """
        if not IS_WINDOWS:
            raise CommandError("Sous Linux, ouvrez le port TCP 3240 dans votre pare-feu "
                               "(ufw allow from 26.0.0.0/8 to any port 3240).")
        usbip_remote = ",".join(allowed_ips) if allowed_ips else "26.0.0.0/8"
        rules = [
            ("USB Share Radmin - USBIP", "TCP", USBIP_PORT, usbip_remote),
            ("USB Share Radmin - Decouverte", "UDP", discovery_port, "26.0.0.0/8"),
        ]
        out = []
        for name, proto, port, remote in rules:
            run_quiet(["netsh", "advfirewall", "firewall", "delete", "rule", f"name={name}"])
            out.append(run_ok(["netsh", "advfirewall", "firewall", "add", "rule",
                               f"name={name}", "dir=in", "action=allow",
                               f"protocol={proto}", f"localport={port}",
                               f"remoteip={remote}", "profile=any"]))
        return "\n".join(out)


# --------------------------------------------------------------------------- #
#  Client : utiliser un périphérique distant
# --------------------------------------------------------------------------- #

class ClientBackend:
    def __init__(self):
        self.refresh_tools()

    def refresh_tools(self):
        self.tool = find_usbip()

    def available(self) -> bool:
        return self.tool is not None

    def tool_status(self) -> str:
        name = "usbip-win2" if IS_WINDOWS else "usbip (linux-tools)"
        if self.tool:
            return f"{name} : trouvé ({self.tool})"
        hint = URL_USBIP_WIN2 if IS_WINDOWS else "sudo apt install linux-tools-generic hwdata  (ou paquet « usbip »)"
        return f"{name} : NON INSTALLÉ  ->  {hint}"

    def _require(self):
        if not self.tool:
            raise CommandError("L'outil client USB/IP n'est pas installé. Voir l'onglet Diagnostic.")

    def _prepare(self):
        if not IS_WINDOWS:
            run_quiet(["modprobe", "vhci-hcd"])

    def list_remote(self, host: str):
        self._require()
        code, out = run([self.tool, "list", "-r", host], timeout=20)
        devices = parse_remote_list(out)
        if code != 0 and not devices:
            raise CommandError(out or f"Impossible de lister les périphériques de {host}")
        return devices

    def attach(self, host: str, busid: str):
        self._require()
        self._prepare()
        cmd = [self.tool, "attach", "-r", host, "-b", busid]
        if IS_WINDOWS:   # usbip-win2 : pas de tentatives en arrière-plan, notre boucle de reconnexion s'en charge
            cmd.append("--once")
        return run_ok(cmd, timeout=45)

    def detach(self, port: str):
        self._require()
        return run_ok([self.tool, "detach", "-p", str(port)])

    def imported(self):
        self._require()
        self._prepare()
        code, out = run([self.tool, "port"])
        return parse_port_list(out)
