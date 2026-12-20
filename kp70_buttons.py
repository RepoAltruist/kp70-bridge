#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""
KP70B: herausfinden, ob und wo eine Taste (z. B. die AI-Taste) etwas meldet.

Liest gleichzeitig alles mit, was der Controller unter Linux schickt:
  - alle Eingabegeraete (evdev) mit Hersteller 20bc
  - alle HID-Kanaele (hidraw) mit Hersteller 20bc
  - mit --usbmon zusaetzlich die rohen USB-Pakete des XInput-Kanals (auch Bits, die der
    Linux-Treiber xpad nicht auswertet)
  - mit --poll zusaetzlich die Zustandsabfrage 02 25 00 00, die Beitongs App sendet

Ablauf: 4 Sekunden nichts anfassen (so lernt das Skript, was ohnehin rauscht), danach
15 Sekunden lang nur die gesuchte Taste ein paar Mal druecken. Angezeigt wird nur, was sich
dabei aendert und in der Ruhephase nicht geaendert hat.

Aufruf (Bridge und GUI vorher beenden, sonst ist das Eingabegeraet belegt):
    sudo python3 kp70_buttons.py
    sudo python3 kp70_buttons.py --usbmon
    sudo python3 kp70_buttons.py --poll
    sudo python3 kp70_buttons.py --compare A M1

--compare sagt an, welche der beiden Tasten gerade zu halten ist, im Wechsel und mehrmals, und prueft am
Ende, ob sich ihre Signale irgendwo unterscheiden. Nutzt --poll und, wenn moeglich, --usbmon.

Es wird nichts am Controller gespeichert und nichts dauerhaft am System geaendert.
--usbmon laedt das Kernelmodul usbmon, falls es fehlt, und entlaedt es am Ende wieder.
--poll sendet nur die Abfrage 02 25 00 00 (liest den Zustand, schreibt nichts).
"""
import argparse
import os
import re
import select
import struct
import subprocess
import sys
import time
from pathlib import Path

VENDOR = "20bc"
KEY_NAMES = {0x130: "A", 0x131: "B", 0x133: "X", 0x134: "Y", 0x136: "LB", 0x137: "RB", 0x13A: "BACK",
             0x13B: "START", 0x13C: "GUIDE", 0x13D: "LS", 0x13E: "RS", 0x2C0: "TRIGGER_HAPPY1"}
EV_NAMES = {0: "SYN", 1: "KEY", 2: "REL", 3: "ABS", 4: "MSC"}


def read(path):
    try:
        return Path(path).read_text().strip()
    except OSError:
        return ""


def usb_dir(sys_path):
    p = os.path.realpath(sys_path)
    while p and p != "/":
        if os.path.exists(p + "/idVendor"):
            return p
        p = os.path.dirname(p)
    return None


def find_nodes():
    ev, hr, usb = [], [], {}
    for d in sorted(Path("/sys/class/input").glob("event*"), key=lambda q: int(q.name[5:])):
        if read(d / "device/id/vendor").lower() == VENDOR:
            ev.append(("/dev/input/" + d.name, read(d / "device/name")))
    for d in sorted(Path("/sys/class/hidraw").glob("hidraw*")):
        if "000020bc" in read(d / "device/uevent").lower():
            name = next((l[9:] for l in read(d / "device/uevent").splitlines() if l.startswith("HID_NAME=")), "")
            hr.append(("/dev/" + d.name, name))
    for d in Path("/sys/bus/usb/devices").iterdir():
        if read(d / "idVendor").lower() == VENDOR:
            usb[(int(read(d / "busnum") or 0), int(read(d / "devnum") or 0))] = read(d / "product")
    return ev, hr, usb


def parse_usbmon(line, devs):
    """Zeile aus usbmon -> (Endpunkt, Daten) einer Antwort vom Controller oder None"""
    t = line.decode(errors="replace").split()
    addr = next((x for x in t if re.match(r"^[CIBZ][io]:\d+:\d+:\d+$", x)), None)
    if not addr or "C" not in t or "=" not in t:
        return None
    typ, _bus, dev, ep = addr.split(":")
    if int(dev) not in devs or typ[1] != "i":
        return None
    return f"USB {typ}:EP{ep}", bytes.fromhex("".join(t[t.index("=") + 1:]))


def signature(samples, rest):
    """Was ist waehrend des Haltens anders als in Ruhe? samples/rest: Listen von Mengen gesetzter Merkmale.
    Es zaehlt nur, was in mindestens 70 % der Proben da ist und in Ruhe fast nie (bzw. umgekehrt)."""
    def share(sets):
        n = {}
        for one in sets:
            for item in one:
                n[item] = n.get(item, 0) + 1
        return {k: v / max(1, len(sets)) for k, v in n.items()}
    a, b = share(samples), share(rest)
    return {("+" if a.get(k, 0) > 0.5 else "-",) + k for k in set(a) | set(b)
            if abs(a.get(k, 0) - b.get(k, 0)) >= 0.7}


def describe(item):
    sign, src, what, *pos = item
    if what == "key":
        return f"{src}: Taste {KEY_NAMES.get(pos[0], hex(pos[0]))}"
    head, size, i, bit = pos
    return f"{src}: Paket {head} ({size} B), Byte {i} Bit {bit} {'gesetzt' if sign == '+' else 'geloescht'}"


def compare(names, fds, poll_fd, mon, devs, rounds=4):
    """Tasten abwechselnd halten lassen und ihre Signale vergleichen"""
    last, keys, buf = {}, set(), [b""]

    def feed(secs, samples=None):
        """Zustand mitfuehren und alle 25 ms eine Probe nehmen"""
        end = tick = time.monotonic()
        end += secs
        while time.monotonic() < end:
            now = time.monotonic()
            if now >= tick:
                tick = now + 0.025
                if samples is not None:
                    one = {(src, "key", code) for src, code in keys}
                    for (src, size, head), data in last.items():
                        one |= {(src, "bit", head, size, i, bit) for i, x in enumerate(data) for bit in range(8)
                                if x >> bit & 1}
                    samples.append(one)
                if poll_fd is not None:
                    try:
                        os.write(poll_fd, bytes([0x02, 0x25, 0, 0]) + bytes(60))
                    except OSError:
                        pass
            for fd in select.select(list(fds), [], [], 0.005)[0]:
                kind, path = fds[fd]
                try:
                    d = os.read(fd, 65536)
                except OSError:
                    continue
                if kind == "ev":
                    for off in range(0, len(d) - 23, 24):
                        _s, _u, et, code, val = struct.unpack_from("llHHi", d, off)
                        if et == 1:
                            (keys.add if val else keys.discard)((path, code))
                elif kind == "hid":
                    last[(path, len(d), d[:2].hex(" "))] = d
                else:
                    *lines, buf[0] = (buf[0] + d).split(b"\n")
                    for got in filter(None, (parse_usbmon(x, devs) for x in lines)):
                        src, data = got
                        if data:
                            last[(src, len(data), data[:2].hex(" "))] = data

    print("\nController hinlegen oder ruhig halten, die Sticks nicht beruehren.")
    print("\n>>> NICHTS anfassen ...", flush=True)
    rest, found = [], {name: [] for name in names}
    feed(1.0)
    feed(2.0, rest)
    for n in range(rounds):
        for name in names:
            print(f"\n>>> Runde {n + 1}/{rounds}: jetzt  {name}  druecken und HALTEN ...", flush=True)
            samples = []
            feed(1.3)
            feed(1.7, samples)
            found[name].append(signature(samples, rest))
            print("    loslassen", flush=True)
            feed(1.3)
            feed(0.4, rest)

    print("\n================ Ergebnis ================")
    print("Mitgelesen:", "Linux-Eingabe" + (", Steuerkanal mit Abfrage" if poll_fd is not None else "")
          + (", rohes USB" if mon is not None else ""))
    sure = {}
    for name in names:
        items = [x for one in found[name] for x in one]
        sure[name] = {x for x in items if items.count(x) >= max(2, rounds - 1)}    # eine verpasste Runde ist erlaubt
        seen = sum(bool(one & sure[name]) for one in found[name])
        print(f"\n{name}  (erkannt in {seen} von {rounds} Runden)")
        for item in sorted(sure[name], key=str) or ():
            print("   ", describe(item))
        if not sure[name]:
            print("    kein Signal gefunden")
    print()
    if len(names) > 2:
        for i, a in enumerate(names):
            same = [b for b in names[i + 1:] if sure[a] and sure[a] == sure[b]]
            if same:
                print(f"GLEICH: {a} und {', '.join(same)}")
        lost = [name for name in names if not sure[name]]
        if lost:
            print("Nicht sicher erkannt, bitte wiederholen:", ", ".join(lost))
        print("Alle uebrigen Tasten unterscheiden sich.")
        return
    a, b = names
    if not sure[a] or not sure[b]:
        print("Kein Urteil moeglich: Mindestens eine Taste wurde nicht sicher erkannt. Bitte wiederholen.")
    elif sure[a] == sure[b]:
        print(f"GLEICH: {a} und {b} sehen auf allen mitgelesenen Wegen voellig gleich aus.")
    else:
        print(f"UNTERSCHIED gefunden zwischen {a} und {b}:")
        for name, other in ((a, b), (b, a)):
            for item in sorted(sure[name] - sure[other], key=str):
                print(f"    nur {name}:", describe(item))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--usbmon", action="store_true")
    ap.add_argument("--poll", action="store_true")
    ap.add_argument("--quiet-secs", type=float, default=4.0)
    ap.add_argument("--press-secs", type=float, default=15.0)
    ap.add_argument("--compare", nargs="+", metavar="TASTE", help="zwei oder mehr Tasten vergleichen, z. B. A M1")
    a = ap.parse_args()
    if a.compare:
        if len(a.compare) < 2:
            ap.error("--compare braucht mindestens zwei Tasten")
        a.poll = a.usbmon = True
    if os.geteuid() != 0:
        sys.exit("Bitte mit sudo starten.")
    ev_nodes, hr_nodes, usb_devs = find_nodes()
    if not ev_nodes and not hr_nodes:
        sys.exit("Kein Geraet mit Hersteller 20bc gefunden. Controller an?")
    print("Gefunden:")
    for path, name in ev_nodes:
        print(f"  Eingabe  {path}  \"{name}\"")
    for path, name in hr_nodes:
        print(f"  HID      {path}  \"{name}\"")
    for (bus, dev), name in usb_devs.items():
        print(f"  USB      Bus {bus} Geraet {dev}  \"{name}\"")

    fds = {}                                            # fd -> (art, pfad)
    for path, _n in ev_nodes:
        try:
            fds[os.open(path, os.O_RDONLY | os.O_NONBLOCK)] = ("ev", path)
        except OSError as e:
            print(f"  [!] {path} nicht lesbar: {e} (laeuft noch die Bridge?)")
    poll_fd = None
    for path, name in hr_nodes:
        try:
            fd = os.open(path, os.O_RDWR | os.O_NONBLOCK)
        except OSError as e:
            print(f"  [!] {path} nicht lesbar: {e}")
            continue
        fds[fd] = ("hid", path)
        if a.poll and "xinput" in name.lower() and poll_fd is None:
            poll_fd = fd
    loaded = False
    mon = None
    if a.usbmon and usb_devs:
        if not os.path.isdir("/sys/kernel/debug/usb/usbmon"):
            loaded = subprocess.run(["modprobe", "usbmon"]).returncode == 0
            print("[+] Kernelmodul usbmon geladen (wird am Ende wieder entladen)" if loaded else
                  "[!] usbmon konnte nicht geladen werden")
        bus = sorted(usb_devs)[0][0]
        try:
            mon = os.open(f"/sys/kernel/debug/usb/usbmon/{bus}u", os.O_RDONLY | os.O_NONBLOCK)
            fds[mon] = ("usb", f"usbmon Bus {bus}")
        except OSError as e:
            print(f"[!] usbmon nicht lesbar: {e}")
    if a.poll and poll_fd is None:
        print("[!] --poll: kein XInput-HID-Kanal gefunden, Abfrage entfaellt")
    devs = {d for (_b, d) in usb_devs}
    if a.compare:
        try:
            compare(a.compare, fds, poll_fd, mon, devs, 4 if len(a.compare) == 2 else 3)
        except KeyboardInterrupt:
            print("\nabgebrochen")
        finally:
            for fd in fds:
                os.close(fd)
            if loaded:
                subprocess.run(["rmmod", "usbmon"])
        return
    mon_buf = b""
    last = {}                                           # (quelle, laenge) -> letzte Daten
    noisy = set()                                       # (quelle, schluessel), die in Ruhe rauschen
    hits = {}

    def show(phase, src, key, text):
        if phase == "quiet":
            noisy.add((src, key))
        elif (src, key) not in noisy:
            hits[(src, key)] = hits.get((src, key), 0) + 1
            print(f"{time.monotonic() - t0:6.2f}  {src}  {text}")

    def bytes_diff(phase, src, data):
        k = (src, len(data))
        old = last.get(k)
        last[k] = data
        if old is None:
            if phase == "press":
                print(f"{time.monotonic() - t0:6.2f}  {src}  neues Paket ({len(data)} B): {data.hex(' ')}")
            return
        for i, (x, y) in enumerate(zip(old, data)):
            if x != y:
                # pro Bit unterscheiden, damit wackelnde Sticks andere Bits nicht verdecken
                for bit in range(8):
                    if (x ^ y) >> bit & 1:
                        show(phase, src, (len(data), i, bit),
                             f"Paket {len(data)} B, Byte {i} Bit {bit}: {x:02x} -> {y:02x}   [{data.hex(' ')}]")

    t0 = time.monotonic()
    phases = [("quiet", a.quiet_secs, "NICHTS anfassen ..."),
              ("press", a.press_secs, "Jetzt nur die gesuchte Taste ein paar Mal druecken (langsam, je 1 s halten)")]
    next_poll = 0.0
    try:
        for phase, secs, msg in phases:
            print(f"\n>>> {msg}  ({secs:.0f} s)")
            end = time.monotonic() + secs
            while time.monotonic() < end:
                if poll_fd is not None and time.monotonic() >= next_poll:
                    next_poll = time.monotonic() + 0.025
                    try:
                        os.write(poll_fd, bytes([0x02, 0x25, 0, 0]) + bytes(60))
                    except OSError:
                        pass
                rl, _, _ = select.select(list(fds), [], [], 0.01)
                for fd in rl:
                    kind, path = fds[fd]
                    try:
                        d = os.read(fd, 65536)
                    except (BlockingIOError, OSError):
                        continue
                    if kind == "ev":
                        for off in range(0, len(d) - 23, 24):
                            _s, _u, et, code, val = struct.unpack_from("llHHi", d, off)
                            if et in (0,):
                                continue
                            if et == 3:                 # Achsen: nur grosse Spruenge melden
                                key = (et, code, val // 4096)
                            else:
                                key = (et, code, val)
                            name = KEY_NAMES.get(code, f"0x{code:x}") if et == 1 else f"0x{code:x}"
                            show(phase, path, key, f"{EV_NAMES.get(et, et)} {name} = {val}")
                    elif kind == "hid":
                        bytes_diff(phase, path, d)
                    else:
                        mon_buf += d
                        while b"\n" in mon_buf:
                            line, mon_buf = mon_buf.split(b"\n", 1)
                            t = line.decode(errors="replace").split()
                            addr = next((x for x in t if re.match(r"^[CIBZ][io]:\d+:\d+:\d+$", x)), None)
                            if not addr or "C" not in t or "=" not in t:
                                continue
                            typ, _bus, dev, ep = addr.split(":")
                            if int(dev) not in devs or typ[1] != "i":
                                continue
                            data = bytes.fromhex("".join(t[t.index("=") + 1:]))
                            bytes_diff(phase, f"USB {typ}:{int(dev)}:EP{ep}", data)
    except KeyboardInterrupt:
        pass
    finally:
        for fd in fds:
            try:
                os.close(fd)
            except OSError:
                pass
        if loaded:
            subprocess.run(["rmmod", "usbmon"])
            print("[+] usbmon wieder entladen")
    print("\nZusammenfassung (nur Aenderungen, die in der Ruhephase nicht vorkamen):")
    if not hits:
        print("  nichts. Die Taste meldet auf diesen Wegen nichts.")
    for (src, key), n in sorted(hits.items(), key=lambda kv: -kv[1])[:20]:
        print(f"  {n:4d}x  {src}  {key}")


if __name__ == "__main__":
    main()
