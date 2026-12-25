"""Interface graphique de USB Share Radmin."""

import sys
import queue
import threading
import time
import tkinter as tk
import webbrowser
from tkinter import messagebox, simpledialog, ttk

from . import APP_NAME, __version__, autostart, backend, devices, firewall, guard, installer, netutil, report, updater
from .backend import CommandError, USBIP_PORT
from .config import Config
from .discovery import DISCOVERY_PORT, PEER_TIMEOUT, Discovery
from .history import History, LogFile
from .tray import Tray
from .role import detect_role

RECONNECT_INTERVAL = 10  # secondes
RELEASE_TIMEOUT = 60     # secondes avant refus automatique d'une demande de libération
SERVER_POLL = 5          # secondes


class App:
    def __init__(self, root: tk.Tk, start_hidden: bool = False):
        self.root = root
        self.role = detect_role()
        self.cfg = Config()
        self.history = History()
        self.logfile = LogFile()
        self._pending_requests = set()   # (ip, busid) des demandes de libération en cours
        updater.cleanup_old()
        self.server = backend.ServerBackend()
        self.client = backend.ClientBackend()
        self.ui_queue = queue.Queue()
        self.peers = {}               # ip -> Peer
        self.local_devices = []
        self.remote_devices = []
        self.imported = []
        self.current_host = None
        self._lock = threading.Lock()
        self._server_actions = threading.Lock()
        self._client_actions = threading.Lock()
        self._diag_enabled = True   # Protection réactivée à chaque lancement
        self._cable_baseline = None
        self._cable_timeout = None
        self._located_key = None
        self._access_ready = not backend.IS_WINDOWS
        self._access_busy = False
        self._allowed = list(self.cfg["allowed_ips"])
        self._remote_serial = 0
        self._retry_remote_at = None
        self._ports_serial = 0
        self._port_error = False
        self._checked_existing = False
        self._attach_pending = set()
        self._reconnecting = set()
        self.quality = {}             # hôte -> netutil.Quality
        self.users = {}               # busid local -> IP du PC distant qui l'utilise
        self._server_wake = threading.Event()
        self._auto_failed = set()     # busid dont le partage automatique a échoué
        self._quitting = False

        root.title(f"{APP_NAME} {__version__}")
        root.geometry("1100x680")
        root.minsize(860, 560)
        if sys.platform == "win32":
            try:
                root.state("zoomed")      # plein écran : rien n'est coupé, même avec un zoom Windows
            except tk.TclError:
                pass
        self._style()
        self._build()

        self.discovery = Discovery(get_name=lambda: self.cfg["name"],
                                   get_shared_devices=self._shared_for_announce,
                                   on_peer=lambda p: self.ui_queue.put(("peer", p)),
                                   log=lambda m: self.ui_queue.put(("log", m)),
                                   on_message=lambda k, m, ip: self.ui_queue.put(("msg", (k, m, ip))))
        self.discovery.announce_enabled = bool(self.cfg["announce"])
        self.discovery.start()

        if backend.IS_WINDOWS and self.server.available():
            self._configure_access(verify_only=True)
        self.root.after(100, self._process_queue)
        self.root.after(200, self._initial_load)
        self.root.after(3000, self._tick_peers)
        threading.Thread(target=self._reconnect_loop, daemon=True).start()
        threading.Thread(target=self._quality_loop, daemon=True).start()
        threading.Thread(target=self._server_loop, daemon=True).start()
        root.protocol("WM_DELETE_WINDOW", self._on_window_close)

        self.tray = Tray(on_open=lambda: self.ui_queue.put(("call", self._show_window)),
                         on_quit=lambda: self.ui_queue.put(("call", self._quit)))
        self.tray.start()
        if start_hidden and self.tray.available:
            root.withdraw()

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
        self.tab_settings = ttk.Frame(nb, padding=10)
        self.tab_history = ttk.Frame(nb, padding=10)
        self.tab_diag = ttk.Frame(nb, padding=10)
        nb.add(self.tab_share, text="  Partager mes USB  ")
        nb.add(self.tab_use, text="  Utiliser un USB distant  ")
        nb.add(self.tab_settings, text="  Paramètres  ")
        nb.add(self.tab_history, text="  Historique  ")
        nb.add(self.tab_diag, text="  Diagnostic & journal  ")
        self.notebook = nb
        self._build_share_tab()
        self._build_use_tab()
        self.install_ui["usbip-win2"] = self._client_install_ui[:4] + (self.client,)
        self._build_settings_tab()
        self._build_history_tab()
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

        # Bandeau affiché seulement si usbipd-win (outil de partage) n'est pas installé
        self.install_bar = ttk.Frame(t, padding=(10, 8), relief="groove")
        btn = ttk.Button(self.install_bar, text="Installer (inclus, 1 clic)",
                         command=lambda: self._install_tool("usbipd"))
        btn.pack(side="left")
        pb = ttk.Progressbar(self.install_bar, length=140, maximum=100)
        pb.pack(side="left", padx=8)
        ttk.Label(self.install_bar, style="Warn.TLabel", wraplength=600, justify="left",
                  text="usbipd-win n'est pas installé : il est nécessaire pour partager vos USB.").pack(side="left")
        self.install_ui = {"usbipd": (self.install_bar, btn, pb, self.lbl_share_hint, self.server)}

        assist = ttk.Frame(t)
        assist.pack(fill="x", pady=(0, 7))
        self.var_diag = tk.BooleanVar(value=True)
        self.diag_switch = ttk.Checkbutton(assist, text="Mode diagnostic USB",
                                           variable=self.var_diag, command=self._toggle_diagnostic)
        self.diag_switch.pack(side="left")
        self.find_cable = ttk.Button(assist, text="Repérer le câble", command=self._locate_cable)
        self.find_cable.pack(side="right")
        self.lbl_cable = ttk.Label(assist, wraplength=480, justify="left", foreground="#15585b")
        self.lbl_cable.pack(side="left", padx=12)
        self._cable_hint()

        frame, self.tree_local = self._tree(
            t, [("busid", "BUSID"), ("type", "Type"), ("desc", "Périphérique"), ("vidpid", "VID:PID"),
                ("state", "État"), ("user", "Utilisé par"), ("auto", "Auto")],
            [55, 170, 285, 80, 135, 160, 45], height=11)
        bar2 = ttk.Frame(t)
        bar2.pack(side="bottom", fill="x", pady=(6, 0))
        bar = ttk.Frame(t)
        bar.pack(side="bottom", fill="x", pady=(8, 0))
        frame.pack(fill="both", expand=True)
        self.tree_local.tag_configure("shared", foreground="#1b7f3b")
        self.tree_local.tag_configure("inuse", foreground="#1565c0")
        self.tree_local.tag_configure("protected", foreground="#80500c")
        self.tree_local.bind("<Double-1>", lambda e: self._toggle_share())

        ttk.Button(bar, text="Actualiser", command=self.refresh_local).pack(side="left")
        ttk.Button(bar, text="Partager", command=lambda: self._share(True)).pack(side="left", padx=6)
        ttk.Button(bar, text="Arrêter le partage", command=lambda: self._share(False)).pack(side="left")
        ttk.Button(bar, text="Déconnecter le PC distant", command=self._release).pack(side="left", padx=6)
        ttk.Button(bar, text="Renommer…", command=self._set_alias).pack(side="left")
        ttk.Button(bar, text="Appliquer le pare-feu", command=self._firewall).pack(side="right")

        self.var_announce = tk.BooleanVar(value=bool(self.cfg["announce"]))
        ttk.Checkbutton(bar2, text="Annoncer ce PC sur le réseau Radmin",
                        variable=self.var_announce, command=self._toggle_announce).pack(side="left")
        ttk.Label(bar2, foreground="#555",
                  text="Clic droit : partage forcé, partage automatique au branchement, surnom.").pack(side="right")

        menu = tk.Menu(self.root, tearoff=0)
        menu.add_command(label="Partager", command=lambda: self._share(True))
        menu.add_command(label="Partager (forcé)", command=lambda: self._share(True, force=True))
        menu.add_command(label="Arrêter le partage", command=lambda: self._share(False))
        menu.add_separator()
        menu.add_command(label="Partager automatiquement ce modèle au branchement (oui/non)",
                         command=self._toggle_auto_share)
        menu.add_command(label="Donner un surnom…", command=self._set_alias)
        menu.add_separator()
        menu.add_command(label="Déconnecter le PC distant", command=self._release)
        self.tree_local.bind("<Button-3>", lambda e: self._popup(self.tree_local, menu, e))

    # -- Onglet utilisation --------------------------------------------- #
    def _build_use_tab(self):
        t = self.tab_use
        self._use_anchor = ttk.Frame(t)
        self._use_anchor.pack(fill="x")
        bar = ttk.Frame(t, padding=(10, 8), relief="groove")
        btn = ttk.Button(bar, text="Installer (inclus, 1 clic)",
                         command=lambda: self._install_tool("usbip-win2"))
        btn.pack(side="left")
        pb = ttk.Progressbar(bar, length=140, maximum=100)
        pb.pack(side="left", padx=8)
        ttk.Label(bar, style="Warn.TLabel", wraplength=600, justify="left",
                  text="usbip-win2 n'est pas installé : il est nécessaire pour utiliser un USB distant."
                  ).pack(side="left")
        self._client_install_ui = (bar, btn, pb, self._use_anchor, None)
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
            right, [("busid", "BUSID"), ("type", "Type"), ("desc", "Périphérique"), ("state", "État")],
            [52, 140, 165, 140], height=5)
        frame.pack(fill="both", expand=True)
        self.tree_remote.bind("<Double-1>", lambda e: self._attach())
        rbar = ttk.Frame(right)
        rbar.pack(fill="x", pady=(6, 0))
        ttk.Button(rbar, text="Actualiser", command=self.refresh_remote).pack(side="left")
        ttk.Button(rbar, text="Connecter à ce PC", command=self._attach).pack(side="left", padx=6)
        self.var_auto = tk.BooleanVar(value=True)
        ttk.Checkbutton(rbar, text="Reconnexion auto", variable=self.var_auto).pack(side="left", padx=8)
        rbar2 = ttk.Frame(right)
        rbar2.pack(fill="x", pady=(4, 0))
        ttk.Button(rbar2, text="Demander la libération", command=self._request_release).pack(side="left")
        ttk.Button(rbar2, text="Connecter dès qu'il se libère", command=self._wait_free).pack(side="left", padx=6)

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

    # -- Onglet paramètres ---------------------------------------------- #
    def _build_settings_tab(self):
        t = self.tab_settings
        cols = ttk.Frame(t)
        cols.pack(fill="both", expand=True)
        left = ttk.Frame(cols)
        left.pack(side="left", fill="both", expand=True, padx=(0, 8))
        right = ttk.Frame(cols)
        right.pack(side="left", fill="both", expand=True)

        gen = ttk.Labelframe(left, text="Général", padding=8)
        gen.pack(fill="x")
        row = ttk.Frame(gen)
        row.pack(fill="x")
        ttk.Label(row, text="Nom de ce PC :").pack(side="left")
        self.var_name = tk.StringVar(value=self.cfg["name"])
        ttk.Entry(row, textvariable=self.var_name, width=24).pack(side="left", padx=6)
        ttk.Button(row, text="Enregistrer", command=self._save_name).pack(side="left")
        self.var_autostart = tk.BooleanVar(value=False)
        cb = ttk.Checkbutton(gen, text="Lancer au démarrage de Windows (réduit, sans demande d'autorisation)",
                             variable=self.var_autostart, command=self._toggle_autostart)
        cb.pack(anchor="w", pady=(8, 0))
        if not autostart.supported():
            cb.state(["disabled"])
        self.var_tray = tk.BooleanVar(value=bool(self.cfg["minimize_to_tray"]))
        ttk.Checkbutton(gen, text="Fermer la fenêtre = réduire près de l'horloge (le partage continue)",
                        variable=self.var_tray,
                        command=lambda: self.cfg.__setitem__("minimize_to_tray", bool(self.var_tray.get()))
                        ).pack(anchor="w", pady=(4, 0))
        self.var_notif = tk.BooleanVar(value=bool(self.cfg["notifications"]))
        ttk.Checkbutton(gen, text="Notifications (connexion, déconnexion, qualité dégradée)",
                        variable=self.var_notif,
                        command=lambda: self.cfg.__setitem__("notifications", bool(self.var_notif.get()))
                        ).pack(anchor="w", pady=(4, 0))
        urow = ttk.Frame(gen)
        urow.pack(fill="x", pady=(4, 0))
        self.var_updates = tk.BooleanVar(value=bool(self.cfg["check_updates"]))
        ttk.Checkbutton(urow, text="Vérifier les mises à jour au démarrage", variable=self.var_updates,
                        command=lambda: self.cfg.__setitem__("check_updates", bool(self.var_updates.get()))
                        ).pack(side="left")
        ttk.Button(urow, text="Vérifier maintenant",
                   command=lambda: self._check_updates(manual=True)).pack(side="right")

        auto = ttk.Labelframe(left, text="Partage automatique au branchement", padding=8)
        auto.pack(fill="both", expand=True, pady=(8, 0))
        ttk.Label(auto, foreground="#555", wraplength=430, justify="left",
                  text="Les cartes réseau exigent un partage manuel. Arrêter un partage désactive la règle du modèle. "
                       "Ajout : clic droit sur un périphérique dans « Partager mes USB ».").pack(fill="x")
        self.lst_auto = tk.Listbox(auto, height=5)
        self.lst_auto.pack(fill="both", expand=True, pady=(6, 0))
        ttk.Button(auto, text="Retirer", command=self._remove_auto_rule).pack(anchor="e", pady=(6, 0))

        acc = ttk.Labelframe(right, text="Qui peut utiliser mes USB partagés ?", padding=8)
        acc.pack(fill="both", expand=True)
        self.var_access = tk.StringVar(value=self.cfg["access_mode"])
        ttk.Radiobutton(acc, text="Tout mon réseau Radmin VPN", value="radmin",
                        variable=self.var_access).pack(anchor="w")
        ttk.Radiobutton(acc, text="Seulement les PC autorisés ci-dessous (recommandé)", value="list",
                        variable=self.var_access).pack(anchor="w", pady=(2, 0))
        self.lst_allowed = tk.Listbox(acc, height=6)
        self.lst_allowed.pack(fill="both", expand=True, pady=(6, 0))
        arow = ttk.Frame(acc)
        arow.pack(fill="x", pady=(6, 0))
        self.var_allow_ip = tk.StringVar()
        ttk.Entry(arow, textvariable=self.var_allow_ip, width=16).pack(side="left")
        ttk.Button(arow, text="Ajouter", command=self._add_allowed).pack(side="left", padx=4)
        ttk.Button(arow, text="Ajouter les PC détectés", command=self._add_detected).pack(side="left")
        brow = ttk.Frame(acc)
        brow.pack(fill="x", pady=(6, 0))
        ttk.Button(brow, text="Retirer", command=self._remove_allowed).pack(side="left")
        ttk.Button(brow, text="Appliquer (pare-feu Windows)", command=self._firewall).pack(side="right")
        ttk.Label(acc, foreground="#555", wraplength=430, justify="left",
                  text="Cliquez sur « Appliquer » pour enregistrer les changements et vérifier les règles USB/IP de Windows.").pack(fill="x", pady=(6, 0))
        self._render_settings_lists()

    def _render_settings_lists(self):
        self.lst_allowed.delete(0, "end")
        for ip in self._allowed:
            name = self.peers[ip].name if ip in self.peers else ""
            self.lst_allowed.insert("end", f"{ip}   {name}".rstrip())
        self.lst_auto.delete(0, "end")
        for vp in self.cfg["auto_share"]:
            dev = next((d for d in self.local_devices if d.vidpid == vp), None)
            self.lst_auto.insert("end", f"{vp}   {self._display_name(dev) if dev else ''}".rstrip())

    # -- Onglet historique ---------------------------------------------- #
    def _build_history_tab(self):
        t = self.tab_history
        ttk.Label(t, foreground="#555", text="Qui a utilisé quel appareil, et quand. "
                  "Enregistré automatiquement ; exportable vers Excel.").pack(fill="x", pady=(0, 6))
        frame, self.tree_hist = self._tree(
            t, [("date", "Date"), ("event", "Événement"), ("device", "Appareil"), ("pc", "PC"),
                ("details", "Détails")], [160, 210, 240, 220, 200], height=14)
        bar = ttk.Frame(t)
        bar.pack(side="bottom", fill="x", pady=(8, 0))
        frame.pack(fill="both", expand=True)
        ttk.Button(bar, text="Exporter (Excel / CSV)…", command=self._export_history).pack(side="left")
        ttk.Button(bar, text="Effacer l'historique", command=self._clear_history).pack(side="right")
        for row in self.history.entries:
            self.tree_hist.insert("", 0, values=row)

    def hist(self, event, device="", pc="", details=""):
        row = self.history.add(event, device, pc, details)
        self.tree_hist.insert("", 0, values=row)

    def _export_history(self):
        from tkinter import filedialog
        path = filedialog.asksaveasfilename(
            parent=self.root, defaultextension=".csv", filetypes=[("CSV (Excel)", "*.csv")],
            initialfile=time.strftime("historique-usb-%Y%m%d.csv"))
        if path:
            self.bg(lambda: self.history.export(path), lambda _: self.log(f"Historique exporté : {path}"),
                    "Export de l'historique")

    def _clear_history(self):
        if messagebox.askyesno(APP_NAME, "Effacer tout l'historique d'utilisation ?"):
            self.history.clear()
            self.tree_hist.delete(*self.tree_hist.get_children())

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
        links2 = ttk.Frame(box)
        links2.pack(fill="x", pady=(6, 0))
        if backend.IS_WINDOWS:
            ttk.Button(links2, text="Installer usbip-win2 (utiliser)",
                       command=lambda: self._install_tool("usbip-win2")).pack(side="right")
            ttk.Button(links2, text="Installer usbipd-win (partager)",
                       command=lambda: self._install_tool("usbipd")).pack(side="right", padx=6)
        ttk.Button(links2, text="Créer un rapport de dépannage", command=self._make_report).pack(side="left")
        ttk.Button(links2, text="Ouvrir le dossier des journaux", command=self._open_log_dir).pack(side="left", padx=6)
        ttk.Label(links2, foreground="#555",
                  text="En cas de problème, envoyez le rapport (.zip créé sur le Bureau).").pack(side="left", padx=6)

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
        self.logfile.write(line)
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
                elif kind == "local":
                    self._render_local(*payload)
                elif kind == "notify":
                    self.notify(payload)
                elif kind == "msg":
                    self._on_app_message(*payload)
        except queue.Empty:
            pass
        if not self._quitting:
            self.root.after(100, self._process_queue)

    def notify(self, message: str):
        """Message dans le journal + notification Windows (si activée)."""
        self.log(message)
        if self.cfg["notifications"]:
            self.tray.notify(message)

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
            hint = "Sélectionnez le câble de diagnostic et cliquez sur « Partager ». Gardez le Wi-Fi et le partage de connexion sur ce PC."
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

    def _update_install_bar(self):
        for tool, (bar, _btn, _pb, anchor, backend_obj) in self.install_ui.items():
            if backend_obj.available() or not backend.IS_WINDOWS:
                bar.pack_forget()
            elif not bar.winfo_ismapped():
                bar.pack(fill="x", pady=(0, 8), after=anchor)

    def _install_tool(self, tool: str, then=None):
        """Installe usbipd-win ("usbipd") ou usbip-win2 ("usbip-win2") depuis le .exe."""
        label = installer.TOOLS[tool]["label"]
        if not backend.IS_WINDOWS:
            messagebox.showinfo(APP_NAME, "Sous Linux, installez les outils avec :\n"
                                          "sudo apt install linux-tools-generic hwdata")
            return
        if not backend.is_admin():
            messagebox.showwarning(APP_NAME, "L'installation demande les droits administrateur.\n"
                                             "Cliquez sur « Relancer en administrateur » puis réessayez.")
            return
        if getattr(self, "_installing", False):
            return
        _bar, btn, pb, _anchor, backend_obj = self.install_ui[tool]
        self._installing = True
        btn.state(["disabled"])
        pb["value"] = 5

        def progress(pct):
            self.ui_queue.put(("call", lambda: pb.configure(value=pct)))

        def reset():
            self._installing = False
            btn.state(["!disabled"])

        def work():
            try:
                return installer.install(tool, progress=progress,
                                         log=lambda m: self.ui_queue.put(("log", m)))
            except CommandError as e:
                if then is None:
                    raise
                return CommandError(str(e))       # installation enchaînée : on continue
            finally:
                self.ui_queue.put(("call", reset))

        def done(summary):
            if isinstance(summary, CommandError):
                self.log(f"Échec de l'installation de {label} : {summary}")
                then(f"{label} : ÉCHEC ({str(summary).splitlines()[0]})")
                return
            backend_obj.refresh_tools()
            self._update_diag()
            self._update_install_bar()
            self.notify(summary)
            self.hist(f"{label} installé", "", "", summary)
            if tool == "usbipd":
                self.refresh_local()
                def configured(ok):
                    if then is not None:
                        then(summary if ok else summary + " Pare-feu à vérifier dans Paramètres.")
                    elif ok:
                        messagebox.showinfo(APP_NAME, summary + "\n\nChoisissez le câble puis cliquez sur « Partager ».")
                self._configure_access(after=configured)
            elif then is not None:
                then(summary)
            else:
                self.refresh_imported()
                self._offer_reboot(summary + "\n\nAprès le redémarrage, relancez USB Share Radmin "
                                             "pour vous connecter au câble.")
        self.bg(work, done, f"Installation de {label}")

    def _offer_reboot(self, msg: str):
        """Message de fin d'installation avec proposition de redémarrer tout de suite."""
        if messagebox.askyesno(APP_NAME, msg + "\n\nRedémarrer le PC maintenant ?\n"
                                               "(Enregistrez d'abord votre travail en cours.)"):
            try:
                backend.run(["shutdown", "/r", "/t", "10", "/c",
                             "Redémarrage demandé par USB Share Radmin (nouveau pilote USB)."])
                self.log("Redémarrage du PC dans 10 secondes…")
            except Exception as e:  # noqa: BLE001
                messagebox.showerror(APP_NAME, f"Redémarrage impossible : {e}\nRedémarrez manuellement.")

    def _recheck_tools(self):
        self.server.refresh_tools()
        self.client.refresh_tools()
        self._update_install_bar()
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
            self.var_name.set(self.cfg["name"])
            self._update_header()
            if self.discovery.announce_enabled:
                self.discovery.broadcast_announce()

    def _initial_load(self):
        if self.cfg.skipped_reconnects:
            self.log("Anciennes reconnexions sans modèle USB ignorées. Connectez chaque appareil une fois à la main.")
        self.log(f"{APP_NAME} {__version__} démarré.")
        if self.cfg["check_updates"]:
            self.root.after(4000, self._check_updates)
        if not self.server.available():
            self.log("Outil serveur absent : " + self.server.tool_status())
        if not self.client.available():
            self.log("Outil client absent : " + self.client.tool_status())
        for host in self.cfg["favorites"]:
            self._put_peer_row(host, host, "?", "manuel")
        self._update_install_bar()
        self._apply_role()
        self.refresh_imported()
        self.discovery.query_all()
        self.bg(autostart.is_enabled, lambda on: self.var_autostart.set(bool(on)))
        for host in self.cfg["favorites"]:
            self.discovery.query(host)

    def _apply_role(self):
        """Premier lancement : installe sans clic les outils manquants.

        Logiciel unique : les deux outils (partager + utiliser). Les versions « PC-Partage » /
        « PC-Technicien » n'installent que le leur et ouvrent le bon onglet."""
        if self.role:
            self.notebook.select(self.tab_share if self.role == "share" else self.tab_use)
            self.log("Version " + ("PC qui partage" if self.role == "share" else "PC technicien") + ".")
        wanted = {"share": ["usbipd"], "use": ["usbip-win2"]}.get(self.role, ["usbipd", "usbip-win2"])
        backends = {"usbipd": self.server, "usbip-win2": self.client}
        todo = [t for t in wanted if not backends[t].available()]
        if not todo or not backend.IS_WINDOWS or not backend.is_admin():
            return
        self.log("Installation automatique : " + ", ".join(installer.TOOLS[t]["label"] for t in todo) + "…")
        results = []

        def next_tool(summary=None):
            if summary:
                results.append(summary)
            if todo:
                tool = todo.pop(0)
                self.notebook.select(self.tab_share if tool == "usbipd" else self.tab_use)
                self._install_tool(tool, then=next_tool)
                return
            self._update_install_bar()
            self._update_diag()
            self._update_header()
            msg = "Installation terminée :\n\n" + "\n".join("• " + r for r in results)
            msg += ("\n\nPour partager : onglet « Partager mes USB », choisissez le câble puis « Partager »."
                    "\nPour utiliser un USB distant : onglet « Utiliser un USB distant ».")
            if any("usbip-win2" in r and "ÉCHEC" not in r for r in results):
                self._offer_reboot(msg + "\n\nUn redémarrage est nécessaire (nouveau pilote USB), "
                                         "puis relancez USB Share Radmin.")
            else:
                messagebox.showinfo(APP_NAME, msg)

        self.root.after(800, next_tool)

    def _on_window_close(self):
        if self.cfg["minimize_to_tray"] and self.tray.available:
            self.root.withdraw()
            if not getattr(self, "_tray_hint_shown", False):
                self._tray_hint_shown = True
                self.tray.notify("USB Share Radmin continue en arrière-plan. "
                                 "Clic sur l'icône près de l'horloge pour le rouvrir.")
        else:
            self._quit()

    def _show_window(self):
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()

    def _quit(self):
        self._quitting = True
        self.tray.stop()
        self.discovery.stop()
        self.root.destroy()

    _on_close = _quit

    # -- paramètres ----------------------------------------------------- #
    def _save_name(self):
        name = self.var_name.get().strip()[:40]
        if name:
            self.cfg["name"] = name
            self._update_header()
            self.discovery.broadcast_announce()
            self.log(f"Nom du PC : {name}")

    def _toggle_autostart(self):
        want = bool(self.var_autostart.get())

        def done(_):
            self.log("Démarrage avec Windows " + ("activé." if want else "désactivé."))
        self.bg(autostart.enable if want else autostart.disable, done,
                "Configuration du démarrage automatique")

    def _add_allowed(self, ip=None):
        ip = (ip or self.var_allow_ip.get()).strip()
        if not netutil.is_radmin_ip(ip):
            messagebox.showwarning(APP_NAME, "Entrez une adresse IP Radmin valide (ex. 26.12.34.56).")
            return
        if ip not in self._allowed:
            self._allowed.append(ip)
        self.var_allow_ip.set("")
        self._render_settings_lists()

    def _add_detected(self):
        ips = [ip for ip in self.peers if netutil.is_radmin_ip(ip)]
        if not ips:
            messagebox.showinfo(APP_NAME, "Aucun PC détecté pour le moment sur le réseau Radmin.\n"
                                          "Lancez le logiciel sur l'autre PC ou ajoutez son IP à la main.")
            return
        for ip in ips:
            self._add_allowed(ip)

    def _remove_allowed(self):
        sel = self.lst_allowed.curselection()
        if sel:
            ip = self.lst_allowed.get(sel[0]).split()[0]
            self._allowed = [x for x in self._allowed if x != ip]
            self._render_settings_lists()

    def _remove_auto_rule(self):
        sel = self.lst_auto.curselection()
        if sel:
            vp = self.lst_auto.get(sel[0]).split()[0]
            self.cfg["auto_share"] = [x for x in self.cfg["auto_share"] if x != vp]
            self._render_settings_lists()
            self.refresh_local()

    # ================================================================== #
    #  Partage (serveur)
    # ================================================================== #
    def _display_name(self, dev) -> str:
        return self.cfg.alias(dev.vidpid, dev.busid) or dev.description

    def _peer_name(self, ip: str) -> str:
        if not ip:
            return ""
        peer = self.peers.get(ip)
        return f"{peer.name} ({ip})" if peer else ip

    def _shared_for_announce(self):
        with self._lock:
            return [{"busid": d.busid, "desc": d.description, "vidpid": d.vidpid,
                     "alias": self.cfg.alias(d.vidpid, d.busid), "user": self.users.get(d.busid, "")}
                    for d in self.local_devices if d.shared]

    def _cable_hint(self, text=""):
        if not text:
            text = ("Nouveaux partages bloqués pour les cartes réseau et téléphones détectés."
                    if self._diag_enabled else "Mode général. Vérifiez le câble avant de partager.")
        self.lbl_cable.configure(text=text)

    def _toggle_diagnostic(self):
        if not self._server_actions.acquire(blocking=False):
            self.var_diag.set(self._diag_enabled)
            messagebox.showinfo(APP_NAME, "Une opération est en cours. Réessayez dans un instant.")
            return
        try:
            self._diag_enabled = bool(self.var_diag.get())
        finally:
            self._server_actions.release()
        self._finish_search()
        self.log("Mode diagnostic USB " + ("activé." if self._diag_enabled else "désactivé pour cette session."))
        self.refresh_local()

    def _finish_search(self, text=""):
        if self._cable_timeout is not None:
            self.root.after_cancel(self._cable_timeout)
            self._cable_timeout = None
        self._cable_baseline = None
        self._located_key = None
        self.find_cable.configure(text="Repérer le câble")
        self._cable_hint(text)

    def _locate_cable(self):
        if self._cable_baseline is not None:
            self._finish_search()
            return
        if not self.server.available():
            messagebox.showinfo(APP_NAME, "Installez d’abord l’outil de partage USB.")
            return
        if not messagebox.askokcancel(APP_NAME,
                "À utiliser avant de brancher le câble de diagnostic.\n\n"
                "Ne débranchez aucun câble en cours d’utilisation. Si le câble est déjà branché, "
                "sélectionnez-le directement dans la liste.\n\n"
                "Cliquez sur OK et attendez le message vous invitant à brancher le câble."):
            return
        self._located_key = None
        self.find_cable.state(["disabled"])
        self._cable_hint("Lecture des ports en cours…")
        def read():
            try:
                return self.server.list_devices()
            except Exception as exc:
                return exc
        def ready(result):
            self.find_cable.state(["!disabled"])
            if isinstance(result, Exception):
                self._finish_search("Lecture impossible. Cliquez sur « Actualiser ».")
                self.log(f"Repérage impossible. {result}")
                return
            self._cable_baseline = {(d.busid, d.vidpid) for d in result}
            self.tree_local.selection_remove(*self.tree_local.selection())
            self.find_cable.configure(text="Annuler")
            self._cable_hint("Branchez seulement le câble de diagnostic maintenant. Recherche pendant 60 s.")
            self._cable_timeout = self.root.after(60000, lambda: self._finish_search(
                "Aucun câble repéré. Vérifiez le pilote et le branchement."))
            self.refresh_local()
        self.bg(read, ready)

    def _choose_local(self, rows, selected):
        if self._cable_baseline is not None:
            new = [d for d in rows if (d.busid, d.vidpid) not in self._cable_baseline]
            if not new:
                return None
            if len(new) > 1:
                self._finish_search("Plusieurs appareils détectés. Sélectionnez votre câble à la main.")
                return None
            device = new[0]
            if devices.protected_hint(device):
                self._finish_search("Téléphone ou carte réseau détecté. Aucun câble sélectionné.")
                return None
            info = ("Déjà partagé. Vérifiez le partage existant." if device.shared
                    else "Vérifiez la ligne puis cliquez sur « Partager ».")
            self._finish_search(f"Nouvel appareil sur le port {device.busid}. {info}")
            self._located_key = (device.busid, device.vidpid, device.description)
            return device
        if self._located_key is not None and (not selected or
                (selected.busid, selected.vidpid, selected.description) != self._located_key or
                not any((d.busid, d.vidpid, d.description) == self._located_key and not d.shared for d in rows)):
            self._located_key = None
            self._cable_hint()
        if selected:
            return next((d for d in rows if d.busid == selected.busid and d.vidpid == selected.vidpid
                         and d.description == selected.description), None)
        return devices.diagnostic_candidate(rows)

    def refresh_local(self):
        """Demande une mise à jour immédiate (faite par le fil de surveillance serveur)."""
        if not self.server.available():
            self.tree_local.delete(*self.tree_local.get_children())
            return
        self._server_wake.set()

    def _server_loop(self):
        """Surveille les USB locaux : partage automatique et « qui utilise quoi »."""
        # Une ancienne règle ne doit pas déclencher de partage pendant le repérage.
        # Conserver la suspension après la sélection, jusqu'au retrait ou à la suppression de la règle.
        held = set()
        while not self._quitting:
            if self.server.available():
                try:
                    devs = self.server.list_devices()
                    present = {(d.busid, d.vidpid) for d in devs}
                    self._auto_failed &= present
                    auto = {key for key in present if key[1] in self.cfg["auto_share"]}
                    held &= auto
                    baseline = self._cable_baseline
                    if baseline is not None:
                        held.update(auto - baseline)
                    for d in devs:
                        key = (d.busid, d.vidpid)
                        if (d.shared or not self._access_ready or d.vidpid not in self.cfg["auto_share"]
                                or key in held or key in self._auto_failed or self._quitting):
                            continue
                        try:
                            with self._server_actions:
                                if not self._access_ready or d.vidpid not in self.cfg["auto_share"]:
                                    continue
                                if devices.protected_hint(d):
                                    raise CommandError("Téléphone ou carte réseau exclu du partage automatique.")
                                result = guard.bind(self.server, d, diagnostic=True)
                                if isinstance(result, guard.Check):
                                    raise CommandError("Carte réseau détectée par Windows. Partage manuel uniquement.")
                                d.state = "Shared"
                            self.ui_queue.put(("notify", f"Partage automatique : {d.description} ({d.busid})"))
                        except CommandError as e:
                            self._auto_failed.add(key)
                            self.ui_queue.put(("log", f"Partage automatique de {d.busid} impossible : {e}"))
                    users = self.server.users()
                    self.ui_queue.put(("local", (devs, users)))
                except CommandError as e:
                    self.ui_queue.put(("log", f"Lecture des USB locaux : {e}"))
            self._server_wake.wait(SERVER_POLL)
            self._server_wake.clear()

    def _render_local(self, devs, users):
        old_users = self.users
        old_id = self._selected(self.tree_local)
        previous = next((d for d in self.local_devices if d.busid == old_id), None)
        with self._lock:
            self.local_devices = devs
            self.users = users
        names = {d.busid: self._display_name(d) for d in devs}
        if not self._checked_existing:
            self._checked_existing = True
            existing = [d.busid for d in devs if d.shared and devices.protected_hint(d)]
            if existing:
                messagebox.showwarning(APP_NAME, "Téléphone ou carte réseau déjà partagé sur " + ", ".join(existing) +
                                       ". Windows peut conserver un ancien partage après redémarrage. "
                                       "Arrêtez ce partage si cet appareil fournit Internet ou Radmin.")
        for busid, ip in users.items():
            if old_users.get(busid) != ip:
                self.notify(f"{names.get(busid, busid)} est maintenant utilisé par {self._peer_name(ip)}")
                self.hist("Utilisé à distance", names.get(busid, busid), self._peer_name(ip))
        for busid, ip in old_users.items():
            if busid not in users:
                self.notify(f"{names.get(busid, busid)} n'est plus utilisé par {self._peer_name(ip)}")
                self.hist("Libéré", names.get(busid, busid), self._peer_name(ip))

        selected = self._choose_local(devs, previous)
        self.tree_local.delete(*self.tree_local.get_children())
        rank = {devices.DIAG.key: 0, devices.SERIAL.key: 1, devices.NETWORK.key: 8, devices.PHONE.key: 8}
        for d in sorted(devs, key=lambda d: rank.get(devices.classify(d.vidpid, d.description).key, 5)):
            low = d.state.lower()
            if low.startswith("attached") or d.busid in users:
                state = "Utilisé à distance"
            elif low.startswith("not shared"):
                state = "Non partagé"
            elif low.startswith("shared"):
                state = "Partagé" + (" (forcé)" if "forced" in low else "")
            else:
                state = d.state
            dtype = devices.classify(d.vidpid, d.description)
            tags = (("inuse",) if d.busid in users else ("shared",) if d.shared
                    else ())
            if self._diag_enabled and devices.protected_hint(d):
                if not d.shared and d.busid not in users:
                    state, tags = "Protégé", ("protected",)
                elif d.busid not in users:
                    state = "Déjà partagé"
            self.tree_local.insert("", "end", iid=d.busid, tags=tags, values=(
                d.busid, dtype.label, names[d.busid], d.vidpid, state,
                self._peer_name(users.get(d.busid, "")),
                "oui" if d.vidpid in self.cfg["auto_share"] else ""))
        if selected:
            self.tree_local.selection_set(selected.busid)
            if previous is None:
                self.tree_local.see(selected.busid)
        in_use = len(users)
        self.tray.set_tooltip(f"{APP_NAME} - {sum(d.shared for d in devs)} partagé(s), {in_use} utilisé(s) "
                              f"à distance, {len(self.imported)} connecté(s) ici")
        if self.discovery.announce_enabled:
            self.discovery.broadcast_announce()
        self._render_settings_lists()

    def _selected_local(self):
        busid = self._selected(self.tree_local)
        if not busid:
            messagebox.showinfo(APP_NAME, "Sélectionnez d'abord un périphérique.")
            return None
        return next((d for d in self.local_devices if d.busid == busid), None)

    def _set_alias(self):
        dev = self._selected_local()
        if not dev:
            return
        name = simpledialog.askstring(
            APP_NAME, f"Surnom pour « {dev.description} » ({dev.busid}) :\n"
                      "(visible aussi par les autres PC ; vide = nom d'origine)",
            initialvalue=self.cfg.alias(dev.vidpid, dev.busid), parent=self.root)
        if name is not None:
            self.cfg.set_alias(dev.vidpid, dev.busid, name.strip())
            self.refresh_local()

    def _toggle_auto_share(self):
        dev = self._selected_local()
        if not dev:
            return
        if dev.vidpid not in self.cfg["auto_share"] and devices.protected_hint(dev):
            messagebox.showwarning(APP_NAME, "Le partage automatique est désactivé pour les téléphones et cartes réseau.")
            return
        on = self.cfg.toggle_auto_share(dev.vidpid)
        self._auto_failed.discard((dev.busid, dev.vidpid))
        self.log(f"Partage automatique de « {self._display_name(dev)} » ({dev.vidpid}) "
                 + ("activé : il sera partagé dès son branchement." if on else "désactivé."))
        self.refresh_local()

    def _release(self):
        dev = self._selected_local()
        if not dev:
            return
        ip = self.users.get(dev.busid)
        if not ip and not dev.state.lower().startswith("attached"):
            messagebox.showinfo(APP_NAME, "Ce périphérique n'est utilisé par aucun PC distant.")
            return
        if not messagebox.askyesno(APP_NAME, f"Déconnecter {self._peer_name(ip) or 'le PC distant'} de "
                                             f"« {self._display_name(dev)} » ?\n\n"
                                             "Pour lui, ce sera comme si l'appareil était débranché."):
            return
        self.bg(lambda: self.server.release(dev.busid),
                lambda _: (self.log(f"{self._display_name(dev)} libéré."), self.refresh_local()),
                "Déconnexion du PC distant")

    def _share(self, share: bool, force: bool = False):
        dev = self._selected_local()
        if not dev:
            return
        busid, name = dev.busid, self._display_name(dev)
        if share and self._diag_enabled and devices.protected_hint(dev):
            messagebox.showwarning(APP_NAME, "Téléphone ou carte réseau protégé par le mode diagnostic USB. "
                                   "Sélectionnez uniquement votre câble de diagnostic.")
            return
        if share and not self._access_ready:
            msg = ("Vérification du pare-feu en cours. Réessayez dans un instant." if self._access_busy
                   else "Vérifiez les paramètres d’accès puis cliquez sur « Appliquer le pare-feu ».")
            messagebox.showwarning(APP_NAME, msg)
            return
        if not share and dev.vidpid in self.cfg["auto_share"]:
            try:
                self.cfg["auto_share"] = [v for v in self.cfg["auto_share"] if v != dev.vidpid]
            except OSError as exc:
                self.cfg.data["auto_share"] = [v for v in self.cfg["auto_share"] if v != dev.vidpid]
                messagebox.showwarning(APP_NAME, f"Arrêt automatique non enregistré. Vérifiez la règle avant "
                                       f"de relancer le logiciel.\n{exc}")
            self.log(f"Partage automatique désactivé pour le modèle {dev.vidpid}.")
        what = ("Partage de " if share else "Arrêt du partage de ") + busid

        def work(consent=None):
            with self._server_actions:
                if not share:
                    return self.server.unshare(busid)
                if self._quitting or not self._access_ready:
                    raise CommandError("Partage annulé. Vérifiez le pare-feu.")
                return guard.bind(self.server, dev, force, consent, diagnostic=self._diag_enabled)

        def done(out):
            if isinstance(out, guard.Check):
                if messagebox.askyesno(APP_NAME,
                        f"« {name} » sur le port {busid} est une carte réseau USB.\n\n"
                        "Confirmez uniquement si elle est reliée au véhicule (ENET / DoIP). "
                        "Si elle assure Internet ou Radmin, le partage peut couper la connexion.\n\n"
                        "Partager cette carte dédiée au véhicule ?", icon="warning", default="no"):
                    self.bg(lambda: work(out), done, what)
                return
            self.log(f"{what} : OK" + (f"\n{out}" if out else ""))
            self.hist("Partage activé" if share else "Partage arrêté", name, "", "forcé" if force else "")
            self.refresh_local()

        self.bg(work, done, what)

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
        self._configure_access(manual=True)

    def _configure_access(self, manual=False, verify_only=False, after=None):
        if self._access_busy:
            if manual:
                messagebox.showinfo(APP_NAME, "Vérification du pare-feu en cours. Réessayez dans un instant.")
            if after:
                after(False)
            return
        mode = self.var_access.get() if manual else self.cfg["access_mode"]
        allowed = list(self._allowed if manual else self.cfg["allowed_ips"])
        self._access_busy = True
        self._access_ready = False

        def work():
            try:
                with self._server_actions:
                    if verify_only:
                        firewall.verify(DISCOVERY_PORT, firewall.addresses(mode, allowed))
                    else:
                        self.server.apply_access(DISCOVERY_PORT, mode, allowed)
                return ""
            except Exception as exc:
                return str(exc) or "Échec de la vérification."

        def done(err):
            self._access_busy = False
            if not err and manual:
                old = self.cfg["access_mode"], self.cfg["allowed_ips"]
                self.cfg.data.update(access_mode=mode, allowed_ips=allowed)
                try:
                    self.cfg.save()
                except OSError as exc:
                    self.cfg.data.update(access_mode=old[0], allowed_ips=old[1])
                    err = f"Règles modifiées, mais préférences non enregistrées. {exc}"
            if err:
                msg = ("Accès USB non confirmé. Les nouveaux partages sont suspendus. "
                       "Vérifiez les partages existants et cliquez sur « Appliquer le pare-feu ».\n\n" + err)
                self.log(msg)
                messagebox.showwarning(APP_NAME, msg)
            else:
                self._access_ready = True
                self.refresh_local()
                scope = ", ".join(allowed) if mode == "list" else "réseau Radmin (26.0.0.0/8)"
                self.log("Règles USB/IP vérifiées pour " + scope + ".")
                if manual:
                    messagebox.showinfo(APP_NAME, "Pare-feu appliqué. Règles vérifiées pour " + scope + ".")
            if after:
                after(not err)

        self.bg(work, done, "Vérification du pare-feu")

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
        while not self._quitting:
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
            self.notify(f"ATTENTION : connexion {q.label.lower()} avec {self._peer_name(host)} "
                        f"({q.detail}). Évitez toute opération d'écriture sur le véhicule.")
            self.hist("Qualité dégradée", "", self._peer_name(host), q.detail)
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

    def _forget_peer_state(self, ip):
        self.peers.pop(ip, None)
        self.quality.pop(ip, None)
        if self.current_host == ip:
            self._remote_serial += 1
            self.current_host = None
            self.remote_devices = []
            self.tree_remote.delete(*self.tree_remote.get_children())
            self._show_quality(None)
            self.lbl_quality.configure(text="Sélectionnez un PC")
            self.tree_peers.selection_remove(ip)
        if ip in self.cfg["favorites"]:
            self._put_peer_row(ip, ip, "?", "manuel")
        elif self.tree_peers.exists(ip):
            self.tree_peers.delete(ip)

    def _on_peer(self, peer):
        previous = self.peers.get(peer.ip)
        if not peer.sharing:
            self._forget_peer_state(peer.ip)
            return
        self.peers[peer.ip] = peer
        source = "manuel" if peer.ip in self.cfg["favorites"] else "auto"
        self._put_peer_row(peer.ip, peer.name, len(peer.devices), source)
        if previous is None:
            self.log(f"PC trouvé : {peer.name} ({peer.ip}) - {len(peer.devices)} USB partagé(s)")
        if self.current_host == peer.ip:
            def topology(p):
                return sorted((d["busid"], d.get("vidpid", ""), d.get("desc", "")) for d in p.devices)
            retry = self._retry_remote_at is not None and time.monotonic() >= self._retry_remote_at
            if previous is None or topology(peer) != topology(previous) or retry:
                self.refresh_remote()
            else:
                for d in self.remote_devices:
                    self.tree_remote.item(d.busid, values=self._remote_values(
                        peer.ip, d.busid, d.vidpid, d.description))

    def _tick_peers(self):
        now = time.time()
        for ip, peer in list(self.peers.items()):
            if now - peer.last_seen > PEER_TIMEOUT:
                self._forget_peer_state(ip)
        for host in self.cfg["favorites"]:
            self.discovery.query(host)
        if self.radmin_ip != netutil.get_radmin_ip():
            self._update_header()
            self._update_diag()
            self.discovery.query_all()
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
        self._forget_peer_state(ip)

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
                       "(bouton « Appliquer le pare-feu » sur l'autre PC).")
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
        self._remote_serial += 1
        serial = self._remote_serial
        self._retry_remote_at = None
        selected = self._selected(self.tree_remote)
        self.remote_devices = []
        self.tree_remote.delete(*self.tree_remote.get_children())

        def done(devs):
            if serial != self._remote_serial or host != self.current_host:
                return
            if isinstance(devs, CommandError):
                self._retry_remote_at = time.monotonic() + 5
                self.log(f"Liste de {host} impossible : {devs}")
                return
            peer = self.peers.get(host)
            if devs is None:  # En l’absence de client, afficher uniquement les annonces.
                devs = [backend.RemoteDevice(d["busid"], d.get("desc", ""), d.get("vidpid", ""))
                        for d in (peer.devices if peer else [])]
            self.remote_devices = list({d.busid: d for d in devs}.values())
            for d in self.remote_devices:
                self.tree_remote.insert("", "end", iid=d.busid, values=self._remote_values(
                    host, d.busid, d.vidpid, d.description))
            if selected and self.tree_remote.exists(selected):
                self.tree_remote.selection_set(selected)
            self.statusbar.configure(text=f"{host} : {len(self.remote_devices)} périphérique(s) partagé(s).")

        if not self.client.available():
            done(None)
            self.log("usbip-win2 n'est pas installé : impossible de se connecter (voir Diagnostic).")
            return

        def get():
            try:
                return self.client.list_remote(host)
            except CommandError as e:
                return e
        self.bg(get, done, f"Interrogation de {host}")

    def _remote_info(self, host, busid) -> dict:
        peer = self.peers.get(host)
        if peer:
            for d in peer.devices:
                if d.get("busid") == busid:
                    return d
        return {}

    def _remote_values(self, host, busid, vidpid, desc):
        info = self._remote_info(host, busid)
        vidpid = vidpid or info.get("vidpid", "")
        name = info.get("alias") or desc or info.get("desc", "")
        user = info.get("user", "")
        my_ips = set(netutil.local_ips())
        if not user:
            state = "Disponible"
        elif user in my_ips:
            state = "Connecté ici"
        else:
            state = "Occupé : " + (self.peers[user].name if user in self.peers else user)
        return (busid, devices.classify(vidpid, desc or info.get("desc", "")).label, name, state)

    def _selected_model(self, busid):
        return next((d.vidpid for d in self.remote_devices if d.busid == busid), "")

    def _check_remote_model(self, host, busid, expected):
        matches = [d.vidpid for d in self.client.list_remote(host) if d.busid == busid]
        if not expected or matches != [expected]:
            raise CommandError("Périphérique absent ou modèle USB différent. Actualisez la liste.")

    def _attach(self):
        host = self.current_host
        busid = self._selected(self.tree_remote)
        if not host or not busid:
            messagebox.showinfo(APP_NAME, "Sélectionnez un PC puis un périphérique.")
            return
        desc = self.tree_remote.item(busid, "values")[2]
        state = self.tree_remote.item(busid, "values")[3]
        auto = bool(self.var_auto.get())
        model = self._selected_model(busid)
        if state.startswith("Occupé") and not messagebox.askyesno(
                APP_NAME, f"« {desc} » semble déjà utilisé ({state[9:]}).\nEssayer quand même ?"):
            return
        q = self.quality.get(host)
        if q and q.level <= 1 and not messagebox.askyesno(
                APP_NAME, f"Qualité de connexion {q.label.lower()} avec {host}.\n{q.detail}\n\n"
                          f"{q.advice}\n\nConnecter quand même ?", icon="warning"):
            return

        def done(out):
            self.notify(f"Connecté : {desc} ({self._peer_name(host)})")
            if not getattr(self, "_driver_tip_shown", False):
                self._driver_tip_shown = True
                messagebox.showinfo(APP_NAME, f"« {desc} » est maintenant branché virtuellement sur CE PC.\n\n"
                                    "Lancez votre logiciel de diagnostic comme si le câble était ici.\n\n"
                                    "S'il ne le voit pas : installez sur CE PC le pilote / logiciel du "
                                    "fabricant du câble. Fermez la session de diagnostic avant de déconnecter l’appareil.")
            self.hist("Connecté ici", desc, self._peer_name(host))
            if out:
                self.log(out)
            if auto and model:
                self.cfg.remember(host, busid, desc, model)
            else:
                self.cfg.forget(host, busid)
                if auto:
                    self.log("Modèle USB inconnu. Reconnexion automatique désactivée.")
            self.refresh_imported()
        key = (host, busid)
        if key in self._attach_pending or key in self._reconnecting:
            return
        self._attach_pending.add(key)

        def attach():
            try:
                with self._client_actions:
                    if host != self.current_host or not any(d.busid == busid for d in self.remote_devices):
                        raise CommandError("La liste des appareils a changé. Sélectionnez à nouveau le périphérique.")
                    if any((i.host, i.busid) == key for i in self.client.imported()):
                        raise CommandError("Ce périphérique est déjà connecté à ce PC.")
                    if model:
                        self._check_remote_model(host, busid, model)
                    if self._quitting or self.current_host != host or self._selected_model(busid) != model:
                        raise CommandError("La sélection a changé. Connexion annulée.")
                    return self.client.attach(*key)
            finally:
                self._attach_pending.discard(key)
        self.bg(attach, done, f"Connexion à {desc}")

    def _auto_keys(self):
        return {(e["host"], e["busid"]) for e in self.cfg["auto_reconnect"]}

    def refresh_imported(self, quiet=False):
        if not self.client.available():
            return

        self._ports_serial += 1
        serial = self._ports_serial

        def done(items):
            if serial != self._ports_serial:
                return
            if isinstance(items, CommandError):
                if not quiet or not self._port_error:
                    self.log(f"Lecture des ports impossible, dernière liste conservée. {items}")
                self._port_error = True
                return
            self._port_error = False
            self.imported = items
            sel = self._selected(self.tree_imported)
            self.tree_imported.delete(*self.tree_imported.get_children())
            auto = self._auto_keys()
            for it in items:
                q = self.quality.get(it.host)
                qtxt = (f"{q.label} ({q.short})" if q.level else q.label) if q else "…"
                alias = self._remote_info(it.host, it.busid).get("alias")
                desc = f"{alias}  —  {it.description}" if alias else it.description
                self.tree_imported.insert("", "end", iid=it.port, tags=self._qtag(it.host), values=(
                    it.port, desc, self._peer_name(it.host), it.busid, qtxt,
                    "oui" if (it.host, it.busid) in auto else ""))
            if sel and self.tree_imported.exists(sel):
                self.tree_imported.selection_set(sel)

        def get():
            try:
                return self.client.imported()
            except CommandError as e:
                return e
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
            self.notify(f"Déconnecté : {item.description if item else 'port ' + port}")
            self.hist("Déconnecté", item.description if item else f"port {port}",
                      self._peer_name(item.host) if item else "")
            self.refresh_imported()
        def detach():
            with self._client_actions:
                if not item or not any((d.port, d.host, d.busid) == (port, item.host, item.busid)
                                       for d in self.client.imported()):
                    raise CommandError("Le port a changé. Actualisez la liste et réessayez.")
                return self.client.detach(port)
        self.bg(detach, done, f"Déconnexion du port {port}")

    # -- demande de libération / file d'attente -------------------------- #
    def _selected_remote(self):
        host = self.current_host
        busid = self._selected(self.tree_remote)
        if not host or not busid:
            messagebox.showinfo(APP_NAME, "Sélectionnez un PC puis un périphérique.")
            return None
        return host, busid, self.tree_remote.item(busid, "values")[2]

    def _wait_free(self, quiet=False):
        sel = self._selected_remote()
        if not sel:
            return
        host, busid, desc = sel
        model = self._selected_model(busid)
        if not model:
            messagebox.showwarning(APP_NAME, "Modèle USB inconnu. Utilisez la connexion manuelle.")
            return
        self.cfg.remember(host, busid, desc, model)
        if not quiet:
            self.log(f"En attente : « {desc} » sera connecté dès qu'il sera libre.")
            self.hist("Mis en attente", desc, self._peer_name(host))
        self.refresh_imported()

    def _request_release(self):
        sel = self._selected_remote()
        if not sel:
            return
        host, busid, desc = sel
        if not self._selected_model(busid):
            messagebox.showwarning(APP_NAME, "Modèle USB inconnu. Actualisez la liste avant de demander la libération.")
            return
        self.discovery.send_message(host, "release_request", busid=busid, device=desc)
        self._wait_free(quiet=True)
        self.log(f"Demande de libération de « {desc} » envoyée à {self._peer_name(host)}. "
                 "Il sera connecté ici dès qu'il sera libéré.")
        self.hist("Demande de libération envoyée", desc, self._peer_name(host))

    def _on_app_message(self, kind, msg, ip):
        busid = str(msg.get("busid", ""))
        requester = f"{msg.get('name', '')} ({ip})" if msg.get("name") else ip
        if kind == "release_reply":
            device = str(msg.get("device", busid))
            if msg.get("accepted"):
                self.notify(f"{requester} a libéré « {device} ». Connexion en cours…")
                self.hist("Libération acceptée", device, requester)
            else:
                self.notify(f"{requester} a refusé de libérer « {device} » pour le moment.")
                self.hist("Libération refusée", device, requester, str(msg.get("reason", "")))
            return
        # kind == "release_request" : quelqu'un veut un appareil que nous partageons
        dev = next((d for d in self.local_devices
                    if d.busid == busid and (d.shared or busid in self.users)), None)
        if dev is None or (ip, busid) in self._pending_requests:
            return
        name = self._display_name(dev)
        user = self.users.get(busid)
        if not user:
            self.discovery.send_message(ip, "release_reply", busid=busid, device=name, accepted=True)
            return
        if user == ip:
            return
        self._pending_requests.add((ip, busid))
        self.hist("Demande de libération reçue", name, requester, f"utilisé par {self._peer_name(user)}")
        self.notify(f"{requester} demande à utiliser « {name} »")
        self._release_dialog(ip, requester, dev, name, user)

    def _release_dialog(self, ip, requester, dev, name, user):
        win = tk.Toplevel(self.root)
        win.title(APP_NAME)
        win.resizable(False, False)
        win.attributes("-topmost", True)
        frm = ttk.Frame(win, padding=16)
        frm.pack(fill="both", expand=True)
        ttk.Label(frm, text="Demande de libération", font=("Segoe UI", 12, "bold")).pack(anchor="w")
        ttk.Label(frm, justify="left", wraplength=420,
                  text=f"{requester} demande à utiliser « {name} ».\n\n"
                       f"Il est actuellement utilisé par {self._peer_name(user)}.\n"
                       "Libérer l'appareil le déconnectera de ce PC (comme un débranchement).").pack(
            anchor="w", pady=(8, 0))
        lbl = ttk.Label(frm, foreground="#555")
        lbl.pack(anchor="w", pady=(8, 0))
        row = ttk.Frame(frm)
        row.pack(fill="x", pady=(12, 0))
        state = {"left": RELEASE_TIMEOUT, "done": False}

        def finish(accept: bool, reason=""):
            if state["done"]:
                return
            state["done"] = True
            self._pending_requests.discard((ip, dev.busid))
            win.destroy()
            if accept:
                def ok(_):
                    self.discovery.send_message(ip, "release_reply", busid=dev.busid, device=name, accepted=True)
                    self.hist("Libération acceptée", name, requester)
                    self.refresh_local()

                def release():
                    try:
                        return self.server.release(dev.busid)
                    except CommandError:
                        self.discovery.send_message(ip, "release_reply", busid=dev.busid, device=name,
                                                    accepted=False, reason="échec de la libération")
                        raise
                self.bg(release, ok, "Libération de l'appareil")
            else:
                self.discovery.send_message(ip, "release_reply", busid=dev.busid, device=name,
                                            accepted=False, reason=reason)
                self.hist("Libération refusée", name, requester, reason)

        def tick():
            if state["done"]:
                return
            if state["left"] <= 0:
                finish(False, "pas de réponse")
                return
            lbl.configure(text=f"Refus automatique dans {state['left']} s")
            state["left"] -= 1
            win.after(1000, tick)

        ttk.Button(row, text="Libérer", command=lambda: finish(True)).pack(side="right")
        ttk.Button(row, text="Refuser", command=lambda: finish(False, "refusé")).pack(side="right", padx=6)
        win.protocol("WM_DELETE_WINDOW", lambda: finish(False, "refusé"))
        win.update_idletasks()
        if self.root.state() == "withdrawn":
            x = (win.winfo_screenwidth() - win.winfo_width()) // 2
            y = (win.winfo_screenheight() - win.winfo_height()) // 3
        else:
            x = self.root.winfo_rootx() + (self.root.winfo_width() - win.winfo_width()) // 2
            y = self.root.winfo_rooty() + (self.root.winfo_height() - win.winfo_height()) // 3
        win.geometry(f"+{max(x, 0)}+{max(y, 0)}")
        win.lift()
        win.focus_force()
        tick()

    # -- mises à jour / rapport ------------------------------------------ #
    def _check_updates(self, manual=False):
        def done(info):
            if not info:
                if manual:
                    messagebox.showinfo(APP_NAME, f"Vous avez la dernière version ({__version__}).")
                return
            self.notify(f"Nouvelle version disponible : {info['version']}")
            if not messagebox.askyesno(APP_NAME, f"Une nouvelle version est disponible : {info['version']} "
                                                 f"(vous avez {__version__}).\n\nL'installer maintenant ?"):
                return
            if updater.can_self_update() and info.get("url"):
                self.bg(lambda: updater.install(info["url"], info["digest"]),
                        lambda _: (self.hist("Mise à jour installée", "", "", info["version"]), self._quit()),
                        "Téléchargement de la mise à jour")
            else:
                webbrowser.open(updater.RELEASE_PAGE)

        def get():
            try:
                return updater.check()
            except Exception as e:  # noqa: BLE001
                if manual:
                    raise CommandError(f"Impossible de vérifier les mises à jour : {e}")
                return None
        self.bg(get, done, "Vérification des mises à jour" if manual else "")

    def _make_report(self):
        extra = self.txt_log.get("1.0", "end")[-20000:]

        def done(path):
            self.log(f"Rapport créé : {path}")
            if backend.IS_WINDOWS:
                import subprocess
                subprocess.Popen(["explorer", "/select,", path])
            messagebox.showinfo(APP_NAME, f"Rapport créé :\n{path}\n\nEnvoyez ce fichier pour obtenir de l'aide.")
        self.bg(lambda: report.build(self.server, self.client, "Journal de la session :\n" + extra),
                done, "Création du rapport")

    def _open_log_dir(self):
        from .config import config_dir
        folder = config_dir()
        if backend.IS_WINDOWS:
            import os
            os.startfile(folder)  # noqa: S606
        else:
            webbrowser.open("file://" + folder)

    def _clear_auto(self):
        self.cfg["auto_reconnect"] = []
        self.log("Liste des reconnexions automatiques vidée.")
        self.refresh_imported()

    def _reconnect_loop(self):
        """Reconnecte automatiquement les USB mémorisés si la liaison Radmin a sauté."""
        while not self._quitting:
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
                if not e.get("vidpid"):
                    continue
                if key in current or key in self._reconnecting:
                    continue
                if not netutil.tcp_check(e["host"], USBIP_PORT, timeout=2):
                    continue
                self._reconnecting.add(key)
                try:
                    self._check_remote_model(*key, e["vidpid"])
                    with self._client_actions:
                        if self._quitting or key not in self._auto_keys() or key in self._attach_pending:
                            continue
                        if key in {(i.host, i.busid) for i in self.client.imported()}:
                            continue
                        if self._quitting or not any(item is e for item in self.cfg["auto_reconnect"]):
                            continue
                        self.client.attach(*key)
                    self.ui_queue.put(("notify", f"Connecté automatiquement : {e.get('desc', '')} ({key[0]})"))
                    self.ui_queue.put(("call", lambda e=e, key=key: self.hist(
                        "Connecté automatiquement", e.get("desc", ""), self._peer_name(key[0]))))
                    self.ui_queue.put(("call", lambda: self.refresh_imported(quiet=True)))
                except CommandError:
                    pass  # l'appareil est peut-être utilisé par un autre PC : on réessaiera
                finally:
                    self._reconnecting.discard(key)


def main():
    import sys
    start_hidden = "--tray" in sys.argv
    if backend.IS_WINDOWS:
        try:  # texte net sur les écrans haute résolution
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:  # noqa: BLE001
            pass
    root = tk.Tk()
    App(root, start_hidden=start_hidden)
    root.mainloop()
