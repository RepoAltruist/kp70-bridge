#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""
KP70 Bridge - Einrichtung fuer den automatischen Betrieb (Linux, udev + systemd).

Zwei Stufen, beide jederzeit wieder entfernbar:

  xinput   Der KP70B bleibt beim Einschalten im XInput-Modus. Eine udev-Regel ruft beim Auftauchen
           des Controllers einmal "kp70-msos fire" auf; das stellt die zwei Abfragen, die Windows beim
           Anstecken stellt (MS-OS-String 0xEE und Extended Compat ID), und beendet sich. Kein Dienst.
             /usr/local/bin/kp70-msos                 (Kopie dieses Skripts)
             /etc/udev/rules.d/70-kp70-msos.rules     (eine Zeile)
             /etc/udev/rules.d/71-kp70-hidraw.rules   (der angemeldete Nutzer darf den Steuerkanal des
                                                       KP70B oeffnen; die App liest dort die AI-Taste)

  bridge   Zusaetzlich startet die Bridge von selbst, sobald der Controller auftaucht, und der
           KP70B erscheint als DualSense. Die GUI verbindet sich mit der laufenden Bridge.
             /usr/local/lib/kp70/kp70_bridge.py    (Kopie der Bridge)
             /etc/kp70/bridge.conf                    (Nutzer und Pfad der GUI-Einstellungen)
             /etc/systemd/system/kp70-bridge.service  (der Dienst, ohne [Install]: startet nur ueber udev)
             /etc/udev/rules.d/71-kp70-bridge.rules   (startet den Dienst beim Auftauchen)
             /etc/polkit-1/rules.d/49-kp70-bridge.rules (Start/Stopp genau dieses Dienstes ohne
                                                       Passwort, nur fuer den eingerichteten Nutzer)

Aufruf:
  python3 kp70_setup.py status [--json]          nur anzeigen (geht auch ohne root)
  sudo python3 kp70_setup.py install xinput
  sudo python3 kp70_setup.py install bridge [--uid N]   (richtet xinput mit ein, falls noetig)
  sudo python3 kp70_setup.py uninstall bridge    entfernt nur die Bridge-Dateien
  sudo python3 kp70_setup.py uninstall all       entfernt alles, auch die XInput-Regel

Vorher wird der Ist-Zustand ausgegeben, danach jede Aenderung. Es wird kein Paket installiert.
Pruefen: journalctl -t kp70-msos -n 10   bzw.   journalctl -u kp70-bridge -n 50
"""
import ctypes
import fcntl
import json
import os
import pwd
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
MARK = "kp70_setup"                                    # steht in jeder Datei, die dieses Skript anlegt

BIN = Path("/usr/local/bin/kp70-msos")
RULE = Path("/etc/udev/rules.d/70-kp70-msos.rules")
RULE_TEXT = (
    f"# KP70B im XInput-Modus halten ({MARK}). Loeschen = rueckgaengig.\n"
    'ACTION=="add", SUBSYSTEM=="usb", ENV{DEVTYPE}=="usb_device", '
    'ATTR{idVendor}=="20bc", ATTR{idProduct}=="515f|5160", '
    'RUN+="' + str(BIN) + ' fire $devnode"\n'
)

HIDRAW = Path("/etc/udev/rules.d/71-kp70-hidraw.rules")   # muss vor 73-seat-late.rules liegen
HIDRAW_LINE = 'KERNEL=="hidraw*", KERNELS=="*:20BC:515F.*|*:20BC:5160.*", TAG+="uaccess"\n'
HIDRAW_TEXT = f"# KP70B: Steuerkanal fuer den angemeldeten Nutzer ({MARK}). Loeschen = rueckgaengig.\n" + HIDRAW_LINE

LIB_DIR = Path("/usr/local/lib/kp70")
LIB_BRIDGE = LIB_DIR / "kp70_bridge.py"
CONF = Path("/etc/kp70/bridge.conf")
UNIT_NAME = "kp70-bridge.service"
UNIT = Path("/etc/systemd/system") / UNIT_NAME
RULE2 = Path("/etc/udev/rules.d/71-kp70-bridge.rules")
POLKIT = Path("/etc/polkit-1/rules.d/49-kp70-bridge.rules")
SOCKET = "/run/kp70/bridge.sock"

UNIT_TEXT = f"""# {MARK}: Beitong KP70B als virtueller DualSense. Startet ueber udev, wenn der Controller auftaucht.
# Entfernen: sudo python3 kp70_setup.py uninstall bridge
[Unit]
Description=KP70 Bridge (Beitong KP70B als virtueller DualSense)
StartLimitIntervalSec=60
StartLimitBurst=5

[Service]
Type=simple
EnvironmentFile={CONF}
ExecStart=/usr/bin/python3 -u {LIB_BRIDGE} --service --user ${{KP70_UID}} $KP70_ARGS
Restart=on-failure
RestartSec=3
RuntimeDirectory=kp70
RuntimeDirectoryMode=0755
"""
RULE2_TEXT = (
    f"# KP70B: Bridge-Dienst beim Auftauchen starten ({MARK}). Loeschen = rueckgaengig.\n"
    'ACTION=="add", SUBSYSTEM=="usb", ENV{DEVTYPE}=="usb_device", '
    'ATTR{idVendor}=="20bc", ATTR{idProduct}=="515f|5160", '
    f'TAG+="systemd", ENV{{SYSTEMD_WANTS}}+="{UNIT_NAME}"\n'
)


def polkit_text(user):
    return f"""// {MARK}: der Nutzer {user} darf den Dienst {UNIT_NAME} ohne Passwort starten und stoppen.
// Gilt nur fuer diesen einen Dienst. Entfernen: sudo python3 kp70_setup.py uninstall bridge
polkit.addRule(function(action, subject) {{
    if (action.id == "org.freedesktop.systemd1.manage-units" &&
        action.lookup("unit") == "{UNIT_NAME}" &&
        subject.user == "{user}" && subject.local && subject.active) {{
        return polkit.Result.YES;
    }}
}});
"""


# ---------------------------------------------------------------- XInput halten (udev RUN)
USBDEVFS_CONTROL = 0xC0185500


class Ctrl(ctypes.Structure):
    _fields_ = [("bRequestType", ctypes.c_uint8), ("bRequest", ctypes.c_uint8), ("wValue", ctypes.c_uint16),
                ("wIndex", ctypes.c_uint16), ("wLength", ctypes.c_uint16), ("timeout", ctypes.c_uint32),
                ("data", ctypes.c_void_p)]


def control_in(fd, rtype, req, value, index, length, timeout_ms=100):
    buf = ctypes.create_string_buffer(length)
    c = Ctrl(rtype, req, value, index, length, timeout_ms, ctypes.addressof(buf))
    n = fcntl.ioctl(fd, USBDEVFS_CONTROL, c)
    return buf.raw[:n]


def log(msg):
    try:
        import syslog
        syslog.openlog("kp70-msos")
        syslog.syslog(msg)
    except Exception:
        pass
    try:
        print(msg, flush=True)
    except Exception:
        pass


def fire(node):
    """MS-OS-String 0xEE lesen, danach Extended Compat ID mit dem gemeldeten Vendor-Code."""
    t0 = time.monotonic()
    fd = None
    while fd is None and time.monotonic() - t0 < 2.0:
        try:
            fd = os.open(node, os.O_RDWR)
        except OSError:
            time.sleep(0.002)
    if fd is None:
        log(f"{node}: nicht zu oeffnen")
        return 1
    try:
        s = control_in(fd, 0x80, 6, 0x03EE, 0, 18)
        code = s[16] if len(s) >= 17 else 0xEE
        c = control_in(fd, 0xC0, code, 0, 4, 40)
        log(f"{node}: String 0xEE {len(s)} B, Compat-ID {len(c)} B nach {(time.monotonic() - t0) * 1000:.0f} ms")
        return 0
    except OSError as e:
        log(f"{node}: Abfrage fehlgeschlagen ({e})")
        return 1
    finally:
        os.close(fd)


# ---------------------------------------------------------------- Zustand
def read(path):
    try:
        return Path(path).read_text()
    except OSError:
        return None


def run(*cmd):
    try:
        r = subprocess.run(list(cmd), capture_output=True, text=True, timeout=10)
        return r.returncode, (r.stdout + r.stderr).strip()
    except (OSError, subprocess.SubprocessError) as e:
        return 1, str(e)


def file_state(path, expected=None):
    text = read(path)
    if text is None:
        return "fehlt"
    if expected is not None and text == expected:
        return "aktuell"
    return "eigene" if MARK in text else "fremd"


def conf_values():
    vals = {}
    for line in (read(CONF) or "").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            vals[k.strip()] = v.strip()
    return vals


def status():
    me = Path(__file__).resolve()
    bin_text, my_text = read(BIN), read(me)
    if bin_text is None:
        bin_state = "fehlt"
    elif bin_text == my_text:
        bin_state = "aktuell"
    elif MARK in bin_text:
        bin_state = "eigene"
    else:
        bin_state = "fremd"
    rule_text = read(RULE)
    rule_ok = rule_text is not None and str(BIN) in rule_text and "20bc" in rule_text
    rule_state = ("fehlt" if rule_text is None else "aktuell" if rule_text == RULE_TEXT else
                  "vorhanden" if rule_ok else "fremd")
    xinput = bin_state != "fehlt" and rule_ok
    src = HERE / "kp70_bridge.py"
    lib_text, src_text = read(LIB_BRIDGE), read(src)
    cv = conf_values()
    uid = cv.get("KP70_UID")
    try:
        user = pwd.getpwuid(int(uid)).pw_name if uid else None
    except (KeyError, ValueError):
        user = None
    hid_text = read(HIDRAW)
    hid_state = ("fehlt" if hid_text is None else "aktuell" if hid_text == HIDRAW_TEXT else
                 "vorhanden" if HIDRAW_LINE.strip() in hid_text else "fremd")
    files = {
        str(LIB_BRIDGE): "fehlt" if lib_text is None else ("aktuell" if lib_text == src_text else "andere Version"),
        str(CONF): "fehlt" if read(CONF) is None else file_state(CONF),
        str(UNIT): file_state(UNIT, UNIT_TEXT),
        str(RULE2): file_state(RULE2, RULE2_TEXT),
        str(POLKIT): file_state(POLKIT, polkit_text(user) if user else None),
    }
    bridge = all(v != "fehlt" for v in files.values())
    _rc, active = run("systemctl", "is-active", UNIT_NAME)
    return {
        "xinput": xinput, "xinput_files": {str(BIN): bin_state, str(RULE): rule_state, str(HIDRAW): hid_state},
        "xinput_update": xinput and hid_state in ("fehlt", "fremd"),
        "bridge": bridge, "bridge_files": files, "bridge_update": bridge and (
            files[str(LIB_BRIDGE)] != "aktuell" or files[str(UNIT)] != "aktuell"),
        "service": active.splitlines()[0] if active else "unbekannt", "user": user, "socket": SOCKET,
    }


def print_status(st):
    print("Ist-Zustand:")
    print("  XInput halten:   " + ("eingerichtet" if st["xinput"] else "nicht eingerichtet"))
    for p, s in st["xinput_files"].items():
        print(f"    {p}: {s}")
    print("  Bridge-Dienst:   " + ("eingerichtet" if st["bridge"] else "nicht eingerichtet")
          + (f", Nutzer {st['user']}" if st["user"] else "") + f", Dienst {st['service']}")
    for p, s in st["bridge_files"].items():
        print(f"    {p}: {s}")
    rc, out = run("sh", "-c", "grep -ils 20bc /etc/udev/rules.d/*.rules /usr/lib/udev/rules.d/*.rules 2>/dev/null")
    others = [x for x in out.splitlines() if x not in (str(RULE), str(RULE2), str(HIDRAW))]
    print("  andere udev-Regeln mit 20bc: " + (", ".join(others) if others else "keine"))


# ---------------------------------------------------------------- Aendern
def write(path, text, mode=0o644):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    old = read(path)
    tmp = path.with_name(path.name + ".kp70tmp")
    tmp.write_text(text)
    os.chmod(tmp, mode)
    os.replace(tmp, path)
    print(f"  {path} " + ("geschrieben" if old is None else ("unveraendert" if old == text else "ersetzt")))


def remove(path):
    path = Path(path)
    if path.exists():
        path.unlink()
        print(f"  {path} geloescht")


def reload_rules():
    rc, out = run("udevadm", "control", "--reload")
    print("  udevadm control --reload: " + ("ok" if rc == 0 else out))


def install_xinput():
    me = Path(__file__).resolve()
    write(BIN, me.read_text(), 0o755)
    write(RULE, RULE_TEXT)
    write(HIDRAW, HIDRAW_TEXT)
    reload_rules()
    run("udevadm", "trigger", "--subsystem-match=hidraw", "--action=change")      # gilt sofort, ohne Anstecken


def install_bridge(uid):
    src = HERE / "kp70_bridge.py"
    if not src.is_file():
        sys.exit(f"[!] {src} fehlt, nichts geaendert.")
    try:
        pw = pwd.getpwuid(uid)
    except KeyError:
        sys.exit(f"[!] Nutzer mit UID {uid} unbekannt, nichts geaendert.")
    st = status()
    if not st["xinput"] or st["xinput_update"]:
        install_xinput()
    gui_conf = Path(pw.pw_dir) / ".config" / "kp70" / "bridge-gui.conf"
    write(LIB_BRIDGE, src.read_text(), 0o755)
    write(CONF, f"# {MARK}: Einstellungen fuer {UNIT_NAME}\nKP70_UID={uid}\n"
                f"KP70_ARGS=--gui-settings {gui_conf}\n")
    write(UNIT, UNIT_TEXT)
    write(RULE2, RULE2_TEXT)
    write(POLKIT, polkit_text(pw.pw_name))
    rc, out = run("systemctl", "daemon-reload")
    print("  systemctl daemon-reload: " + ("ok" if rc == 0 else out))
    run("systemctl", "try-restart", UNIT_NAME)         # laeuft der Dienst schon, dann mit der neuen Bridge weiter
    reload_rules()


def uninstall_bridge():
    rc, _out = run("systemctl", "stop", UNIT_NAME)
    if rc == 0:
        print(f"  {UNIT_NAME} gestoppt")
    for p in (RULE2, UNIT, POLKIT, CONF, LIB_BRIDGE):
        remove(p)
    for d in (CONF.parent, LIB_DIR):
        try:
            d.rmdir()
            print(f"  {d} (leer) geloescht")
        except OSError:
            pass
    rc, out = run("systemctl", "daemon-reload")
    print("  systemctl daemon-reload: " + ("ok" if rc == 0 else out))
    reload_rules()


def uninstall_xinput():
    remove(RULE)
    remove(HIDRAW)
    remove(BIN)
    reload_rules()


def main():
    args = sys.argv[1:]
    if len(args) >= 2 and args[0] == "fire":
        sys.exit(fire(args[1]))
    if not args or args[0] == "status":
        st = status()
        if "--json" in args:
            print(json.dumps(st))
        else:
            print_status(st)
        return
    if os.geteuid() != 0:
        sys.exit("Bitte mit sudo starten (oder aus der GUI heraus).")
    cmd, what = args[0], (args[1] if len(args) > 1 else "")
    uid = int(os.environ.get("PKEXEC_UID") or os.environ.get("SUDO_UID") or 0)
    if "--uid" in args:
        uid = int(args[args.index("--uid") + 1])
    print_status(status())
    print("\nAenderung:")
    if cmd == "install" and what == "xinput":
        install_xinput()
    elif cmd == "install" and what == "bridge":
        if not uid:
            sys.exit("[!] Nutzer unbekannt: mit sudo oder pkexec starten oder --uid angeben.")
        install_bridge(uid)
    elif cmd == "uninstall" and what == "bridge":
        uninstall_bridge()
    elif cmd == "uninstall" and what == "all":
        uninstall_bridge()
        uninstall_xinput()
    else:
        sys.exit(__doc__)
    print()
    print_status(status())
    print("\nWirkt beim naechsten Einschalten bzw. Anstecken des Controllers.")
    print("Rueckgaengig: sudo python3 kp70_setup.py uninstall bridge   bzw.   uninstall all")


if __name__ == "__main__":
    main()
