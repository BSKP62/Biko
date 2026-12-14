"""Icône dans la zone de notification (barre des tâches) + notifications.

Facultatif : nécessite les paquets `pystray` et `Pillow` (inclus dans le .exe).
Sans eux, l'application fonctionne normalement, sans icône.
"""

import threading

from . import APP_NAME


def _make_image(size: int = 64):
    from PIL import Image, ImageDraw
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    s = size / 64.0
    d.rounded_rectangle((2 * s, 2 * s, 62 * s, 62 * s), radius=14 * s, fill=(21, 101, 192))
    # symbole « USB » simplifié : tige + trois branches
    w = (255, 255, 255)
    d.line((32 * s, 12 * s, 32 * s, 50 * s), fill=w, width=int(4 * s))
    d.polygon([(32 * s, 8 * s), (26 * s, 16 * s), (38 * s, 16 * s)], fill=w)
    d.line((32 * s, 38 * s, 20 * s, 28 * s), fill=w, width=int(4 * s))
    d.line((20 * s, 28 * s, 20 * s, 22 * s), fill=w, width=int(4 * s))
    d.ellipse((16 * s, 17 * s, 24 * s, 25 * s), fill=w)
    d.line((32 * s, 32 * s, 44 * s, 24 * s), fill=w, width=int(4 * s))
    d.rectangle((41 * s, 17 * s, 47 * s, 23 * s), fill=w)
    d.ellipse((27 * s, 47 * s, 37 * s, 57 * s), fill=w)
    return img


class Tray:
    """Icône de notification. Les rappels sont exécutés dans le fil de l'icône :
    l'appelant doit les relayer vers le fil de l'interface."""

    def __init__(self, on_open, on_quit):
        self.on_open = on_open
        self.on_quit = on_quit
        self.icon = None
        self.available = False

    def start(self) -> bool:
        try:
            import pystray
            menu = pystray.Menu(
                pystray.MenuItem("Ouvrir", lambda *_: self.on_open(), default=True),
                pystray.MenuItem("Quitter", lambda *_: self.on_quit()),
            )
            self.icon = pystray.Icon("usbshare_radmin", _make_image(), APP_NAME, menu)
        except Exception:  # noqa: BLE001  (paquet absent ou pas d'environnement graphique)
            return False
        threading.Thread(target=self._run, daemon=True).start()
        self.available = True
        return True

    def _run(self):
        try:
            self.icon.run()
        except Exception:  # noqa: BLE001
            self.available = False

    def notify(self, message: str, title: str = APP_NAME):
        if self.icon is not None and self.available:
            try:
                self.icon.notify(message, title)
            except Exception:  # noqa: BLE001
                pass

    def set_tooltip(self, text: str):
        if self.icon is not None:
            try:
                self.icon.title = text[:120]
            except Exception:  # noqa: BLE001
                pass

    def stop(self):
        if self.icon is not None:
            try:
                self.icon.stop()
            except Exception:  # noqa: BLE001
                pass
