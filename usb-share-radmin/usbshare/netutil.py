"""Outils réseau : détection de l'adresse Radmin VPN, test de connexion."""

import ipaddress
import socket
import statistics
import time
from dataclasses import dataclass

# Radmin VPN attribue des adresses dans 26.0.0.0/8.
RADMIN_NETWORK = ipaddress.ip_network("26.0.0.0/8")
RADMIN_BROADCAST = "26.255.255.255"


def is_radmin_ip(ip: str) -> bool:
    try:
        return ipaddress.ip_address(ip) in RADMIN_NETWORK
    except ValueError:
        return False


def local_ips() -> list:
    """Toutes les adresses IPv4 locales connues (hors loopback)."""
    ips = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except OSError:
        pass
    for target in ("26.0.0.1", "8.8.8.8"):
        ip = _source_ip_for(target)
        if ip:
            ips.add(ip)
    return sorted(ip for ip in ips if not ip.startswith("127."))


def _source_ip_for(target: str):
    """Adresse source que l'OS utiliserait pour joindre `target` (aucun paquet envoyé)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect((target, 9))
        return s.getsockname()[0]
    except OSError:
        return None
    finally:
        s.close()


def get_radmin_ip():
    """Adresse IP Radmin VPN de ce PC, ou None si Radmin VPN n'est pas connecté."""
    ip = _source_ip_for("26.0.0.1")
    if ip and is_radmin_ip(ip):
        return ip
    for ip in local_ips():
        if is_radmin_ip(ip):
            return ip
    return None


def tcp_check(host: str, port: int, timeout: float = 3.0) -> bool:
    """Vrai si un port TCP distant accepte la connexion."""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def valid_host(host: str) -> bool:
    host = host.strip()
    if not host:
        return False
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        pass
    # nom d'hôte simple
    return all(part and len(part) <= 63 and part.replace("-", "").isalnum()
               for part in host.split("."))


# --------------------------------------------------------------------------- #
#  Qualité de connexion (pour le diagnostic à distance)
# --------------------------------------------------------------------------- #

@dataclass
class Quality:
    level: int          # 0 injoignable, 1 mauvaise, 2 moyenne, 3 bonne, 4 excellente
    label: str
    color: str
    advice: str
    median_ms: float = 0.0
    jitter_ms: float = 0.0
    loss_pct: float = 0.0

    @property
    def short(self) -> str:
        if self.level == 0:
            return "—"
        return f"{self.median_ms:.0f} ms"

    @property
    def detail(self) -> str:
        if self.level == 0:
            return "Aucune réponse du port USB/IP (3240)."
        return (f"Délai {self.median_ms:.0f} ms  ·  variation {self.jitter_ms:.0f} ms  ·  "
                f"pertes {self.loss_pct:.0f} %")


GREEN, ORANGE, RED, GREY = "#1b7f3b", "#d17a00", "#c62828", "#757575"


def rate_quality(samples_ms: list, attempts: int) -> Quality:
    """Classe une série de mesures (en ms ; les échecs ne figurent pas dans la liste)."""
    if not samples_ms:
        return Quality(0, "Injoignable", GREY,
                       "L'autre PC ne répond pas : vérifiez Radmin VPN, usbipd-win et le pare-feu.")
    med = statistics.median(samples_ms)
    jitter = max(samples_ms) - min(samples_ms) if len(samples_ms) > 1 else 0.0
    loss = 100.0 * (attempts - len(samples_ms)) / attempts
    if loss > 0 or med >= 150 or jitter >= 60:
        q = Quality(1, "Mauvaise", RED,
                    "Risque de coupure : diagnostic déconseillé. Ne lancez aucun codage ni "
                    "programmation. Vérifiez que Radmin est en connexion directe (pas relais).")
    elif med >= 80 or jitter >= 30:
        q = Quality(2, "Moyenne", ORANGE,
                    "Lecture des défauts et données en direct possibles. Évitez le codage ; "
                    "jamais de programmation de calculateur.")
    elif med >= 40:
        q = Quality(3, "Bonne", GREEN,
                    "Diagnostic OK. La programmation de calculateur reste déconseillée à distance.")
    else:
        q = Quality(4, "Excellente", GREEN,
                    "Diagnostic OK. La programmation de calculateur reste déconseillée à distance.")
    q.median_ms, q.jitter_ms, q.loss_pct = med, jitter, loss
    return q


def measure_quality(host: str, port: int, attempts: int = 5,
                    timeout: float = 2.0, pause: float = 0.15) -> Quality:
    """Mesure le délai d'ouverture de connexion TCP (≈ un aller-retour réseau).

    Une première connexion « d'échauffement » n'est pas comptée : elle inclut souvent
    des délais de mise en route (pile réseau, ARP, tunnel Radmin qui se réveille).
    """
    try:
        with socket.create_connection((host, port), timeout=timeout):
            pass
    except OSError:
        pass
    samples = []
    for i in range(attempts):
        start = time.perf_counter()
        try:
            with socket.create_connection((host, port), timeout=timeout):
                samples.append((time.perf_counter() - start) * 1000.0)
        except OSError:
            pass
        if i < attempts - 1:
            time.sleep(pause)
    return rate_quality(samples, attempts)
