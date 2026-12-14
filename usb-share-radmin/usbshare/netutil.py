"""Outils réseau : détection de l'adresse Radmin VPN, test de connexion."""

import ipaddress
import socket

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
