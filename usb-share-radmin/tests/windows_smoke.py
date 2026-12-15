"""Test de fumée sur un vrai Windows (exécuté par GitHub Actions).

Vérifie, avec usbipd-win et usbip-win2 réellement installés :
  - détection des outils, droits admin, IP locales ;
  - lecture des USB locaux (usbipd list) ;
  - création des règles de pare-feu ;
  - interrogation du service usbipd local par le client (usbip list -r 127.0.0.1) ;
  - lecture des ports importés (usbip port) ;
  - découverte UDP (requête -> annonce) ;
  - ouverture de l'interface graphique complète + captures d'écran.
Écrit un rapport dans smoke-report.txt et des captures smoke-*.png.
"""

import json
import os
import socket
import sys
import time
import traceback

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from usbshare import backend, netutil  # noqa: E402

OUT = os.environ.get("SMOKE_OUT", os.getcwd())
report = []
failures = []


def check(name, func, required=True):
    try:
        res = func()
        report.append(f"[OK]   {name}: {res}")
        return res
    except Exception as e:  # noqa: BLE001
        report.append(f"[{'FAIL' if required else 'WARN'}] {name}: {type(e).__name__}: {e}")
        if required:
            failures.append(name)
        return None


server = backend.ServerBackend()
client = backend.ClientBackend()


def auto_install():
    """L'installation d'usbipd-win est faite par le logiciel lui-même (machine vierge)."""
    from usbshare import installer
    if server.available():
        raise RuntimeError(f"usbipd-win était déjà installé ({server.tool}) : test non significatif")
    steps = []
    summary = installer.install_usbipd(log=steps.append)
    server.refresh_tools()
    if not server.available():
        raise RuntimeError("usbipd.exe introuvable après installation")
    for _ in range(30):                      # le service démarre en quelques secondes
        if netutil.tcp_check("127.0.0.1", 3240, timeout=1):
            break
        time.sleep(1)
    else:
        raise RuntimeError("le service usbipd n'écoute pas sur le port 3240")
    return summary + " | " + " | ".join(steps)


def unsigned_rejected():
    from usbshare import installer
    fake = os.path.join(OUT, "faux-installeur.msi")
    with open(fake, "wb") as f:
        f.write(b"MZ" + os.urandom(4096))
    try:
        installer.check_signature(fake)
    except backend.CommandError as e:
        return f"refusé comme prévu : {e}"
    raise RuntimeError("un fichier NON signé a été accepté !")


check("Fichier non signé refusé", unsigned_rejected)
check("Installation automatique d'usbipd-win", auto_install)


def bundled_present():
    from usbshare import installer
    found = {t: installer.find_bundled(t) for t in installer.TOOLS}
    missing = [t for t, p in found.items() if not p]
    if missing:
        raise RuntimeError(f"installeur(s) non inclus : {missing}")
    return " | ".join(f"{t}: {os.path.basename(p)}" for t, p in found.items())


def auto_install_client():
    """usbip-win2 installé par le logiciel depuis la copie incluse."""
    from usbshare import installer
    if client.available():
        raise RuntimeError(f"usbip-win2 était déjà installé ({client.tool}) : test non significatif")
    steps = []
    summary = installer.install_usbip_win2(log=steps.append)
    client.refresh_tools()
    if not client.available():
        raise RuntimeError("usbip.exe introuvable après installation")
    return summary + " | " + " | ".join(steps)


check("Installeurs inclus dans le logiciel", bundled_present)
check("Installation automatique d'usbip-win2", auto_install_client)

check("Windows", lambda: backend.IS_WINDOWS)
check("Administrateur", lambda: backend.is_admin())
check("IP locales", netutil.local_ips, required=False)
check("Outil serveur (usbipd-win)", lambda: server.tool or (_ for _ in ()).throw(RuntimeError("absent")))
check("Outil client (usbip-win2)", lambda: client.tool or (_ for _ in ()).throw(RuntimeError("absent")))
check("usbipd list (brut)", lambda: backend.run([server.tool, "list"])[1].replace("\n", " | "))
check("USB locaux analysés", lambda: [(d.busid, d.description, d.state) for d in server.list_devices()])
check("Pare-feu", lambda: server.open_firewall(32401).replace("\n", " "))
check("Règle pare-feu présente", lambda: "USB Share Radmin" in backend.run(
    ["netsh", "advfirewall", "firewall", "show", "rule", "name=USB Share Radmin - USBIP"])[1]
    or (_ for _ in ()).throw(RuntimeError("règle introuvable")))
check("Service usbipd joignable (TCP 3240)", lambda: netutil.tcp_check("127.0.0.1", 3240)
      or (_ for _ in ()).throw(RuntimeError("port 3240 fermé")))
check("Qualité de connexion vers usbipd local", lambda: (lambda q: f"{q.label} - {q.detail}")(
    netutil.measure_quality("127.0.0.1", 3240)))
check("usbipd state -> utilisateurs", lambda: server.users())


def fw_rule(name):
    code, out = backend.run(["powershell", "-NoProfile", "-Command",
        f"$r = Get-NetFirewallRule -DisplayName '{name}' -ErrorAction SilentlyContinue; "
        "if ($r) { $r.Enabled; ($r | Get-NetFirewallAddressFilter).RemoteAddress -join ',' }"])
    return out.replace("\n", " ").replace("\r", "")


def access_list_mode():
    server.apply_access(32401, "list", ["26.1.2.3", "26.4.5.6"])
    ours, theirs = fw_rule("USB Share Radmin - USBIP"), fw_rule("usbipd")
    if "26.1.2.3" not in ours or "26.4.5.6" not in ours:
        raise RuntimeError(f"règle USBIP inattendue : {ours}")
    if "False" not in theirs:
        raise RuntimeError(f"la règle usbipd d'origine devrait être désactivée : {theirs}")
    return f"notre règle = {ours} | règle usbipd = {theirs}"


def access_radmin_mode():
    server.apply_access(32401, "radmin", [])
    ours, theirs = fw_rule("USB Share Radmin - USBIP"), fw_rule("usbipd")
    if "26.0.0.0" not in ours or "True" not in theirs:
        raise RuntimeError(f"ours={ours} theirs={theirs}")
    return f"notre règle = {ours} | règle usbipd = {theirs}"


check("Accès : PC autorisés seulement (pare-feu)", access_list_mode)
check("Accès : tout le réseau Radmin (pare-feu)", access_radmin_mode)


def autostart_cycle():
    from usbshare import autostart
    autostart.enable()
    on = autostart.is_enabled()
    detail = backend.run(["schtasks", "/query", "/tn", autostart.TASK_NAME, "/v", "/fo", "LIST"])[1]
    autostart.disable()
    off = autostart.is_enabled()
    if not on or off:
        raise RuntimeError(f"activé={on} après suppression={off}")
    run_level = [line.strip() for line in detail.splitlines() if "Run" in line and ":" in line][:3]
    return f"créée puis supprimée ; {run_level}"


check("Démarrage avec Windows (tâche planifiée)", autostart_cycle)


def tray_test():
    from usbshare.tray import Tray, _make_image
    _make_image().save(os.path.join(OUT, "smoke-icone.png"))
    t = Tray(lambda: None, lambda: None)
    ok = t.start()
    time.sleep(2)
    t.notify("Test de notification")
    t.stop()
    if not ok:
        raise RuntimeError("icône indisponible (pystray ?)")
    return "icône créée, notification envoyée"


check("Icône de notification", tray_test)


def updates_check():
    from usbshare import updater
    info = updater.check()
    return f"version locale {updater.__version__} ; plus récente disponible : {info and info['version']}"


check("Vérification des mises à jour (API GitHub)", updates_check, required=False)


def report_test():
    import zipfile
    from usbshare import report
    from usbshare.history import History, LogFile
    History().add("Test", "Valise", "PC-Test")
    LogFile().write("ligne de test")
    path = report.build(server, client, "test", dest_dir=OUT)
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        diag = z.read("diagnostic.txt").decode("utf-8", "replace")
    os.replace(path, os.path.join(OUT, "smoke-rapport.zip"))
    if "usbipd-win" not in diag:
        raise RuntimeError("rapport incomplet")
    return f"{names} ; {len(diag)} caractères"


check("Rapport de dépannage", report_test)
check("Types d'appareils", lambda: [(d.busid, __import__("usbshare.devices", fromlist=["x"]).classify(
    d.vidpid, d.description).label) for d in server.list_devices()])
check("Client -> usbip list -r 127.0.0.1 (brut)", lambda: backend.run(
    [client.tool, "list", "-r", "127.0.0.1"], timeout=20)[1].replace("\n", " | "), required=False)
check("Client -> liste distante analysée", lambda: client.list_remote("127.0.0.1"), required=False)
check("usbip port", lambda: client.imported(), required=False)


def discovery_roundtrip():
    from usbshare.discovery import Discovery, DISCOVERY_PORT, MAGIC
    d = Discovery(lambda: "Smoke", lambda: [{"busid": "9-9", "desc": "Test"}], lambda p: None)
    d.announce_enabled = True
    if not d.start():
        raise RuntimeError("port UDP indisponible")
    try:
        c = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        c.settimeout(3)
        c.sendto(json.dumps({"magic": MAGIC, "t": "query"}).encode(), ("127.0.0.1", DISCOVERY_PORT))
        return c.recvfrom(4096)[0].decode()
    finally:
        d.stop()


check("Découverte UDP", discovery_roundtrip)


def gui_test():
    import tkinter as tk
    from tkinter import messagebox
    from usbshare import gui

    popups = []
    for fn in ("showerror", "showinfo", "showwarning"):
        setattr(messagebox, fn, lambda *a, _fn=fn, **k: popups.append((_fn, a)))

    try:
        from PIL import ImageGrab
    except ImportError:
        ImageGrab = None

    root = tk.Tk()
    app = gui.App(root)
    nb = root.nametowidget(app.tab_share.winfo_parent())
    state = {}

    def shot(name):
        root.update()
        time.sleep(0.5)
        root.update()
        if ImageGrab:
            try:
                x, y = root.winfo_rootx(), root.winfo_rooty()
                w, h = root.winfo_width(), root.winfo_height()
                ImageGrab.grab(bbox=(x, y, x + w, y + h)).save(os.path.join(OUT, f"smoke-{name}.png"))
            except Exception as e:  # noqa: BLE001
                state.setdefault("shot_err", str(e))

    def step(i=0):
        if i == 0:
            app.var_host.set("127.0.0.1")
            app._add_host()
            nb.select(0)
            root.after(2500, lambda: step(1))
        elif i == 1:
            shot("partager")
            state["local_rows"] = len(app.tree_local.get_children())
            nb.select(1)
            root.after(3000, lambda: step(2))
        elif i == 2:
            shot("utiliser")
            state["peers"] = app.tree_peers.get_children()
            state["remote_rows"] = len(app.tree_remote.get_children())
            nb.select(2)
            root.after(1000, lambda: step(3))
        else:
            shot("diagnostic")
            state["log"] = app.txt_log.get("1.0", "end").strip().replace("\n", " | ")
            app._on_close()

    root.after(1500, step)
    root.mainloop()
    state["popups"] = popups
    return state


check("Interface graphique", gui_test)

with open(os.path.join(OUT, "smoke-report.txt"), "w", encoding="utf-8") as f:
    f.write("\n".join(report) + "\n")
print("\n".join(report))
if failures:
    print("ÉCHECS :", ", ".join(failures))
    sys.exit(1)
