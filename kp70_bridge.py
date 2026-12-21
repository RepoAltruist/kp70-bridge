#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""
KP70B <-> virtueller DualSense (Linux).

Trigger-Effekte gehen als Live-Befehl 02 56 an den Controller, so wie bei Beitongs eigenen
Spiel-Adaptern. Der Profil-Speicher (02 62) wird dabei nicht beschrieben.
Umgesetzt: Druckpunkt, Vibration, Daempfung, Aus.

  KP70B (XInput, xpad-evdev)  --Eingaben-->  virtueller DualSense (uhid)
  Spiel --DualSense-Output-Report (Adaptive Trigger)--> Uebersetzer --> KP70B Vendor-HID

Voraussetzungen:
  - Controller ist stabil im XINPUT-Modus (kp70_setup.py install xinput)

Aufruf:
  sudo python3 kp70_bridge.py [--desc PFAD] [--swap] [--raw] [--no-grab] [--freq-scale 1.0]
                                 [--vib-scale 0.7] [--vib-pre 0.0]

  --swap      linken/rechten Triggerblock im DualSense-Report tauschen (falls seitenverkehrt)
  --raw       jeden DualSense-Output-Report roh mitloggen
  --no-grab   Xbox-Eingabegeraet NICHT exklusiv greifen (Spiel sieht dann beide Pads)
  --no-hide   Xbox-Eingabegeraet NICHT vor Steam/Spielen verstecken
  --deadzone X       Totzone der Sticks, Anteil vom Vollausschlag (Standard 0.10)
  --show-sticks      jede Sekunde die rohen Stick-Werte ausgeben (Drift pruefen)
  --min-interval S   Mindestabstand zwischen Befehlen an den KP70B (Standard 0.05 s).
                     Aenderungen dazwischen werden zusammengefasst, nur der letzte Stand geht raus.
  --freq-hold S      reine Frequenzaenderungen einer laufenden Trigger-Vibration hoechstens
                     alle S Sekunden uebernehmen (Standard 0 = sofort)
  --max-writes N     Obergrenze fuer Pakete an den KP70B pro Minute (Standard 0 = keine). Darueber
                     wird gewartet; der Controller behaelt solange den letzten Stand.
  --freq-step N      Vibrationsfrequenz auf N-er-Schritte runden (Standard 1 = aus), damit
                     Frequenz-Sweeps des Spiels nicht jeden Einzelschritt schreiben.

Verstecken: solange die Bridge laeuft, werden die Rechte von /dev/input/eventN und
jsN des Xbox-Pads auf 000 gesetzt (nur root kommt ran). Beim Beenden werden die
alten Rechte wiederhergestellt; nach Neuverbinden legt udev die Knoten ohnehin neu an.

Griff-Rumble: die Motorwerte aus dem DualSense-Report gehen ueber die normale
xpad-Rumble-Schnittstelle an den KP70B (abschaltbar mit --no-rumble), mit --rumble hid
direkt per 02 16.

Audio-Haptik (abschaltbar mit --no-audio): Die Bridge legt in PipeWire einen
virtuellen 4-Kanal-Sink mit Namen und USB-Kennung des DualSense an. Spiele, die Haptik als Ton
schicken (z.B. Final Fantasy XVI), spielen darauf; der Pegel der Kanaele 3/4 geht als
Griff-Vibration (02 16) an den KP70B. Steam muss NACH der Bridge gestartet werden, sonst
findet das Spiel den Sink nicht. Der Sink wird beim Beenden wieder entfernt.
  --audio-gain X       Verstaerkung (Standard 2.0)
  --audio-min N        kleinster Motorwert bei anliegendem Signal (Standard 40)
  --audio-max N        groesster Motorwert (Standard 255)
  --audio-threshold X  Pegel, ab dem ein Signal zaehlt (Standard 0.02)
  --audio-motor fine|heavy|both   (Standard fine)
  --audio-show         Pegel und Motorwert laufend anzeigen

Fernbedienung (fuer die GUI kp70_gui.py):
  --control          Befehle zeilenweise ueber die Standardeingabe annehmen und jede Sekunde eine Zeile
                     "@status {...}" ausgeben, bei Aenderungen bis zu 30-mal pro Sekunde "@input {...}"
                     (Sticks, Tasten, Trigger, Effekte). Endet die Eingabe (GUI geschlossen), raeumt die Bridge auf.
                       set vib_scale|rumble_scale|audio_scale X
                       set min_interval SEKUNDEN
                       profiles reload      Spielprofile neu einlesen und sofort anwenden
                       inject L|R HEX22     Triggerblock (11 Byte) so verarbeiten, als kaeme er vom Spiel
                       test trig L|R|both damping|mg|pistol|default SEKUNDEN WERTE...
                       test grip SCHWER FEIN SEKUNDEN
                       quit
  --direct           Direktmodus fuer die Testknoepfe der GUI: kein virtueller DualSense, kein Sink, nichts
                     wird gegriffen oder versteckt. Nimmt nur "test trig", "test grip" und "quit" ueber die
                     Standardeingabe an und sendet sie als 02 56 / 02 16 an den KP70B.
                     Ausserdem der Profil-Speicher, d.h. DAUERHAFTE Trigger-Modi:
                       profile read
                       profile write L=MODUS[:W,W,..] R=MODUS[:W,W,..]   MODUS: default|damping|pistol|mg
                       profile default      exakt die Paketfolge, die iControl bei "Default" sendet
                     Antwort jeweils als eine Zeile "@profile {...}" (Zustand vorher/nachher).
  --user UID         Nutzer, in dessen Sitzung PipeWire laeuft (sonst SUDO_UID bzw. PKEXEC_UID)
  --kp-hidraw PFAD   diesen KP70B benutzen (bei mehreren Controllern), z.B. /dev/hidraw2
  --audio-scale X    Gesamtstaerke der Audio-Haptik (Standard 1.0)

Dienstbetrieb (eingerichtet mit kp70_setup.py install bridge):
  --service          wie --control, aber Befehle und Status laufen ueber einen Unix-Socket statt ueber die
                     Standardeingabe, damit sich die GUI jederzeit verbinden und wieder trennen kann.
                     Wartet bis zu --wait Sekunden auf den Controller, Griff-Vibration per 02 16.
                     Fehlt der Controller oder ist er nicht im XInput-Modus, endet die Bridge ohne Fehler.
                     Ist die PipeWire-Sitzung des Nutzers noch nicht da (vor dem Anmelden), wird der
                     Audio-Sink angelegt, sobald sie erscheint.
  --socket PFAD      Socket fuer --service (Standard /run/kp70/bridge.sock, nur fuer --user lesbar)
  --wait S           so lange auf den Controller warten (Standard 0, mit --service 20)
  --ai-button touchpad|off  AI-Taste in der Mitte: Touchpad-Klick (Standard) oder nichts
  --back-button create|touchpad|both  BACK als Create-Taste (Standard), Touchpad-Klick oder beides
  --profiles PFAD    Spielprofile der GUI (profiles.json): Die Bridge schaut alle 2 s, welches Programm laeuft,
                     und nimmt das Profil dieses Spiels, sonst "default". Standard: profiles.json neben --gui-settings
  --gui-settings PFAD  Reglerwerte aus der Einstellungsdatei der GUI uebernehmen
                     (~/.config/kp70/bridge-gui.conf: vib_scale, rumble_scale, audio_scale in %,
                     min_interval in ms)

Bewusst NICHT enthalten: Touchpad, Gyro.
Beenden mit Ctrl-C: Trigger werden auf Default gesetzt, virtueller DualSense und Sink entfernt.
Es wird nichts installiert und nichts dauerhaft am System geaendert.
"""
import argparse
import array
import builtins
import collections
import configparser
import fcntl
import json
import math
import os
import pwd
import select
import signal
import socket
import stat
import struct
import subprocess
import sys
import time
from pathlib import Path

VERSION = "0.1.0"
OUT = {"clients": [], "service": False, "tail": collections.deque(maxlen=300)}


def print(*a, **k):
    """Ausgabe, die nie abstuerzt: bei 'sudo ... | tee' stirbt tee bei Ctrl-C zuerst.
    Im Dienstbetrieb geht jede Zeile auch an die verbundenen GUIs; Zeilen mit @ (Status, Eingaben)
    gehen dann nur dorthin und nicht ins Journal."""
    text = k.get("sep", " ").join(str(x) for x in a) + k.get("end", "\n")
    internal = text.startswith("@")
    if not (internal and OUT["service"]):
        try:
            builtins.print(*a, **{**k, "flush": True})
        except (OSError, ValueError):
            pass
    if OUT["service"] and not internal:
        OUT["tail"].append(text)
    if OUT["clients"]:
        data = text.encode(errors="replace")
        for c in list(OUT["clients"]):
            try:
                c["sock"].send(data)
            except OSError:                            # GUI weg oder haengt: Verbindung schliessen
                client_drop(c)


def client_drop(c):
    try:
        OUT["clients"].remove(c)
    except ValueError:
        pass
    try:
        c["sock"].close()
    except OSError:
        pass


def read_small(path, limit=1 << 20):
    """Textdatei des Nutzers lesen. Die Bridge laeuft als root: nur normale Dateien bis limit Byte,
    damit ein Link auf /dev/zero oder eine FIFO sie nicht aufhaengt."""
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError(f"{path}: keine normale Datei")
        chunks, size = [], 0
        while True:
            d = os.read(fd, 65536)
            if not d:
                break
            size += len(d)
            if size > limit:
                raise OSError(f"{path}: groesser als {limit} Byte")
            chunks.append(d)
    finally:
        os.close(fd)
    return b"".join(chunks).decode("utf-8")


def scale_value(text, div):
    """Zahl aus einer Datei -> Bridge-Einheit, begrenzt wie bei "set" (0 bis 4). Ungueltig -> ValueError."""
    x = float(text) / div
    if not math.isfinite(x):
        raise ValueError(text)
    return max(0.0, min(4.0, x))


def load_gui_settings(path):
    """Reglerwerte aus der QSettings-Datei der GUI -> {name: wert in Bridge-Einheiten}"""
    cp = configparser.ConfigParser(interpolation=None)
    try:
        cp.read_string(read_small(path))
    except (configparser.Error, OSError, UnicodeDecodeError):
        return {}
    sec = cp["General"] if cp.has_section("General") else {}
    res = {}
    if sec.get("ai_button") in AI_MAPS:
        res["ai_button"] = sec.get("ai_button")
    if sec.get("back_button") in ("touchpad", "create", "both"):
        res["back_button"] = sec.get("back_button")
    for key, div in (("vib_scale", 100.0), ("rumble_scale", 100.0), ("audio_scale", 100.0), ("min_interval", 1000.0)):
        try:
            if key in sec:
                res[key] = scale_value(sec[key], div)
        except ValueError:
            pass
    return res


# Spielprofile: Werte in Einheiten der GUI (Prozent, Millisekunden), mit erlaubtem Bereich
PROFILE_RANGES = {"vib_scale": (0, 150), "min_interval": (10, 100), "rumble_scale": (0, 200), "audio_scale": (0, 200)}
PROFILE_CHOICES = {"ai_button": ("touchpad", "off"), "back_button": ("touchpad", "create", "both")}   # wie AI_MAPS


def load_profiles(path):
    """profiles.json der GUI -> {"default": {...}, "games": {Programmname: {...}}} oder None.
    Unbekannte oder ungueltige Werte fallen weg."""
    try:
        data = json.loads(read_small(path))
    except (OSError, ValueError):                      # UnicodeDecodeError ist ein ValueError
        return None

    def clean(values):
        res = {}
        if not isinstance(values, dict):
            return res
        for key, (low, high) in PROFILE_RANGES.items():
            v = values.get(key)
            if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v):
                res[key] = max(low, min(high, float(v)))
        for key, allowed in PROFILE_CHOICES.items():
            if values.get(key) in allowed:
                res[key] = values[key]
        return res
    if not isinstance(data, dict):
        return None
    games = data.get("games") if isinstance(data.get("games"), dict) else {}
    return {"default": clean(data.get("default")),
            "games": {str(name): clean(v) for name, v in games.items() if str(name).strip()}}


def profile_commands(values):
    """Profilwerte -> Steuerbefehle wie von der GUI"""
    out = []
    for key, div in (("vib_scale", 100.0), ("rumble_scale", 100.0), ("audio_scale", 100.0), ("min_interval", 1000.0)):
        if key in values:
            out.append(f"set {key} {values[key] / div:.3f}")
    out += [f"set {key} {values[key]}" for key in PROFILE_CHOICES if key in values]
    return out


def running_programs():
    """Namen aller laufenden Programme (letzter Teil des Pfads, klein geschrieben), auch Windows-Spiele unter Wine"""
    names = set()
    for d in os.listdir("/proc"):
        if d.isdigit():
            try:
                with open(f"/proc/{d}/cmdline", "rb") as f:
                    first = f.read(4096).split(b"\0")[0].decode(errors="replace")
            except OSError:
                continue
            names.add(first.replace("\\", "/").rsplit("/", 1)[-1].lower())
    return names


def session_ready(uid):
    """PipeWire/Pulse-Socket der Nutzersitzung vorhanden?"""
    return any(os.path.exists(f"/run/user/{uid}/{n}") for n in ("pipewire-0", "pulse/native"))


# ---------------------------------------------------------------- KP70B-Seite
def hx(s):
    return bytes.fromhex(s)


def pad64(b):
    b = bytes(b)[:64]
    return b + b"\0" * (64 - len(b))


TPL_0F = pad64(hx(  # LEFT DEFAULT (per 02 52 vom Controller bestaetigt)
    "02 62 0f 0c 00 af 00 00 00 af 00 00 00 af 00 00"
    "00 af 00 00 00 af 00 00 00 af 00 00 01 02 00 00"
    "46 00 1e 1b 0c 20 64 00 26 14 46 01 00 01 34"
    "01 01 00 14 01"))
TPL_12 = pad64(hx(  # RIGHT DEFAULT
    "02 62 12 0c 06 01 00 01 01 32 01 00 5a 05 57 00"
    "32 01 3c 01 05 37 37 01 00 14 00 01 14 4b 10 01"
    "00 00 00 00 00 46 00 1e 1b 0c 20 64 00 26 14 46"
    "01 00 01 34"))
TPL_15 = pad64(hx(
    "02 62 15 0c 01 01 00 14 01 06 01 00 01 01 32 01"
    "00 5a 05 57 00 32 01 3c 01 05 37 37 01 00 00 00"
    "01 14 4b 10 01 03 ff ff ff ff ff ff 22 00 05 01"))

SEL_MG = bytes([0x08, 0x01, 0x02])
SEL_PISTOL = bytes([0x0A, 0x02, 0x02])
SEL_TRUCK = bytes([0x01, 0x00, 0x00])


def pct(v, lo=0):
    return max(lo, min(100, int(round(v))))


def build_blocks(state):
    """state = {'L': (mode, vals), 'R': (mode, vals)} -> [paket_links, paket_rechts]

    Live-Befehl 02 56 <Seite> <Modus> <Parameter>:
      Modus 00 aus | 01 Daempfung (Start, Kraft) | 02 Vibration (4 Werte) | 03 Druckpunkt (Start, Widerstand, Weg)
    """
    out = []
    for side, code in (("L", 0x00), ("R", 0x01)):
        mode, v = state[side]
        if mode == "damping":
            body = [0x01, pct(v[0]), pct(v[1], 1)]
        elif mode == "mg":
            body = [0x02, pct(v[0]), pct(v[1], 1), pct(v[2], 1), pct(v[3], 1)]
        elif mode == "pistol":
            body = [0x03, pct(v[0]), pct(v[1], 1), pct(v[2], 1)]
        else:
            body = [0x00]
        out.append(pad64(bytes([0x02, 0x56, code] + body)))
    return out


# ------------------------------------------------- DualSense -> KP70B Uebersetzung
FREQ_SCALE = 1.0
FREQ_STEP = 1
VIB_SCALE = 0.7      # Vibrationsstaerke: DualSense-Stufe -> KP70B-Prozent (1.0 = unveraendert)
VIB_PRE = 0.0        # Widerstand vor der Vibration als Anteil der Staerke


def vib(start, vf, hz):
    vf = max(1.0, vf * VIB_SCALE)
    return ("mg", (start, vf, max(1.0, vf * VIB_PRE), qfreq(hz)))   # Start, Kraft, Anfangswiderstand, Hz


def qfreq(hz):
    f = max(1.0, hz * FREQ_SCALE)
    return max(1, int(round(f / FREQ_STEP)) * FREQ_STEP) if FREQ_STEP > 1 else f


def zones(block):
    """Offizielle DS-Modi 0x21/0x26: 10 Zonen, je 3 Bit Staerke."""
    mask = block[1] | (block[2] << 8)
    packed = block[3] | (block[4] << 8) | (block[5] << 16) | (block[6] << 24)
    return [((packed >> (3 * i)) & 7) + 1 if mask & (1 << i) else 0 for i in range(10)]


def translate(block):
    """11-Byte-DualSense-Triggerblock -> (mode, vals) fuer den KP70B."""
    m = block[0]
    if m in (0x00, 0x05):
        return ("default", ())
    if m == 0x25:                                   # Weapon: Start-/Endzone als Bitmaske
        mask = block[1] | (block[2] << 8)
        bits = [i for i in range(16) if mask & (1 << i)]
        if len(bits) < 2:
            return ("default", ())
        start, end = bits[0], bits[-1]
        strength = (block[3] & 7) + 1
        return ("pistol", (start * 100 / 9, strength * 100 / 8, (end - start) * 100 / 9))
    if m == 0x21:                                   # Feedback / Slope / Multi-Position
        z = zones(block)
        act = [i for i, s in enumerate(z) if s]
        if not act:
            return ("default", ())
        return ("damping", (act[0] * 10, max(z) * 100 / 8))
    if m == 0x26:                                   # Trigger-Vibration
        z = zones(block)
        act = [i for i, s in enumerate(z) if s]
        if not act:
            return ("default", ())
        return vib(act[0] * 10, max(z) * 100 / 8, block[9])
    # einfache (inoffizielle) Modi
    if m == 0x01:
        return ("damping", (block[1] * 100 / 255, max(1, block[2] * 100 / 255)))
    if m == 0x02:
        s, e = block[1] * 100 / 255, block[2] * 100 / 255
        return ("pistol", (s, max(1, block[3] * 100 / 255), max(0, e - s)))
    if m == 0x06:
        return vib(block[3] * 100 / 255, block[2] * 100 / 255, block[1])
    return None


# ---------------------------------------------------------------- Geraete finden
def ioc(direction, typ, nr, size):
    return (direction << 30) | (size << 16) | (ord(typ) << 8) | nr


EVIOCGID = ioc(2, "E", 0x02, 8)
EVIOCGRAB = ioc(1, "E", 0x90, 4)
EVIOCSFF = ioc(1, "E", 0x80, 48)


def EVIOCGPHYS(n):
    return ioc(2, "E", 0x07, n)


def EVIOCGNAME(n):
    return ioc(2, "E", 0x06, n)


def usb_dir(sys_path):
    """sysfs-Verzeichnis des USB-Geraets, zu dem ein Knoten gehoert (oder None)"""
    p = os.path.realpath(sys_path)
    while p and p != "/":
        if os.path.exists(p + "/idVendor"):
            return p
        p = os.path.dirname(p)
    return None


def find_pad_evdev(usb=None):
    for ev in sorted(Path("/dev/input").glob("event*"), key=lambda p: int(p.name[5:])):
        if usb and not os.path.realpath(f"/sys/class/input/{ev.name}/device").startswith(usb + "/"):
            continue
        try:
            fd = os.open(ev, os.O_RDONLY | os.O_NONBLOCK)
        except OSError:
            continue
        try:
            ident = bytearray(8)
            fcntl.ioctl(fd, EVIOCGID, ident)
            _, vendor, product, _ = struct.unpack("HHHH", ident)
            if vendor != 0x20BC or product not in (0x515F, 0x5160):
                continue
            phys, name = bytearray(128), bytearray(128)
            fcntl.ioctl(fd, EVIOCGPHYS(128), phys)
            fcntl.ioctl(fd, EVIOCGNAME(128), name)
            if phys.split(b"\0")[0].endswith(b"/input0"):
                return str(ev), name.split(b"\0")[0].decode(errors="replace")
        except OSError:
            continue
        finally:
            os.close(fd)
    return None, None


def find_kp_hidraw():
    for u in sorted(Path("/sys/class/hidraw").glob("hidraw*/device/uevent")):
        try:
            low = u.read_text(errors="ignore").lower()
        except OSError:
            continue
        if "000020bc" in low and ("0000515f" in low or "00005160" in low) and "xinput" in low:
            return "/dev/" + u.parts[-3]
    return None


# HID-Report-Descriptor eines DualSense am USB (289 Byte). Mit --desc laesst sich ein anderer testen.
DS_REPORT_DESC = bytes.fromhex(
    "05010905a1018501093009310932093509330934150026ff007508950681"
    "020600ff09209501810205010939150025073500463b0165147504950181"
    "42650005091901290f150025017501950f81020600ff0921950d81020600"
    "ff0922150026ff0075089534810285020923952f9102850509339528b102"
    "85080934952fb102850909249513b102850a0925951ab102850b09419529"
    "b102850c09429529b10285200926953fb102852109279504b10285220940"
    "953fb10285800928953fb10285810929953fb1028582092a9509b1028583"
    "092b953fb1028584092c953fb1028585092d9502b10285a0092e9501b102"
    "85e0092f953fb10285f00930953fb10285f10931953fb10285f20932950f"
    "b10285f40935953fb10285f509369503b102c0")


def find_descriptor(arg):
    cands = []
    if arg:
        p = Path(arg)
        cands += [p] if p.is_file() else sorted(p.glob("*.report_descriptor.bin"))
    for base in (Path.cwd(), Path(__file__).resolve().parent):
        cands += sorted((base / "real_dualsense_descriptors").glob("*.report_descriptor.bin"))
    for c in cands:
        if c.is_file():
            return c
    return None


# ---------------------------------------------------------------- uhid / DualSense
UHID_DESTROY, UHID_START, UHID_STOP, UHID_OPEN, UHID_CLOSE, UHID_OUTPUT = 1, 2, 3, 4, 5, 6
UHID_GET_REPORT, UHID_GET_REPORT_REPLY, UHID_CREATE2, UHID_INPUT2 = 9, 10, 11, 12
UHID_SET_REPORT, UHID_SET_REPORT_REPLY = 13, 14
EVENT_SIZE = 4380

# Antworten des virtuellen DualSense auf Feature-Abfragen. Alle Werte sind kuenstlich: Adresse und Kalibrierung
# gehoeren zu keinem echten Geraet. 02:... ist eine lokal verwaltete Adresse, die kein Hersteller vergibt.
DS_UNIQ = "02:4b:50:37:30:42"
DS_MAC = bytes.fromhex(DS_UNIQ.replace(":", ""))[::-1]  # im Report steht sie rueckwaerts
DS_FW = hx("03 00 04 00 14 05 00 00 2a 00 10 01")      # Firmware-Typ und -Stand, Hardware-Stand
FEATURE_REPORTS = {
    # Adresse des Controllers; die des gekoppelten Rechners bleibt leer
    0x09: b"\x09" + DS_MAC + hx("08 25 00") + bytes(6),
    # Firmware-Datum und -Stand
    0x20: b"\x20Jul  4 202510:10:32" + DS_FW + bytes(12) + hx("30 06 00 00 38 00 01 00 0a 00 02 00 06"),
    # Kalibrierung von Gyro und Beschleunigung: runde Nennwerte, der virtuelle DualSense meldet keine Bewegung
    0x05: b"\x05" + struct.pack("<17h", 0, 0, 0, 8848, -8848, 8848, -8848, 8848, -8848, 540, 540,
                                8192, -8192, 8192, -8192, 8192, -8192) + bytes(2),
    0x22: b"\x22" + DS_FW[:2] + hx("14 05 00 00 2a 00 10 01") + bytes(6) + DS_MAC + hx("0a 00 02 00 06"),
}


def zb(s, n):
    b = s.encode()[: n - 1]
    return b + b"\0" * (n - len(b))


def uhid_write(fd, payload):
    os.write(fd, payload + b"\0" * (EVENT_SIZE - len(payload)))


def uhid_create(fd, rd):
    uhid_write(fd, struct.pack(
        "<I128s64s64sHHIIII4096s", UHID_CREATE2,
        zb("Sony Interactive Entertainment DualSense Wireless Controller", 128),
        zb("usb-kp70-bridge/input3", 64), zb(DS_UNIQ, 64),
        len(rd), 0x03, 0x054C, 0x0CE6, 0x8111, 0, rd + b"\0" * (4096 - len(rd))))


# ---------------------------------------------------------------- Audio-Haptik
# Mit Final Fantasy XVI bestaetigt: Das Spiel nimmt einen
# nachgebauten Sink an, wenn Name, Beschreibung und USB-Kennung stimmen und Steam danach startet.
DS_SINK = "alsa_output.usb-Sony_Interactive_Entertainment_DualSense_Wireless_Controller-00.Direct__Direct__sink"
DS_DESC = "DualSense wireless controller (PS5) Direct DualSense Wireless Controller"
DS_PROPS = [("device.bus", "usb"), ("device.vendor.id", "0x054c"), ("device.product.id", "0x0ce6"),
            ("device.form_factor", "controller"), ("device.vendor.name", "Sony Corp."),
            ("device.product.name", "DualSense wireless controller (PS5)"),
            ("device.nick", "DualSense Wireless Controller"), ("node.nick", "DualSense Wireless Controller")]
A_RATE, A_CH, A_FRAMES = 48000, 4, 480                 # 10 ms je Block
A_BYTES = A_FRAMES * A_CH * 2
A_SILENCE = bytes(A_BYTES)


class AudioConv:
    """10-ms-Bloecke (s16le, 4 Kanaele) -> Motorwert 0..255 aus dem Spitzenpegel der Kanaele 3/4."""

    def __init__(self, gain, vmin, vmax, threshold, hold=0.03):
        self.gain, self.vmin, self.vmax, self.threshold, self.hold = gain, vmin, vmax, threshold, hold
        self.value, self.peak, self.last_active = 0, 0.0, -1.0
        self.scale = 1.0                               # Gesamtstaerke, zur Laufzeit aenderbar

    def feed(self, block, now):
        if block == A_SILENCE:                         # der Normalfall, wenn kein Spiel Haptik als Ton schickt
            self.peak = 0.0
            self.silence(now)
            return self.value
        a = array.array("h")
        a.frombytes(block)
        if sys.byteorder != "little":
            a.byteswap()
        l, r = a[2::A_CH], a[3::A_CH]
        self.peak = max(max(l), -min(l), max(r), -min(r)) / 32768.0
        if self.peak >= self.threshold:
            self.last_active = now
            v = int(round(self.vmin + (self.vmax - self.vmin) * min(1.0, self.peak * self.gain)))
            self.value = max(0, min(255, int(v * self.scale))) & ~0x03    # 4er-Schritte, spart Pakete
        elif now - self.last_active > self.hold:
            self.value = 0
        return self.value

    def silence(self, now):
        if now - self.last_active > self.hold:
            self.value = 0


class UserPA:
    """pactl/parec als der Nutzer ausfuehren, der sudo aufgerufen hat (PipeWire laeuft in seiner Sitzung)."""

    def __init__(self, uid=0):
        uid = int(uid or os.environ.get("SUDO_UID") or os.environ.get("PKEXEC_UID") or 0)
        if not uid:
            raise OSError("Nutzer unbekannt (mit sudo starten oder --user UID angeben)")
        pw = pwd.getpwuid(uid)
        env = {"HOME": pw.pw_dir, "USER": pw.pw_name, "LOGNAME": pw.pw_name, "XDG_RUNTIME_DIR": f"/run/user/{uid}",
               "PATH": os.environ.get("PATH", "/usr/bin:/bin"), "LC_ALL": "C"}
        self.kw = {"user": uid, "group": pw.pw_gid, "extra_groups": os.getgrouplist(pw.pw_name, pw.pw_gid), "env": env}

    def run(self, *cmd):
        try:
            r = subprocess.run(list(cmd), capture_output=True, text=True, timeout=5, **self.kw)
            return r.returncode, r.stdout.strip(), r.stderr.strip()
        except (OSError, subprocess.SubprocessError) as e:
            return 1, "", str(e)

    def sink_state(self, name, text=None):
        if text is None:
            text = self.run("pactl", "list", "short", "sinks")[1]
        for line in text.splitlines():
            f = line.split("\t")
            if len(f) > 1 and f[1] == name:
                return f[-1]
        return None

    def sink_modules(self, name):
        out = self.run("pactl", "list", "short", "modules")[1]
        return [l.split("\t")[0] for l in out.splitlines() if "module-null-sink" in l and name in l]

    def sink_props(self, name):
        out = self.run("pactl", "list", "sinks")[1]
        cur, res = None, {}
        for line in out.splitlines():
            t = line.strip()
            if t.startswith("Name: "):
                cur = t[6:]
            elif cur == name and t.startswith("Description: "):
                res["Description"] = t[13:]
            elif cur == name and " = " in t:
                k, v = t.split(" = ", 1)
                res[k] = v.strip('"')
        return res


def audio_sink_create(pa):
    """Legt den virtuellen DualSense-Sink an. -> Modulnummer; OSError mit Begruendung, wenn es nicht geht."""
    old = pa.sink_modules(DS_SINK)
    for m in old:                                      # Rest eines abgebrochenen Laufs (unser eigener Sink)
        pa.run("pactl", "unload-module", m)
    if old:
        print(f"[+] Audio: alten virtuellen Sink entfernt ({len(old)})")
        time.sleep(0.2)
    if pa.sink_state(DS_SINK) is not None:
        raise OSError("ein DualSense-Sink existiert schon (steckt der echte DualSense?)")
    base = ["pactl", "load-module", "module-null-sink", f"sink_name={DS_SINK}", "format=s16le", f"rate={A_RATE}",
            f"channels={A_CH}", "channel_map=front-left,front-right,rear-left,rear-right"]
    props = [("device.description", DS_DESC), ("node.description", DS_DESC)] + DS_PROPS
    # Der Wert von sink_properties muss als Ganzes in Anfuehrungszeichen stehen, sonst endet er am ersten Leerzeichen.
    variants = ["'" + " ".join(f'{k}="{v}"' for k, v in props) + "'",
                '"' + " ".join(f"{k}='{v}'" for k, v in props) + '"']
    err = "pactl nicht verfuegbar"
    for var in variants:
        rc, out, err = pa.run(*base, "sink_properties=" + var)
        if rc == 0 and out.isdigit():
            got = pa.sink_props(DS_SINK)
            if got.get("Description") == DS_DESC and all(got.get(k) == v for k, v in DS_PROPS[:3]):
                return out
            pa.run("pactl", "unload-module", out)
            err = f"Eigenschaften kamen nicht richtig an (Beschreibung {got.get('Description')!r})"
    raise OSError(err or "unbekannter Fehler")


# ---------------------------------------------------------------- Eingaben
EV_SYN, EV_KEY, EV_ABS = 0, 1, 3
SYN_DROPPED = 3
ABS_X, ABS_Y, ABS_Z, ABS_RX, ABS_RY, ABS_RZ, ABS_HAT0X, ABS_HAT0Y = 0, 1, 2, 3, 4, 5, 0x10, 0x11
BTN_A, BTN_B, BTN_X, BTN_Y = 0x130, 0x131, 0x133, 0x134      # xpad: X=0x133, Y=0x134
BTN_TL, BTN_TR, BTN_SELECT, BTN_START, BTN_MODE, BTN_THUMBL, BTN_THUMBR = 0x136, 0x137, 0x13A, 0x13B, 0x13C, 0x13D, 0x13E

absv = {ABS_X: 0, ABS_Y: 0, ABS_RX: 0, ABS_RY: 0, ABS_Z: 0, ABS_RZ: 0, ABS_HAT0X: 0, ABS_HAT0Y: 0}
keys = {}
# AI-Taste in der Mitte: meldet sich nur auf dem Hersteller-Kanal (hidraw), als Paket 02 25 ... mit
# Byte 10 Bit 6 (0x40) gedrueckt. Mit kp70_buttons.py gefunden (Dongle). Der Linux-Treiber
# xpad sieht sie nicht. Die Bridge legt sie auf den Touchpad-Klick des virtuellen DualSense, in vielen
# Spielen die Karte (--ai-button). Die PS-Taste liegt schon auf FN (BTN_MODE).
AI_MAPS = ("touchpad", "off")
AI = {"down": False, "map": "touchpad"}
# BACK des KP70B: Standard Create-Taste (links neben dem Touchpad), wahlweise Touchpad-Klick (--back-button).
BACK = {"map": "create"}


def ai_from_packet(p):
    """Antwort/Meldung des KP70B auswerten. -> True, wenn sich der Zustand der AI-Taste geaendert hat."""
    if len(p) > 10 and p[0] == 0x02 and p[1] == 0x25:
        down = bool(p[10] & 0x40)
        if down != AI["down"]:
            AI["down"] = down
            return True
    return False


BTN_NAMES = {BTN_A: "A", BTN_B: "B", BTN_X: "X", BTN_Y: "Y", BTN_TL: "LB", BTN_TR: "RB", BTN_SELECT: "BACK",
             BTN_START: "START", BTN_MODE: "GUIDE", BTN_THUMBL: "LS", BTN_THUMBR: "RS"}


def sync_pad(ev):
    """Tatsaechlichen Zustand aller Achsen und Tasten beim Kernel abfragen.

    Noetig beim Start und wenn der Kernel Ereignisse verworfen hat (SYN_DROPPED, z. B. waehrend der Sink
    angelegt wird): Sonst bliebe der letzte Wert stehen und ein Stick oder eine Taste haengt."""
    for code in list(absv):
        try:
            buf = bytearray(24)
            fcntl.ioctl(ev, ioc(2, "E", 0x40 + code, 24), buf)
            absv[code] = struct.unpack_from("i", buf, 0)[0]
        except OSError:
            pass
    try:
        buf = bytearray(96)                            # EVIOCGKEY: ein Bit je Taste
        fcntl.ioctl(ev, ioc(2, "E", 0x18, 96), buf)
        for code in BTN_NAMES:
            keys[code] = buf[code // 8] >> (code % 8) & 1
    except OSError:
        pass


DPAD = {(0, -1): 0, (1, -1): 1, (1, 0): 2, (1, 1): 3, (0, 1): 4, (-1, 1): 5, (-1, 0): 6, (-1, -1): 7}


DEADZONE = 0.10


def stick_pair(x, y):
    """Runde Totzone um die Mitte, danach wieder auf den vollen Bereich gestreckt."""
    fx, fy = x / 32768.0, y / 32768.0
    m = math.hypot(fx, fy)
    if m <= DEADZONE:
        return 128, 128
    k = (min(m, 1.0) - DEADZONE) / (1.0 - DEADZONE) / m
    return (max(0, min(255, int(round(128 + fx * k * 127)))),
            max(0, min(255, int(round(128 + fy * k * 127)))))


def ds_input_report(seq):
    r = bytearray(64)
    r[0] = 0x01
    r[1], r[2] = stick_pair(absv[ABS_X], absv[ABS_Y])
    r[3], r[4] = stick_pair(absv[ABS_RX], absv[ABS_RY])
    l2, r2 = max(0, min(255, absv[ABS_Z])), max(0, min(255, absv[ABS_RZ]))
    r[5], r[6], r[7] = l2, r2, seq & 0xFF
    b = DPAD.get((absv[ABS_HAT0X], absv[ABS_HAT0Y]), 8)
    b |= 0x10 if keys.get(BTN_X) else 0        # Square
    b |= 0x20 if keys.get(BTN_A) else 0        # Cross
    b |= 0x40 if keys.get(BTN_B) else 0        # Circle
    b |= 0x80 if keys.get(BTN_Y) else 0        # Triangle
    r[8] = b
    b = 0
    b |= 0x01 if keys.get(BTN_TL) else 0
    b |= 0x02 if keys.get(BTN_TR) else 0
    b |= 0x04 if l2 > 20 else 0
    b |= 0x08 if r2 > 20 else 0
    b |= 0x10 if keys.get(BTN_SELECT) and BACK["map"] in ("create", "both") else 0   # Create
    b |= 0x20 if keys.get(BTN_START) else 0    # Options
    b |= 0x40 if keys.get(BTN_THUMBL) else 0
    b |= 0x80 if keys.get(BTN_THUMBR) else 0
    r[9] = b
    r[10] = 0x01 if keys.get(BTN_MODE) else 0         # PS (FN-Taste)
    if (AI["down"] and AI["map"] == "touchpad") or (keys.get(BTN_SELECT) and BACK["map"] in ("touchpad", "both")):
        r[10] |= 0x02                          # Touchpad-Klick
    r[33] = r[37] = 0x80                       # kein Finger auf dem Touchpad
    r[53] = 0x2A                               # Akku voll
    return bytes(r)


# ---------------------------------------------------------------- Profil-Speicher (dauerhaft)
# Echte Templates des Controllers, nur bekannte Bytes werden geaendert.
# Beide Seiten werden immer zusammen aus den Templates gebaut.
PROFILE_PARAMS = {"default": 0, "damping": 2, "pistol": 3, "mg": 4}


def profile_blocks(cfg):
    """cfg = {"L": (mode, vals), "R": (mode, vals)} -> [Block 0f, Block 12, Block 15]"""
    p0f, p12, p15 = bytearray(TPL_0F), bytearray(TPL_12), bytearray(TPL_15)
    for side in ("L", "R"):
        mode, v = cfg[side]
        if mode == "pistol":
            bsp, br, btd = pct(v[0]), pct(v[1], 1), pct(v[2])
            if side == "R":
                p12[32:35] = SEL_PISTOL
                p15[29:33] = bytes([bsp, br, btd, 1])
            else:
                p0f[27:30] = SEL_PISTOL
                p12[24:28] = bytes([bsp, br, btd, 1])
        elif mode == "mg":
            vsp, vf, vsf, fq = pct(v[0]), pct(v[1], 1), pct(v[2], 1), pct(v[3], 1)
            if side == "R":
                p12[32:35] = SEL_MG
                p15[6:11] = bytes([vsp, vf, vsf, fq, 1])
            else:
                p0f[27:30] = SEL_MG
                p0f[48:52] = bytes([1, vsp, vf, vsf])
                p12[4] = fq
        elif mode == "damping":
            pos, force = pct(v[0]), pct(v[1], 1)
            if side == "R":
                p12[32:35] = SEL_TRUCK
                p12[36:38] = bytes([pos, force])
            else:
                p0f[27:30] = SEL_TRUCK
                p0f[31:33] = bytes([pos, force])
    return [bytes(p0f), bytes(p12), bytes(p15)]


def profile_appdefault():
    """Byte fuer Byte, was iControl V1.0.5 bei "Default" sendet."""
    a = profile_blocks({"L": ("default", ()), "R": ("default", ())})
    b0f = bytearray(a[0])
    b0f[29] = 0x00
    b15 = bytearray(a[2])
    b15[30] = 0x14
    a[2] = bytes(b15)
    return [pad64(hx("02 36 00 00"))] + a + [bytes(b0f), a[1], a[2]]


def profile_read(kp):
    """-> {addr: 64 Byte Antwort} fuer die Bloecke 0c, 0f, 12, 15 (nur lesen)"""
    out = {}
    for addr in (0x0C, 0x0F, 0x12, 0x15):
        while select.select([kp], [], [], 0)[0]:
            os.read(kp, 64)
        os.write(kp, pad64(bytes([0x02, 0x52, addr, 0x0C])))
        end = time.monotonic() + 0.5
        while time.monotonic() < end:
            if select.select([kp], [], [], 0.05)[0]:
                r = os.read(kp, 64)
                if r[:4] == bytes([0x02, 0x52, addr, 0x0C]):
                    out[addr] = r
                    break
    return out


def profile_decode(blocks):
    """Gelesene Bloecke -> {"L": [mode, vals], "R": [mode, vals]} (Offsets wie beim Schreiben)"""
    b0f, b12, b15 = blocks.get(0x0F), blocks.get(0x12), blocks.get(0x15)
    res = {}
    if b0f is None or b12 is None or b15 is None:
        return res
    sel = {"L": b0f[27], "R": b12[32]}
    names = {0x00: "default", 0x01: "damping", 0x08: "mg", 0x0A: "pistol"}
    for side in ("L", "R"):
        mode = names.get(sel[side], f"unbekannt_{sel[side]:02x}")
        if mode == "pistol":
            vals = list(b15[29:32]) if side == "R" else list(b12[24:27])
        elif mode == "mg":
            vals = list(b15[6:10]) if side == "R" else list(b0f[49:52]) + [b12[4]]
        elif mode == "damping":
            vals = list(b12[36:38]) if side == "R" else list(b0f[31:33])
        else:
            vals = []
        res[side] = [mode, vals]
    return res


def profile_report(kp, tag, extra=None):
    blocks = profile_read(kp)
    info = {"tag": tag, "ok": len(blocks) == 4, "state": profile_decode(blocks),
            "raw": {f"{a:02x}": b[:52].hex() for a, b in blocks.items()}}
    if extra:
        info.update(extra)
    print("@profile " + json.dumps(info))
    return info


def profile_send(kp, pkts):
    for pk in pkts:
        os.write(kp, pad64(pk))
        end = time.monotonic() + 0.06
        while time.monotonic() < end:
            if select.select([kp], [], [], 0.01)[0]:
                os.read(kp, 64)


def profile_parse(args):
    """["L=pistol:30,80,20", "R=default"] -> cfg"""
    cfg = {"L": ("default", ()), "R": ("default", ())}
    for a in args:
        side, _, rest = a.partition("=")
        mode, _, vals = rest.partition(":")
        if side not in cfg or mode not in PROFILE_PARAMS:
            raise ValueError(f"ungueltig: {a}")
        v = tuple(float(x) for x in vals.split(",") if x != "")
        if len(v) != PROFILE_PARAMS[mode]:
            raise ValueError(f"{mode} braucht {PROFILE_PARAMS[mode]} Werte")
        cfg[side] = (mode, v)
    return cfg


# ---------------------------------------------------------------- Direktmodus (nur Tests)
def direct_main(a):
    """Testbefehle ohne virtuellen DualSense direkt an das Vendor-HID des KP70B senden."""
    kp_path = a.kp_hidraw or find_kp_hidraw()
    if not kp_path or not os.path.exists(kp_path):
        sys.exit("[!] KP70B-Vendor-HID nicht gefunden.")
    kp = os.open(kp_path, os.O_RDWR | os.O_NONBLOCK)
    running = [True]
    signal.signal(signal.SIGINT, lambda *_: running.__setitem__(0, False))
    signal.signal(signal.SIGTERM, lambda *_: running.__setitem__(0, False))
    os.set_blocking(0, False)
    state = {"L": ("default", ()), "R": ("default", ())}
    until = {"L": 0.0, "R": 0.0}
    grip = {"v": (0, 0), "until": 0.0, "t": 0.0}
    need = {"damping": 2, "mg": 4, "pistol": 3, "default": 0}
    buf = b""

    def write_side(side):
        os.write(kp, build_blocks(state)[0 if side == "L" else 1])

    def command(line):
        w = line.split()
        try:
            if not w:
                return
            if w[0] == "quit":
                running[0] = False
            elif w[0] == "test" and w[1] == "trig":
                sides = {"L": ["L"], "R": ["R"], "both": ["L", "R"]}[w[2]]
                vals = tuple(max(0.0, min(255.0, float(x))) for x in w[5:])
                if len(vals) != need[w[3]]:
                    raise ValueError("Anzahl der Werte")
                for side in sides:
                    state[side] = (w[3], vals)
                    until[side] = time.monotonic() + max(0.05, min(10.0, float(w[4])))
                    write_side(side)
            elif w[0] == "test" and w[1] == "grip":
                grip["v"] = tuple(max(0, min(255, int(float(x)))) for x in w[2:4])
                grip["until"] = time.monotonic() + max(0.05, min(10.0, float(w[4])))
                grip["t"] = 0.0
            elif w[0] == "profile" and len(w) >= 2 and w[1] == "read":
                profile_report(kp, "read")
            elif w[0] == "profile" and len(w) >= 2 and w[1] == "write":
                cfg = profile_parse(w[2:])
                before = profile_report(kp, "before")
                if not before["ok"]:
                    raise ValueError("Profil-Speicher nicht lesbar, nichts geschrieben")
                profile_send(kp, profile_blocks(cfg))
                time.sleep(0.2)
                profile_report(kp, "after", {"wanted": {s: [m, list(v)] for s, (m, v) in cfg.items()}})
            elif w[0] == "profile" and len(w) >= 2 and w[1] == "default":
                profile_report(kp, "before")
                profile_send(kp, profile_appdefault())
                time.sleep(0.2)
                profile_report(kp, "after")
            elif w[0] != "set":                        # Regler haben im Direktmodus keine Wirkung
                raise ValueError("unbekannter Befehl")
        except (ValueError, KeyError, IndexError) as e:
            print(f"[!] Befehl nicht verstanden ({e}): {line}")

    print(f"[+] kp70_bridge {VERSION} Direktmodus: Testbefehle gehen ohne virtuellen DualSense an {kp_path}")
    print("[+] Profil-Speicher wird nur auf ausdruecklichen Befehl (profile write/default) beschrieben")
    try:
        while running[0]:
            rl, _, _ = select.select([0, kp], [], [], 0.02)
            if kp in rl:
                try:
                    os.read(kp, 64)
                except OSError:
                    pass
            if 0 in rl:
                try:
                    d = os.read(0, 4096)
                except BlockingIOError:
                    d = None
                if d == b"":
                    break
                if d:
                    buf += d
                    while b"\n" in buf:
                        line, buf = buf.split(b"\n", 1)
                        command(line.decode(errors="replace").strip())
            now = time.monotonic()
            for side in ("L", "R"):
                if until[side] and now >= until[side]:
                    until[side] = 0.0
                    state[side] = ("default", ())
                    write_side(side)
            if grip["until"]:
                if now >= grip["until"]:
                    grip["until"] = 0.0
                    os.write(kp, pad64(bytes([0x02, 0x16, 0, 0])))
                elif now - grip["t"] >= 0.05:
                    grip["t"] = now
                    os.write(kp, pad64(bytes([0x02, 0x16, grip["v"][0], grip["v"][1]])))
    except OSError as e:
        print(f"[!] Geraet weg oder Fehler: {e}")
    finally:
        try:
            state["L"] = state["R"] = ("default", ())
            for blk in build_blocks(state):
                os.write(kp, blk)
            os.write(kp, pad64(bytes([0x02, 0x16, 0, 0])))
            os.close(kp)
        except OSError:
            pass
        print("[+] Direktmodus beendet, Trigger und Vibration aus.")


# ---------------------------------------------------------------- main
def main():
    global FREQ_SCALE, FREQ_STEP, DEADZONE, VIB_SCALE, VIB_PRE
    ap = argparse.ArgumentParser(add_help=True)
    ap.add_argument("--desc")
    ap.add_argument("--swap", action="store_true")
    ap.add_argument("--raw", action="store_true")
    ap.add_argument("--no-grab", action="store_true")
    ap.add_argument("--no-hide", action="store_true")
    ap.add_argument("--no-rumble", action="store_true")
    ap.add_argument("--rumble", choices=("xpad", "hid"), default="xpad")
    ap.add_argument("--rumble-scale", type=float, default=1.0)
    ap.add_argument("--no-audio", action="store_true", help="keine Audio-Haptik, keinen virtuellen Sink anlegen")
    ap.add_argument("--audio-gain", type=float, default=2.0)
    ap.add_argument("--audio-min", type=int, default=40)
    ap.add_argument("--audio-max", type=int, default=255)
    ap.add_argument("--audio-threshold", type=float, default=0.02)
    ap.add_argument("--audio-motor", choices=("fine", "heavy", "both"), default="fine")
    ap.add_argument("--audio-show", action="store_true")
    ap.add_argument("--audio-scale", type=float, default=1.0)
    ap.add_argument("--control", action="store_true")
    ap.add_argument("--direct", action="store_true")
    ap.add_argument("--service", action="store_true")
    ap.add_argument("--socket", default="/run/kp70/bridge.sock")
    ap.add_argument("--wait", type=float, default=None)
    ap.add_argument("--gui-settings")
    ap.add_argument("--profiles")
    ap.add_argument("--user", type=int, default=0)
    ap.add_argument("--kp-hidraw")
    ap.add_argument("--back-button", choices=("touchpad", "create", "both"), default=None,
                    help="BACK als Create-Taste (Standard), als Touchpad-Klick oder als beides melden")
    ap.add_argument("--ai-button", choices=AI_MAPS, default=None,
                    help="AI-Taste als Touchpad-Klick melden (Standard) oder ignorieren")
    ap.add_argument("--deadzone", type=float, default=0.10)
    ap.add_argument("--show-sticks", action="store_true")
    ap.add_argument("--freq-scale", type=float, default=1.0)
    ap.add_argument("--freq-step", type=int, default=1)
    ap.add_argument("--vib-scale", type=float, default=0.7)
    ap.add_argument("--vib-pre", type=float, default=0.0)
    ap.add_argument("--min-interval", type=float, default=0.05)
    ap.add_argument("--freq-hold", type=float, default=0.0)
    ap.add_argument("--max-writes", type=int, default=0)
    a = ap.parse_args()
    FREQ_SCALE = a.freq_scale
    VIB_SCALE, VIB_PRE = a.vib_scale, a.vib_pre
    if a.gui_settings:
        gs = load_gui_settings(a.gui_settings)
        if "vib_scale" in gs:
            VIB_SCALE = gs["vib_scale"]
        if "rumble_scale" in gs:
            a.rumble_scale = gs["rumble_scale"]
        if "audio_scale" in gs:
            a.audio_scale = gs["audio_scale"]
        if "min_interval" in gs:
            a.min_interval = max(0.005, min(0.2, gs["min_interval"]))
    if not a.profiles and a.gui_settings:
        a.profiles = str(Path(a.gui_settings).with_name("profiles.json"))
    if a.service:
        a.control = True
        a.rumble = "hid"
        OUT["service"] = True
    a.stdin_ctl = a.control and not a.service
    if a.wait is None:
        a.wait = 20.0 if a.service else 0.0
    AI["map"] = a.ai_button or (gs.get("ai_button") if a.gui_settings else None) or "touchpad"
    BACK["map"] = a.back_button or (gs.get("back_button") if a.gui_settings else None) or "create"
    FREQ_STEP = a.freq_step
    DEADZONE = max(0.0, min(0.5, a.deadzone))
    if os.geteuid() != 0:
        sys.exit("Bitte mit sudo starten.")
    if a.direct:
        return direct_main(a)
    print(f"[+] kp70_bridge {VERSION}  -  Trigger per 02 56, Audio-Haptik per virtuellem Sink, "
          "Profil-Speicher wird nicht beschrieben" + ("  (Dienst)" if a.service else ""))
    if a.gui_settings:
        print(f"[+] Reglerwerte aus {a.gui_settings}: Trigger-Vibration {VIB_SCALE:.2f}, Griff {a.rumble_scale:.2f}, "
              f"Audio {a.audio_scale:.2f}, Takt {a.min_interval * 1000:.0f} ms")

    if a.desc:
        desc = find_descriptor(a.desc)
        if not desc:
            sys.exit("[!] DualSense-Descriptor nicht gefunden: " + a.desc)
        rd = desc.read_bytes()
    else:
        desc, rd = "eingebaut", DS_REPORT_DESC
    deadline = time.monotonic() + max(0.0, a.wait)
    if a.wait:
        print(f"[+] Warte bis zu {a.wait:.0f} s auf den KP70B im XInput-Modus")
    while True:
        kp_path = a.kp_hidraw or find_kp_hidraw()
        kp_ok = bool(kp_path and os.path.exists(kp_path))
        kp_usb = usb_dir(f"/sys/class/hidraw/{os.path.basename(kp_path)}/device") if (kp_ok and a.kp_hidraw) else None
        ev_path, ev_name = find_pad_evdev(kp_usb) if kp_ok else (None, None)
        if ev_path or time.monotonic() >= deadline:
            break
        time.sleep(0.5)
    if not kp_ok or not ev_path:
        msg = ("[!] KP70B-Vendor-HID nicht gefunden." if not kp_ok else
               "[!] KP70B-Eingabegeraet (xpad) nicht gefunden. Controller im XINPUT-Modus?")
        if a.service:                                  # kein Fehler: der Dienst startet beim naechsten Auftauchen neu
            print(msg + " Dienst endet.")
            return
        sys.exit(msg)
    print(f"[+] Descriptor: {desc} ({len(rd)} Bytes)")
    print(f"[+] Eingaben:   {ev_path} \"{ev_name}\"")
    print(f"[+] Trigger:    {kp_path}")

    running = [True]
    signal.signal(signal.SIGINT, lambda *_: running.__setitem__(0, False))
    signal.signal(signal.SIGTERM, lambda *_: running.__setitem__(0, False))

    ev = os.open(ev_path, os.O_RDWR | os.O_NONBLOCK)
    kp = os.open(kp_path, os.O_RDWR | os.O_NONBLOCK)
    uh = os.open("/dev/uhid", os.O_RDWR)
    sync_pad(ev)                                       # echten Stand abfragen, statt mit 0 zu starten
    off = [n for n, c in (("links x", ABS_X), ("links y", ABS_Y), ("rechts x", ABS_RX), ("rechts y", ABS_RY))
           if abs(absv[c]) > 8000]
    if off:
        print(f"[!] Stick steht in Ruhe nicht in der Mitte ({', '.join(off)}). Wird er gerade gehalten? "
              "Sonst ist vermutlich der Gyro-Modus am Controller an (Bewegung wird auf den Stick gelegt).")
    if not a.no_grab:
        fcntl.ioctl(ev, EVIOCGRAB, 1)
        print("[+] Xbox-Eingabegeraet exklusiv gegriffen (Spiele sehen nur den DualSense)")

    hidden = []          # (pfad, alte_rechte)
    if not a.no_hide:
        nodes = [Path(ev_path)]
        nodes += [Path("/dev/input") / j.name
                  for j in Path("/sys/class/input", Path(ev_path).name, "device").glob("js*")]
        for n in nodes:
            try:
                old = n.stat().st_mode & 0o7777
                os.chmod(n, 0)
                hidden.append((n, old))
                print(f"[+] versteckt: {n} (Rechte {old:o} -> 000)")
            except OSError as e:
                print(f"[!] konnte {n} nicht verstecken: {e}")

    state = {"L": ("default", ()), "R": ("default", ())}
    sent = [None, None, None]
    last_block = {"L": None, "R": None}

    t_start = time.monotonic()
    kpstat = {"dirty": False, "last": 0.0, "writes": 0, "skipped": 0, "report": time.monotonic(),
              "total": 0, "window": [], "warned": 0.0}
    pending = {"L": None, "R": None}       # zurueckgehaltene Frequenzaenderung
    freq_t = {"L": 0.0, "R": 0.0}

    def ts():
        return f"{time.monotonic() - t_start:8.2f}"

    def kp_flush(force=False):
        """Schreibt den aktuellen Stand, hoechstens alle --min-interval Sekunden."""
        now = time.monotonic()
        if not kpstat["dirty"] or (not force and now - kpstat["last"] < a.min_interval):
            return
        kpstat["window"] = [t for t in kpstat["window"] if now - t < 60.0]
        if not force and a.max_writes and len(kpstat["window"]) >= a.max_writes:
            if now - kpstat["warned"] > 10.0:
                kpstat["warned"] = now
                print(f"{ts()} [kp70] Schreibgrenze {a.max_writes}/min erreicht, warte")
            return
        kpstat["dirty"] = False
        kpstat["last"] = now
        for i, blk in enumerate(build_blocks(state)):
            if blk != sent[i]:
                try:
                    os.write(kp, blk)
                    sent[i] = blk
                    kpstat["writes"] += 1
                    kpstat["total"] += 1
                    kpstat["window"].append(now)
                except OSError as e:
                    print(f"[kp70] Schreibfehler: {e}")

    def kp_apply():
        if kpstat["dirty"]:
            kpstat["skipped"] += 1
        kpstat["dirty"] = True
        kp_flush()

    rumble = {"id": -1, "last": (0, 0), "ok": not a.no_rumble}
    ctl = {"in_check": 0.0, "in_sent": 0.0, "in_last": "", "buf": b"", "status_t": 0.0, "game_t": -10.0,
           "test_until": {"L": 0.0, "R": 0.0}}
    audio = {"peak_s": 0.0, "on": False, "value": 0, "pa": None, "module": None, "rec": None, "fd": -1, "buf": b"",
             "conv": None, "last_data": 0.0, "state": None, "state_t": 0.0, "proc": None,
             "show_t": 0.0, "peak": 0.0, "vmax": 0, "first": False}

    def kp_rumble(strong, weak):
        """Gewuenschte Motorwerte merken; gesendet wird in kp_rumble_flush()."""
        rumble["want"] = (strong, weak)

    def kp_rumble_flush():
        """DualSense-Motorwerte (0..255) -> xpad Force-Feedback, hoechstens alle 20 ms."""
        want = rumble.get("want")
        if a.rumble == "hid":
            # Direkt ueber das Vendor-HID: 02 16 <schwerer Motor> <feiner Motor>, 0..255.
            # Solange ein Wert anliegt, alle 50 ms auffrischen (iControl sendet im 60-ms-Takt).
            # Motorwerte des Spiels und Audio-Haptik teilen sich diesen Ausgang: der groessere Wert gewinnt.
            sc = a.rumble_scale
            w = want if (rumble["ok"] and want is not None) else (0, 0)
            heavy, fine = min(255, int(w[0] * sc)), min(255, int(w[1] * sc))
            av = audio["value"] if audio["on"] else 0
            if av and a.audio_motor in ("heavy", "both"):
                heavy = max(heavy, av)
            if av and a.audio_motor in ("fine", "both"):
                fine = max(fine, av)
            now = time.monotonic()
            gt = rumble.get("test")
            if gt:                                     # Testknopf der GUI
                if now < gt[2]:
                    heavy, fine = max(heavy, gt[0]), max(fine, gt[1])
                else:
                    rumble["test"] = None
            out = (heavy, fine)
            changed = out != rumble["last"]
            refresh = out != (0, 0) and now - rumble.get("t", 0.0) >= 0.05
            if not (changed and now - rumble.get("t", 0.0) >= 0.02) and not refresh:
                return
            rumble["t"] = now
            rumble["last"] = out
            pkt = pad64(bytes([0x02, 0x16, heavy, fine]))
            try:
                os.write(kp, pkt)
                kpstat["total"] += 1
            except OSError as e:
                print(f"[rumble] Schreibfehler: {e}")
            return
        if not rumble["ok"] or want is None or want == rumble["last"]:
            return
        now = time.monotonic()
        if now - rumble.get("t", 0.0) < 0.02:
            return
        rumble["t"] = now
        rumble["last"] = want
        strong, weak = want
        try:
            # Ein Effekt mit Laenge 0 (laeuft, bis er geaendert wird) wird einmal gestartet und
            # danach nur noch mit neuen Werten ueberschrieben, auch mit 0/0. Ein Stopp-Befehl
            # direkt nach dem Ueberschreiben geht im Kernel verloren, dann laufen die Motoren weiter.
            eff = bytearray(struct.pack("HhHHHHH", 0x50, rumble["id"], 0, 0, 0, 0, 0)
                            + b"\0\0" + struct.pack("HH", strong * 257, weak * 257) + b"\0" * 28)
            fcntl.ioctl(ev, EVIOCSFF, eff)
            rumble["id"] = struct.unpack_from("h", eff, 2)[0]
            if not rumble.get("started"):
                os.write(ev, struct.pack("llHHi", 0, 0, 0x15, rumble["id"], 1))
                rumble["started"] = True
        except OSError as e:
            rumble["ok"] = False
            print(f"[rumble] abgeschaltet: {e}")

    def on_output(p):
        if a.raw and p != rumble.get("lastraw"):
            rumble["lastraw"] = p
            print(f"{ts()} [raw] {p[:48].hex(' ')}")
        if len(p) < 33 or p[0] != 0x02:
            return
        ctl["game_t"] = time.monotonic()
        # Motorwerte gelten nur mit Flag "Vibration" (Byte 1 Bit 0) oder "Vibration v2" (Byte 39 Bit 2).
        # Pakete, die nur Bit 1 setzen, enthalten keine gueltigen Motorwerte.
        if (p[1] & 0x01) or (len(p) > 39 and p[39] & 0x04):
            kp_rumble(p[4], p[3])              # [4] = links/stark, [3] = rechts/schwach
        blocks = {"R": p[11:22], "L": p[22:33]}
        if a.swap:
            blocks = {"R": blocks["L"], "L": blocks["R"]}
        flags = {"R": 0x04, "L": 0x08}
        changed = False
        for side in ("L", "R"):
            if not p[1] & flags[side] or blocks[side] == last_block[side]:
                continue
            last_block[side] = blocks[side]
            t = translate(blocks[side])
            if t is None:
                print(f"{ts()} [ds] {side} unbekannter Modus: {blocks[side].hex(' ')}")
                continue
            cur = state[side]
            now = time.monotonic()
            if (t[0] == "mg" and cur[0] == "mg" and tuple(t[1][:3]) == tuple(cur[1][:3])
                    and now - freq_t[side] < a.freq_hold):
                pending[side] = t                      # nur Frequenz anders: spaeter
                continue
            pending[side] = None
            if t[0] == "mg":
                freq_t[side] = now
            if t == cur:
                continue
            state[side] = t
            changed = True
            print(f"{ts()} [ds] {side} {blocks[side].hex(' ')} -> {t[0]} {[round(x) for x in t[1]]}")
        if changed:
            kp_apply()

    def audio_start():
        """Virtuellen Sink anlegen und mitlesen. Scheitert das, laeuft die Bridge ohne Audio-Haptik weiter."""
        try:
            pa = audio["pa"] = UserPA(a.user)
            before = pa.run("pactl", "get-default-sink")[1]
            audio["module"] = audio_sink_create(pa)
            after = pa.run("pactl", "get-default-sink")[1]
            if after != before:
                print(f"[!] Audio: Standard-Ausgabe hat sich geaendert: {before} -> {after}")
                print(f"    Zurueck mit: pactl set-default-sink {before}")
            rec = audio["rec"] = subprocess.Popen(
                ["parec", "-d", DS_SINK + ".monitor", "--format=s16le", f"--rate={A_RATE}", f"--channels={A_CH}",
                 "--channel-map=front-left,front-right,rear-left,rear-right", "--raw", "--latency-msec=10"],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0, start_new_session=True, **pa.kw)
            audio["fd"] = rec.stdout.fileno()
            os.set_blocking(audio["fd"], False)
            audio["conv"] = AudioConv(a.audio_gain, max(0, min(255, a.audio_min)), max(0, min(255, a.audio_max)),
                                      a.audio_threshold)
            audio["conv"].scale = max(0.0, a.audio_scale)
            audio["last_data"] = time.monotonic()
            audio["on"] = True
            print(f"[+] Audio-Haptik: virtueller DualSense-Sink angelegt (Modul {audio['module']}), "
                  f"gain {a.audio_gain}, min {a.audio_min}, Motor {a.audio_motor}. Steam erst jetzt starten.")
        except (OSError, KeyError, ValueError) as e:
            audio_stop()
            uid_ = a.user or int(os.environ.get("SUDO_UID") or os.environ.get("PKEXEC_UID") or 0)
            if uid_ and not session_ready(uid_):
                audio["wait_uid"] = uid_
                print(f"[+] Audio-Haptik: Sitzung von Nutzer {uid_} noch nicht da, Sink folgt nach dem Anmelden")
            else:
                print(f"[!] Audio-Haptik nicht aktiv: {e}")

    def audio_stop():
        audio["on"] = False
        audio["value"] = 0
        for key in ("rec", "proc"):
            pr = audio.get(key)
            audio[key] = None
            if pr is not None:
                try:
                    pr.terminate()
                    pr.wait(timeout=2)
                except Exception:
                    pass
        audio["fd"] = -1
        if audio["module"] is not None and audio["pa"] is not None:
            audio["pa"].run("pactl", "unload-module", audio["module"])
            audio["module"] = None

    def audio_read():
        try:
            d = os.read(audio["fd"], 65536)
        except BlockingIOError:
            return
        except OSError:
            d = b""
        if d == b"":
            print(f"{ts()} [audio] Aufnahme beendet (PipeWire neu gestartet?), Audio-Haptik aus")
            audio_stop()
            uid_ = a.user or int(os.environ.get("SUDO_UID") or os.environ.get("PKEXEC_UID") or 0)
            if a.service and uid_:                     # im Dienst nach dem naechsten Anmelden wieder anlegen
                audio["wait_uid"] = uid_
                audio["wait_t"] = time.monotonic() + 5.0
            return
        now = time.monotonic()
        audio["last_data"] = now
        buf = audio["buf"] + d
        n = len(buf) // A_BYTES
        if n > 6:                                      # Rueckstand: nur das Neueste zaehlt
            buf = buf[(n - 2) * A_BYTES:]
            n = 2
        conv = audio["conv"]
        for i in range(n):
            v = conv.feed(buf[i * A_BYTES:(i + 1) * A_BYTES], now)
            audio["peak"] = max(audio["peak"], conv.peak)
            audio["peak_s"] = max(audio["peak_s"], conv.peak)
            audio["vmax"] = max(audio["vmax"], v)
        audio["buf"] = buf[n * A_BYTES:]
        audio["value"] = conv.value

    def audio_tick(now):
        conv = audio["conv"]
        if now - audio["last_data"] > 0.1:
            conv.silence(now)
            audio["value"] = conv.value
        if now - audio["show_t"] >= 0.5:
            if audio["vmax"] and not audio["first"]:
                audio["first"] = True
                print(f"{ts()} [audio] erstes Haptik-Signal vom Spiel (Pegel {audio['peak']:.3f})")
            if audio["vmax"] and a.audio_show:
                print(f"{ts()} [audio] Pegel {audio['peak']:.3f} -> Motor {audio['vmax']:3d}")
            audio["show_t"], audio["peak"], audio["vmax"] = now, 0.0, 0
        # Zustand des Sinks alle 5 s abfragen, ohne die Eingabeschleife anzuhalten
        pr = audio["proc"]
        if pr is not None and pr.poll() is not None:
            audio["proc"] = None
            try:
                state = audio["pa"].sink_state(DS_SINK, pr.stdout.read().decode(errors="replace")) or "WEG"
            except Exception:
                state = None
            if state and state != audio["state"]:
                audio["state"] = state
                print(f"{ts()} [audio] Sink {state}" + ("  (das Spiel spielt darauf)" if state == "RUNNING" else ""))
        elif pr is None and (watched() or not a.control) and now - audio["state_t"] >= 5.0:
            audio["state_t"] = now
            try:
                audio["proc"] = subprocess.Popen(["pactl", "list", "short", "sinks"], stdout=subprocess.PIPE,
                                                 stderr=subprocess.DEVNULL, start_new_session=True, **audio["pa"].kw)
            except OSError:
                pass

    def ctl_command(line):
        global VIB_SCALE
        w = line.split()
        if not w:
            return
        try:
            if w[0] == "quit":
                running[0] = False
            elif w[0] == "set" and len(w) == 3 and w[1] == "ai_button":
                if w[2] not in AI_MAPS:
                    raise ValueError("ai_button: touchpad|off")
                AI["map"] = w[2]
                AI["down"] = False
            elif w[0] == "set" and len(w) == 3 and w[1] == "back_button":
                if w[2] not in ("touchpad", "create", "both"):
                    raise ValueError("back_button: touchpad|create|both")
                BACK["map"] = w[2]
            elif w[0] == "set" and len(w) == 3:
                x = max(0.0, min(4.0, float(w[2])))
                if w[1] == "vib_scale":
                    VIB_SCALE = x
                elif w[1] == "rumble_scale":
                    a.rumble_scale = x
                elif w[1] == "min_interval":
                    a.min_interval = max(0.005, min(0.2, x))
                elif w[1] == "audio_scale":
                    a.audio_scale = x
                    if audio["conv"] is not None:
                        audio["conv"].scale = x
                else:
                    raise ValueError("unbekannte Einstellung")
            elif w[:2] == ["profiles", "reload"]:
                prof["mtime"] = None
                profile_tick(time.monotonic(), force=True)
            elif w[0] == "inject" and len(w) == 3:
                block = bytes.fromhex(w[2])
                if len(block) != 11 or w[1] not in ("L", "R"):
                    raise ValueError("inject braucht L|R und 11 Byte")
                rep_ = bytearray(48)
                rep_[0] = 0x02
                if w[1] == "R":
                    rep_[1], rep_[11:22] = 0x04, block
                else:
                    rep_[1], rep_[22:33] = 0x08, block
                on_output(bytes(rep_))
            elif w[0] == "test" and w[1] == "trig" and len(w) >= 5:
                sides = {"L": ["L"], "R": ["R"], "both": ["L", "R"]}[w[2]]
                mode = w[3]
                if mode not in ("damping", "mg", "pistol", "default"):
                    raise ValueError("unbekannter Modus")
                dur = max(0.05, min(10.0, float(w[4])))
                vals = tuple(max(0.0, min(255.0, float(x))) for x in w[5:])
                need = {"damping": 2, "mg": 4, "pistol": 3, "default": 0}[mode]
                if len(vals) != need:
                    raise ValueError(f"{mode} braucht {need} Werte")
                for side in sides:
                    state[side] = (mode, vals)
                    ctl["test_until"][side] = time.monotonic() + dur
                kp_apply()
            elif w[0] == "test" and w[1] == "grip" and len(w) == 5:
                h, f = (max(0, min(255, int(float(x)))) for x in w[2:4])
                a.rumble = "hid"
                rumble["test"] = (h, f, time.monotonic() + max(0.05, min(10.0, float(w[4]))))
            else:
                raise ValueError("unbekannter Befehl")
        except (ValueError, KeyError, IndexError) as e:
            print(f"[!] Befehl nicht verstanden ({e}): {line}")

    def ctl_read():
        try:
            d = os.read(0, 4096)
        except BlockingIOError:
            return
        except OSError:
            d = b""
        if d == b"":                                   # GUI weg: sauber beenden
            running[0] = False
            return
        ctl["buf"] += d
        while b"\n" in ctl["buf"]:
            line, ctl["buf"] = ctl["buf"].split(b"\n", 1)
            ctl_command(line.decode(errors="replace").strip())

    def ctl_input(now):
        """Eingaben und aktuelle Effekte fuer die Live-Anzeige der GUI, hoechstens 30-mal pro Sekunde."""
        if now - ctl["in_check"] < 0.033:
            return
        ctl["in_check"] = now
        snap = json.dumps({
            "in": {"lx": absv[ABS_X], "ly": absv[ABS_Y], "rx": absv[ABS_RX], "ry": absv[ABS_RY],
                   "lt": max(0, min(255, absv[ABS_Z])), "rt": max(0, min(255, absv[ABS_RZ])),
                   "hat": [absv[ABS_HAT0X], absv[ABS_HAT0Y]],
                   "buttons": sorted({n for c, n in BTN_NAMES.items() if keys.get(c)}
                                     | ({"AI"} if AI["down"] else set()))},
            "eff": {side: [state[side][0], [round(float(x), 1) for x in state[side][1]]] for side in ("L", "R")},
            "grip": list(rumble["last"])})
        if snap != ctl["in_last"] or now - ctl["in_sent"] >= 1.0:
            ctl["in_last"], ctl["in_sent"] = snap, now
            print("@input " + snap)

    prof = {"t": -10.0, "mtime": None, "data": None, "name": None, "applied": None}

    def profile_tick(now, force=False):
        """Spielprofil zum laufenden Spiel anwenden. Prueft alle 2 s; die Datei wird nur bei Aenderung gelesen."""
        if not a.profiles or (not force and now - prof["t"] < 2.0):
            return
        prof["t"] = now
        try:
            mtime = os.stat(a.profiles).st_mtime_ns
        except OSError:
            mtime = None
        if mtime != prof["mtime"]:
            prof["mtime"] = mtime
            prof["data"] = load_profiles(a.profiles) if mtime else None
        data = prof["data"]
        if not data:
            return
        name = None
        if data["games"]:
            names = running_programs()
            name = next((g for g in sorted(data["games"]) if g.lower() in names), None)
        values = data["games"][name] if name else data["default"]
        key = (name, json.dumps(values, sort_keys=True))
        if key == prof["applied"]:
            return
        changed = name != prof["name"] or prof["applied"] is None
        prof["applied"], prof["name"] = key, name
        for cmd in profile_commands(values):
            ctl_command(cmd)
        if changed:
            print(f"{ts()} [profil] {name or 'Standard'}")

    def watched():
        """Schaut gerade eine App zu? Nur dann Anzeigedaten aufbereiten und den Sink-Zustand abfragen."""
        return a.stdin_ctl or bool(OUT["clients"])

    def ctl_tick(now):
        for side in ("L", "R"):
            if ctl["test_until"][side] and now >= ctl["test_until"][side]:
                ctl["test_until"][side] = 0.0
                state[side] = ("default", ())
                last_block[side] = None                # das Spiel darf seinen Effekt danach neu setzen
                kp_apply()
        if watched() and now - ctl["status_t"] >= 1.0:
            ctl["status_t"] = now
            print("@status " + json.dumps({
                "audio": audio["on"], "sink": audio["state"], "peak": round(audio["peak_s"], 3),
                "L": state["L"][0], "R": state["R"][0], "grip": list(rumble["last"]),
                "game": now - ctl["game_t"] < 2.0, "packets": kpstat["total"],
                "out_age": round(now - ctl["game_t"], 1) if ctl["game_t"] > 0 else None,
                "min_interval": a.min_interval, "vib_scale": VIB_SCALE, "rumble_scale": a.rumble_scale,
                "audio_scale": a.audio_scale,
                "profile": (prof["name"] or "") if prof["data"] else None}))
            audio["peak_s"] = 0.0

    def profile_selectors():
        """Liest die Selector-Bytes aus dem Profil-Speicher (nur lesen). -> (links, rechts) oder None"""
        res = {}
        for addr, off in ((0x0F, 27), (0x12, 32)):
            try:
                while select.select([kp], [], [], 0)[0]:
                    os.read(kp, 64)
                os.write(kp, pad64(bytes([0x02, 0x52, addr, 0x0C])))
                end = time.monotonic() + 0.4
                while time.monotonic() < end and addr not in res:
                    if select.select([kp], [], [], 0.05)[0]:
                        r = os.read(kp, 64)
                        if r[:4] == bytes([0x02, 0x52, addr, 0x0C]):
                            res[addr] = r[off]
            except OSError:
                return None
        return (res.get(0x0F), res.get(0x12)) if len(res) == 2 else None

    sel = profile_selectors()
    if sel is None:
        print("[?] Profil-Speicher nicht lesbar, Pruefung uebersprungen")
    elif sel != (0, 0):
        print(f"[!] Im Profil-Speicher ist ein Trigger-Modus aktiv (links {sel[0]:02x}, rechts {sel[1]:02x}).")
        print("    Der wirkt dauerhaft und ueberlagert die Live-Effekte.")
        print("    Zuruecksetzen: Bridge stoppen, in der App Profile -> Auf Standard zuruecksetzen.")
    else:
        print("[+] Profil-Speicher: beide Trigger im Standardmodus")

    try:
        uhid_create(uh, rd)
        kpstat["dirty"] = True
        kp_flush(force=True)
        if not a.no_audio:
            if a.rumble != "hid":
                a.rumble = "hid"
                print("[+] Audio-Haptik braucht den direkten Weg 02 16: Vibration laeuft wie mit --rumble hid")
            audio_start()
        if a.stdin_ctl:
            os.set_blocking(0, False)
        srv = None
        if a.service:
            try:
                os.unlink(a.socket)
            except OSError:
                pass
            os.makedirs(os.path.dirname(a.socket), exist_ok=True)
            srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            srv.bind(a.socket)
            if a.user:
                os.chown(a.socket, a.user, -1)
            os.chmod(a.socket, 0o600)
            srv.listen(4)
            srv.setblocking(False)
            print(f"[+] Steuerung ueber {a.socket}")
        print("[+] Virtueller DualSense erstellt. Ctrl-C beendet.\n")
        seq, last_send, dirty = 0, 0.0, True
        while running[0]:
            socks = ([srv] if srv else []) + [c["sock"] for c in OUT["clients"]]
            # ohne offene Trigger- oder Motorbefehle genuegt es, zum naechsten Eingabe-Report aufzuwachen
            busy = kpstat["dirty"] or rumble["last"] != (0, 0) or rumble.get("want", (0, 0)) != rumble["last"]
            wait = 0.004 if busy else max(0.0005, min(0.008, last_send + 0.008 - time.monotonic()))
            rl, _, _ = select.select([uh, ev, kp] + ([audio["fd"]] if audio["on"] else [])
                                      + ([0] if a.stdin_ctl else []) + socks, [], [], wait)
            for fd in rl:
                if srv is not None and fd is srv:
                    try:
                        conn, _addr = srv.accept()
                    except OSError:
                        continue
                    conn.setblocking(False)
                    c = {"sock": conn, "buf": b""}
                    try:                               # bisherige Ausgaben nachliefern, dann live
                        conn.sendall(("@hello " + json.dumps({"version": VERSION, "service": True}) + "\n"
                                      + "".join(OUT["tail"])).encode(errors="replace"))
                        OUT["clients"].append(c)
                    except OSError:
                        conn.close()
                    ctl["in_last"] = ""                # sofort eine Eingabezeile schicken
                    continue
                cl = next((c for c in OUT["clients"] if fd is c["sock"]), None)
                if cl is not None:
                    try:
                        d = cl["sock"].recv(4096)
                    except BlockingIOError:
                        continue
                    except OSError:
                        d = b""
                    if not d:                          # GUI getrennt: Bridge laeuft weiter
                        client_drop(cl)
                        continue
                    cl["buf"] += d
                    if len(cl["buf"]) > 65536:         # keine Zeile ist so lang: Verbindung kaputt
                        client_drop(cl)
                        continue
                    while b"\n" in cl["buf"]:
                        line, cl["buf"] = cl["buf"].split(b"\n", 1)
                        ctl_command(line.decode(errors="replace").strip())
                    continue
                if a.stdin_ctl and fd == 0:
                    ctl_read()
                elif audio["on"] and fd == audio["fd"]:
                    audio_read()
                elif fd == uh:
                    d = os.read(uh, EVENT_SIZE)
                    et = struct.unpack_from("<I", d, 0)[0]
                    if et == UHID_OUTPUT:
                        size = struct.unpack_from("<H", d, 4100)[0]
                        on_output(d[4:4 + min(size, 128)])
                    elif et == UHID_GET_REPORT:
                        rid, rnum = struct.unpack_from("<I", d, 4)[0], d[8]
                        data = pad64(FEATURE_REPORTS.get(rnum, bytes([rnum])))
                        uhid_write(uh, struct.pack("<IIHH", UHID_GET_REPORT_REPLY, rid, 0, len(data)) + data)
                    elif et == UHID_SET_REPORT:
                        rid = struct.unpack_from("<I", d, 4)[0]
                        size = struct.unpack_from("<H", d, 10)[0]
                        if d[9] == 1:                       # Output-Report via SET_REPORT
                            on_output(d[12:12 + min(size, 128)])
                        uhid_write(uh, struct.pack("<IIH", UHID_SET_REPORT_REPLY, rid, 0))
                elif fd == ev:
                    try:
                        d = os.read(ev, 24 * 64)
                    except BlockingIOError:
                        continue
                    lost = False
                    for off in range(0, len(d) - 23, 24):
                        _, _, et, code, val = struct.unpack_from("llHHi", d, off)
                        if et == EV_SYN and code == SYN_DROPPED:
                            lost = True
                        elif et == EV_ABS:
                            absv[code] = val
                            dirty = True
                        elif et == EV_KEY:
                            keys[code] = val
                            dirty = True
                    if lost:
                        sync_pad(ev)
                        dirty = True
                elif fd == kp:
                    try:
                        if ai_from_packet(os.read(kp, 64)):     # sonst nur Quittungen
                            dirty = True
                    except BlockingIOError:
                        pass
            now = time.monotonic()
            if a.show_sticks and now - kpstat.get("stickt", 0.0) >= 1.0:
                kpstat["stickt"] = now
                print(f"{ts()} [sticks] links x={absv[ABS_X]:6d} y={absv[ABS_Y]:6d}   "
                      f"rechts x={absv[ABS_RX]:6d} y={absv[ABS_RY]:6d}   LT={absv[ABS_Z]} RT={absv[ABS_RZ]}")
            for side in ("L", "R"):
                if pending[side] and now - freq_t[side] >= a.freq_hold:
                    if state[side][0] == "mg" and pending[side] != state[side]:
                        state[side] = pending[side]
                        freq_t[side] = now
                        kpstat["dirty"] = True
                    pending[side] = None
            kp_flush()
            if audio["on"]:
                audio_tick(now)
            elif audio.get("wait_uid") and now >= audio.get("wait_t", 0.0):
                audio["wait_t"] = now + 5.0
                if session_ready(audio["wait_uid"]):
                    audio["wait_uid"] = None
                    time.sleep(1.0)                    # PipeWire kurz fertig starten lassen
                    audio_start()
            profile_tick(now)
            if a.control:
                ctl_tick(now)
                if watched():
                    ctl_input(now)
            kp_rumble_flush()
            if now - kpstat["report"] >= 5.0:
                if kpstat["writes"]:
                    print(f"{ts()} [kp70] {kpstat['writes']} Pakete in 5 s geschrieben, "
                          f"{kpstat['skipped']} Zwischenstaende zusammengefasst")
                kpstat["writes"] = kpstat["skipped"] = 0
                kpstat["report"] = now
            if dirty or now - last_send >= 0.008:
                rep = ds_input_report(seq)
                uhid_write(uh, struct.pack("<IH", UHID_INPUT2, len(rep)) + rep)
                seq += 1
                last_send, dirty = now, False
    except OSError as e:
        print(f"[!] Geraet weg oder Fehler: {e}")
    finally:
        # Erst aufraeumen, dann melden: nichts hier darf an einer Ausgabe scheitern.
        if a.service:
            try:
                os.unlink(a.socket)
            except OSError:
                pass
        state["L"] = state["R"] = ("default", ())
        had_audio = audio["module"] is not None
        try:
            audio_stop()
        except Exception:
            pass
        try:
            kp_rumble(0, 0)
            rumble["t"] = 0.0
            kp_rumble_flush()
            time.sleep(0.03)                           # Kernel sendet die 0/0 im naechsten Takt
            if a.rumble == "hid":
                os.write(kp, pad64(bytes([0x02, 0x16, 0x00, 0x00])))
            kpstat["dirty"] = True
            kp_flush(force=True)
        except Exception:
            pass
        try:
            uhid_write(uh, struct.pack("<I", UHID_DESTROY))
        except Exception:
            pass
        restored = []
        for n, old in hidden:
            try:
                os.chmod(n, old)
                restored.append(f"{n} ({old:o})")
            except OSError:
                pass                                   # Knoten existiert nicht mehr
        for fd in (ev, kp, uh):
            try:
                os.close(fd)
            except Exception:
                pass
        print(f"\n[+] In dieser Sitzung an den KP70B gesendet: {kpstat['total']} Pakete")
        print("[+] Aufgeraeumt: Trigger aus, DualSense entfernt" + (", virtueller Sink entfernt" if had_audio else "")
              + ", Rechte wiederhergestellt: " + ", ".join(restored))


if __name__ == "__main__":
    main()
