"""Interface graphique de USB Share Radmin."""

import queue
import threading
import time
import tkinter as tk
import webbrowser
from tkinter import messagebox, simpledialog, ttk

from . import APP_NAME, __version__, backend, netutil
from .backend import CommandError, USBIP_PORT
from .config import Config
from .discovery import DISCOVERY_PORT, PEER_TIMEOUT, Discovery

RECONNECT_INTERVAL = 10  # secondes


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.cfg = Config()
        self.server = backend.ServerBackend()
        self.client = backend.ClientBackend()
        self.ui_queue = queue.Queue()
        self.peers = {}               # ip -> Peer
        self.local_devices = []
        self.remote_devices = []
        self.imported = []
        self.current_host = None
        self._lock = threading.Lock()
        self._reconnecting = set()
        self.quality = {}             # hôte -> netutil.Quality

        root.title(f"{APP_NAME} {__version__}")
        root.geometry("1040x660")
        root.minsize(860, 560)
        self._style()
        self._build()

        self.discovery = Discovery(get_name=lambda: self.cfg["name"],
                                   get_shared_devices=self._shared_for_announce,
                                   on_peer=lambda p: self.ui_queue.put(("peer", p)),
                                   log=lambda m: self.ui_queue.put(("log", m)))
        self.discovery.announce_enabled = bool(self.cfg["announce"])
        self.discovery.start()

        self.root.after(100, self._process_queue)
        self.root.after(200, self._initial_load)
        self.root.after(3000, self._tick_peers)
        threading.Thread(target=self._reconnect_loop, daemon=True).start()
        threading.Thread(target=self._quality_loop, daemon=True).start()
        root.protocol("WM_DELETE_WINDOW", self._on_close)

    # ================================================================== #
    #  Construction de l'interface
    # ================================================================== #
    def _style(self):
        st = ttk.Style()
        try:
            st.theme_use("vista" if backend.IS_WINDOWS else "clam")
        except tk.TclError:
            pass
        st.configure("Title.TLabel", font=("Segoe UI", 15, "bold"))
        st.configure("Info.TLabel", font=("Segoe UI", 10))
        st.configure("Warn.TLabel", foreground="#b00020", font=("Segoe UI", 10, "bold"))
        st.configure("Ok.TLabel", foreground="#1b7f3b", font=("Segoe UI", 10, "bold"))
        st.configure("Treeview", rowheight=24)

    def _build(self):
        top = ttk.Frame(self.root, padding=(12, 10, 12, 4))
        top.pack(fill="x")
        ttk.Label(top, text="USB Share Radmin", style="Title.TLabel").pack(side="left")
        ttk.Button(top, text="Renommer ce PC", command=self._rename).pack(side="right")
        self.lbl_status = ttk.Label(top, text="", style="Info.TLabel")
        self.lbl_status.pack(side="right", padx=12)

        self.admin_bar = ttk.Frame(self.root, padding=(12, 0, 12, 4))
        if not backend.is_admin():
            self.admin_bar.pack(fill="x")
            ttk.Label(self.admin_bar, style="Warn.TLabel",
                      text="Droits administrateur requis pour partager / connecter des USB.").pack(side="left")
            if backend.IS_WINDOWS:
                ttk.Button(self.admin_bar, text="Relancer en administrateur",
                           command=self._elevate).pack(side="left", padx=8)
            else:
                ttk.Label(self.admin_bar, text="(lancez avec sudo)").pack(side="left", padx=8)

        nb = ttk.Notebook(self.root)
        nb.pack(fill="both", expand=True, padx=10, pady=(4, 6))
        self.tab_share = ttk.Frame(nb, padding=10)
        self.tab_use = ttk.Frame(nb, padding=10)
        self.tab_diag = ttk.Frame(nb, padding=10)
        nb.add(self.tab_share, text="  Partager mes USB  ")
        nb.add(self.tab_use, text="  Utiliser un USB distant  ")
        nb.add(self.tab_diag, text="  Diagnostic & journal  ")
        self._build_share_tab()
        self._build_use_tab()
        self._build_diag_tab()

        self.statusbar = ttk.Label(self.root, text="Prêt.", relief="sunken", anchor="w", padding=(8, 2))
        self.statusbar.pack(fill="x", side="bottom")
        self._update_header()

    def _tree(self, parent, columns, widths, height=10):
        frame = ttk.Frame(parent)
        tree = ttk.Treeview(frame, columns=[c for c, _ in columns], show="headings",
                            height=height, selectmode="browse")
        for (cid, title), w in zip(columns, widths):
            tree.heading(cid, text=title)
            tree.column(cid, width=w, stretch=(w > 200), anchor="w")
        sb = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=sb.set)
        tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        return frame, tree

    # -- Onglet partage ------------------------------------------------- #
    def _build_share_tab(self):
        t = self.tab_share
        self.lbl_share_hint = ttk.Label(t, style="Info.TLabel", wraplength=900, justify="left")
        self.lbl_share_hint.pack(fill="x", pady=(0, 8))

        frame, self.tree_local = self._tree(
            t, [("busid", "BUSID"), ("vidpid", "VID:PID"), ("desc", "Périphérique"), ("state", "État")],
            [80, 100, 480, 170], height=12)
        frame.pack(fill="both", expand=True)
        self.tree_local.tag_configure("shared", foreground="#1b7f3b")
        self.tree_local.bind("<Double-1>", lambda e: self._toggle_share())

        bar = ttk.Frame(t)
        bar.pack(fill="x", pady=(8, 0))
        ttk.Button(bar, text="Actualiser", command=self.refresh_local).pack(side="left")
        ttk.Button(bar, text="Partager", command=lambda: self._share(True)).pack(side="left", padx=6)
        ttk.Button(bar, text="Arrêter le partage", command=lambda: self._share(False)).pack(side="left")
        self.var_announce = tk.BooleanVar(value=bool(self.cfg["announce"]))
        ttk.Checkbutton(bar, text="Annoncer sur Radmin",
                        variable=self.var_announce, command=self._toggle_announce).pack(side="left", padx=16)
        ttk.Button(bar, text="Ouvrir le pare-feu",
                   command=self._firewall).pack(side="right")

        ttk.Label(t, foreground="#555", wraplength=900, justify="left",
                  text="Astuce : un périphérique partagé n'est plus utilisable sur ce PC tant qu'un "
                       "autre PC y est connecté. Les claviers/souris utilisés localement peuvent "
                       "nécessiter « Partager (forcé) » via clic droit.").pack(fill="x", pady=(8, 0))
        menu = tk.Menu(self.root, tearoff=0)
        menu.add_command(label="Partager", command=lambda: self._share(True))
        menu.add_command(label="Partager (forcé)", command=lambda: self._share(True, force=True))
        menu.add_command(label="Arrêter le partage", command=lambda: self._share(False))
        self.tree_local.bind("<Button-3>", lambda e: self._popup(self.tree_local, menu, e))

    # -- Onglet utilisation --------------------------------------------- #
    def _build_use_tab(self):
        t = self.tab_use
        upper = ttk.Panedwindow(t, orient="horizontal")
        upper.pack(fill="both", expand=True)

        left = ttk.Labelframe(upper, text="PC du réseau Radmin", padding=6)
        right = ttk.Labelframe(upper, text="Périphériques partagés par le PC sélectionné", padding=6)
        upper.add(left, weight=2)
        upper.add(right, weight=3)

        frame, self.tree_peers = self._tree(
            left, [("name", "Nom"), ("ip", "IP"), ("n", "USB"), ("ping", "Délai"), ("src", "Source")],
            [130, 105, 40, 60, 60], height=6)
        frame.pack(fill="both", expand=True)
        self.tree_peers.bind("<<TreeviewSelect>>", lambda e: self._on_peer_select())

        add = ttk.Frame(left)
        add.pack(fill="x", pady=(6, 0))
        ttk.Label(add, text="IP Radmin :").pack(side="left")
        self.var_host = tk.StringVar()
        ent = ttk.Entry(add, textvariable=self.var_host, width=16)
        ent.pack(side="left", padx=4)
        ent.bind("<Return>", lambda e: self._add_host())
        ttk.Button(add, text="Ajouter", command=self._add_host).pack(side="left")
        ttk.Button(add, text="Retirer", command=self._remove_host).pack(side="left", padx=4)
        add2 = ttk.Frame(left)
        add2.pack(fill="x", pady=(4, 0))
        ttk.Button(add2, text="Rechercher sur Radmin", command=self._search).pack(side="left")
        ttk.Button(add2, text="Tester la connexion", command=self._test_host).pack(side="left", padx=4)

        frame, self.tree_remote = self._tree(
            right, [("busid", "BUSID"), ("vidpid", "VID:PID"), ("desc", "Périphérique")],
            [70, 90, 330], height=5)
        frame.pack(fill="both", expand=True)
        self.tree_remote.bind("<Double-1>", lambda e: self._attach())
        rbar = ttk.Frame(right)
        rbar.pack(fill="x", pady=(6, 0))
        ttk.Button(rbar, text="Actualiser", command=self.refresh_remote).pack(side="left")
        ttk.Button(rbar, text="Connecter à ce PC", command=self._attach).pack(side="left", padx=6)
        self.var_auto = tk.BooleanVar(value=True)
        ttk.Checkbutton(rbar, text="Reconnexion auto", variable=self.var_auto).pack(side="left", padx=8)

        qf = ttk.Labelframe(right, text="Qualité de connexion", padding=(8, 4))
        qf.pack(fill="x", pady=(8, 0))
        qrow = ttk.Frame(qf)
        qrow.pack(fill="x")
        self.cv_quality = tk.Canvas(qrow, width=18, height=18, highlightthickness=0)
        self.cv_quality.pack(side="left")
        self._dot = self.cv_quality.create_oval(2, 2, 16, 16, fill=netutil.GREY, outline="")
        self.lbl_quality = ttk.Label(qrow, text="Sélectionnez un PC", font=("Segoe UI", 11, "bold"))
        self.lbl_quality.pack(side="left", padx=6)
        ttk.Button(qrow, text="Mesurer", command=self._measure_now).pack(side="right")
        self.lbl_quality_detail = ttk.Label(qf, text="", foreground="#555")
        self.lbl_quality_detail.pack(fill="x", pady=(2, 0))
        self.lbl_quality_advice = ttk.Label(qf, text="", wraplength=470, justify="left")
        self.lbl_quality_advice.pack(fill="x", pady=(4, 0))

        lower = ttk.Labelframe(t, text="USB distants connectés sur ce PC", padding=6)
        lower.pack(fill="both", expand=True, pady=(8, 0))
        frame, self.tree_imported = self._tree(
            lower, [("port", "Port"), ("desc", "Périphérique"), ("host", "Hôte"), ("busid", "BUSID"),
                    ("q", "Qualité"), ("auto", "Auto")],
            [50, 340, 120, 70, 160, 50], height=4)
        for tag, col in (("q0", netutil.GREY), ("q1", netutil.RED), ("q2", netutil.ORANGE)):
            self.tree_imported.tag_configure(tag, foreground=col)
            self.tree_peers.tag_configure(tag, foreground=col)
        lbar = ttk.Frame(lower)
        lbar.pack(side="bottom", fill="x", pady=(6, 0))
        frame.pack(fill="both", expand=True)
        ttk.Button(lbar, text="Actualiser", command=self.refresh_imported).pack(side="left")
        ttk.Button(lbar, text="Déconnecter", command=self._detach).pack(side="left", padx=6)
        ttk.Button(lbar, text="Oublier les reconnexions auto", command=self._clear_auto).pack(side="right")

    # -- Onglet diagnostic ---------------------------------------------- #
    def _build_diag_tab(self):
        t = self.tab_diag
        box = ttk.Labelframe(t, text="État des composants", padding=8)
        box.pack(fill="x")
        self.lbl_diag = ttk.Label(box, justify="left", font=("Consolas", 10))
        self.lbl_diag.pack(fill="x", anchor="w")
        links = ttk.Frame(box)
        links.pack(fill="x", pady=(6, 0))
        ttk.Button(links, text="Télécharger Radmin VPN",
                   command=lambda: webbrowser.open(backend.URL_RADMIN)).pack(side="left")
        if backend.IS_WINDOWS:
            ttk.Button(links, text="Télécharger usbipd-win (pour partager)",
                       command=lambda: webbrowser.open(backend.URL_USBIPD_WIN)).pack(side="left", padx=6)
            ttk.Button(links, text="Télécharger usbip-win2 (pour se connecter)",
                       command=lambda: webbrowser.open(backend.URL_USBIP_WIN2)).pack(side="left")
        ttk.Button(links, text="Revérifier", command=self._recheck_tools).pack(side="right")

        logf = ttk.Labelframe(t, text="Journal", padding=6)
        logf.pack(fill="both", expand=True, pady=(8, 0))
        self.txt_log = tk.Text(logf, height=12, wrap="word", state="disabled", font=("Consolas", 9))
        sb = ttk.Scrollbar(logf, command=self.txt_log.yview)
        self.txt_log.configure(yscrollcommand=sb.set)
        self.txt_log.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self._update_diag()

    # ================================================================== #
    #  Utilitaires
    # ================================================================== #
    def log(self, msg: str):
        line = time.strftime("%H:%M:%S ") + msg.rstrip()
        self.txt_log.configure(state="normal")
        self.txt_log.insert("end", line + "\n")
        self.txt_log.see("end")
        self.txt_log.configure(state="disabled")
        self.statusbar.configure(text=msg.splitlines()[0][:160] if msg else "")

    def bg(self, func, done=None, what=""):
        """Exécute `func` dans un thread ; `done(résultat)` est rappelé dans le thread UI."""
        if what:
            self.statusbar.configure(text=what + "…")

        def worker():
            try:
                res = func()
            except CommandError as e:
                self.ui_queue.put(("error", (what, str(e))))
                return
            except Exception as e:  # noqa: BLE001
                self.ui_queue.put(("error", (what, f"{type(e).__name__}: {e}")))
                return
            if done:
                self.ui_queue.put(("call", lambda: done(res)))
        threading.Thread(target=worker, daemon=True).start()

    def _process_queue(self):
        try:
            while True:
                kind, payload = self.ui_queue.get_nowait()
                if kind == "call":
                    payload()
                elif kind == "log":
                    self.log(payload)
                elif kind == "error":
                    what, err = payload
                    self.log(f"ERREUR {what} : {err}")
                    if what:
                        messagebox.showerror(APP_NAME, f"{what} a échoué :\n\n{err}")
                elif kind == "peer":
                    self._on_peer(payload)
                elif kind == "quality":
                    self._on_quality(*payload)
        except queue.Empty:
            pass
        self.root.after(100, self._process_queue)

    @staticmethod
    def _selected(tree):
        sel = tree.selection()
        return sel[0] if sel else None

    @staticmethod
    def _popup(tree, menu, event):
        row = tree.identify_row(event.y)
        if row:
            tree.selection_set(row)
            menu.tk_popup(event.x_root, event.y_root)

    def _update_header(self):
        ip = netutil.get_radmin_ip()
        self.radmin_ip = ip
        if ip:
            self.lbl_status.configure(text=f"Radmin VPN : {ip}   |   Nom : {self.cfg['name']}", style="Ok.TLabel")
            hint = (f"Les membres de votre réseau Radmin VPN peuvent se connecter aux périphériques partagés "
                    f"ci-dessous en utilisant l'adresse {ip}. Sélectionnez un périphérique puis « Partager ».")
        else:
            self.lbl_status.configure(text=f"Radmin VPN non détecté   |   Nom : {self.cfg['name']}", style="Warn.TLabel")
            hint = ("Radmin VPN ne semble pas connecté (aucune adresse 26.x.x.x). Lancez Radmin VPN et "
                    "rejoignez le même réseau que l'autre PC.")
        self.lbl_share_hint.configure(text=hint)

    def _update_diag(self):
        lines = [
            f"Système          : {'Windows' if backend.IS_WINDOWS else 'Linux'}",
            f"Administrateur   : {'oui' if backend.is_admin() else 'NON'}",
            f"Radmin VPN       : {netutil.get_radmin_ip() or 'non connecté'}",
            f"IP locales       : {', '.join(netutil.local_ips()) or '-'}",
            f"Serveur (partage): {self.server.tool_status()}",
            f"Client (connexion): {self.client.tool_status()}",
            f"Ports utilisés   : TCP {USBIP_PORT} (USB/IP), UDP {DISCOVERY_PORT} (découverte)",
        ]
        self.lbl_diag.configure(text="\n".join(lines))

    def _recheck_tools(self):
        self.server.refresh_tools()
        self.client.refresh_tools()
        self._update_diag()
        self._update_header()
        self.refresh_local()
        self.refresh_imported()

    def _elevate(self):
        if backend.relaunch_as_admin():
            self._on_close()
        else:
            messagebox.showerror(APP_NAME, "Impossible d'obtenir les droits administrateur.")

    def _rename(self):
        name = simpledialog.askstring(APP_NAME, "Nom de ce PC sur le réseau :",
                                      initialvalue=self.cfg["name"], parent=self.root)
        if name and name.strip():
            self.cfg["name"] = name.strip()[:40]
            self._update_header()
            if self.discovery.announce_enabled:
                self.discovery.broadcast_announce()

    def _initial_load(self):
        self.log(f"{APP_NAME} {__version__} démarré.")
        if not self.server.available():
            self.log("Outil serveur absent : " + self.server.tool_status())
        if not self.client.available():
            self.log("Outil client absent : " + self.client.tool_status())
        for host in self.cfg["favorites"]:
            self._put_peer_row(host, host, "?", "manuel")
        self.refresh_local()
        self.refresh_imported()
        self.discovery.query_all()
        for host in self.cfg["favorites"]:
            self.discovery.query(host)

    def _on_close(self):
        self.discovery.stop()
        self.root.destroy()

    # ================================================================== #
    #  Partage (serveur)
    # ================================================================== #
    def _shared_for_announce(self):
        with self._lock:
            return [{"busid": d.busid, "desc": d.description} for d in self.local_devices if d.shared]

    def refresh_local(self):
        if not self.server.available():
            self.tree_local.delete(*self.tree_local.get_children())
            return

        def done(devs):
            with self._lock:
                self.local_devices = devs
            sel = self._selected(self.tree_local)
            self.tree_local.delete(*self.tree_local.get_children())
            for d in devs:
                state = d.state
                low = state.lower()
                if low.startswith("not shared"):
                    state = "Non partagé"
                elif low.startswith("shared"):
                    state = "Partagé" + (" (forcé)" if "forced" in low else "")
                elif low.startswith("attached"):
                    state = "Utilisé à distance"
                self.tree_local.insert("", "end", iid=d.busid, tags=("shared",) if d.shared else (),
                                       values=(d.busid, d.vidpid, d.description, state))
            if sel and self.tree_local.exists(sel):
                self.tree_local.selection_set(sel)
            self.statusbar.configure(text=f"{len(devs)} périphérique(s) USB local(aux).")
            if self.discovery.announce_enabled:
                self.discovery.broadcast_announce()
        self.bg(self.server.list_devices, done, "")

    def _share(self, share: bool, force: bool = False):
        busid = self._selected(self.tree_local)
        if not busid:
            messagebox.showinfo(APP_NAME, "Sélectionnez d'abord un périphérique.")
            return
        if share:
            func = lambda: self.server.share(busid, force)  # noqa: E731
            what = f"Partage de {busid}"
        else:
            func = lambda: self.server.unshare(busid)  # noqa: E731
            what = f"Arrêt du partage de {busid}"

        def done(out):
            self.log(f"{what} : OK" + (f"\n{out}" if out else ""))
            self.refresh_local()
        self.bg(func, done, what)

    def _toggle_share(self):
        busid = self._selected(self.tree_local)
        dev = next((d for d in self.local_devices if d.busid == busid), None)
        if dev:
            self._share(not dev.shared)

    def _toggle_announce(self):
        on = bool(self.var_announce.get())
        self.cfg["announce"] = on
        self.discovery.announce_enabled = on
        self.discovery.broadcast_announce()
        self.log("Annonce sur le réseau Radmin " + ("activée." if on else "désactivée."))

    def _firewall(self):
        def done(out):
            self.log("Pare-feu configuré : TCP 3240 et UDP découverte autorisés depuis 26.0.0.0/8.")
            messagebox.showinfo(APP_NAME, "Règles de pare-feu ajoutées (réseau Radmin 26.0.0.0/8 uniquement).")
        self.bg(lambda: self.server.open_firewall(DISCOVERY_PORT), done, "Configuration du pare-feu")

    # ================================================================== #
    #  Utilisation (client)
    # ================================================================== #
    def _qtag(self, host):
        q = self.quality.get(host)
        return (f"q{q.level}",) if q and q.level <= 2 else ()

    def _put_peer_row(self, ip, name, count, source):
        q = self.quality.get(ip)
        values = (name, ip, count, q.short if q else "", source)
        if self.tree_peers.exists(ip):
            self.tree_peers.item(ip, values=values, tags=self._qtag(ip))
        else:
            self.tree_peers.insert("", "end", iid=ip, values=values, tags=self._qtag(ip))

    # -- Qualité de connexion ------------------------------------------- #
    def _quality_hosts(self):
        hosts = []
        if self.current_host:
            hosts.append(self.current_host)
        for it in self.imported:
            if it.host and it.host not in hosts:
                hosts.append(it.host)
        return hosts[:8]

    def _quality_loop(self):
        while True:
            for host in self._quality_hosts():
                q = netutil.measure_quality(host, USBIP_PORT)
                self.ui_queue.put(("quality", (host, q)))
            time.sleep(4)

    def _measure_now(self):
        host = self.current_host
        if not host:
            messagebox.showinfo(APP_NAME, "Sélectionnez d'abord un PC.")
            return
        self.lbl_quality.configure(text="Mesure en cours…")
        self.bg(lambda: netutil.measure_quality(host, USBIP_PORT, attempts=10),
                lambda q: self._on_quality(host, q), "")

    def _on_quality(self, host, q):
        old = self.quality.get(host)
        self.quality[host] = q
        in_use = any(it.host == host for it in self.imported)
        if in_use and old and old.level >= 2 and q.level <= 1:
            self.log(f"ATTENTION : connexion {q.label.lower()} avec {host} ({q.detail}). "
                     "Évitez toute opération d'écriture sur le véhicule.")
        elif in_use and old and old.level <= 1 and q.level >= 2:
            self.log(f"Connexion avec {host} redevenue {q.label.lower()} ({q.detail}).")
        if self.tree_peers.exists(host):
            vals = list(self.tree_peers.item(host, "values"))
            vals[3] = q.short
            self.tree_peers.item(host, values=vals, tags=self._qtag(host))
        for it in self.imported:
            if it.host == host and self.tree_imported.exists(it.port):
                vals = list(self.tree_imported.item(it.port, "values"))
                vals[4] = f"{q.label} ({q.short})" if q.level else q.label
                self.tree_imported.item(it.port, values=vals, tags=self._qtag(host))
        if host == self.current_host:
            self._show_quality(q)

    def _show_quality(self, q):
        if q is None:
            self.cv_quality.itemconfigure(self._dot, fill=netutil.GREY)
            self.lbl_quality.configure(text="Mesure en cours…", foreground="")
            self.lbl_quality_detail.configure(text="")
            self.lbl_quality_advice.configure(text="")
            return
        self.cv_quality.itemconfigure(self._dot, fill=q.color)
        self.lbl_quality.configure(text=q.label, foreground=q.color)
        self.lbl_quality_detail.configure(text=q.detail)
        self.lbl_quality_advice.configure(text=q.advice)

    def _on_peer(self, peer):
        known = peer.ip in self.peers
        self.peers[peer.ip] = peer
        source = "manuel" if peer.ip in self.cfg["favorites"] else "auto"
        if not peer.sharing and source == "auto":
            if self.tree_peers.exists(peer.ip):
                self.tree_peers.delete(peer.ip)
            return
        self._put_peer_row(peer.ip, peer.name, len(peer.devices), source)
        if not known:
            self.log(f"PC trouvé : {peer.name} ({peer.ip}) - {len(peer.devices)} USB partagé(s)")
        if (self.current_host == peer.ip and not self.remote_devices and peer.devices
                and self.client.available()):
            self.refresh_remote()

    def _tick_peers(self):
        now = time.time()
        for ip, peer in list(self.peers.items()):
            if now - peer.last_seen > PEER_TIMEOUT and ip not in self.cfg["favorites"]:
                del self.peers[ip]
                if self.tree_peers.exists(ip):
                    self.tree_peers.delete(ip)
        for host in self.cfg["favorites"]:
            self.discovery.query(host)
        self.refresh_imported(quiet=True)
        self.root.after(5000, self._tick_peers)

    def _add_host(self):
        host = self.var_host.get().strip()
        if not netutil.valid_host(host):
            messagebox.showwarning(APP_NAME, "Entrez une adresse IP Radmin valide (ex. 26.12.34.56).")
            return
        self.cfg.add_favorite(host)
        name = self.peers[host].name if host in self.peers else host
        self._put_peer_row(host, name, "?", "manuel")
        self.discovery.query(host)
        self.tree_peers.selection_set(host)
        self.var_host.set("")

    def _remove_host(self):
        ip = self._selected(self.tree_peers)
        if not ip:
            return
        self.cfg.remove_favorite(ip)
        self.peers.pop(ip, None)
        self.tree_peers.delete(ip)

    def _search(self):
        self.discovery.query_all()
        for host in self.cfg["favorites"]:
            self.discovery.query(host)
        self.log("Recherche des PC qui partagent sur le réseau Radmin…")

    def _test_host(self):
        host = self._selected(self.tree_peers) or self.var_host.get().strip()
        if not host:
            messagebox.showinfo(APP_NAME, "Sélectionnez un PC ou entrez une IP.")
            return

        def done(q):
            self._on_quality(host, q)
            ok = q.level > 0
            if ok:
                msg = (f"{host} : port USB/IP {USBIP_PORT} joignable.\n\n"
                       f"Qualité : {q.label}\n{q.detail}\n\n{q.advice}")
            else:
                msg = (f"{host} : port {USBIP_PORT} injoignable.\n\nVérifiez que :\n"
                       "- les deux PC sont dans le même réseau Radmin VPN ;\n"
                       "- usbipd-win est installé sur l'autre PC ;\n"
                       "- le pare-feu de l'autre PC autorise le port 3240 "
                       "(bouton « Ouvrir le pare-feu » sur l'autre PC).")
            self.log(msg.splitlines()[0])
            (messagebox.showinfo if ok else messagebox.showwarning)(APP_NAME, msg)
        self.bg(lambda: netutil.measure_quality(host, USBIP_PORT, attempts=10), done, f"Test de {host}")

    def _on_peer_select(self):
        ip = self._selected(self.tree_peers)
        if ip and ip != self.current_host:
            self.current_host = ip
            self._show_quality(self.quality.get(ip))
            self.remote_devices = []
            self.tree_remote.delete(*self.tree_remote.get_children())
            self.refresh_remote()

    def refresh_remote(self):
        host = self.current_host
        if not host:
            return
        if not self.client.available():
            # sans client on affiche au moins ce que l'annonce indique
            peer = self.peers.get(host)
            self.tree_remote.delete(*self.tree_remote.get_children())
            for d in (peer.devices if peer else []):
                self.tree_remote.insert("", "end", iid=d["busid"], values=(d["busid"], "", d.get("desc", "")))
            self.log("usbip-win2 n'est pas installé : impossible de se connecter (voir Diagnostic).")
            return

        def done(devs):
            if host != self.current_host:
                return
            self.remote_devices = devs
            self.tree_remote.delete(*self.tree_remote.get_children())
            for d in devs:
                self.tree_remote.insert("", "end", iid=d.busid, values=(d.busid, d.vidpid, d.description))
            self.statusbar.configure(text=f"{host} : {len(devs)} périphérique(s) partagé(s).")
            if not devs:
                self.log(f"{host} ne partage aucun périphérique pour le moment.")

        def fail_quiet():
            try:
                return self.client.list_remote(host)
            except CommandError as e:
                self.ui_queue.put(("log", f"Liste de {host} impossible : {e}"))
                return []
        self.bg(fail_quiet, done, f"Interrogation de {host}")

    def _attach(self):
        host = self.current_host
        busid = self._selected(self.tree_remote)
        if not host or not busid:
            messagebox.showinfo(APP_NAME, "Sélectionnez un PC puis un périphérique.")
            return
        desc = self.tree_remote.item(busid, "values")[2]
        auto = bool(self.var_auto.get())
        q = self.quality.get(host)
        if q and q.level <= 1 and not messagebox.askyesno(
                APP_NAME, f"Qualité de connexion {q.label.lower()} avec {host}.\n{q.detail}\n\n"
                          f"{q.advice}\n\nConnecter quand même ?", icon="warning"):
            return

        def done(out):
            self.log(f"Connecté : {desc} ({host} / {busid})" + (f"\n{out}" if out else ""))
            if auto:
                self.cfg.remember(host, busid, desc)
            self.refresh_imported()
        self.bg(lambda: self.client.attach(host, busid), done, f"Connexion à {desc}")

    def _auto_keys(self):
        return {(e["host"], e["busid"]) for e in self.cfg["auto_reconnect"]}

    def refresh_imported(self, quiet=False):
        if not self.client.available():
            return

        def done(items):
            self.imported = items
            sel = self._selected(self.tree_imported)
            self.tree_imported.delete(*self.tree_imported.get_children())
            auto = self._auto_keys()
            for it in items:
                q = self.quality.get(it.host)
                qtxt = (f"{q.label} ({q.short})" if q.level else q.label) if q else "…"
                self.tree_imported.insert("", "end", iid=it.port, tags=self._qtag(it.host), values=(
                    it.port, it.description, it.host, it.busid, qtxt,
                    "oui" if (it.host, it.busid) in auto else ""))
            if sel and self.tree_imported.exists(sel):
                self.tree_imported.selection_set(sel)

        def get():
            try:
                return self.client.imported()
            except CommandError as e:
                if not quiet:
                    self.ui_queue.put(("log", f"Lecture des ports : {e}"))
                return self.imported
        self.bg(get, done)

    def _detach(self):
        port = self._selected(self.tree_imported)
        if not port:
            messagebox.showinfo(APP_NAME, "Sélectionnez un périphérique connecté.")
            return
        item = next((i for i in self.imported if i.port == port), None)
        if item:
            self.cfg.forget(item.host, item.busid)  # sinon il serait reconnecté aussitôt

        def done(out):
            self.log(f"Déconnecté (port {port}).")
            self.refresh_imported()
        self.bg(lambda: self.client.detach(port), done, f"Déconnexion du port {port}")

    def _clear_auto(self):
        self.cfg["auto_reconnect"] = []
        self.log("Liste des reconnexions automatiques vidée.")
        self.refresh_imported()

    def _reconnect_loop(self):
        """Reconnecte automatiquement les USB mémorisés si la liaison Radmin a sauté."""
        while True:
            time.sleep(RECONNECT_INTERVAL)
            entries = list(self.cfg["auto_reconnect"])
            if not entries or not self.client.available():
                continue
            try:
                current = {(i.host, i.busid) for i in self.client.imported()}
            except CommandError:
                continue
            for e in entries:
                key = (e["host"], e["busid"])
                if key in current or key in self._reconnecting:
                    continue
                if not netutil.tcp_check(e["host"], USBIP_PORT, timeout=2):
                    continue
                self._reconnecting.add(key)
                try:
                    self.client.attach(*key)
                    self.ui_queue.put(("log", f"Reconnexion automatique : {e.get('desc', '')} ({key[0]} / {key[1]})"))
                    self.ui_queue.put(("call", lambda: self.refresh_imported(quiet=True)))
                except CommandError:
                    pass  # l'appareil est peut-être utilisé par un autre PC : on réessaiera
                finally:
                    self._reconnecting.discard(key)


def main():
    if backend.IS_WINDOWS:
        try:  # texte net sur les écrans haute résolution
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:  # noqa: BLE001
            pass
    root = tk.Tk()
    App(root)
    root.mainloop()
