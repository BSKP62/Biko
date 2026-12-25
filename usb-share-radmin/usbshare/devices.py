"""Reconnaissance du type de périphérique USB (à partir du VID:PID et de la description)."""

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class DeviceType:
    key: str
    label: str
    realtime: bool = False      # sensible au délai réseau (audio/vidéo)
    note: str = ""


DIAG = DeviceType("diag", "Interface de diagnostic",
                  note="Lecture défauts / données OK ; jamais de programmation à distance.")
SERIAL = DeviceType("serial", "Série (diag possible)",
                    note="Puce USB-série : souvent un câble ou une valise de diagnostic.")
STORAGE = DeviceType("storage", "Stockage")
PRINTER = DeviceType("printer", "Imprimante")
SCANNER = DeviceType("scanner", "Scanner")
CAMERA = DeviceType("camera", "Caméra", realtime=True, note="Nécessite une connexion rapide et stable.")
AUDIO = DeviceType("audio", "Audio", realtime=True, note="Nécessite une connexion rapide et stable.")
KEYBOARD = DeviceType("keyboard", "Clavier")
MOUSE = DeviceType("mouse", "Souris")
HID = DeviceType("hid", "Périphérique d'entrée")
LICENSE = DeviceType("license", "Clé de licence (dongle)",
                     note="Vérifiez que la licence autorise l'usage à distance.")
MCU = DeviceType("mcu", "Microcontrôleur / carte")
BLUETOOTH = DeviceType("bluetooth", "Bluetooth")
PHONE = DeviceType("phone", "Téléphone / tablette",
                   note="Conserver ce périphérique sur le PC local pour le partage de connexion.")
NETWORK = DeviceType("network", "Carte réseau USB",
                     note="À partager seulement si elle est reliée à la voiture, pas si elle donne Internet.")
HUB = DeviceType("hub", "Hub USB")
OTHER = DeviceType("other", "Périphérique USB")

# Fabricants de puces USB-série très utilisées dans les câbles / valises de diagnostic
SERIAL_VIDS = {"0403", "1a86", "067b", "10c4", "04d8"}
# Fabricants de clés de licence
LICENSE_VIDS = {"0529", "064f", "096e", "04b9", "1bc0", "0471"}
PRINTER_VIDS = {"04f9", "04a9", "04b8", "03f0", "043d", "0924"}
MCU_VIDS = {"2341", "2a03", "1b4f", "239a", "2e8a"}
# Cartes réseau USB (les partager couperait Internet / Radmin sur le PC qui partage)
NETWORK_IDS = {"0bda:8150", "0bda:8151", "0bda:8152", "0bda:8153", "0bda:8155", "0bda:8156",
               "0b95:1790", "0b95:772a", "0b95:772b", "0b95:7720", "0b95:178a", "2357:0601",
               "0fe6:9700", "13b1:0041"}
# Quelques interfaces de diagnostic connues (VID:PID)
DIAG_IDS = {
    "0403:cc4d",  # Tactrix OpenPort 2.0 (J2534)
    "0403:d6da",  # Autocom/Delphi (certaines versions)
    "0403:fa24",
}

DIAG_WORDS = ("obd", "vci", "diag", "j2534", "passthru", "pass-thru", "elm327", "elm 327",
              "vcds", "hex-v2", "hex-net", "hex v2", "dcan", "d-can", "kkl", "k+can", "kline",
              "k-line", "ds150", "autocom", "delphi", "mongoose", "openport", "icom", "enet",
              "multiplexer", "can bus", "canbus", "vas", "xentry", "autel", "bosch kts",
              "kts", "texa", "actia", "scanner auto", "vag")

RULES = [
    (("fingerprint", "biometric"), HID),
    (("print",), PRINTER),
    (("scan",), SCANNER),
    (("mass storage", "disk", "flash", "sandisk", "kingston", "storage", "card reader",
      "lecteur de carte", "ssd", "hdd", "transcend", "lexar"), STORAGE),
    (("camera", "webcam", "video", "caméra", "uvc", "capture"), CAMERA),
    (("audio", "headset", "microphone", "speaker", "sound", "casque"), AUDIO),
    (("keyboard", "clavier"), KEYBOARD),
    (("mouse", "souris", "trackball"), MOUSE),
    (("sentinel", "hasp", "safenet", "codemeter", "wibu", "rockey", "dongle", "hardlock",
      "senselock", "marx"), LICENSE),
    (("arduino", "esp32", "raspberry", "pico", "stm32", "teensy"), MCU),
    (("bluetooth",), BLUETOOTH),
    (("hub",), HUB),
    (("serial", "uart", "com port", "(com", "ftdi", "ch340", "cp210", "pl2303", "usb-serial"), SERIAL),
    (("input device", "hid"), HID),
]


def _has(text: str, words) -> bool:
    """Vrai si un des mots apparaît en début de mot dans `text` (« vas » ≠ « canvas »)."""
    return any(re.search(r"(?<![a-z0-9])" + re.escape(w), text) for w in words)


NETWORK_WORDS = (
    "ethernet", "network", "wi-fi", "wifi", "wlan", "lan ", "family controller", "gbe",
    "gigabit", "fast ethernet", "nic ", "rndis", "802.11", "wireless", "sans fil",
    "réseau", "reseau", "tethering", "modem", "usb lan", "cdc ncm", "cdc ecm",
    "enet", "doip", "rtl815", "ax88179", "ax88772", "ndis",
)


def network_hint(vidpid, description):
    return ((vidpid or "").lower() in NETWORK_IDS
            or _has(" " + (description or "").lower() + " ", NETWORK_WORDS))


def phone_hint(description):
    text = " " + (description or "").lower() + " "
    return _has(text, ("iphone", "ipad", "apple mobile device", "android", "smartphone",
                       "téléphone", "telephone", "mobile phone", "mtp usb device", "usb tethering",
                       "partage de connexion", "samsung mobile", "google pixel"))


def protected_hint(dev):
    return phone_hint(dev.description) or network_hint(dev.vidpid, dev.description)


def diagnostic_candidate(devs):
    """Une interface de diagnostic identifiable, et aucune autre candidate."""
    options = [d for d in devs if classify(d.vidpid, d.description) is DIAG]
    return options[0] if len(options) == 1 else None


def classify(vidpid: str = "", description: str = "") -> DeviceType:
    vp = (vidpid or "").lower()
    vid = vp.split(":")[0] if ":" in vp else ""
    text = f" {(description or '').lower()} "
    if phone_hint(text):
        return PHONE
    if network_hint(vp, text):
        return NETWORK
    if vp in DIAG_IDS or _has(text, DIAG_WORDS):
        return DIAG
    if vid in LICENSE_VIDS:
        return LICENSE
    for words, dtype in RULES:
        if _has(text, words):
            return dtype
    if vid in SERIAL_VIDS:
        return SERIAL
    if vid in PRINTER_VIDS:
        return PRINTER
    if vid in MCU_VIDS:
        return MCU
    return OTHER
