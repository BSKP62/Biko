"""Tests d’interface isolés, sans pilote, modification Windows ni connexion VPN."""

import os, sys, time, json, tempfile, traceback

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import tkinter as tk
from usbshare import gui, backend, netutil, discovery, autostart, guard, firewall
from usbshare.config import Config
from unittest.mock import Mock, patch

me = "26.1.1.1"
peer = "26.2.2.2"
other = "26.3.3.3"
dev = "1-1"
vid = "0781:5581"
name = "Test USB"
# Simulate USB hardware, Windows CLI, VPN and scheduler only. The GUI, config, history, callbacks and parsing are real.
backend.IS_WINDOWS = True
backend.is_admin = lambda: True
backend.find_usbipd_win = lambda: "usbipd"
backend.find_usbip = lambda: "usbip"
netutil.local_ips = lambda: [me]
netutil.get_radmin_ip = lambda: me
netutil.measure_quality = lambda *a, **k: netutil.rate_quality([20] * 5, 5)
netutil.tcp_check = lambda *a, **k: True
discovery.Discovery.start = lambda self: True
sends = []
discovery.Discovery._send = lambda self, payload, addr, *p: sends.append((json.loads(payload), addr))
gui.Tray.start = lambda self: False
gui.App._reconnect_loop_orig = gui.App._reconnect_loop
gui.App._reconnect_loop = lambda self: None
gui.App._quality_loop = lambda self: None
test_dir = tempfile.TemporaryDirectory()
os.environ.update(APPDATA=test_dir.name, XDG_CONFIG_HOME=test_dir.name)
autostart.is_enabled = lambda: False
cfg = Config()
cfg["check_updates"] = False
popups = []
answers = []
for f in ["showinfo", "showerror", "showwarning"]:
    setattr(gui.messagebox, f, lambda *a, _f=f, **k: popups.append((_f, a[1])))


def respond(*a, **kw):
    popups.append(("confirm", a[1]))
    return answers.pop(0) if answers else False


gui.messagebox.askyesno = respond
state = dict(
    shared=False,
    device=vid,
    attached=False,
    busy=False,
    fw_fail=False,
    port_fail=False,
    remote=[dev],
    attach_calls=0,
)
state.update(protected=False, remote_ips=["26.0.0.0/8"], usbkey="SERIAL-A", bad_read=False)


def hardware():
    return "USB\\VID_" + state["device"].replace(":", "&PID_").upper() + "\\" + state["usbkey"]


calls = []


def run(c, *args, **kwargs):
    calls.append(c)
    tool, cmd = c[:2]
    if tool == "usbipd":
        if cmd == "list":
            if state.get("unplugged"):
                return 0, "Connected:\n\nPersisted:"
            status = "Shared" if state["shared"] else "Not shared"
            return 0, f"Connected:\n{dev:<5}  {state['device']}  {name:<60}  {status}\n\nPersisted:"
        if cmd == "state":
            return 0, json.dumps(
                {"Devices": [{"BusId": dev, "InstanceId": hardware(), "ClientIPAddress": None}]}
            )
        if cmd in ("bind", "unbind"):
            state["shared"] = cmd == "bind"
            return 0, ""
        if cmd == "detach":
            return 0, ""
    if tool == "usbip":
        if cmd == "list":
            return 0, "Exportable USB devices\n" + "".join(
                f"{d:^11}: {name} ({state.get('remote_model', vid)})\n" for d in state["remote"]
            )
        if cmd == "attach":
            state["attach_calls"] += 1
            if state["busy"]:
                return 1, "Device busy"
            state["attached"] = True
            return 0, "successfully attached to port 1"
        if cmd == "port":
            if state["port_fail"]:
                return 1, "Cannot open virtual controller"
            return 0, "Imported USB devices\n" + (
                f"Port 01: device in use at High Speed(480Mbps)\n         {name} ({vid})\n           -> usbip://{peer}:3240/{dev}\n"
                if state["attached"]
                else ""
            )
        if cmd == "detach":
            state["attached"] = False
            return 0, ""
    if tool == "powershell.exe":
        if c[-1] == guard.NETWORK_PS:
            cards = [] if state["device"] == vid else [dict(id=hardware(), protected=state["protected"])]
            return 0, json.dumps(dict(cards=cards))
        if c[-1] == firewall.READ_RULES_PS:
            rows = [dict(name="usbipd", enabled=state["bad_read"])]
            for suffix, proto, port, remote in [
                ("USBIP", "TCP", "3240", state["remote_ips"]),
                ("Decouverte", "UDP", "32401", ["26.0.0.0/8"]),
            ]:
                rows.append(
                    dict(
                        name="USB Share Radmin - " + suffix,
                        enabled=True,
                        allow=True,
                        inbound=True,
                        port=port,
                        protocol=proto,
                        remote=remote,
                    )
                )
            return 0, json.dumps(dict(active=True, rules=rows))
    if tool == "netsh":
        if "add" in c and "protocol=TCP" in c:
            state["remote_ips"] = next(x.split("=")[1].split(",") for x in c if x.startswith("remoteip="))
        if state["fw_fail"] and "enable=no" in c:
            return 1, "Access denied"
        return 0, "OK"
    raise AssertionError(c)


backend.run = run
errors = []
root = tk.Tk()


def onexc(*args):
    traceback.print_exception(*args)
    errors.append(args)


root.report_callback_exception = onexc
app = gui.App(root)


def wait(t=0.28):
    end = time.monotonic() + t
    while time.monotonic() < end:
        root.update()
        time.sleep(0.01)
    if errors:
        raise AssertionError(errors)


failures = []


def check(test, label, detail=""):
    if not test:
        failures.append(label)
    print("PASS" if test else "OBSERVED ISSUE", label, detail, flush=True)


def retry_once():
    class Finish(Exception):
        pass

    fake = Mock()
    fake.sleep.side_effect = [None, Finish()]
    with patch.object(gui, "time", fake):
        try:
            app._reconnect_loop_orig()
        except Finish:
            pass
    wait()


def ann(devices, sharing=True):
    app._on_peer(discovery.Peer(peer, "Hôte", devices, time.time(), sharing))


def values():
    return [app.tree_remote.item(i, "values") for i in app.tree_remote.get_children()]


def data(d=dev, u=None):
    return {"busid": d, "vidpid": vid, "desc": name, "user": u or ""}


wait(0.55)
for i in range(5):
    app.notebook.select(i)
    wait(0.05)
check(len(app.notebook.tabs()) == 5 and not errors, "5 tabs", root.title())
app.notebook.select(0)
app.tree_local.selection_set(dev)
app._share(True)
wait()
check(state["shared"] and app.local_devices[0].shared, "manual share")
app._share(False)
wait()
check(not state["shared"] and not app.local_devices[0].shared, "manual stop")
app._toggle_auto_share()
wait()
check(state["shared"], "auto share")
app._share(False)
wait(0.5)
check(not state["shared"], "stop with auto on", [c[1] for c in calls if c[1] in ("bind", "unbind")])
if vid in app.cfg["auto_share"]:
    app._toggle_auto_share()
wait()
app._share(False)
wait()
check(
    not state["shared"] and vid not in Config()["auto_share"], "auto rule remains off after loading config"
)
check(app._diag_enabled and app.var_diag.get(), "USB diagnostics mode on by default")
phone = backend.LocalDevice("2-7", "1234:0001", "Apple Mobile Device Ethernet", "Not shared")
diag = backend.LocalDevice("2-8", "0403:cc4d", "USB diagnostic J2534", "Not shared")
android = backend.LocalDevice("2-8", "1234:2222", "Android RNDIS", "Not shared")
app._render_local([], {})
app._render_local([phone, diag], {})
check(app.tree_local.selection() == (diag.busid,), "phone first does not displace diagnostic cable")
check(app.tree_local.item(phone.busid, "values")[4] == "Protégé", "visible protection on phone")
app._render_local([phone, android], {})
check(not app.tree_local.selection(), "changed device loses selection")
app.tree_local.selection_set(phone.busid)
popups.clear()
app._share(True, force=True)
check(
    not state["shared"] and any(f == "showwarning" for f, _ in popups),
    "no forced phone share in diagnostic mode",
)
app._render_local([phone], {})
app._render_local([diag, backend.LocalDevice("2-4", "0403:cc4d", "OpenPort", "Not shared")], {})
check(not app.tree_local.selection(), "multiple diagnostic cables leave no default selection")
app.refresh_local()
wait()
gui.messagebox.askokcancel = lambda *args, **kwargs: True
app.find_cable.invoke()
wait()
check(app._cable_baseline == {(dev, vid)}, "capture before cable plug")
app._render_local(
    [*app.local_devices, backend.LocalDevice("9-8", "1234:5678", "USB Device", "Not shared")], {}
)
check(
    app.tree_local.selection() == ("9-8",) and not state["shared"],
    "generic cable identified without sharing",
)
app.find_cable.invoke()
wait()
app._render_local([*app.local_devices, phone], {})
check(not app.tree_local.selection() and app._cable_baseline is None, "phone not proposed by locator")
app.find_cable.invoke()
wait()
app.find_cable.invoke()
check(app._cable_baseline is None and app._cable_timeout is None, "cancel cable search")
app.find_cable.invoke()
wait()
app._render_local([*app.local_devices, phone, diag], {})
check(not app.tree_local.selection() and app._cable_baseline is None, "more than one new device")
state["unplugged"] = True
app.refresh_local()
wait()
app.cfg.toggle_auto_share(vid)
app.find_cable.invoke()
wait()
check(app._cable_baseline == set(), "empty list is a valid baseline")
before = sum(c[1] == "bind" for c in calls)
state["unplugged"] = False
app.refresh_local()
wait()
app.refresh_local()
wait()
check(
    app.tree_local.selection() == (dev,) and not state["shared"]
    and before == sum(c[1] == "bind" for c in calls),
    "locating a cable suspends previous automatic rule",
)
app._share(True)
wait()
check(state["shared"], "can share located cable manually")
app._share(False)
wait()
check(not state["shared"] and vid not in Config()["auto_share"], "stop located cable and remove rule")
state["device"] = "0bda:8152"
app.refresh_local()
wait()
check(not app.tree_local.selection(), "no automatic selection of network card")
app.tree_local.selection_set(dev)
popups.clear()
app._share(True, force=True)
wait()
check(
    not state["shared"] and any(f == "showwarning" for f, _ in popups),
    "network protected even without default route",
)
app.diag_switch.invoke()
wait()
check(not app._diag_enabled, "general mode remains available for dedicated Ethernet hardware")
popups.clear()
app._share(True)
wait()
check(
    not state["shared"] and any("carte réseau" in p[1] for p in popups),
    "network adapter manual share: cancellation",
)
popups.clear()
app._toggle_auto_share()
wait()
check(
    any("carte réseau" in p[1] for p in popups) or not state["shared"],
    "network adapter auto share: confirmation before sharing",
    dict(shared=state["shared"], questions=popups),
)
state["protected"] = True
answers.append(True)
popups.clear()
app._share(True, force=True)
wait()
check(
    not state["shared"] and not any(p[0] == "confirm" for p in popups),
    "forced sharing must respect the Internet route",
)
state["protected"] = False
app._share(True)
wait(0.5)
check(state["shared"], "dedicated adapter can be shared after consent")
app._share(False)
wait()
popups.clear()
state["usbkey"] = "SERIAL-B"
app._share(True)
wait(0.5)
check(not state["shared"] and any(p[0] == "confirm" for p in popups), "new consent for second adapter")
app.diag_switch.invoke()
state["device"] = vid
app.refresh_local()
wait()
app.notebook.select(2)
app._add_allowed(peer)
app.var_access.set("list")
app._firewall()
wait()
check(
    any("remoteip=" + peer in c and "protocol=TCP" in c for c in calls)
    and any("enable=no" in c for c in calls),
    "allow list commands",
    [c[-1] for c in calls if "set" in c],
)
state["fw_fail"] = True
popups.clear()
app._firewall()
wait()
check(
    not any("Pare-feu appliqué" in x[1] for x in popups),
    "must not show success after netsh set failure",
    popups,
)
state["fw_fail"] = False
state["bad_read"] = True
popups.clear()
app._firewall()
wait()
check(
    not app._access_ready and any(t == "showwarning" for t, _ in popups),
    "block on ineffective firewall rule",
)
state["bad_read"] = False
app._firewall()
wait()
check(app._access_ready and Config()["allowed_ips"] == [peer], "access restored after verified rule")
app.notebook.select(1)
ann([data()])
app.tree_peers.selection_set(peer)
wait()
check(app.current_host == peer and len(values()) == 1, "select remote host", values())
ann([data(u=other)])
app.tree_remote.selection_set(dev)
popups.clear()
app._attach()
wait()
check(
    len(popups) == 1 and not state["attached"] and "Occupé" in values()[0][-1],
    "busy device: declining confirmation",
)
ann([data()])
app._on_quality(peer, netutil.rate_quality([200, 201], 2))
popups.clear()
app._attach()
wait()
check(
    len(popups) == 1 and not state["attached"] and "Qualité" in popups[0][1],
    "bad link: declining confirmation",
)
app._on_quality(peer, netutil.rate_quality([15, 17], 2))
app._attach()
wait()
check(
    state["attached"] and len(app.imported) == 1 and (peer, dev) in app._auto_keys(),
    "connect and save reconnection",
)
state["attached"] = False
state["remote_model"] = "0bda:8152"
retry_once()
check(state["attach_calls"] == 1, "other USB model cannot reconnect on same port")
state["remote_model"] = vid
state["remote"] = []
retry_once()
check(state["attach_calls"] == 1, "no reconnection to missing device")
state["remote"] = [dev]
with patch.object(netutil, "tcp_check", return_value=False):
    retry_once()
check(state["attach_calls"] == 1, "offline host does not trigger attachment")
retry_once()
check(state["attached"] and state["attach_calls"] == 2, "reconnect after lost link")
app.tree_imported.selection_set("1")
app._detach()
wait()
retry_once()
check(not state["attached"] and not app._auto_keys(), "user disconnect cancels reconnection")
state["busy"] = True
ann([data(u=other)])
app._request_release()
wait()
retry_once()
check(
    not state["attached"] and any(m[0]["t"] == "release_request" and m[1] == peer for m in sends),
    "busy, request sent, waiting",
)
state["busy"] = False
ann([data()])
app._on_app_message("release_reply", {"accepted": True, "busid": dev}, peer)
retry_once()
check(state["attached"] and app.imported, "connection after release")
state["port_fail"] = True
popups.clear()
before = state["attach_calls"]
app.refresh_imported()
wait()
retry_once()
check(
    state["attach_calls"] == before and len(app.imported) == 1,
    "failed port query should not trigger fresh attach",
    dict(attempts=state["attach_calls"] - before, popups=popups, display=len(app.imported)),
)
state["port_fail"] = False
app._clear_auto()
wait()
state["remote"] = [dev, "2-3"]
ann([data(), data("2-3")])
wait()
check(len(values()) == 2, "second device offered without manual refresh", values())
app.refresh_remote()
wait()
check(len(values()) == 2, "manual refresh shows two devices", values())
state["remote"] = ["2-3"]
ann([data("2-3")])
wait()
check(app.tree_remote.get_children() == ("2-3",), "first device withdrawn", values())
app.refresh_remote()
wait()
check(app.tree_remote.get_children() == ("2-3",), "manual refresh repairs list", values())
app.peers[peer].last_seen = time.time() - 60
app._tick_peers()
wait()
check(
    not app.current_host and not values(),
    "after remote host times out",
    dict(peers=app.tree_peers.get_children(), current=app.current_host, rows=values()),
)
print(
    "END: Tk exceptions", len(errors), "history", len(app.history.entries), "simulated commands", len(calls)
)
app._quit()
test_dir.cleanup()
if failures:
    raise AssertionError(failures)
