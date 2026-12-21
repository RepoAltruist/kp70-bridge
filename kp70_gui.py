#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""
KP70 Bridge - Bedienoberflaeche (Qt / PySide6).

Zeigt die erkannten Beitong-KP70B-Controller, startet und stoppt die Bridge
(kp70_bridge.py, muss im selben Ordner liegen; fuer den Autostart auch kp70_setup.py), zeigt Eingaben und
Trigger-Effekte live, stellt die Staerken ein und bietet Tests und Fehlersuche.

Start (als normaler Nutzer, NICHT mit sudo):
    python3 kp70_gui.py

Die Bridge braucht Root-Rechte. Die Oberflaeche startet sie ueber pkexec, dabei fragt das
System einmal nach dem Passwort. Wird das Fenster geschlossen, beendet sich die Bridge und
raeumt auf (Trigger aus, virtueller DualSense und Audio-Sink entfernt).

Benoetigt: Paket pyside6 (Arch/CachyOS: sudo pacman -S pyside6).
Es wird nichts installiert und nichts am System veraendert; gespeichert werden nur die
Einstellungen der Oberflaeche in ~/.config/kp70/bridge-gui.conf, Spielprofile in ~/.config/kp70/profiles.json
(die liest auch die Bridge).

Inoffizielles Projekt, nicht mit Beitong oder Sony verbunden. Lizenz: GPL-3.0 oder neuer (GPL-3.0-or-later).
"""
import array
import collections
import fcntl
import json
import math
import os
import re
import select
import shutil
import struct
import sys
import tempfile
import threading
import time
from pathlib import Path

try:
    from PySide6.QtCore import (QEasingCurve, QLocale, QPointF, QProcess, QRectF, QSettings, QSize, Qt, QTimer,
                                QVariantAnimation, Signal)
    from PySide6.QtGui import (QColor, QFont, QIcon, QLinearGradient, QPainter, QPainterPath,
                               QPalette, QPen, QPixmap, QRadialGradient)
    from PySide6.QtWidgets import (QApplication, QButtonGroup, QComboBox, QDialog, QFrame, QGridLayout, QHBoxLayout,
                                   QLabel, QListWidget, QMenu, QMessageBox, QPlainTextEdit, QPushButton, QRadioButton,
                                   QScrollArea, QSizePolicy, QSlider, QStackedWidget, QStyledItemDelegate,
                                   QSystemTrayIcon, QToolButton, QVBoxLayout, QWidget)
    from PySide6.QtNetwork import QLocalServer, QLocalSocket
except ImportError:
    sys.exit("PySide6 fehlt. Arch/CachyOS: sudo pacman -S pyside6")
try:                                                   # Ansichten des Controllers, SVG-Dateien in assets
    from kp70_pad_view import SideArt, load_view
except ImportError:                                    # Datei oder Paket qt6-svg fehlt: Hinweis statt Grafik
    SideArt = load_view = None

VERSION = "0.1.0"
BRIDGE = Path(__file__).resolve().parent / "kp70_bridge.py"
APP_ICON = "input-gaming"                        # Controller-Symbol aus dem Symbolthema des Systems
DESKTOP_FILE = Path.home() / ".local" / "share" / "applications" / "kp70-bridge.desktop"
SETUP = Path(__file__).resolve().parent / "kp70_setup.py"
SERVICE = "kp70-bridge.service"
PYTHON = "/usr/bin/python3"
APPIMAGE = os.environ.get("APPIMAGE")              # gesetzt, wenn die App aus einer AppImage laeuft
ROOT_DIR = []                                      # Ordner mit Kopien fuer root, nur aus einer AppImage
PIDS = {"515f": "Kabel", "5160": "Funk-Dongle"}
MODE_NAMES = {"default": "aus", "damping": "Widerstand", "mg": "Vibration", "pistol": "Druckpunkt"}
SINK_NAMES = {"RUNNING": "aktiv, das Spiel sendet Haptik", "IDLE": "bereit", "SUSPENDED": "bereit",
              "WEG": "nicht vorhanden", None: "wird geprüft"}

# ---------------------------------------------------------------- Sprache
LANG = "de"
EN = {
    # Grundbegriffe
    "Kabel": "Cable", "Funk-Dongle": "Wireless dongle", "aus": "off", "Aus": "Off", "bereit": "ready",
    "gestoppt": "stopped", "läuft": "running", "keine": "none", "links": "left", "rechts": "right", "Links": "Left",
    "Rechts": "Right", "Beide": "Both", "Widerstand": "Resistance", "Vibration": "Vibration",
    "Druckpunkt": "Pressure point",
    "aktiv, das Spiel sendet Haptik": "active, the game is sending haptics",
    "nicht vorhanden": "not present", "wird geprüft": "checking", "kein Effekt": "no effect",
    "Standard (kein Effekt)": "Default (no effect)", "unbekannter Modus": "unknown mode",
    "Startposition": "Start position", "Kraft": "Strength", "Weg bis zum Durchbruch": "Travel to breakthrough",
    "Vor-Widerstand": "Pre-resistance", "Frequenz": "Frequency",
    "Kein Effekt, der Trigger bewegt sich frei.": "No effect, the trigger moves freely.",
    "Der Trigger wird ab der Startposition schwerer.": "The trigger gets heavier from the start position on.",
    "Widerstand ab der Startposition, der nach dem eingestellten Weg durchbricht.":
        "Resistance from the start position that breaks through after the set travel.",
    "Der Trigger vibriert ab der Startposition.": "The trigger vibrates from the start position on.",
    "links {l} · rechts {r}": "left {l} · right {r}",
    # Navigation
    "Übersicht": "Home", "Start": "Start", "Mein Controller": "My controller",
    "Adaptive Trigger": "Adaptive triggers", "Profile": "Profiles", "Beleuchtung": "Lighting",
    "Fehlersuche": "Troubleshooting", "Protokoll": "Log", "Einstellungen": "Settings",
    "Seitenleiste ein- oder ausklappen": "Collapse or expand the sidebar",
    "Helles oder dunkles Design": "Light or dark theme", "Dunkles Design": "Dark theme",
    "Helles Design": "Light theme", "Trigger": "Triggers", "Tasten": "Buttons", "Sticks": "Sticks",
    # Startseite
    "In Arbeit": "Work in progress", "Live-Ansicht": "Live view",
    "Sticks und Tasten werden angezeigt, sobald die Bridge läuft (ohne Bridge fehlt das Leserecht auf das "
    "Eingabegerät).":
        "Sticks and buttons are shown once the bridge is running (without the bridge there is no read access to the "
        "input device).",
    "Spiel": "Game", "Signale vom Spiel": "Signals from the game", "Audio-Haptik": "Audio haptics",
    "Griff-Motoren": "Grip motors",
    "Griff-Motoren und Audio-Haptik.": "Grip motors and audio haptics.",
    "Gerade": "Right now",
    # Mein Controller
    "Abfragerate": "Polling rate",
    "Rücktasten M1 bis M6 erkennen": "Detect back buttons M1 to M6",
    "Totzonen (Sticks, Trigger)": "Dead zones (sticks, triggers)",
    "Was Linux über den gewählten Controller weiß.": "What Linux knows about the selected controller.",
    "Geräteinformationen": "Device information", "Name": "Name", "Hersteller": "Manufacturer",
    "Verbindung": "Connection", "VID:PID": "VID:PID", "Firmware-Version (USB)": "Firmware version (USB)",
    "Modus": "Mode", "Steuerkanal": "Control channel", "Eingabegerät": "Input device", "USB": "USB",
    "Seriennummer": "Serial number", "Akku": "Battery", "Griff-Vibration": "Grip vibration",
    "Audio-Haptik (über die Bridge)": "Audio haptics (via the bridge)",
    "Trigger-Modi dauerhaft": "Permanent trigger modes", "RGB-Beleuchtung": "RGB lighting",
    "Akkustand": "Battery level", "Gyro": "Gyro", "Firmware-Update": "Firmware update",
    "Firmware-Updates sind bewusst nicht vorgesehen, dafür bleibt Beitongs eigene App zuständig.":
        "Firmware updates are deliberately not included; use Beitong's own app for that.",
    "{speed} Mbit/s, Bus {bus} Gerät {dev}": "{speed} Mbit/s, bus {bus} device {dev}",
    "anderer Modus (nicht XInput)": "other mode (not XInput)", "wird noch nicht ausgelesen": "not read yet",
    "Funktionen": "Features",
    "Wie oft der Controller neue Werte schickt. Gemessen an den Zeitstempeln des Kernels, während sich ein Stick "
    "bewegt. Nur ohne laufende Bridge.":
        "How often the controller sends new values. Measured from kernel timestamps while a stick moves. Only while "
        "the bridge is stopped.",
    # Adaptive Trigger
    "Live": "Live", "Linker Trigger": "Left trigger", "Rechter Trigger": "Right trigger",
    "Effekt testen": "Test effect", "Seite": "Side", "Dauer": "Duration", "Testen": "Test",
    "Aufladen (Vorführung)": "Charge-up (demo)", "Trigger-Vibration": "Trigger vibration",
    "Trigger-Takt": "Trigger interval",
    "Die Tests gehen über den virtuellen DualSense (Seite Fehlersuche).":
        "Tests go through the virtual DualSense (Troubleshooting page).",
    "Die Tests gehen direkt an den Controller.": "Tests go directly to the controller.",
    "Der Controller hat eine eigene Totzone; die ersten Prozent des Wegs meldet er noch als 0.":
        "The controller has its own dead zone; it reports the first few percent of travel as 0.",
    "Adaptive Trigger: wie Effekte aus Spielen ankommen, Effekte ausprobieren und Modi dauerhaft im Controller "
    "speichern.":
        "Adaptive triggers: how effects from games arrive, try effects and store modes permanently in the "
        "controller.",
    "Im Controller speichern": "Store in the controller",
    "Trigger-Vibration = Stärke, mit der Vibrationseffekte aus Spielen ankommen. Trigger-Takt = kürzester Abstand "
    "zwischen zwei Trigger-Befehlen; kleiner folgt dem Spiel genauer, sendet aber mehr Befehle.":
        "Trigger vibration = strength of vibration effects from games. Trigger interval = shortest gap between two "
        "trigger commands; smaller follows the game more closely but sends more commands.",
    # Vibration
    "Griff-Vibration: Motorwerte, die das Spiel sendet. Audio-Haptik: Spiele, die ihre Haptik als Ton an den "
    "DualSense schicken (z. B. Final Fantasy XVI); die Bridge macht daraus Stöße der Griff-Motoren.":
        "Grip vibration: motor values the game sends. Audio haptics: games that send their haptics as audio to the "
        "DualSense (e.g. Final Fantasy XVI); the bridge turns it into pulses of the grip motors.",
    "Griff schwer": "Grip heavy", "Griff fein": "Grip fine",
    "Drei kurze Stöße auf den virtuellen Audio-Sink. Nur bei laufender Bridge.":
        "Three short pulses on the virtual audio sink. Only while the bridge is running.",
    "Schwer = großer Motor links, fein = kleiner Motor rechts.":
        "Heavy = large motor on the left, fine = small motor on the right.",
    # Tasten und Sticks
    "Bei laufender Bridge sind M1 bis M6 nicht von A, B, X, Y, L3 und R3 zu unterscheiden, und PROFILE fehlt. Für "
    "den ganzen Check die Bridge stoppen.":
        "While the bridge is running, M1 to M6 cannot be told apart from A, B, X, Y, L3 and R3, and PROFILE is "
        "missing. Stop the bridge for the full check.",
    "Die AI-Taste wird erst mit laufender Bridge angezeigt (ohne Bridge fehlt das Leserecht auf den Steuerkanal). "
    "Abhilfe: unter Übersicht → Automatisch starten auf \"Einrichtung aktualisieren\" klicken.":
        "The AI button only shows while the bridge is running (without it there is no read access to the control "
        "channel). Fix: click \"Update the setup\" under Home → Start automatically.",
    "Jede Taste einmal drücken, LT und RT ganz durch.": "Press every button once, LT and RT all the way.",
    "Losgelassen sollte der Stick nahe 0 % stehen, sonst driftet er. Ein Punkt ist ein einzelner Messwert, die "
    "Skala reicht von -32767 bis 32767. Die Lupe zeigt die Messwerte der letzten 1,5 Sekunden vergrößert, der "
    "Rahmen im Kreis zeigt, wo. Änderungen unter 8 Punkten filtert der Linux-Treiber heraus.":
        "Released, the stick should rest near 0 %, otherwise it drifts. One point is a single reading on a scale "
        "from -32767 to 32767. The magnifier enlarges the readings of the last 1.5 seconds; the frame in the circle "
        "shows where. The Linux driver filters out changes below 8 points.",
    "Stick bewegen zum Messen": "Move a stick to measure", "Tasten-Check": "Button check",
    "{n} von {total} Tasten geprüft": "{n} of {total} buttons checked",
    "Schultern": "Shoulders", "Mitte": "Center", "Steuerkreuz": "D-pad",
    "Alle Tasten prüfen und festlegen, was AI- und BACK-Taste im Spiel tun.":
        "Check every button and choose what the AI and BACK buttons do in games.",
    "Drift, Rauschen und Rundheit der Sticks prüfen.": "Check the sticks for drift, noise and roundness.",
    "Was der virtuelle DualSense meldet. Viele Spiele legen die Karte auf den Touchpad-Klick (z. B. Final Fantasy "
    "XVI). Die PS-Taste liegt auf FN.":
        "What the virtual DualSense reports. Many games put the map on the touchpad click (e.g. Final Fantasy XVI). "
        "The PS button is on FN.",
    "Alle Haken entfernen und neu prüfen": "Clear all ticks and check again",
    "Zurücksetzen": "Reset",
    # Profile
    "Trigger-Modi dauerhaft im Controller speichern. Sie gelten dann immer, auch ohne Bridge und in Spielen ohne "
    "DualSense-Unterstützung.":
        "Store trigger modes permanently in the controller. They then always apply, even without the bridge and in "
        "games without DualSense support.",
    "Auslesen": "Read", "Noch nicht ausgelesen.": "Not read yet.", "Neu einstellen": "New setting",
    "Dauerhaft speichern": "Save permanently", "Auf Standard zurücksetzen": "Reset to default",
    "Letzte Sicherung zurückschreiben": "Restore last backup",
    "Vor jedem Schreiben wird der bisherige Zustand ausgelesen und unter ~/.config/kp70/profile-backups gesichert. "
    "Rückweg: \"Letzte Sicherung zurückschreiben\" oder \"Auf Standard zurücksetzen\" (sendet genau das, was "
    "Beitongs App bei \"Default\" sendet).":
        "Before every write the previous state is read and backed up to ~/.config/kp70/profile-backups. To undo: "
        "\"Restore last backup\" or \"Reset to default\" (sends exactly what Beitong's app sends for \"Default\").",
    "Wichtig: Ein gespeicherter Modus überlagert die Effekte der Bridge. Zum Spielen mit der Bridge beide Trigger "
    "auf Standard lassen. Geprüft sind Druckpunkt und Vibration, Widerstand im Speicher noch nicht.":
        "Important: a stored mode overrides the bridge's effects. To play with the bridge, leave both triggers on "
        "default. Pressure point and vibration are verified, resistance in memory is not yet.",
    "Zum Lesen und Schreiben des Speichers die Bridge stoppen.": "Stop the bridge to read or write the memory.",
    "Lese den Speicher … (beim ersten Mal Passwort bestätigen)":
        "Reading memory … (confirm the password the first time)",
    "Kein Controller im XInput-Modus gefunden.": "No controller in XInput mode found.",
    "Bisher:": "Before:", "Neu:": "New:",
    "Der bisherige Zustand wird vorher gesichert. Rückweg: \"Letzte Sicherung zurückschreiben\" oder \"Auf Standard "
    "zurücksetzen\".\n\nJetzt dauerhaft speichern?":
        "The previous state is backed up first. To undo: \"Restore last backup\" or \"Reset to default\".\n\nSave "
        "permanently now?",
    "Schreibe …": "Writing …",
    "Beide Trigger im Speicher auf Standard setzen (genau die Befehle, die Beitongs App bei \"Default\" sendet)? "
    "Der bisherige Zustand wird vorher gesichert.":
        "Set both triggers in memory to default (exactly the commands Beitong's app sends for \"Default\")? The "
        "previous state is backed up first.",
    "Sicherung nicht lesbar: {p}": "Backup not readable: {p}",
    "Die Sicherung enthält einen unbekannten Modus und wird nicht geschrieben.":
        "The backup contains an unknown mode and will not be written.",
    "Sicherung vom {t} zurückschreiben?": "Restore the backup from {t}?",
    "Speicher nicht vollständig lesbar.": "Memory not fully readable.",
    "Sicherung gespeichert: {p}": "Backup saved: {p}", "Sicherung fehlgeschlagen: {e}": "Backup failed: {e}",
    "Gespeichert und zur Kontrolle neu ausgelesen.": "Saved and read back to verify.",
    "Geschrieben, aber der Speicher meldet etwas anderes. Bitte Protokoll ansehen.":
        "Written, but the memory reports something else. Please check the log.",
    "Ausgelesen um {t}.": "Read at {t}.",
    "Gilt, solange {name} läuft.": "Applies while {name} is running.",
    "Gilt, wenn kein Spiel mit eigenem Profil läuft.": "Applies when no game with its own profile is running.",
    "Laufendes Spiel hinzufügen": "Add running game",
    "Legt ein Profil für {name} an.": "Creates a profile for {name}.",
    "Profil entfernen": "Remove profile",
    "Profil für {name} entfernen? Danach gilt dort wieder Standard.":
        "Remove the profile for {name}? Default applies there again afterwards.",
    "Standard": "Default",
    "Starte zuerst das Spiel, dann erscheint es hier.": "Start the game first, then it appears here.",
    "Werte von Standard übernehmen": "Copy values from Default", "gilt gerade": "active now",
    "Eingestellt wird auf den Seiten Trigger, Vibration und Tasten. Dort gilt immer das Profil, das oben rechts "
    "gewählt ist. Änderungen wirken sofort, auch im laufenden Spiel.":
        "Settings are made on the Triggers, Vibration and Buttons pages. They always apply to the profile selected "
        "at the top right. Changes take effect immediately, even in a running game.",
    "Im Spiel": "In games", "Profil {name}": "profile {name}",
    "Jedes Spiel kann eigene Einstellungen haben. Läuft ein Spiel mit eigenem Profil, gilt dieses, sonst Standard. "
    "Die Bridge erkennt das Spiel selbst, auch ohne offene App.":
        "Every game can have its own settings. If a game with its own profile is running, that profile applies, "
        "otherwise Default. The bridge detects the game itself, even without the app open.",
    "Profil, das du auf den Seiten Trigger, Vibration und Tasten bearbeitest":
        "Profile you edit on the Triggers, Vibration and Buttons pages",
    "Trigger-Vibration {a} % · Trigger-Takt {b} ms · Griff-Vibration {c} % · Audio-Haptik {d} %\nAI-Taste: {e} · "
    "BACK-Taste: {f}":
        "Trigger vibration {a} % · trigger interval {b} ms · grip vibration {c} % · audio haptics {d} %\nAI button: "
        "{e} · BACK button: {f}",
    "Profile pro Spiel": "Profiles per game", "Profil": "Profile",
    # WIP-Seiten
    "RGB-Licht des KP70B.": "RGB light of the KP70B.",
    "Der KP70B hat eine RGB-Beleuchtung. Die Befehle dafür sind noch nicht entschlüsselt. Geplant ist, sie unter "
    "Windows bei Beitongs App mitzuschneiden.":
        "The KP70B has RGB lighting. Its commands are not decoded yet. The plan is to capture them from Beitong's "
        "app on Windows.",
    "Farbe und Helligkeit": "Color and brightness",
    "Effekte (Atmen, Farbwechsel)": "Effects (breathing, color cycle)",
    "Licht aus": "Light off", "Tasten umbelegen": "Remap buttons",
    "Stick-Totzonen sind im Controller gespeichert. Die Befehle dafür sind noch nicht entschlüsselt.":
        "Stick dead zones are stored in the controller. The commands for them are not decoded yet.",
    "Tasten im Controller umbelegen geht bisher nur mit Beitongs App. Die Befehle dafür sind noch nicht "
    "entschlüsselt.":
        "Remapping buttons in the controller only works with Beitong's app so far. The commands for it are not "
        "decoded yet.",
    "Stick-Totzonen auslesen und einstellen": "Read and set stick dead zones",
    "Ansprechkurve": "Response curve",
    "Rücktasten M1 bis M6 belegen": "Assign back buttons M1 to M6",
    "Trigger-Totzone einstellen": "Set trigger dead zone",
    # Fehlersuche, Protokoll
    "Testbefehle senden an": "Send test commands to", "den Controller direkt": "the controller directly",
    "den virtuellen DualSense (wie ein Spiel, nur bei laufender Bridge)":
        "the virtual DualSense (like a game, only while the bridge is running)",
    "Aufgezeichnete Spielszenen": "Recorded game scenes",
    "Solange die Bridge läuft, wird jede Folge von Trigger-Effekten aus dem Spiel mitgeschrieben. Einfach spielen, "
    "danach hier die Szene auswählen und mit denselben Zeitabständen noch einmal abspielen.":
        "While the bridge is running, every sequence of trigger effects from the game is recorded. Just play, then "
        "pick the scene here and replay it with the same timing.",
    "Ausgewählte Szene abspielen": "Replay selected scene",
    "Ausgaben der Bridge seit dem letzten Start.": "Bridge output since the last start.",
    "{n} Befehle": "{n} commands", "nur Aus-Befehle": "only off commands",
    "Gilt für die Knöpfe unter Testen. Klappt ein Effekt direkt, aber nicht über den virtuellen DualSense, liegt "
    "der Fehler in der Bridge. Klappt beides, liegt es am Spiel.":
        "Applies to the Test buttons. If an effect works directly but not through the virtual DualSense, the fault "
        "is in the bridge. If both work, it is the game.",
    "Wenn ein Effekt im Spiel nicht ankommt.": "When an effect does not arrive in the game.",
    "Wird angezeigt, solange die Bridge läuft.": "Shown while the bridge is running.",
    "Zustand der Bridge": "Bridge status",
    # Einstellungen
    "Sprache": "Language",
    "Wird beim nächsten Start der App übernommen.": "Applied the next time the app starts.",
    "Darstellung": "Appearance", "BACK-Taste": "BACK button", "AI-Taste (Mitte)": "AI button (center)",
    "Touchpad-Klick": "Touchpad click", "Create-Taste": "Create button",
    "Touchpad-Klick und Create": "Touchpad click and Create", "nichts": "nothing",
    "Rundheit: Den Stick langsam einmal am Rand im Kreis führen. Die Fläche zeigt, wie weit er in jede Richtung "
    "kommt. Gibt der Controller rund aus, liegt sie auf dem Kreis, gibt er eckig aus, ragt sie in den Diagonalen "
    "hinaus.":
        "Roundness: slowly move the stick once around the edge. The area shows how far it reaches in each "
        "direction. With round output it lies on the circle, with square output it sticks out at the diagonals.",
    "Rundheit: Stick einmal am Rand kreisen": "Roundness: circle the stick along the edge",
    "Abweichung vom Kreis": "Deviation from circle", "Lupe": "Magnifier", "Abstand zur Mitte": "Distance from center",
    "Streuung": "Spread", "Stick-Test": "Stick test", "Linker Stick": "Left stick", "Rechter Stick": "Right stick",
    ",": ".", "Front": "Front", "Vorne": "Front", "Hinten": "Back", "Seiten": "Sides", "Rückseite": "Back",
    "Zwischen 2D und 3D umschalten": "Switch between 2D and 3D",
    "Vorderseite ein- oder ausblenden": "Show or hide the front",
    "Rückseite ein- oder ausblenden": "Show or hide the back",
    "Seitenansichten mit LT und RT ein- oder ausblenden": "Show or hide the side views with LT and RT",
    "Controller-Grafik nicht verfügbar. Benötigt werden das Paket qt6-svg sowie kp70_pad_view.py und der Ordner "
    "assets neben der App.":
        "Controller graphic not available. It needs the package qt6-svg as well as kp70_pad_view.py and the folder "
        "assets next to the app.",
    "Rot": "Red", "Blau": "Blue", "Grün": "Green", "Weiß": "White", "Standardwerte": "Defaults",
    "Macht den Beitong KP70B unter Linux zu einem DualSense: adaptive Trigger, Vibration und Audio-Haptik in "
    "Spielen, die den DualSense unterstützen.":
        "Turns the Beitong KP70B into a DualSense on Linux: adaptive triggers, vibration and audio haptics in games "
        "that support the DualSense.",
    "Inoffizielles Projekt, nicht mit Beitong oder Sony verbunden. DualSense ist eine Marke von Sony Interactive "
    "Entertainment.":
        "Unofficial project, not affiliated with Beitong or Sony. DualSense is a trademark of Sony Interactive "
        "Entertainment.",
    "Lizenz: GPL-3.0 oder neuer": "License: GPL-3.0 or later", "App": "App",
    "Beitong KP70B als DualSense unter Linux": "Beitong KP70B as a DualSense on Linux",
    "Der Schalter unten in der Seitenleiste wechselt direkt zwischen hell und dunkel. Die Akzentfarbe gilt im Stil "
    "Schlicht. Gedrückte Tasten leuchten in der Live-Ansicht in dieser Farbe.":
        "The switch at the bottom of the sidebar flips directly between light and dark. The accent color applies to "
        "the Simple style. Pressed buttons light up in this color in the live view.",
    "Farbschema": "Color scheme", "Wie das System": "Same as system", "Hell": "Light", "Dunkel": "Dark",
    "Im Anwendungsmenü anzeigen": "Show in the application menu",
    "Legt {path} an. Damit erscheint die App mit eigenem Symbol im Startmenü und in der Fensterleiste.":
        "Creates {path}. The app then appears with its own icon in the application menu and the title bar.",
    "Schlicht (GNOME)": "Simple (GNOME)", "Violett": "Violet", "Türkis": "Teal", "Gelb": "Yellow", "Orange": "Orange",
    "Rosa": "Pink", "Lila": "Purple", "Schiefer": "Slate", "Akzentfarbe": "Accent color", "Stil": "Style",
    "Gedrückte Tasten": "Pressed buttons",
    # Systembereich und erster Start
    "Beim Schließen im Hintergrund weiterlaufen": "Keep running in the background when closed",
    "Das Fenster verschwindet, die Bridge läuft weiter. Öffnen und Beenden über das Symbol im Systembereich.":
        "The window disappears, the bridge keeps running. Open and quit via the icon in the system tray.",
    "Kein Systembereich gefunden. Die App wird beim Schließen beendet.":
        "No system tray found. The app quits when closed.",
    "Läuft im Hintergrund weiter. Öffnen und Beenden über das Symbol im Systembereich.":
        "Still running in the background. Open and quit via the icon in the system tray.",
    "Fenster öffnen": "Open window", "Beenden": "Quit", "Fertig": "Done",
    "Läuft als Dienst. Die App kann geschlossen werden, die Bridge läuft weiter.":
        "Running as a service. You can close the app, the bridge keeps running.",
    "Beim Schließen bleibt die App im Systembereich, die Bridge läuft weiter.":
        "When closed, the app stays in the system tray and the bridge keeps running.",
    "Die Bridge läuft, solange diese App offen ist.": "The bridge runs as long as this app is open.",
    "Willkommen bei KP70 Bridge": "Welcome to KP70 Bridge",
    "Zwei Fragen vorab. Beides lässt sich später unter Einstellungen → App ändern.":
        "Two quick questions first. You can change both later under Settings → App.",
    "Die App erscheint mit eigenem Symbol in der Suche und lässt sich an die Leiste anheften.":
        "The app shows up with its own icon in search and can be pinned to the taskbar.",
    # Kopfzeile, Status, Meldungen
    "Kein Controller gefunden": "No controller found", "keines erkannt": "none detected",
    "Controller einschalten bzw. Kabel oder Dongle anstecken. Die Liste aktualisiert sich von selbst.":
        "Switch on the controller or plug in the cable or dongle. The list updates by itself.",
    "Bereit": "Ready", "Stopp": "Stop",
    "{name} liegt nicht im Ordner {folder}.": "{name} is not in the folder {folder}.",
    "Bitte als normaler Nutzer starten, nicht mit sudo.": "Please start as a normal user, not with sudo.",
    "startet, bitte Passwort bestätigen": "starting, please confirm the password",
    "wird beendet": "stopping", "noch keine": "none yet", "gerade aktiv": "active right now",
    "zuletzt vor {n} s": "last {n} s ago", "zuletzt vor {n} min": "last {n} min ago",
    "schwer {h}  ·  fein {f}": "heavy {h}  ·  fine {f}",
    "Start abgebrochen: Passwortabfrage nicht bestätigt.": "Start cancelled: password prompt not confirmed.",
    "Bridge beendet mit Code {code}.": "Bridge exited with code {code}.",
    "pkexec konnte nicht gestartet werden (Paket polkit installiert?).":
        "pkexec could not be started (is the polkit package installed?).",
    "Virtueller DualSense nicht gefunden.": "Virtual DualSense not found.",
    "Kein Schreibzugriff auf {node} ({err}). Der Test über den virtuellen DualSense braucht Zugriff wie ein Spiel.":
        "No write access to {node} ({err}). The test through the virtual DualSense needs access like a game.",
    "pacat konnte nicht gestartet werden (Paket libpulse installiert?).":
        "pacat could not be started (is the libpulse package installed?).",
    "nur ohne laufende Bridge": "only while the bridge is stopped",
    "Fehlgeschlagen: {error}": "Failed: {error}",
    # Autostart
    "Der Controller startet immer im richtigen Modus.": "The controller always starts in the right mode.",
    "Die Bridge startet von selbst, sobald der Controller da ist, auch ohne diese App.":
        "The bridge starts by itself as soon as the controller appears, even without this app.",
    "Spiele sehen dann immer einen DualSense. Die App verbindet sich mit der laufenden Bridge; Start und Stopp oben "
    "gehen ohne Passwort. Bei Spielen mit Audio-Haptik muss Steam nach der Bridge starten, also nach dem "
    "Einschalten des Controllers.":
        "Games then always see a DualSense. The app connects to the running bridge; Start and Stop at the top work "
        "without a password. For games with audio haptics, Steam has to start after the bridge, that is after the "
        "controller is switched on.",
    "Automatisch starten": "Start automatically", "XInput-Modus halten": "Keep XInput mode",
    "Als DualSense starten": "Start as DualSense",
    "Der KP70B bleibt beim Einschalten im XInput-Modus und springt nicht mehr in einen anderen Modus. Es läuft "
    "nichts im Hintergrund: eine udev-Regel stellt beim Anstecken einmal die Abfrage, die Windows auch stellt.":
        "The KP70B stays in XInput mode when switched on and no longer jumps to another mode. Nothing runs in the "
        "background: a udev rule sends the same request Windows sends, once, when the controller is plugged in.",
    "Einrichtung aktualisieren": "Update the setup",
    "Gefunden, aber nicht im XInput-Modus. Die Bridge braucht den XInput-Modus (Übersicht → Automatisch starten → "
    "XInput-Modus halten).":
        "Found, but not in XInput mode. The bridge needs XInput mode (Home → Start automatically → Keep XInput "
        "mode).",
    "{name} fehlt im Ordner der App, Einrichtung nicht möglich.":
        "{name} is missing from the app folder, setup is not possible.",
    "Eingerichtet für Nutzer {user}. Dienst: {state}.": "Set up for user {user}. Service: {state}.",
    "wartet auf den Controller": "waiting for the controller",
    "Fehler (siehe journalctl -u kp70-bridge)": "error (see journalctl -u kp70-bridge)",
    "startet": "starting", "startet …": "starting …", "läuft im Hintergrund": "running in the background",
    "Bitte zuerst die Bridge oben stoppen.": "Please stop the bridge at the top first.",
    "Angelegt werden:": "Will be created:",
    "Angelegt bzw. aktualisiert werden:": "Will be created or updated:",
    "Gelöscht werden (auch der Bridge-Dienst, er braucht den XInput-Modus):":
        "Will be deleted (including the bridge service, it needs XInput mode):",
    "Der Dienst wird gestoppt, gelöscht werden:": "The service is stopped; will be deleted:",
    "Hinter jeder Datei steht ihr Ist-Zustand.": "Each file is followed by its current state.",
    "Rückweg: den Schalter wieder umlegen oder \"sudo python3 kp70_setup.py uninstall all\".":
        "To undo: flip the switch back or run \"sudo python3 kp70_setup.py uninstall all\".",
    "Fortfahren? (fragt einmal nach dem Passwort)": "Continue? (asks for the password once)",
    "Abgebrochen: Passwortabfrage nicht bestätigt.": "Cancelled: password prompt not confirmed.",
    "Fehlgeschlagen, siehe Protokoll.": "Failed, see the log.", "Fehler, siehe Protokoll": "Error, see the log",
    "fehlgeschlagen": "failed", "Richte ein …": "Setting up …", "fehlt": "missing", "aktuell": "up to date",
    "eigene": "ours, other version", "fremd": "foreign, will be replaced", "andere Version": "other version",
    "vorhanden": "present",
    "Ohne App geht das Entfernen auch mit \"sudo python3 kp70_setup.py uninstall all\".":
        "Without the app you can remove it with \"sudo python3 kp70_setup.py uninstall all\".",
    "Vorher zeigt ein Fenster, was angelegt wird. Ausschalten entfernt alles wieder.":
        "A window shows beforehand what will be created. Switching off removes everything again.",
}


def T(text):
    """Text in der eingestellten Sprache (Deutsch ist die Grundlage, EN die Uebersetzung)."""
    return EN.get(text, text) if LANG == "en" else text



# ---------------------------------------------------------------- Farben
# (r, g, b, a) mit a = 0..255. Zwei Stile: "adwaita" (schlicht wie GNOME-Apps) und "violet" (kraeftiger, mit Farbverlauf)
STYLES = {
    "adwaita": {
        "dark": {
            "text": (238, 238, 240, 255), "muted": (158, 158, 166, 255),
            "accent": (53, 132, 228, 255), "accent2": (53, 132, 228, 255), "on_accent": (255, 255, 255, 255),
            "card": (255, 255, 255, 15), "card_hover": (255, 255, 255, 26), "border": (255, 255, 255, 18),
            "side": (255, 255, 255, 9), "input": (255, 255, 255, 14), "press": (255, 255, 255, 30),
            "popup": (54, 54, 58, 255), "success": (51, 209, 122, 255), "danger": (255, 123, 99, 255),
            "bg": [(34, 34, 38, 255), (34, 34, 38, 255), (34, 34, 38, 255)],
            "glow": [(0, 0, 0, 0), (0, 0, 0, 0), (0, 0, 0, 0)],
            "track": (0, 0, 0, 70), "nav_mark": (0, 0, 0, 0),
        },
        "light": {
            "text": (32, 32, 36, 255), "muted": (108, 108, 116, 255),
            "accent": (53, 132, 228, 255), "accent2": (53, 132, 228, 255), "on_accent": (255, 255, 255, 255),
            "card": (255, 255, 255, 255), "card_hover": (240, 240, 243, 255), "border": (0, 0, 6, 24),
            "side": (234, 234, 237, 255), "input": (255, 255, 255, 255), "press": (0, 0, 6, 22),
            "popup": (255, 255, 255, 255), "success": (38, 162, 105, 255), "danger": (192, 28, 40, 255),
            "bg": [(246, 246, 248, 255), (246, 246, 248, 255), (246, 246, 248, 255)],
            "glow": [(0, 0, 0, 0), (0, 0, 0, 0), (0, 0, 0, 0)],
            "track": (0, 0, 6, 18), "nav_mark": (0, 0, 0, 0),
        },
    },
    "violet": {
        "dark": {
            "text": (241, 236, 247, 255), "muted": (167, 156, 184, 255),
            "accent": (229, 142, 242, 255), "accent2": (157, 107, 255, 255), "on_accent": (26, 15, 34, 255),
            "card": (255, 255, 255, 14), "card_hover": (255, 255, 255, 24), "border": (255, 255, 255, 26),
            "side": (255, 255, 255, 7), "input": (0, 0, 0, 70), "press": (255, 255, 255, 34),
            "popup": (36, 26, 46, 255), "success": (61, 220, 132, 255), "danger": (255, 107, 129, 255),
            "bg": [(15, 11, 22, 255), (27, 17, 38, 255), (43, 20, 48, 255)],
            "glow": [(122, 63, 176, 95), (196, 70, 156, 70), (70, 90, 200, 50)],
            "track": (0, 0, 0, 80), "nav_mark": (229, 142, 242, 255),
        },
        "light": {
            "text": (36, 27, 48, 255), "muted": (109, 99, 128, 255),
            "accent": (176, 79, 214, 255), "accent2": (106, 77, 232, 255), "on_accent": (255, 255, 255, 255),
            "card": (255, 255, 255, 185), "card_hover": (255, 255, 255, 240), "border": (70, 40, 100, 38),
            "side": (255, 255, 255, 110), "input": (255, 255, 255, 210), "press": (70, 40, 100, 32),
            "popup": (255, 255, 255, 255), "success": (24, 160, 90, 255), "danger": (214, 58, 82, 255),
            "bg": [(246, 241, 251, 255), (237, 230, 248, 255), (248, 236, 245, 255)],
            "glow": [(190, 140, 255, 80), (255, 150, 210, 70), (140, 190, 255, 60)],
            "track": (70, 40, 100, 28), "nav_mark": (176, 79, 214, 255),
        },
    },
}
STYLE_NAMES = (("adwaita", "Schlicht (GNOME)"), ("violet", "Violett"))
# Akzentfarben von GNOME 47, gelten im Stil "adwaita"
ACCENTS = (("blue", "Blau", (53, 132, 228)), ("teal", "Türkis", (33, 144, 164)), ("green", "Grün", (58, 148, 74)),
           ("yellow", "Gelb", (200, 136, 0)), ("orange", "Orange", (237, 91, 0)), ("red", "Rot", (230, 45, 66)),
           ("pink", "Rosa", (213, 97, 153)), ("purple", "Lila", (145, 65, 172)), ("slate", "Schiefer", (111, 131, 150)))
THEMES = STYLES["adwaita"]                             # Startfarben der Widgets, bis apply_theme sie setzt


def theme_colors(style, mode, accent):
    """Farben fuer Stil, hell/dunkel und Akzentfarbe"""
    c = dict(STYLES.get(style, STYLES["adwaita"])[mode if mode in ("dark", "light") else "dark"])
    if style != "violet":
        rgb = next((v for key, _name, v in ACCENTS if key == accent), ACCENTS[0][2])
        c["accent"] = c["accent2"] = (*rgb, 255)
    return c


def qc(t, alpha=None):
    c = QColor(t[0], t[1], t[2], t[3] if alpha is None else alpha)
    return c


def css(t, alpha=None):
    return f"rgba({t[0]}, {t[1]}, {t[2]}, {t[3] if alpha is None else alpha})"


QSS = """
QWidget {{ color: {text}; font-size: 10pt; }}
QWidget#page, QStackedWidget, QScrollArea, QWidget#qt_scrollarea_viewport {{ background: transparent; border: none; }}
QFrame#sidebar {{ background: {side}; border: none; border-right: 1px solid {border}; }}
QFrame#sep {{ background: {border}; border: none; }}
QFrame#card {{ background: {card}; border: 1px solid {border}; border-radius: 14px; }}
QFrame#tile {{ background: {card}; border: 1px solid {border}; border-radius: 12px; }}
QFrame#tile[clickable="true"]:hover {{ background: {card_hover}; border: 1px solid {accent_soft}; }}
QLabel {{ background: transparent; border: none; }}
QLabel#title {{ font-size: 20pt; font-weight: 700; }}
QFrame#pill {{ background: {card}; border: 1px solid {border}; border-radius: 19px; }}
QPushButton#start {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {accent}, stop:1 {accent2});
                     color: {on_accent}; font-weight: 700; padding: 0 18px; border: none; border-radius: 19px; }}
QPushButton#start:disabled {{ background: {press}; color: {muted}; }}
QPushButton#stop {{ background: transparent; color: {danger}; font-weight: 700; padding: 0 18px;
                    border: 1px solid {danger}; border-radius: 19px; }}
QPushButton#stop:hover {{ background: {danger_soft}; }}
QComboBox#device {{ background: transparent; border: none; padding: 6px 4px; font-weight: 600; }}
QFrame#chip {{ background: {card}; border: 1px solid {border}; border-radius: 12px; }}
QLabel#chiptitle {{ color: {muted}; font-size: 8.5pt; }}
QLabel#section {{ color: {muted}; font-size: 8.5pt; font-weight: 700; padding-top: 6px; }}
QLabel#cardtitle {{ font-size: 11.5pt; font-weight: 600; }}
QLabel#muted {{ color: {muted}; }}
QLabel#value {{ font-weight: 600; }}
QLabel#brand {{ font-size: 13pt; font-weight: 700; }}
QLabel#ok {{ color: {success}; font-weight: 700; }}
QLabel#wip {{ color: {on_accent}; background: {accent}; border-radius: 8px; padding: 2px 10px; font-weight: 700; }}
QPushButton {{ padding: 8px 16px; border-radius: 9px; border: 1px solid {border}; background: {card}; color: {text}; }}
QPushButton:hover {{ background: {card_hover}; border: 1px solid {accent_soft}; }}
QPushButton:pressed {{ background: {press}; }}
QPushButton:disabled {{ color: {muted}; background: transparent; border: 1px solid {border}; }}
QPushButton#primary {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {accent}, stop:1 {accent2});
                       color: {on_accent}; font-weight: 700; padding: 10px 28px; border: none; }}
QPushButton#primary:disabled {{ background: {press}; color: {muted}; }}
QPushButton#danger {{ background: transparent; color: {danger}; font-weight: 700; padding: 10px 28px;
                      border: 1px solid {danger}; }}
QPushButton#danger:hover {{ background: {danger_soft}; }}
QPushButton:flat {{ border: none; background: transparent; color: {accent}; padding: 2px 0; }}
QToolButton#nav {{ border: none; border-left: 3px solid transparent; border-radius: 8px; padding: 9px 10px;
                   color: {muted}; background: transparent; text-align: left; }}
QToolButton#nav:hover {{ background: {card}; color: {text}; }}
QToolButton#nav:checked {{ background: {card_hover}; color: {text}; font-weight: 600; border-left: 3px solid {nav_mark}; }}
QToolButton#menu {{ border: none; background: transparent; padding: 6px; border-radius: 8px; }}
QToolButton#menu:hover {{ background: {card}; }}
QComboBox {{ background: {input}; border: 1px solid {border}; border-radius: 9px; padding: 7px 12px;
             combobox-popup: 0; }}
QComboBox::drop-down {{ border: none; width: 30px; }}
QComboBox::down-arrow {{ image: url("{arrow}"); width: 14px; height: 14px; }}
QPushButton#seg {{ padding: 7px 14px; border-radius: 16px; }}
QPushButton#seg:checked {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {accent}, stop:1 {accent2});
                           color: {on_accent}; font-weight: 700; border: none; }}
QComboBox:disabled {{ color: {muted}; }}
QFrame#comboPopup {{ background: transparent; border: none; }}
QComboBox QAbstractItemView {{ background: {popup}; border: 1px solid {border}; border-radius: 12px; padding: 5px;
                               outline: none; color: {text}; }}
QComboBox QAbstractItemView::item {{ min-height: 32px; padding: 0 12px; border-radius: 8px; color: {text}; }}
QComboBox QAbstractItemView::item:hover, QComboBox QAbstractItemView::item:selected {{ background: {card_hover};
                                                                                      color: {text}; }}
QPushButton#ghost {{ background: transparent; border: none; color: {accent}; padding: 6px 12px; font-weight: 600; }}
QPushButton#ghost:hover {{ background: {card_hover}; border: none; }}
QPlainTextEdit, QListWidget {{ background: {input}; border: 1px solid {border}; border-radius: 10px; }}
QPlainTextEdit {{ font-family: monospace; font-size: 9pt; }}
QListWidget::item {{ padding: 7px 8px; border-radius: 6px; }}
QListWidget::item:selected {{ background: {card_hover}; color: {text}; }}
QRadioButton {{ spacing: 8px; }}
QRadioButton::indicator {{ width: 14px; height: 14px; border-radius: 9px; border: 2px solid {muted};
                           background: transparent; }}
QRadioButton::indicator:checked {{ border: 2px solid {accent}; background: qradialgradient(cx:0.5, cy:0.5,
    radius:0.5, fx:0.5, fy:0.5, stop:0 {accent}, stop:0.5 {accent}, stop:0.56 transparent); }}
QRadioButton:disabled {{ color: {muted}; }}
QSlider::groove:horizontal {{ height: 4px; background: {press}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {accent2}, stop:1 {accent});
                                border-radius: 2px; }}
QSlider::handle:horizontal {{ width: 12px; height: 12px; margin: -7px 0; border-radius: 9px; background: {accent};
                              border: 3px solid {popup}; }}
QScrollBar:vertical {{ width: 10px; background: transparent; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {press}; border-radius: 4px; min-height: 30px; }}
QScrollBar::handle:vertical:disabled {{ background: transparent; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
QToolTip {{ background: {popup}; color: {text}; border: 1px solid {border}; padding: 6px 8px; }}
"""


def make_qss(c, arrow=""):
    keys = {k: css(v) for k, v in c.items() if isinstance(v, tuple)}
    keys["arrow"] = arrow
    keys["accent_soft"] = css(c["accent"], 130)
    keys["danger_soft"] = css(c["danger"], 40)
    return QSS.format(**keys)


def mix(a, b, t):
    """Farbe zwischen zwei QColor, t = 0..1"""
    t = max(0.0, min(1.0, t))
    return QColor(round(a.red() + (b.red() - a.red()) * t), round(a.green() + (b.green() - a.green()) * t),
                  round(a.blue() + (b.blue() - a.blue()) * t), round(a.alpha() + (b.alpha() - a.alpha()) * t))


# ---------------------------------------------------------------- Symbole
def make_icon(kind, color, size=44):
    """Linien-Symbole, in der Farbe des aktuellen Designs gezeichnet (Koordinaten fuer 44 px)."""
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(size / 44.0, size / 44.0)
    pen = QPen(QColor(color))
    pen.setWidthF(3.0)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    P = QPointF
    if kind == "home":
        p.drawPolyline([P(6, 21), P(22, 7), P(38, 21)])
        p.drawPolyline([P(11, 17), P(11, 37), P(33, 37), P(33, 17)])
        p.drawPolyline([P(18, 37), P(18, 27), P(26, 27), P(26, 37)])
    elif kind == "controller":
        path = QPainterPath()
        path.moveTo(12, 13)
        path.cubicTo(18, 11, 26, 11, 32, 13)
        path.cubicTo(39, 15, 42, 27, 39, 33)
        path.cubicTo(36, 37, 31, 33, 28, 29)
        path.lineTo(16, 29)
        path.cubicTo(13, 33, 8, 37, 5, 33)
        path.cubicTo(2, 27, 5, 15, 12, 13)
        p.drawPath(path)
        p.drawLine(P(13, 18), P(13, 24))
        p.drawLine(P(10, 21), P(16, 21))
        p.drawPoint(P(29, 19))
        p.drawPoint(P(33, 23))
    elif kind == "triggers":
        p.drawPolyline([P(4, 24), P(12, 24), P(16, 12), P(22, 34), P(27, 18), P(30, 24), P(40, 24)])
    elif kind == "vibration":
        p.drawRoundedRect(QRectF(15, 8, 14, 28), 3, 3)
        for x0, s in ((9, -1), (35, 1)):
            p.drawLine(P(x0, 15), P(x0, 29))
            p.drawLine(P(x0 + 5 * s, 18), P(x0 + 5 * s, 26))
    elif kind == "rgb":
        p.drawArc(QRectF(10, 5, 24, 24), -30 * 16, 240 * 16)
        p.drawLine(P(15, 27), P(17, 32))
        p.drawLine(P(29, 27), P(27, 32))
        p.drawLine(P(17, 32), P(27, 32))
        p.drawLine(P(18, 37), P(26, 37))
    elif kind == "mapping":
        for x, y in ((22, 9), (13, 22), (31, 22), (22, 35)):
            p.drawEllipse(P(x, y), 5, 5)
    elif kind == "profiles":
        p.drawPolyline([P(26, 6), P(10, 6), P(10, 38), P(34, 38), P(34, 14), P(26, 6), P(26, 14), P(34, 14)])
        p.drawLine(P(16, 24), P(28, 24))
        p.drawLine(P(16, 31), P(24, 31))
    elif kind == "debug":
        p.drawEllipse(P(19, 19), 11, 11)
        p.drawLine(P(27, 27), P(38, 38))
    elif kind == "log":
        for y in (12, 22, 32):
            p.drawPoint(P(8, y))
            p.drawLine(P(15, y), P(37, y))
    elif kind == "settings":                           # Zahnrad mit acht Zaehnen
        gear = QPainterPath()
        for k in range(32):
            radius, turn = ((12.5, -17), (17, -9), (17, 9), (12.5, 17))[k % 4]
            a = math.radians(k // 4 * 45 + turn)
            point = P(22 + radius * math.cos(a), 22 + radius * math.sin(a))
            gear.lineTo(point) if k else gear.moveTo(point)
        gear.closeSubpath()
        p.drawPath(gear)
        p.drawEllipse(P(22, 22), 5.2, 5.2)
    elif kind == "about":
        p.drawEllipse(P(22, 22), 16, 16)
        p.drawLine(P(22, 20), P(22, 31))
        p.drawPoint(P(22, 14))
    elif kind == "menu":
        for y in (13, 22, 31):
            p.drawLine(P(8, y), P(36, y))
    elif kind == "down":
        p.drawPolyline([P(11, 17), P(22, 28), P(33, 17)])
    elif kind == "chevron":
        p.drawPolyline([P(17, 11), P(28, 22), P(17, 33)])
    elif kind == "check":
        p.drawPolyline([P(9, 23), P(18, 32), P(36, 13)])
    elif kind == "chip":
        p.drawRoundedRect(QRectF(12, 12, 20, 20), 3, 3)
        for v in (17, 22, 27):
            for a, b in (((v, 6), (v, 12)), ((v, 32), (v, 38)), ((6, v), (12, v)), ((32, v), (38, v))):
                p.drawLine(P(*a), P(*b))
    elif kind == "usb":
        p.drawLine(P(22, 6), P(22, 38))
        p.drawPolyline([P(17, 11), P(22, 6), P(27, 11)])
        p.drawPolyline([P(22, 26), P(13, 20), P(13, 15)])
        p.drawPolyline([P(22, 30), P(31, 24), P(31, 19)])
        p.drawEllipse(P(22, 38), 2, 2)
    elif kind == "power":
        p.drawArc(QRectF(9, 10, 26, 26), 120 * 16, 300 * 16)
        p.drawLine(P(22, 6), P(22, 21))
    p.end()
    return QIcon(pm)


def icon_label(kind, color, size=26):
    lab = QLabel()
    lab.setPixmap(make_icon(kind, color, 96).pixmap(QSize(size, size)))
    lab.setFixedSize(size + 4, size + 4)
    lab.setProperty("icon_kind", kind)
    return lab


# ---------------------------------------------------------------- Hell/Dunkel-Schalter
class ThemeSwitch(QWidget):
    """Hell/Dunkel-Schalter: links Sonne mit Wolken, rechts Mond mit Sternen.
    Gezeichnet in einem 64 x 32-Raster und skaliert (kompakt: 46 x 23)."""
    toggled = Signal(bool)

    def __init__(self):
        super().__init__()
        self.on = False
        self.pos = 0.0
        self.hover = False
        self.set_compact(False)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setToolTip(T("Helles oder dunkles Design"))
        self.anim = QVariantAnimation(self)
        self.anim.setDuration(520)
        curve = QEasingCurve(QEasingCurve.Type.OutBack)
        curve.setOvershoot(1.25)
        self.anim.setEasingCurve(curve)
        self.anim.valueChanged.connect(self._set_pos)

    def set_compact(self, compact):
        self.setFixedSize(46, 23) if compact else self.setFixedSize(64, 32)

    def _set_pos(self, v):
        self.pos = float(v)
        self.update()

    def set_on(self, on, animate=True):
        self.on = bool(on)
        self.anim.stop()
        if not animate:
            self.pos = 1.0 if self.on else 0.0
            self.update()
            return
        self.anim.setStartValue(float(self.pos))
        self.anim.setEndValue(1.0 if self.on else 0.0)
        self.anim.start()

    def flip(self):
        self.set_on(not self.on)
        self.toggled.emit(self.on)

    def mouseReleaseEvent(self, event):
        if self.rect().contains(event.position().toPoint()):
            self.flip()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.flip()
        else:
            super().keyPressEvent(event)

    def enterEvent(self, _event):
        self.hover = True
        self.update()

    def leaveEvent(self, _event):
        self.hover = False
        self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.scale(self.width() / 64.0, self.height() / 32.0)
        W, H = 64.0, 32.0
        night = max(0.0, min(1.0, self.pos))
        track = QRectF(0.75, 0.75, W - 1.5, H - 1.5)
        clip = QPainterPath()
        clip.addRoundedRect(track, H / 2, H / 2)
        p.setClipPath(clip)                                # alles bleibt in der Pille
        day = QLinearGradient(0, 0, W, H)
        day.setColorAt(0, QColor("#5ec8ff"))
        day.setColorAt(1, QColor("#ffcf73"))
        p.fillRect(track, day)
        p.setPen(Qt.PenStyle.NoPen)
        cloud = QPainterPath()                             # eine Wolke als eine Flaeche: flacher Boden, drei Bogen
        cloud.setFillRule(Qt.FillRule.WindingFill)
        cloud.addRoundedRect(QRectF(39, 19, 19, 6), 3, 3)
        cloud.addEllipse(QPointF(44.5, 19.5), 4, 4)
        cloud.addEllipse(QPointF(50, 17.5), 5.5, 5.5)
        cloud.addEllipse(QPointF(55, 20.5), 3.5, 3.5)
        p.setBrush(QColor(255, 255, 255, 235))
        p.drawPath(cloud)
        p.setOpacity(night)
        sky = QLinearGradient(0, 0, W, H)
        sky.setColorAt(0, QColor("#141845"))
        sky.setColorAt(1, QColor("#3b2a74"))
        p.fillRect(track, sky)
        p.setBrush(QColor(255, 255, 255))
        for x, y, r in ((8, 8, 0.9), (18, 20, 0.9), (26, 11, 1.3), (14, 25, 0.8), (31, 23, 0.7)):
            p.drawEllipse(QPointF(x, y), r, r)
        p.setOpacity(1.0)
        shade = QLinearGradient(0, 0, 0, H)
        shade.setColorAt(0, QColor(0, 0, 0, 70))
        shade.setColorAt(0.35, QColor(0, 0, 0, 0))
        p.fillRect(track, shade)

        d = 26.0
        x = max(2.0, min(W - d - 2.0, 3 + self.pos * (W - 6 - d)))
        center = QPointF(x + d / 2, H / 2)
        glow_col = mix(QColor(255, 200, 80, 150), QColor(201, 209, 255, 120), night)
        glow = QRadialGradient(center, d * 0.8)
        glow.setColorAt(0.55, glow_col)
        glow.setColorAt(1.0, QColor(glow_col.red(), glow_col.green(), glow_col.blue(), 0))
        p.fillRect(track, glow)                            # Schein nur innerhalb der Pille

        p.save()
        p.translate(center)
        p.rotate(self.pos * 360.0)
        r = d / 2
        sun = QRadialGradient(QPointF(-r * 0.3, -r * 0.3), r * 1.3)
        sun.setColorAt(0, QColor("#fff7c2"))
        sun.setColorAt(0.7, QColor("#ffc23d"))
        sun.setColorAt(1, QColor("#f5a623"))
        p.setOpacity(1.0 - night)
        p.setBrush(sun)
        p.drawEllipse(QPointF(0, 0), r, r)
        moon = QRadialGradient(QPointF(-r * 0.3, -r * 0.3), r * 1.3)
        moon.setColorAt(0, QColor("#ffffff"))
        moon.setColorAt(0.7, QColor("#c9d1ff"))
        moon.setColorAt(1, QColor("#aab4ec"))
        p.setOpacity(night)
        p.setBrush(moon)
        p.drawEllipse(QPointF(0, 0), r, r)
        p.setBrush(QColor(120, 130, 190, 110))
        for cx, cy, cr in ((r * 0.28, -r * 0.2, r * 0.22), (-r * 0.3, r * 0.3, r * 0.16), (r * 0.15, r * 0.45, r * 0.1)):
            p.drawEllipse(QPointF(cx, cy), cr, cr)
        p.restore()
        p.setClipping(False)
        p.setOpacity(1.0)
        pen = QPen(QColor(76, 201, 240, 220) if self.hover or self.hasFocus() else QColor(255, 255, 255, 60))
        pen.setWidthF(1.2)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(track, H / 2, H / 2)
        p.end()


class DepthSwitch(ThemeSwitch):
    """Pille 2D/3D, Bedienung wie ThemeSwitch: links Zeichenpapier mit flachem Quadrat, rechts ein Raum mit
    Fluchtlinien. Das Quadrat rollt hinueber und klappt dabei zu einem Wuerfel auf. Raster 80 x 32."""
    FACES = (((0, 0, 1), (1, 0, 0), (0, 1, 0)), ((0, 0, -1), (-1, 0, 0), (0, 1, 0)), ((1, 0, 0), (0, 0, -1), (0, 1, 0)),
             ((-1, 0, 0), (0, 0, 1), (0, 1, 0)), ((0, -1, 0), (1, 0, 0), (0, 0, 1)), ((0, 1, 0), (1, 0, 0), (0, 0, -1)))

    def __init__(self):
        super().__init__()
        self.setFixedSize(80, 32)
        self.setToolTip(T("Zwischen 2D und 3D umschalten"))
        self.anim.setDuration(620)

    def cube(self, half):
        """Sichtbare Flaechen des Wuerfels -> [(Helligkeit 0..1, vier Ecken)]"""
        yaw, pitch = math.radians(self.pos * 125), math.radians(self.pos * 28)
        cy, sy, cp, sp = math.cos(yaw), math.sin(yaw), math.cos(pitch), math.sin(pitch)

        def turn(v):
            x, z = v[0] * cy + v[2] * sy, v[2] * cy - v[0] * sy
            return x, v[1] * cp + z * sp, z * cp - v[1] * sp
        res = []
        for face in self.FACES:
            n, u, v = (turn(a) for a in face)
            if n[2] > 0.02:
                light = max(0.0, -0.45 * n[0] - 0.75 * n[1] + 0.48 * n[2])
                res.append((light, [tuple(half * (n[i] + a * u[i] + b * v[i]) for i in (0, 1))
                                    for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1))]))
        return res

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        W, H = float(self.width()), float(self.height())
        deep = max(0.0, min(1.0, self.pos))
        track = QRectF(0.75, 0.75, W - 1.5, H - 1.5)
        clip = QPainterPath()
        clip.addRoundedRect(track, H / 2, H / 2)
        p.setClipPath(clip)
        paper = QLinearGradient(0, 0, W, H)                # 2D: Zeichenpapier mit Karos
        paper.setColorAt(0, QColor("#2b7fd4"))
        paper.setColorAt(1, QColor("#54b6ea"))
        p.fillRect(track, paper)
        p.setPen(QPen(QColor(255, 255, 255, 60), 0.7))
        for i in range(1, 14):
            p.drawLine(QPointF(i * 6, 0), QPointF(i * 6, H))
        for i in range(1, 6):
            p.drawLine(QPointF(0, i * 6 - 2), QPointF(W, i * 6 - 2))

        p.setOpacity(deep)                                 # 3D: Himmel, Horizont, Boden mit Fluchtlinien
        space = QLinearGradient(0, 0, 0, H)
        for at, color in ((0.0, "#150f3d"), (0.5, "#5a2a9c"), (0.6, "#ff6fb1"), (0.62, "#2a1458"), (1.0, "#160a38")):
            space.setColorAt(at, QColor(color))
        p.fillRect(track, space)
        p.setPen(QPen(QColor(255, 150, 220, 150), 0.8))
        horizon = H * 0.61
        for i in range(-9, 10):
            p.drawLine(QPointF(W / 2 + i * 4, horizon), QPointF(W / 2 + i * 16, H))
        for y in (2.0, 5.0, 9.5):
            p.drawLine(QPointF(0, horizon + y), QPointF(W, horizon + y))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255))
        for x, y, size in ((12, 7, 0.8), (27, 5, 0.6), (46, 6, 0.8), (71, 6, 0.7)):
            p.drawEllipse(QPointF(x, y), size, size)
        p.setOpacity(1.0)
        shade = QLinearGradient(0, 0, 0, H)
        shade.setColorAt(0, QColor(0, 0, 0, 70))
        shade.setColorAt(0.35, QColor(0, 0, 0, 0))
        p.fillRect(track, shade)

        font = QFont(p.font())
        font.setBold(True)
        font.setPixelSize(14)
        p.setFont(font)
        for text, x, seen in (("3D", 9, deep), ("2D", W - 43, 1.0 - deep)):
            p.setOpacity(seen)
            for dy, color in ((1, QColor(0, 0, 0, 130)), (0, QColor(255, 255, 255))):
                p.setPen(color)
                p.drawText(QRectF(x, dy, 34, H), Qt.AlignmentFlag.AlignCenter, text)
        p.setOpacity(1.0)

        center = QPointF(max(15.0, min(W - 16.0, 17 + self.pos * (W - 35))), H / 2)
        glow = QRadialGradient(center, 21)
        glow.setColorAt(0.3, QColor(255, 140, 220, round(170 * deep)))
        glow.setColorAt(1.0, QColor(255, 140, 220, 0))
        p.fillRect(track, glow)
        p.save()
        p.translate(center)
        p.setPen(QPen(mix(QColor("#1d5fa8"), QColor("#2a1458"), deep), 1.1, Qt.PenStyle.SolidLine,
                      Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        for light, points in self.cube(9.0 - 1.8 * deep):
            face = QPainterPath()
            face.moveTo(*points[0])
            for point in points[1:]:
                face.lineTo(*point)
            face.closeSubpath()
            p.setBrush(mix(QColor(255, 255, 255), mix(QColor("#7a3fe0"), QColor("#ffe3f6"), light * 1.15), deep))
            p.drawPath(face)
        p.restore()
        p.setClipping(False)
        p.setPen(QPen(QColor(76, 201, 240, 220) if self.hover or self.hasFocus() else QColor(255, 255, 255, 60), 1.2))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(track, H / 2, H / 2)
        p.end()


class Toggle(QWidget):
    """Kleiner Ein/Aus-Schalter (Pille mit Kugel). Klick meldet nur den Wunsch (requested); den echten
    Zustand setzt das Fenster mit set_on, wenn die Aenderung geklappt hat."""
    requested = Signal(bool)

    def __init__(self):
        super().__init__()
        self.on = False
        self.pos = 0.0
        self.busy = False
        self.c = THEMES["dark"]
        self.setFixedSize(48, 26)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.anim = QVariantAnimation(self)
        self.anim.setDuration(260)
        self.anim.setEasingCurve(QEasingCurve(QEasingCurve.Type.OutCubic))
        self.anim.valueChanged.connect(self._set_pos)

    def _set_pos(self, v):
        self.pos = float(v)
        self.update()

    def set_colors(self, colors):
        self.c = colors
        self.update()

    def set_on(self, on, animate=True):
        self.on = bool(on)
        self.anim.stop()
        if not animate:
            self.pos = 1.0 if self.on else 0.0
            self.update()
            return
        self.anim.setStartValue(float(self.pos))
        self.anim.setEndValue(1.0 if self.on else 0.0)
        self.anim.start()

    def mouseReleaseEvent(self, event):
        if self.isEnabled() and self.rect().contains(event.position().toPoint()):
            self.requested.emit(not self.on)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.requested.emit(not self.on)
        else:
            super().keyPressEvent(event)

    def paintEvent(self, _event):
        c = self.c
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        W, H = float(self.width()), float(self.height())
        r = QRectF(0.5, 0.5, W - 1, H - 1)
        p.setOpacity(1.0 if self.isEnabled() else 0.45)
        p.setPen(QPen(qc(c["border"]), 1))
        track = qc(c["press"])
        track.setAlpha(max(track.alpha(), 46))            # aus: Schiene auch auf weissen Karten sichtbar
        p.setBrush(track)
        p.drawRoundedRect(r, H / 2, H / 2)
        if self.pos > 0.01:
            g = QLinearGradient(0, 0, W, 0)
            g.setColorAt(0, qc(c["accent2"], round(255 * self.pos)))
            g.setColorAt(1, qc(c["accent"], round(255 * self.pos)))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(g)
            p.drawRoundedRect(r, H / 2, H / 2)
        d = H - 6
        x = 3 + self.pos * (W - 6 - d)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 40))                    # leichter Schatten unter dem Knopf
        p.drawEllipse(QRectF(x, 3.8, d, d))
        p.setBrush(QColor(255, 255, 255))
        p.drawEllipse(QRectF(x, 3, d, d))
        if self.hasFocus():
            p.setPen(QPen(qc(c["accent"]), 1.2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(r, H / 2, H / 2)
        p.end()


class Chip(Toggle):
    """Beschrifteter Schalter der 3D-Ansicht (Vorne, Hinten, Seiten): gefuellt = wird angezeigt."""

    def __init__(self, text, tip):
        super().__init__()
        self.text = text
        self.setFixedSize(82, 32)
        self.setToolTip(tip)

    def paintEvent(self, _event):
        c = self.c
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        W, H = float(self.width()), float(self.height())
        track = QRectF(0.5, 0.5, W - 1, H - 1)
        p.setOpacity(1.0 if self.isEnabled() else 0.35)
        p.setPen(QPen(qc(c["border"]), 1))
        p.setBrush(qc(c["press"]))
        p.drawRoundedRect(track, H / 2, H / 2)
        if self.pos > 0.01:
            g = QLinearGradient(0, 0, W, 0)
            g.setColorAt(0, qc(c["accent2"], round(255 * self.pos)))
            g.setColorAt(1, qc(c["accent"], round(255 * self.pos)))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(g)
            p.drawRoundedRect(track, H / 2, H / 2)
        font = QFont(p.font())
        font.setBold(True)
        p.setFont(font)
        p.setPen(mix(qc(c["muted"]), qc(c["on_accent"]), self.pos))
        p.drawText(QRectF(0, 0, W, H), Qt.AlignmentFlag.AlignCenter, self.text)
        if self.hasFocus():
            p.setPen(QPen(qc(c["accent"]), 1.2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(track, H / 2, H / 2)
        p.end()


def for_root(path):
    """Pfad, unter dem pkexec eine der eigenen Dateien als root starten kann. Aus einer AppImage liegen sie in
    deren FUSE-Laufwerk, und das darf nur der eigene Nutzer lesen, nicht root. Dann gehen Bridge und Setup
    vorher in einen eigenen Ordner, beide zusammen, weil das Setup die Bridge neben sich erwartet."""
    if not APPIMAGE:
        return str(path)
    if not ROOT_DIR:
        ROOT_DIR.append(Path(tempfile.mkdtemp(prefix="kp70-", dir=os.environ.get("XDG_RUNTIME_DIR"))))
    for f in (BRIDGE, SETUP):
        shutil.copyfile(f, ROOT_DIR[0] / f.name)
    return str(ROOT_DIR[0] / path.name)


def setup_status():
    """Zustand der Autostart-Einrichtung (kp70_setup.py status --json, ohne root) oder None."""
    if not SETUP.is_file():
        return None
    try:
        import subprocess
        r = subprocess.run([PYTHON, str(SETUP), "status", "--json"], capture_output=True, text=True, timeout=8)
        return json.loads(r.stdout)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


# ---------------------------------------------------------------- Gamepad
PAD_PARTS = ("front", "back", "sides")                 # was die Live-Ansicht zeigen kann


def parse_parts(text):
    """Gespeicherte Auswahl -> Menge aus PAD_PARTS. Vorne oder Hinten ist immer dabei."""
    parts = {x for x in str(text).split("+") if x in PAD_PARTS}
    return parts if parts & {"front", "back"} else parts | {"front"}


def toggle_part(parts, name):
    """Einen Teil an- oder abwaehlen. Faellt die letzte grosse Ansicht weg, kommt die andere dafuer."""
    parts = set(parts) ^ {name}
    if not parts & {"front", "back"}:
        parts.add("back" if name == "front" else "front")
    return parts


class GamepadView(QWidget):
    """Gamepad mit Live-Eingaben, gezeichnet von kp70_pad_view.py: Sticks, Tasten und Steuerkreuz bewegen sich,
    gedrueckte Tasten leuchten. Um das Gehaeuse leuchtet es, solange die Bridge laeuft."""

    def __init__(self, names):
        super().__init__()
        self.title = ""
        self.place = None                              # (oben, Breite, Hoehe) der Zeichnung, gibt PadPanel vor
        self.level = 0.0
        self.c = THEMES["dark"]
        self.inp = empty_input()
        self.shown = None                              # zuletzt gezeichneter Stand
        self.grip = (0, 0)
        self.glow_color = None                         # None = Akzentfarbe des Designs
        self.view, self.arts = names[0], {}
        for name in names if load_view is not None else ():
            try:
                self.arts[name] = load_view(name)
            except (OSError, RuntimeError) as e:       # SVG fehlt oder passt nicht
                print(f"Ansicht {name} nicht verfuegbar: {e}", file=sys.stderr)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.anim = QVariantAnimation(self)
        self.anim.setDuration(500)
        self.anim.valueChanged.connect(self.set_level)

    def set_level(self, v):
        self.level = float(v)
        self.update()

    def set_active(self, on):
        self.anim.stop()
        self.anim.setStartValue(float(self.level))
        self.anim.setEndValue(1.0 if on else 0.0)
        self.anim.start()

    def set_colors(self, colors):
        self.c = colors
        self.update()

    def set_glow_color(self, color):
        self.glow_color = QColor(color) if color else None
        self.update()

    def set_view(self, view):
        self.view = view
        self.update()

    def set_input(self, inp, grip):
        sticks, buttons = pad_state(inp)
        if self.view == "back":                        # von hinten sind die Sticks nicht zu sehen
            sticks = None
        shown = (sticks, buttons, inp.get("lt", 0), inp.get("rt", 0), tuple(grip))
        if shown != self.shown:
            self.shown = shown
            self.inp = {k: (list(v) if isinstance(v, list) else v) for k, v in inp.items()}
            self.grip = tuple(grip)
            self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        font = QFont(p.font())
        font.setBold(True)
        p.setFont(font)
        p.setPen(qc(self.c["text"]))
        p.drawText(QRectF(0, 0, self.width(), 22), Qt.AlignmentFlag.AlignCenter, self.title)
        top, w, h = self.place or (26, self.width() * 0.96, self.height() - 26)
        p.translate(QPointF(round((self.width() - w) / 2), top))
        art = self.arts.get(self.view)
        if art is not None:
            self.paint_art(p, w, h, art)
        else:
            p.setPen(qc(self.c["muted"]))
            p.drawText(QRectF(0, 0, w, h), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                       T("Controller-Grafik nicht verfügbar. Benötigt werden das Paket qt6-svg sowie "
                         "kp70_pad_view.py und der Ordner assets neben der App."))
        p.end()

    def paint_art(self, p, w, h, art):
        accent = qc(self.c["accent"])
        sticks, buttons = pad_state(self.inp)
        p.save()
        art.paint(p, w, h, self.devicePixelRatioF(), self.glow_color or accent, sticks=sticks,
                  triggers={"left": self.inp.get("lt", 0) / 255.0, "right": self.inp.get("rt", 0) / 255.0},
                  buttons=buttons, glow=self.level, glow_color=accent, grip=self.grip)
        p.restore()


# ---------------------------------------------------------------- Trigger-Anzeige
def effect_text(mode, v):
    if mode == "damping" and len(v) >= 2:
        return T("Widerstand") + " · " + T("Kraft") + f" {round(v[1])} %"
    if mode == "pistol" and len(v) >= 2:
        return T("Druckpunkt") + " · " + T("Kraft") + f" {round(v[1])} %"
    if mode == "mg" and len(v) > 3:
        return T("Vibration") + f" · {round(v[3])} Hz"
    return T("kein Effekt")


class TriggerView(QWidget):
    """Trigger als senkrechter Weg: oben Ruhe, unten ganz gedrueckt. Flaeche = Effekt, Linie = Druck."""

    def __init__(self, label, compact=False):
        super().__init__()
        self.label = label
        self.compact = compact
        self.press = 0
        self.effect = ("default", [])
        self.c = THEMES["dark"]
        if compact:
            self.setFixedWidth(92)
        else:
            self.setMinimumWidth(150)
        self.setMinimumHeight(200)

    def set_colors(self, colors):
        self.c = colors
        self.update()

    def set_data(self, press, effect):
        effect = (effect[0], list(effect[1]))
        if press != self.press or effect != self.effect or effect[0] == "mg":
            self.press, self.effect = press, effect
            self.update()

    def paintEvent(self, _event):
        c = self.c
        w, h = float(self.width()), float(self.height())
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        font = QFont(p.font())
        font.setBold(True)
        p.setFont(font)
        p.setPen(qc(c["text"]))
        p.drawText(QRectF(0, 0, w, 22), Qt.AlignmentFlag.AlignCenter, self.label)
        tw = min(44.0, w - 30.0)
        x0, y0, y1 = (w - tw) / 2, 30.0, h - 54.0
        th = max(10.0, y1 - y0)
        track = QRectF(x0, y0, tw, th)
        p.setPen(QPen(qc(c["border"]), 1))
        p.setBrush(qc(c["track"]))
        p.drawRoundedRect(track, 11, 11)

        def ypos(pct):
            return y0 + max(0.0, min(100.0, pct)) / 100.0 * th

        p.save()
        clip = QPainterPath()
        clip.addRoundedRect(track, 11, 11)
        p.setClipPath(clip)
        mode, v = self.effect
        acc, acc2 = qc(c["accent"]), qc(c["accent2"])

        def zone(top, bottom, strength):
            g = QLinearGradient(0, top, 0, bottom)
            g.setColorAt(0, qc(c["accent"], round(70 + 150 * strength)))
            g.setColorAt(1, qc(c["accent2"], round(50 + 120 * strength)))
            p.fillRect(QRectF(x0, top, tw, bottom - top), g)

        if mode == "damping" and len(v) >= 2:
            zone(ypos(v[0]), y1, min(1.0, v[1] / 100.0))
        elif mode == "pistol" and len(v) >= 3:
            a, b = ypos(v[0]), ypos(v[0] + max(v[2], 4))
            zone(a, b, min(1.0, v[1] / 100.0))
            pen = QPen(acc)
            pen.setWidthF(3)
            p.setPen(pen)
            p.drawLine(QPointF(x0, a), QPointF(x0 + tw, a))
        elif mode == "mg" and len(v) >= 4:
            top = ypos(v[0])
            p.fillRect(QRectF(x0, top, tw, y1 - top), qc(c["accent2"], 40))
            amp = tw * 0.32 * max(0.25, min(1.0, v[1] / 100.0))
            phase = time.monotonic() * 2 * math.pi * min(v[3], 30) * 0.5
            path = QPainterPath()
            yy = top
            path.moveTo(x0 + tw / 2 + amp * math.sin(yy / 4.0 + phase), yy)
            while yy < y1:
                yy += 2
                path.lineTo(x0 + tw / 2 + amp * math.sin(yy / 4.0 + phase), yy)
            pen = QPen(acc)
            pen.setWidthF(2.2)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(path)
        py = ypos(self.press / 255.0 * 100.0)
        p.fillRect(QRectF(x0, y0, tw, py - y0), qc(c["text"], 38))
        p.restore()
        pen = QPen(qc(c["text"]))
        pen.setWidthF(2.5)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        if self.press > 0:
            p.drawLine(QPointF(x0 - 6, py), QPointF(x0 + tw + 6, py))
        _ = acc2
        p.drawText(QRectF(0, y1 + 6, w, 20), Qt.AlignmentFlag.AlignCenter, f"{round(self.press / 2.55)} %")
        font.setBold(False)
        font.setPointSizeF(max(7.0, font.pointSizeF() * 0.85))
        p.setFont(font)
        p.setPen(qc(c["muted"]))
        text = effect_text(mode, v)
        if self.compact and " · " in text:
            text = text.split(" · ")[0]
        p.drawText(QRectF(0, y1 + 28, w, 20), Qt.AlignmentFlag.AlignCenter, text)
        p.end()


def pad_state(inp):
    """Eingaben im Format der Zeichnungen aus kp70_pad_view.py -> (Sticks, gedrueckte Tasten)"""
    names = {"A": "a", "B": "b", "X": "x", "Y": "y", "LB": "lb", "RB": "rb", "BACK": "back", "START": "start",
             "AI": "ai", "GUIDE": "fn", "PROFILE": "profile", "LS": "l3", "RS": "r3",
             "M1": "m1", "M2": "m2", "M3": "m3", "M4": "m4", "M5": "xr", "M6": "xl"}
    pressed = set(inp.get("buttons", []))
    if not inp.get("split"):                           # Werte der Bridge: A und M1 sind dort dasselbe
        pressed |= {TWINS[b] for b in pressed if b in TWINS}
    buttons = {names[b] for b in pressed if b in names}
    hx, hy = (inp.get("hat") or [0, 0])[:2]
    buttons |= {name for name, on in (("up", hy < 0), ("down", hy > 0), ("left", hx < 0), ("right", hx > 0)) if on}
    # auf 1 % gerundet: feiner ist nicht zu sehen, und das Zittern eines ruhenden Sticks loest kein Neuzeichnen aus
    return {side: tuple(round(inp.get(axis, 0) / 32767.0, 2) for axis in axes)
            for side, axes in (("left", ("lx", "ly")), ("right", ("rx", "ry")))}, buttons


class ControllerSide(TriggerView):
    """Linke oder rechte Seite des Controllers in der Uebersicht, vor allem fuer den Weg von LT/RT.
    Fehlt die Zeichnung, erscheint der Balken von TriggerView."""

    def __init__(self, label, side, trigger):
        super().__init__(label, compact=True)
        self.trigger, self.place = trigger, None        # (oben, Breite, Hoehe) der Zeichnung, sonst selbst
        self.state = pad_state(empty_input())
        self.trigger_only = False
        self.glow_color = None
        try:
            self.side_art = SideArt(side) if SideArt is not None else None
        except (OSError, RuntimeError) as e:
            print(f"Seitenansicht nicht verfuegbar: {e}", file=sys.stderr)
            self.side_art = None
        if self.side_art:
            self.setMinimumSize(0, 0)                  # Groesse und Platz gibt PadPanel vor
            self.setMaximumWidth(16777215)

    def set_trigger_only(self, on):
        """2D-Ansicht: nur LT/RT statt der ganzen Seite"""
        self.trigger_only = on
        if self.side_art:
            self.side_art.set_trigger_only(on)
            self.update()

    def set_state(self, state, color):
        if self.trigger_only:                          # nur LT/RT zu sehen: Sticks bewegen nichts im Bild
            state = (pad_state(empty_input())[0], state[1])
        if (state, color) != (self.state, self.glow_color):
            self.state, self.glow_color = state, color
            self.update()

    def paintEvent(self, event):
        if not self.side_art:
            super().paintEvent(event)
            return
        c, w = self.c, float(self.width())
        top, art_w, art_h = self.place or (26, *self.side_art.fit(w, self.height() - 26 - 46))
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        font = QFont(p.font())
        font.setBold(True)
        p.setFont(font)
        p.setPen(qc(c["text"]))
        p.drawText(QRectF(0, 0, w, 22), Qt.AlignmentFlag.AlignCenter, self.label)
        p.save()
        p.translate(QPointF(round((w - art_w) / 2), top))
        self.side_art.paint(p, art_w, self.devicePixelRatioF(), self.glow_color or qc(c["accent"]),
                            self.press / 255.0, *self.state)
        p.restore()
        y = top + art_h + 4
        p.drawText(QRectF(0, y, w, 20), Qt.AlignmentFlag.AlignCenter, f"{self.trigger}  {round(self.press / 2.55)} %")
        font.setBold(False)
        font.setPointSizeF(max(7.0, font.pointSizeF() * 0.85))
        p.setFont(font)
        p.setPen(qc(c["muted"]))
        p.drawText(QRectF(0, y + 20, w, 20), Qt.AlignmentFlag.AlignCenter, effect_text(*self.effect).split(" · ")[0])
        p.end()


def panel_rows(w, parts):
    """Welche Bilder stehen in welcher Zeile? Die Seiten stehen neben der Vorderseite: Jeder Stick liegt dann
    neben demselben Stick im grossen Bild, und beide Seiten schauen zur Mitte."""
    sides = "sides" in parts
    front = [x for x, on in (("left", sides), ("front", "front" in parts), ("right", sides)) if on]
    if not {"front", "back"} <= set(parts):
        return [["left", "back", "right"] if sides and "back" in parts else front or ["back"]]
    return [front, ["back"]] if w < (800 if sides else 500) else [front + ["back"]]


# Breite und Hoehe der Zeichnungen, 1.0 = Hoehe der Rueckseite. Damit sind alle Bilder gleich gross: gleiche Mitte,
# gleiche Hoehe. Die schraeg gesehene Vorderseite ist perspektivisch verkuerzt und dafuer 5 % groesser.
PAD_SIZES = {"3d": (1.514, 0.993), "front": (1.486, 1.016), "back": (1.440, 1.023), "side": (0.648, 1.022),
             "trigger": (0.620, 0.406)}
PAD_TITLE, PAD_FOOT, PAD_GAP = 30, 48, 18              # Zeile fuer die Ueberschrift, fuer LT/RT, Abstand


PAD_CAP = 330                                          # Rueckseite hoechstens so hoch in px, wenn nichts anderes gesagt


def panel_plan(w, parts, flat, cap=PAD_CAP):
    """Anordnung der Live-Ansicht -> (Hoehe, {Bild: ((x, y, Breite, Hoehe), Platz der Zeichnung darin)})

    Die Breite bestimmt die Groesse, hoechstens PAD_CAP: So bleibt im Vollbild Platz fuer den Rest der Seite."""
    rows = panel_rows(w, {"front", "sides"} if flat else parts)
    kinds = {"front": "front" if flat else "3d", "back": "back", "left": "trigger" if flat else "side"}
    kinds["right"] = kinds["left"]
    glow = {"front": 1.04, "back": 1.04}               # seitlich Platz fuer den Schein
    feet = [PAD_FOOT if "left" in row else 10 for row in rows]
    unit = float(cap)
    for row in rows:
        unit = min(unit, (w - PAD_GAP * (len(row) - 1)) / sum(PAD_SIZES[kinds[x]][0] * glow.get(x, 1) for x in row))
    unit = max(unit, 20.0)                             # passt immer in die Breite
    res, y = {}, 0.0
    for row, foot in zip(rows, feet):
        wide = {x: unit * PAD_SIZES[kinds[x]][0] * glow.get(x, 1) for x in row}
        x = (w - sum(wide.values()) - PAD_GAP * (len(row) - 1)) / 2
        for name in row:
            art_w, art_h = (unit * size for size in PAD_SIZES[kinds[name]])
            # alle auf derselben Mittellinie, nur die abgeschnittenen Seiten in 2D oben bei den Triggern
            top = PAD_TITLE + (unit * 0.1 if kinds[name] == "trigger" else (unit - art_h) / 2)
            res[name] = ((round(x), round(y), round(wide[name]), round(PAD_TITLE + unit + foot)),
                         (round(top), art_w, art_h))
            x += wide[name] + PAD_GAP
        y += PAD_TITLE + unit + foot + PAD_GAP
    return round(y - PAD_GAP), res


class PadPanel(QWidget):
    """Live-Ansicht aus bis zu vier Bildern. 3D: Vorne, Hinten, Seiten nach Wahl (set_parts).
    2D: flache Vorderseite mit LT und RT daneben. Die Anordnung berechnet panel_plan."""

    def __init__(self, left, right):
        super().__init__()
        self.parts, self.flat, self.cap = set(PAD_PARTS), False, PAD_CAP
        self.front, self.back = GamepadView(("3d", "front")), GamepadView(("back",))
        self.views = {"front": self.front, "back": self.back, "left": left, "right": right}
        self.front.title, self.back.title = T("Front"), T("Rückseite")
        for view in self.views.values():
            view.setParent(self)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def set_parts(self, parts, flat):
        self.parts, self.flat = set(parts), flat
        self.front.set_view("front" if flat else "3d")
        for side in ("left", "right"):
            self.views[side].set_trigger_only(flat)
        self.arrange()

    def arrange(self):
        height, plan = panel_plan(self.width(), self.parts, self.flat, self.cap)
        if height != self.maximumHeight():
            self.setFixedHeight(height)
        for name, view in self.views.items():
            if name in plan:
                rect, view.place = plan[name]
                view.setGeometry(*rect)
                view.update()
            view.setVisible(name in plan)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.arrange()


def points_text(value, sign=True):
    """Rohwert mit Tausenderabstand: +12 345"""
    return (f"{value:+,d}" if sign and value else f"{value:,d}").replace(",", "\u202f").replace("-", "\u2212")


CHECK_ROWS = (("Tasten", ("a", "b", "x", "y")), ("Schultern", ("lb", "rb", "lt", "rt")),
              ("Mitte", ("back", "start", "ai", "fn")), ("Sticks", ("l3", "r3")),
              ("Steuerkreuz", ("up", "down", "left", "right")),
              ("Hinten", ("m1", "m2", "m3", "m4", "xr", "xl", "profile")))
CHECK_LABELS = {"back": "BACK", "start": "START", "profile": "PROFILE", "xr": "M5", "xl": "M6",
                "up": "\u2191", "down": "\u2193", "left": "\u2190", "right": "\u2192"}    # sonst Name gross
TWIN_KEYS = {"m1", "m2", "m3", "m4", "xl", "xr"}       # ohne Steuerkanal nicht von A, B, X, Y, L3, R3 zu trennen


class ButtonCheck(QWidget):
    """Tasten-Check: jede Taste als Kachel. Sie leuchtet beim Druecken und bleibt danach gruen abgehakt."""
    CHIP_H, GAP, LABEL_W = 34.0, 8.0, 118.0

    def __init__(self):
        super().__init__()
        self.c = THEMES["dark"]
        self.glow_color = None
        self.seen, self.held = set(), set()
        self.keys = {k for _name, keys in CHECK_ROWS for k in keys}
        self.chip_w, self.chip_h = 74.0, self.CHIP_H
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(self.height_for(self.chip_h))

    def height_for(self, chip_h):
        return round(52 + len(CHECK_ROWS) * (chip_h + 10))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        most = max(len(keys) for _name, keys in CHECK_ROWS)
        self.chip_w = max(46.0, min(130.0, (self.width() - self.LABEL_W - self.GAP * (most - 1)) / most))
        self.chip_h = max(self.CHIP_H, min(46.0, self.chip_w * 0.38))
        if self.height_for(self.chip_h) != self.maximumHeight():
            self.setFixedHeight(self.height_for(self.chip_h))

    def set_colors(self, colors):
        self.c = colors
        self.update()

    def reset(self):
        self.seen.clear()
        self.update()

    def set_data(self, buttons, color, split):
        held = (set(buttons) & self.keys) - (set() if split else TWIN_KEYS)
        if held != self.held or color != self.glow_color:
            self.held, self.glow_color = held, color
            self.seen |= held
            self.update()

    def paintEvent(self, _event):
        c = self.c
        color = self.glow_color or qc(c["accent"])
        ok = qc(c["success"])
        w = float(self.width())
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        font = QFont(p.font())
        bold = QFont(font)
        bold.setBold(True)
        done, total = len(self.seen), len(self.keys)
        most = max(len(keys) for _name, keys in CHECK_ROWS)
        chip, chip_h = self.chip_w, self.chip_h
        full = self.LABEL_W + most * chip + (most - 1) * self.GAP
        x0 = max(0.0, (w - full) / 2)                  # Raster mittig
        p.translate(QPointF(x0, 0))
        w = min(w, full)
        p.setFont(bold)
        p.setPen(qc(c["text"]))
        p.drawText(QRectF(0, 0, w, 22), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   T("{n} von {total} Tasten geprüft").format(n=done, total=total))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(qc(c["track"]))
        p.drawRoundedRect(QRectF(0, 28, w, 6), 3, 3)
        if done:
            g = QLinearGradient(0, 0, w, 0)
            g.setColorAt(0, qc(c["accent2"]))
            g.setColorAt(1, ok if done == total else qc(c["accent"]))
            p.setBrush(g)
            p.drawRoundedRect(QRectF(0, 28, w * done / total, 6), 3, 3)
        y = 50.0
        for name, keys in CHECK_ROWS:
            p.setFont(font)
            p.setPen(qc(c["muted"]))
            p.drawText(QRectF(0, y, self.LABEL_W, chip_h), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                       T(name))
            x = self.LABEL_W
            for key in keys:
                box = QRectF(x, y, chip, chip_h)
                if key in self.held:
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(color)
                    ink = QColor(20, 20, 20) if color.lightness() > 170 else QColor(255, 255, 255)
                elif key in self.seen:
                    fill = QColor(ok)
                    fill.setAlpha(45)
                    p.setPen(QPen(ok, 1.4))
                    p.setBrush(fill)
                    ink = qc(c["text"])
                else:
                    p.setPen(QPen(qc(c["border"]), 1.2))
                    p.setBrush(qc(c["track"]))
                    ink = qc(c["muted"])
                p.drawRoundedRect(box, chip_h / 2, chip_h / 2)
                label = CHECK_LABELS.get(key, key.upper())
                if label == "PROFILE" and chip < 80:
                    label = "PROF"
                p.setFont(bold)
                p.setPen(ink)
                p.drawText(box, Qt.AlignmentFlag.AlignCenter, label)
                if key in self.seen and key not in self.held:      # Haken oben rechts
                    mark = QPointF(x + chip - 5, y + 5)
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(ok)
                    p.drawEllipse(mark, 7, 7)
                    pen = QPen(QColor(255, 255, 255), 1.8)
                    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                    p.setPen(pen)
                    p.drawLine(QPointF(mark.x() - 3.2, mark.y() + 0.2), QPointF(mark.x() - 0.9, mark.y() + 2.5))
                    p.drawLine(QPointF(mark.x() - 0.9, mark.y() + 2.5), QPointF(mark.x() + 3.4, mark.y() - 2.4))
                x += chip + self.GAP
            y += chip_h + 10
        p.end()


class SidePair(QWidget):
    """LT und RT als abgeschnittene Seitenansichten nebeneinander. Waechst mit der Breite, je Seite hoechstens 440 px."""

    def __init__(self, left, right):
        super().__init__()
        self.views = (left, right)
        for view in self.views:
            view.setParent(self)
            view.set_trigger_only(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.arrange()

    def arrange(self):
        w = float(self.width())
        each = max(60.0, min(440.0, (w - 40) / 2.5))   # beide Seiten samt Abstand passen immer
        art_h = each * PAD_SIZES["trigger"][1] / PAD_SIZES["trigger"][0]
        height = round(PAD_TITLE + art_h + PAD_FOOT)
        if height != self.maximumHeight():
            self.setFixedHeight(height)
        gap = each * 0.3
        x = (w - 2 * each - gap) / 2
        for view in self.views:
            view.place = (PAD_TITLE, each, art_h)
            view.setGeometry(round(x), 0, round(each), height)
            view.update()
            x += each + gap

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.arrange()


class StickTest(QWidget):
    """Links der Stick als Punkt im Kreis, rechts die Lupe: jeder einzelne Messwert der
    letzten Zeit als Punkt, stark vergroessert. Darunter X und Y in Prozent und als Rohwert (rechts/oben = plus)."""
    FADE = 1.5                                         # Sekunden, bis ein Messpunkt in der Lupe verschwindet
    SECTORS = 48                                       # Richtungen fuer die Rundheit
    SPANS = (100, 250, 500, 1000, 2500)                # Ausschnitt der Lupe: Mitte +- so viel

    def __init__(self, label):
        super().__init__()
        self.label = label
        self.c = THEMES["dark"]
        self.glow_color = None
        self.raw = (0, 0)
        self.points = []                               # (Zeit, x, y) als Rohwerte
        self.reach = [0.0] * self.SECTORS              # je Richtung: weitester Ausschlag (1 = Kreisrand)
        self.rest = 0.0                                # seit wann der Stick in der Mitte ruht
        self.setMinimumWidth(280)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(round(2 * 80 + 132))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        r = max(80.0, min(200.0, (self.width() - 36) / 4))     # Hoehe folgt der Breite
        if round(2 * r + 132) != self.maximumHeight():
            self.setFixedHeight(round(2 * r + 132))

    def set_colors(self, colors):
        self.c = colors
        self.update()

    def set_data(self, x, y, color, points=()):
        """points: alle Messwerte seit dem letzten Aufruf. Mit der Bridge kommt nur der jeweils letzte."""
        now = time.monotonic()
        fresh = list(points) or ([(x, y)] if (x, y) != self.raw else [])
        self.points += [(now, *p) for p in fresh]
        for px, py in fresh:
            self.measure(now, px, py)
        had = bool(self.points)
        self.points = [p for p in self.points if now - p[0] < self.FADE][-1500:]
        changed = (x, y) != self.raw or color != self.glow_color
        self.raw, self.glow_color = (x, y), color
        if had or changed:
            self.update()

    def measure(self, now, x, y):
        """Rundheit: weitesten Ausschlag je Richtung merken. Eine neue Runde beginnt nach 2 s Ruhe in der Mitte."""
        size = math.hypot(x, y) / 32767.0
        if size < 0.25:
            self.rest = self.rest or now
        elif size > 0.6:
            if self.rest and now - self.rest > 2.0:
                self.reach = [0.0] * self.SECTORS
            self.rest = 0.0
            i = int((math.atan2(y, x) + math.pi) / (2 * math.pi) * self.SECTORS) % self.SECTORS
            self.reach[i] = max(self.reach[i], size)

    def roundness(self):
        """-> mittlere Abweichung vom Kreis in Prozent oder None, solange nicht genug Richtungen gemessen sind"""
        seen = [x for x in self.reach if x]
        if len(seen) < self.SECTORS * 0.75:
            return None
        return sum(abs(x - 1.0) for x in seen) / len(seen) * 100

    def lens(self):
        """Ausschnitt der Lupe -> (Mitte x, Mitte y, Spanne). In Ruhe rastet die Mitte ein, damit das Bild steht.
        Bei grossen Bewegungen faehrt die Lupe mit dem Stick mit, sonst waeren keine einzelnen Punkte zu sehen."""
        xs, ys = ([p[i] for p in self.points] + [self.raw[i - 1]] for i in (1, 2))
        mx, my = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
        reach = max(max(xs) - min(xs), max(ys) - min(ys)) / 2
        span = next((s for s in self.SPANS if reach <= s * 0.7), None)
        if span is None:
            return *self.raw, self.SPANS[-1]
        return round(mx / span * 2) * span / 2, round(my / span * 2) * span / 2, span

    def paintEvent(self, _event):
        c = self.c
        color = self.glow_color or qc(c["accent"])
        w, h = float(self.width()), float(self.height())
        now = time.monotonic()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        font = QFont(p.font())
        bold = QFont(font)
        bold.setBold(True)
        gap = 24.0
        r = max(20.0, min((w - gap - 12) / 4, (h - 132) / 2))
        cx, cy = w / 2 - gap / 2 - r, 34 + r
        lx, top = w / 2 + gap / 2, cy - r              # linke obere Ecke der Lupe
        mx, my, span = self.lens()
        p.setFont(bold)
        p.setPen(qc(c["text"]))
        p.drawText(QRectF(cx - r, 0, 2 * r, 22), Qt.AlignmentFlag.AlignCenter, self.label)
        p.drawText(QRectF(lx, 0, 2 * r, 22), Qt.AlignmentFlag.AlignCenter, T("Lupe") + f"  {round(32767 / span)}\u00d7")

        # ganzer Weg
        p.setPen(QPen(qc(c["border"]), 1.2))
        p.setBrush(qc(c["track"]))
        p.drawEllipse(QPointF(cx, cy), r, r)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(QPointF(cx, cy), r / 2, r / 2)
        p.drawLine(QPointF(cx - r, cy), QPointF(cx + r, cy))
        p.drawLine(QPointF(cx, cy - r), QPointF(cx, cy + r))

        def big(x, y):
            return QPointF(cx + max(-1.0, min(1.0, x / 32767.0)) * r, cy + max(-1.0, min(1.0, y / 32767.0)) * r)
        error = self.roundness()
        if error is not None:                          # weitester Ausschlag je Richtung als Flaeche
            shape = QPainterPath()
            for i, size in enumerate(self.reach):
                if size:
                    angle = (i + 0.5) / self.SECTORS * 2 * math.pi - math.pi
                    point = big(size * math.cos(angle) * 32767, size * math.sin(angle) * 32767)
                    shape.lineTo(point) if shape.elementCount() else shape.moveTo(point)
            shape.closeSubpath()
            ink = QColor(color)
            ink.setAlpha(45)
            line = QColor(color)
            line.setAlpha(170)
            p.setPen(QPen(line, 1.4))
            p.setBrush(ink)
            p.drawPath(shape)
        p.setPen(QPen(qc(c["text"]), 2))
        p.setBrush(color)
        p.drawEllipse(big(*self.raw), 7, 7)

        # Lupe. Ein Rahmen im Kreis zeigt, welcher Ausschnitt vergroessert ist (mindestens 10 px, sonst unsichtbar)
        mark = big(mx, my)
        half = max(5.0, span / 32767.0 * r)
        ink = QColor(color)
        ink.setAlpha(110)
        p.setPen(QPen(ink, 1))
        p.drawLine(QPointF(mark.x() + half, mark.y() - half), QPointF(lx + 14, top))
        p.drawLine(QPointF(mark.x() + half, mark.y() + half), QPointF(lx + 14, top + 2 * r))
        ink.setAlpha(220)
        p.setPen(QPen(ink, 1.4))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(QRectF(mark.x() - half, mark.y() - half, 2 * half, 2 * half))
        box = QRectF(lx, top, 2 * r, 2 * r)
        shape = QPainterPath()
        shape.addRoundedRect(box, 14, 14)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(qc(c["track"]))
        p.drawPath(shape)
        p.save()
        p.setClipPath(shape)
        for i in range(-3, 4):                         # Raster: 4 Felder je Richtung, Mitte etwas staerker
            p.setPen(QPen(qc(c["border"]), 1.4 if i == 0 else 0.7))
            at = i * r / 4
            p.drawLine(QPointF(lx + r + at, top), QPointF(lx + r + at, top + 2 * r))
            p.drawLine(QPointF(lx, top + r + at), QPointF(lx + 2 * r, top + r + at))

        def near(x, y):
            return QPointF(lx + r + (x - mx) / span * r, top + r + (y - my) / span * r)
        p.setPen(Qt.PenStyle.NoPen)
        for t, x, y in self.points[-400:]:
            ink = QColor(color)
            ink.setAlpha(round(40 + 190 * max(0.0, 1.0 - (now - t) / self.FADE)))
            p.setBrush(ink)
            p.drawEllipse(near(x, y), 2.6, 2.6)
        p.setPen(QPen(qc(c["text"]), 1.6))
        p.setBrush(color)
        p.drawEllipse(near(*self.raw), 4.5, 4.5)
        p.setFont(font)
        p.setPen(qc(c["muted"]))
        p.drawText(QRectF(lx, top + 2 * r - 22, 2 * r - 10, 20), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                   f"\u00b1{points_text(span, False)}")
        p.restore()
        p.setPen(QPen(qc(c["border"]), 1.2))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(shape)

        # Werte: unter dem Kreis X, unter der Lupe Y
        y = cy + r + 12
        for name, val, x in (("X", self.raw[0], cx - r), ("Y", -self.raw[1], lx)):
            share = round(max(-100.0, min(100.0, val / 327.67)), 1) + 0.0         # + 0.0: kein "-0.0"
            percent = (f"{share:+.1f}" if share else "0.0").replace(".", T(",")).replace("-", "\u2212") + " %"
            p.setFont(bold)
            p.setPen(qc(c["muted"]))
            p.drawText(QRectF(x, y, 2 * r * 0.16, 22), Qt.AlignmentFlag.AlignCenter, name)
            p.setPen(qc(c["text"]))
            p.drawText(QRectF(x + 2 * r * 0.16, y, 2 * r * 0.42, 22), Qt.AlignmentFlag.AlignCenter, points_text(val))
            p.setFont(font)
            p.setPen(qc(c["muted"]))
            p.drawText(QRectF(x + 2 * r * 0.58, y, 2 * r * 0.42, 22), Qt.AlignmentFlag.AlignCenter, percent)
        xs, ys = ([p_[i] for p_ in self.points] + [self.raw[i - 1]] for i in (1, 2))
        for text, x in ((T("Abstand zur Mitte") + " " + points_text(round(math.hypot(*self.raw)), False), cx - r),
                        (T("Streuung") + f" {points_text(max(xs) - min(xs), False)} \u00d7 "
                         f"{points_text(max(ys) - min(ys), False)}", lx)):
            p.drawText(QRectF(x - 10, y + 24, 2 * r + 20, 20), Qt.AlignmentFlag.AlignCenter, text)
        round_text = (T("Rundheit: Stick einmal am Rand kreisen") if error is None else
                      T("Abweichung vom Kreis") + f" {error:.1f} %".replace(".", T(",")))
        p.drawText(QRectF(0, y + 44, w, 20), Qt.AlignmentFlag.AlignCenter, round_text)
        p.end()


# ---------------------------------------------------------------- weitere Bausteine
class StatusBadge(QWidget):
    """Leuchtender Punkt vor dem Controller-Namen, Farbe zeigt den Zustand der Bridge."""

    def __init__(self):
        super().__init__()
        self.color = QColor("#9a9a9a")
        self.icon_color = "#ffffff"
        self.setFixedSize(22, 22)

    def set_color(self, color):
        self.color = QColor(color)
        self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        c = self.color
        glow = QRadialGradient(QPointF(11, 11), 11)
        glow.setColorAt(0.35, QColor(c.red(), c.green(), c.blue(), 110))
        glow.setColorAt(1, QColor(c.red(), c.green(), c.blue(), 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(glow)
        p.drawEllipse(QPointF(11, 11), 11, 11)
        p.setBrush(c)
        p.drawEllipse(QPointF(11, 11), 5, 5)
        p.end()


class ElideLabel(QLabel):
    """Einzeilig: Zu langer Text endet mit ..., der ganze Text steht im Tooltip."""

    def __init__(self, text=""):
        super().__init__(text)
        self.full = text
        self.setMinimumWidth(10)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    def setText(self, text):
        self.full = text
        super().setText(text)
        self.setToolTip(text)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setFont(self.font())
        p.setPen(self.palette().color(QPalette.ColorRole.WindowText))
        p.drawText(self.rect(), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   self.fontMetrics().elidedText(self.full, Qt.TextElideMode.ElideRight, self.width()))
        p.end()


class StatStrip(QWidget):
    """Zeile kleiner Kacheln mit dem Zustand (Spiel, Trigger, Haptik): breit in einer Reihe, sonst in zwei."""

    def __init__(self, items):
        super().__init__()
        self.values, self.chips, self.cols = {}, [], 0
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(10)
        for key, kind, title in items:
            chip = QFrame()
            chip.setObjectName("chip")
            row = QHBoxLayout(chip)
            row.setContentsMargins(12, 9, 12, 9)
            row.setSpacing(10)
            row.addWidget(icon_label(kind, "#ffffff", 18))
            col = QVBoxLayout()
            col.setSpacing(1)
            head = QLabel(T(title))
            head.setObjectName("chiptitle")
            col.addWidget(head)
            value = ElideLabel("-")
            value.setObjectName("value")
            col.addWidget(value)
            row.addLayout(col, 1)
            self.values[key] = value
            self.chips.append(chip)
        self.arrange(1200)

    def arrange(self, width):
        cols = len(self.chips) if width >= 1000 else (len(self.chips) + 1) // 2 if width >= 480 else 2
        if cols == self.cols:
            return
        self.cols = cols
        for chip in self.chips:
            self.grid.removeWidget(chip)
        for i, chip in enumerate(self.chips):
            self.grid.addWidget(chip, i // cols, i % cols)
        for c in range(len(self.chips)):
            self.grid.setColumnStretch(c, 1 if c < cols else 0)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.arrange(self.width())


class Tile(QFrame):
    """Kachel mit Symbol, Titel und Beschreibung; optional anklickbar."""

    def __init__(self, kind, title, text="", on_click=None, chevron=True):
        super().__init__()
        self.setObjectName("tile")
        self.on_click = on_click
        self.setProperty("clickable", "true" if on_click else "false")
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        if on_click:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(12)
        self.icon = icon_label(kind, "#ffffff")
        lay.addWidget(self.icon, 0, Qt.AlignmentFlag.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(2)
        self.title = QLabel(title)
        self.title.setObjectName("value")
        self.title.setWordWrap(True)
        col.addWidget(self.title)
        self.text = muted(text)
        self.text.setVisible(bool(text))
        col.addWidget(self.text)
        lay.addLayout(col, 1)
        self.chev = icon_label("chevron", "#ffffff", 16) if (on_click and chevron) else None
        if self.chev:
            lay.addWidget(self.chev, 0, Qt.AlignmentFlag.AlignVCenter)

    def set_text(self, text):
        self.text.setText(text)
        self.text.setVisible(bool(text))

    def mouseReleaseEvent(self, event):
        if self.on_click and self.rect().contains(event.position().toPoint()):
            self.on_click()


class NiceCombo(QComboBox):
    """Aufklappliste, die so breit wie ihr laengster Eintrag und so hoch wie ihr Inhalt ist.

    Qt rechnet die Hoehe ohne die Abstaende aus dem Stylesheet: Die Liste war dadurch scrollbar und unten blieb
    eine leere Zeile."""

    def showPopup(self):
        view = self.view()
        view.setTextElideMode(Qt.TextElideMode.ElideNone)
        fm = view.fontMetrics()
        icon = self.iconSize().width() + 10 if any(not self.itemIcon(i).isNull() for i in range(self.count())) else 0
        widest = max((fm.horizontalAdvance(self.itemText(i)) for i in range(self.count())), default=0)
        # 2 x 12 Innenabstand Eintrag, 2 x 5 Innenabstand Liste, Rahmen, Reserve fuer Fettschrift/Scrollleiste
        view.setMinimumWidth(max(self.width(), widest + icon + 24 + 10 + 2 + 28))
        fits = self.count() <= self.maxVisibleItems()
        view.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff if fits
                                        else Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        super().showPopup()
        if fits:
            self._fit_popup()
            QTimer.singleShot(0, self._fit_popup)      # nochmal, falls Qt die Groesse nach dem Zeigen setzt

    def _fit_popup(self):
        view = self.view()
        popup = view.window()
        if not popup.isVisible():
            return
        rows = sum(max(view.sizeHintForRow(i), view.visualRect(self.model().index(i, 0)).height())
                   for i in range(self.count()))
        extra = rows - view.viewport().height()       # so viel fehlt (oder ist zu viel) fuer alle Zeilen
        if extra:
            top = popup.y()
            above = top + popup.height() <= self.mapToGlobal(self.rect().topLeft()).y() + 1
            popup.resize(popup.width(), popup.height() + extra)
            if above:                                  # Liste steht ueber dem Kasten: nach oben wachsen
                popup.move(popup.x(), top - extra)
        view.scrollToTop()


def nice_combo(cb):
    """Aufklappliste mit runden Ecken. Fusion malt hinter die Liste sonst eine eckige Menue-Flaeche;
    "combobox-popup: 0" im Stylesheet schaltet die ab, der Rest macht das Fenster rahmenlos und durchsichtig."""
    cb.setItemDelegate(QStyledItemDelegate(cb))        # sonst greifen die Stile fuer die Eintraege nicht
    popup = cb.view().window()
    popup.setObjectName("comboPopup")
    popup.setWindowFlags(popup.windowFlags() | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.NoDropShadowWindowHint)
    popup.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    popup.setAutoFillBackground(False)
    popup.setContentsMargins(0, 0, 0, 0)
    if hasattr(popup, "setFrameShape"):                # der Behaelter ist ein QFrame: eigenen Rahmen weg
        popup.setFrameShape(QFrame.Shape.NoFrame)
    cb.setCursor(Qt.CursorShape.PointingHandCursor)
    return cb


def app_icon():
    """Controller-Symbol des Systems (Breeze, Adwaita, Papirus ...). Fehlt es, das Gamepad-Emoji."""
    icon = QIcon.fromTheme(APP_ICON)
    if not icon.isNull():
        return icon
    icon = QIcon()
    for size in (16, 24, 32, 48, 64, 128):
        pm = QPixmap(size, size)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        font = QFont()
        font.setPixelSize(round(size * 0.8))
        p.setFont(font)
        p.drawText(QRectF(0, 0, size, size), Qt.AlignmentFlag.AlignCenter, "\U0001F3AE")
        p.end()
        icon.addPixmap(pm)
    return icon


def dot_icon(rgb):
    """Farbiger Punkt fuer die Auswahl der Akzentfarbe"""
    pm = QPixmap(32, 32)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(*rgb))
    p.drawEllipse(QPointF(16, 16), 12, 12)
    p.end()
    return QIcon(pm)


def card(title=None, kind=None):
    frame = QFrame()
    frame.setObjectName("card")
    lay = QVBoxLayout(frame)
    lay.setContentsMargins(20, 16, 20, 18)
    lay.setSpacing(12)
    if title:
        row = QHBoxLayout()
        row.setSpacing(10)
        if kind:
            row.addWidget(icon_label(kind, "#ffffff", 22))
        head = QLabel(title)
        head.setObjectName("cardtitle")
        row.addWidget(head, 1)
        lay.addLayout(row)
    return frame, lay


def muted(text):
    lab = QLabel(text)
    lab.setObjectName("muted")
    lab.setWordWrap(True)
    return lab


def switch_line(toggle, title, text, tip=""):
    """Schalter links, daneben fette Zeile und Erklaerung -> (Layout, Erklaerung)"""
    line = QHBoxLayout()
    line.setSpacing(14)
    line.addWidget(toggle, 0, Qt.AlignmentFlag.AlignTop)
    col = QVBoxLayout()
    col.setSpacing(1)
    head = QLabel(title)
    head.setObjectName("value")
    col.addWidget(head)
    note = muted(text)
    col.addWidget(note)
    line.addLayout(col, 1)
    if tip:
        toggle.setToolTip(tip)
        head.setToolTip(tip)
    return line, note


def page(title, subtitle=None):
    """Eine Seite im rechten Bereich: scrollt, wenn das Fenster zu klein ist. -> (Scrollbereich, Layout)"""
    inner = QWidget()
    inner.setObjectName("page")
    lay = QVBoxLayout(inner)
    lay.setContentsMargins(28, 14, 18, 24)            # rechts 10 weniger: dort steht immer die Bildlaufleiste
    lay.setSpacing(16)
    if subtitle:
        lay.addWidget(muted(subtitle))
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setFrameShape(QFrame.Shape.NoFrame)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    # Die senkrechte Leiste ist immer da und nur ohne Inhalt zum Scrollen unsichtbar. Nur bei Bedarf eingeblendet
    # macht sie die Seite schmaler, Texte brechen um, und an der Grenze schaltet sie dauernd an und aus.
    area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
    bar = area.verticalScrollBar()
    bar.setEnabled(False)
    bar.rangeChanged.connect(lambda low, high: bar.setEnabled(high > low))
    area.viewport().setAutoFillBackground(False)
    area.setWidget(inner)
    area.setProperty("page_title", title)              # zeigt die Kopfzeile
    return area, lay


def section(text):
    """Kleine Ueberschrift innerhalb einer Karte"""
    lab = QLabel(text.upper())
    lab.setObjectName("section")
    return lab


def wip_card(text, items=()):
    frame, lay = card()
    row = QHBoxLayout()
    badge = QLabel("WIP")
    badge.setObjectName("wip")
    row.addWidget(badge)
    row.addWidget(QLabel(T("In Arbeit")), 1)
    lay.addLayout(row)
    lay.addWidget(muted(T(text)))
    for it in items:
        lay.addWidget(muted("•  " + T(it)))
    return frame


def usb_attr(usb, name):
    return read(Path(usb) / name) if usb else ""


# ---------------------------------------------------------------- Effekt-Editor
EFFECT_PARAMS = {
    "damping": [("start", "Startposition", 0, 100, 20, "%"), ("force", "Kraft", 1, 100, 70, "%")],
    "pistol": [("start", "Startposition", 0, 100, 30, "%"), ("force", "Widerstand", 1, 100, 80, "%"),
               ("travel", "Weg bis zum Durchbruch", 0, 100, 20, "%")],
    "mg": [("start", "Startposition", 0, 100, 30, "%"), ("force", "Kraft", 1, 100, 70, "%"),
           ("pre", "Vor-Widerstand", 1, 100, 1, "%"), ("hz", "Frequenz", 1, 100, 11, "Hz")],
}
MODE_LABELS = [("default", "Aus"), ("damping", "Widerstand"), ("pistol", "Druckpunkt"), ("mg", "Vibration")]
MODE_HELP = {
    "default": "Kein Effekt, der Trigger bewegt sich frei.",
    "damping": "Der Trigger wird ab der Startposition schwerer.",
    "pistol": "Widerstand ab der Startposition, der nach dem eingestellten Weg durchbricht.",
    "mg": "Der Trigger vibriert ab der Startposition.",
}


class EffectEditor(QWidget):
    """Auswahl eines Trigger-Effekts mit seinen Reglern. Werte in Prozent bzw. Hz, wie der KP70B sie nimmt."""

    def __init__(self, settings, key, mode="pistol"):
        super().__init__()
        self.settings, self.key = settings, key
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        row = QHBoxLayout()
        row.setSpacing(6)
        self.group = QButtonGroup(self)
        self.buttons = {}
        for m, text in MODE_LABELS:
            b = QPushButton(T(text))
            b.setObjectName("seg")
            b.setCheckable(True)
            b.clicked.connect(lambda _c=False, mm=m: self.set_mode(mm))
            self.group.addButton(b)
            self.buttons[m] = b
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        self.help = muted("")
        lay.addWidget(self.help)
        self.stack = QStackedWidget()
        self.sliders = {}
        self.index = {}
        for m, _text in MODE_LABELS:
            w = QWidget()
            w.setObjectName("page")
            grid = QGridLayout(w)
            grid.setContentsMargins(0, 0, 0, 0)
            grid.setHorizontalSpacing(14)
            grid.setVerticalSpacing(10)
            self.sliders[m] = {}
            for i, (pk, text, lo, hi, default, unit) in enumerate(EFFECT_PARAMS.get(m, [])):
                grid.addWidget(QLabel(T(text)), i, 0)
                sl = QSlider(Qt.Orientation.Horizontal)
                sl.setRange(lo, hi)
                sl.setMinimumHeight(24)
                sl.setValue(int(settings.value(f"{key}/{m}/{pk}", default, type=int)))
                lab = QLabel(f"{sl.value()} {unit}")
                lab.setObjectName("value")
                lab.setMinimumWidth(56)
                lab.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                sl.valueChanged.connect(lambda v, la=lab, u=unit, skey=f"{key}/{m}/{pk}": (
                    la.setText(f"{v} {u}"), self.settings.setValue(skey, v)))
                self.sliders[m][pk] = sl
                grid.addWidget(sl, i, 1)
                grid.addWidget(lab, i, 2)
            grid.setColumnMinimumWidth(0, 170)
            grid.setColumnStretch(1, 1)
            self.index[m] = self.stack.addWidget(w)
        lay.addWidget(self.stack)
        self.set_mode(str(settings.value(f"{key}/mode", mode)))

    def set_mode(self, mode):
        if mode not in self.buttons:
            mode = "default"
        self.buttons[mode].setChecked(True)
        self.stack.setCurrentIndex(self.index[mode])
        self.help.setText(T(MODE_HELP[mode]))
        self.settings.setValue(f"{self.key}/mode", mode)

    def mode(self):
        for m, b in self.buttons.items():
            if b.isChecked():
                return m
        return "default"

    def values(self):
        m = self.mode()
        return [self.sliders[m][pk].value() for pk, *_ in EFFECT_PARAMS.get(m, [])]

    def set_effect(self, mode, vals):
        if mode not in self.buttons:
            return
        for (pk, *_rest), v in zip(EFFECT_PARAMS.get(mode, []), vals):
            self.sliders[mode][pk].setValue(int(v))
        self.set_mode(mode)


def ds_zone(pct):
    return max(0, min(9, int(round(pct / 10.0))))


def ds_strength(pct):
    return max(1, min(8, int(round(pct / 100.0 * 8))))


def ds_block(mode, v):
    """Effekt (Werte wie beim KP70B) -> 11-Byte-Triggerblock, wie ein Spiel ihn an den DualSense sendet.
    Der DualSense kennt nur 10 Zonen und 8 Stufen; den Vor-Widerstand der Vibration kennt er nicht."""
    if mode == "damping":
        z0, s = ds_zone(v[0]), ds_strength(v[1])
        mask = sum(1 << i for i in range(z0, 10))
        packed = sum((s - 1) << (3 * i) for i in range(z0, 10))
        return bytes([0x21, mask & 0xFF, mask >> 8]) + packed.to_bytes(4, "little") + bytes(4)
    if mode == "pistol":
        start = max(0, min(8, int(round(v[0] * 9 / 100.0))))
        end = max(start + 1, min(9, start + int(round(v[2] * 9 / 100.0))))
        mask = (1 << start) | (1 << end)
        return bytes([0x25, mask & 0xFF, mask >> 8, ds_strength(v[1]) - 1]) + bytes(7)
    if mode == "mg":
        z0, s = ds_zone(v[0]), ds_strength(v[1])
        mask = sum(1 << i for i in range(z0, 10))
        packed = sum((s - 1) << (3 * i) for i in range(z0, 10))
        return (bytes([0x26, mask & 0xFF, mask >> 8]) + packed.to_bytes(4, "little")
                + bytes([0, 0, max(1, min(255, int(v[3]))), 0]))
    return bytes([0x05] + [0] * 10)


# ---------------------------------------------------------------- System
KEYMAP = {0x130: "A", 0x131: "B", 0x133: "X", 0x134: "Y", 0x136: "LB", 0x137: "RB", 0x13A: "BACK",
          0x13B: "START", 0x13C: "GUIDE", 0x13D: "LS", 0x13E: "RS"}


ABSMAP = {0: "lx", 1: "ly", 3: "rx", 4: "ry", 2: "lt", 5: "rt", 0x10: "hx", 0x11: "hy"}


# Die Tasten hinten und oben senden dasselbe wie eine Taste vorne
TWINS = {"A": "M1", "B": "M2", "X": "M3", "Y": "M4", "RS": "M5", "LS": "M6"}
# Antwort auf die Zustandsabfrage 02 25: (Name, Byte, Bit). Dort steht, welche Taste wirklich gedrueckt ist; mit #
# die Taste vorne. Gemessen: PROFILE, A, AI, M1 bis M6 (M5/M6 = Zusatztasten oben, senden R3 bzw. L3).
HID_BITS = (("PROFILE", 9, 0x08), ("#A", 9, 0x10), ("#B", 9, 0x20), ("#X", 9, 0x40), ("#Y", 9, 0x80),
            ("#LS", 8, 0x40), ("#RS", 8, 0x80), ("M1", 10, 0x01), ("M2", 10, 0x02), ("M3", 10, 0x04), ("M4", 10, 0x08),
            ("M5", 10, 0x10), ("M6", 10, 0x20), ("AI", 10, 0x40))


def empty_input():
    return {"lx": 0, "ly": 0, "rx": 0, "ry": 0, "lt": 0, "rt": 0, "buttons": [], "hat": [0, 0]}


def find_pad_event(usb):
    """Eingabegeraet (evdev) des KP70B mit Sticks, das zum gewaehlten Controller gehoert"""
    for d in sorted(Path("/sys/class/input").glob("event*"), key=lambda q: int(q.name[5:])):
        dev = d / "device"
        if read(dev / "id" / "vendor").lower() != "20bc":
            continue
        caps = read(dev / "capabilities" / "abs").split()
        if not caps or (int(caps[-1], 16) & 0x1B) != 0x1B:
            continue
        if usb and not os.path.realpath(dev).startswith(usb + "/"):
            continue
        return "/dev/input/" + d.name
    return None


class HidPoll(threading.Thread):
    """Fragt ueber den Steuerkanal alle 25 ms den Zustand ab (02 25 00 00, wie Beitongs App; aendert nichts).

    Noetig fuer PROFILE: Die AI-Taste meldet der Controller von selbst, PROFILE nur in der Antwort. Eigener
    Thread, weil das Schreiben kurz blockieren kann. Ruht, solange niemand die Antworten abholt."""
    QUERY = bytes([0x02, 0x25]) + bytes(62)

    def __init__(self, fd):
        super().__init__(daemon=True)
        self.fd, self.done, self.wanted = os.dup(fd), threading.Event(), time.monotonic()

    def run(self):
        try:
            while not self.done.wait(0.025):
                if time.monotonic() - self.wanted < 0.3:
                    os.write(self.fd, self.QUERY)
        except OSError:                                # Controller weg
            pass
        finally:
            os.close(self.fd)


class EvFeed(threading.Thread):
    """Liest das Eingabegeraet in einem eigenen Thread und puffert die Daten fuer poll().

    Der Kernel-Puffer reicht nur fuer wenige Millisekunden. Im 33-ms-Takt der GUI laeuft er bei schnellen
    Bewegungen ueber (SYN_DROPPED)."""

    def __init__(self, fd):
        super().__init__(daemon=True)
        self.fd, self.done, self.gone, self.lost = os.dup(fd), threading.Event(), False, False
        self.chunks = collections.deque(maxlen=8192)   # reicht fuer einige Sekunden ohne Abholen

    def run(self):
        try:
            while not self.done.is_set():
                if select.select([self.fd], [], [], 0.1)[0]:
                    try:
                        d = os.read(self.fd, 24 * 256)
                    except BlockingIOError:
                        continue
                    if not d:
                        break
                    if len(self.chunks) == self.chunks.maxlen:
                        self.lost = True               # aeltester Block faellt gleich heraus
                    self.chunks.append(d)
        except (OSError, ValueError):                  # Controller weg
            pass
        finally:
            self.gone = True
            os.close(self.fd)

    def take(self):
        """-> (Bloecke seit dem letzten Aufruf, ob dazwischen etwas verloren ging)"""
        lost, self.lost = self.lost, False
        out = []
        while self.chunks:
            out.append(self.chunks.popleft())
        return out, lost


class PadReader:
    """Liest Sticks, Tasten und Trigger nur mit, ohne das Geraet zu greifen. Gesendet wird nur die
    Zustandsabfrage von HidPoll."""

    def __init__(self):
        self.fd = None
        self.state = empty_input()
        self.keys = set()
        self.error = None
        self.retry = 0.0
        self.usb = None                                # zu diesem Controller gehoert fd
        self.hid_fd, self.hid_path, self.hid_error, self.hid_retry = None, None, None, 0.0
        self.hid_poll, self.hid_keys, self.hid_last, self.hid_time = None, set(), set(), 0.0
        self.reports = []                              # Zeitstempel des Kernels je Bericht
        self.unsure = {}                               # Taste -> seit wann unklar ist, ob vorne oder hinten
        self.feed = None                               # EvFeed fuer fd

    def close(self):
        if self.feed is not None:
            self.feed.done.set()
            self.feed = None
        if self.fd is not None:
            try:
                os.close(self.fd)
            except OSError:
                pass
            self.fd = None
        self.close_hid()

    def close_hid(self):
        if self.hid_fd is not None:
            try:
                os.close(self.hid_fd)
            except OSError:
                pass
            self.hid_fd = None
        if self.hid_poll is not None:
            self.hid_poll.done.set()
            self.hid_poll = None
        self.hid_keys, self.hid_last = set(), set()

    def ensure_hid(self, path):
        """Steuerkanal (hidraw) oeffnen: AI und PROFILE stehen allein dort, xpad kennt sie nicht."""
        if path != self.hid_path:
            self.close_hid()
            self.hid_path, self.hid_error, self.hid_retry = path, None, 0.0
        if not path or self.hid_fd is not None or time.monotonic() < self.hid_retry:
            return
        self.hid_retry = time.monotonic() + 2.0
        try:
            self.hid_fd = os.open(path, os.O_RDWR | os.O_NONBLOCK)
            self.hid_error = None
            self.hid_poll = HidPoll(self.hid_fd)
            self.hid_poll.start()
        except PermissionError:
            self.hid_error = "perm"
        except OSError:
            self.hid_error = "missing"

    def poll_hid(self):
        """-> Namen aus HID_BITS: gedrueckt oder seit dem letzten Aufruf gedrueckt gewesen"""
        if self.hid_fd is None:
            return set()
        self.hid_poll.wanted = time.monotonic()
        pressed = set(self.hid_keys)
        for _ in range(256):
            try:
                d = os.read(self.hid_fd, 64)
            except BlockingIOError:
                break
            except OSError:                            # Controller weg
                self.close_hid()
                return set()
            if not d:
                break
            if len(d) > 10 and d[0] == 0x02 and d[1] == 0x25:     # wie ai_from_packet() in der Bridge
                down = {name for name, i, bit in HID_BITS if d[i] & bit}
                self.hid_time = time.monotonic()
                # In den Antworten steht ab und zu ein einzelnes falsches Byte: erst zwei gleiche Pakete zaehlen
                if down == self.hid_last or not self.hid_poll.is_alive():
                    self.hid_keys = down
                    pressed |= down
                self.hid_last = down
        return pressed

    def rate(self):
        """-> Berichte pro Sekunde, gemessen waehrend sich etwas bewegt, oder None"""
        self.reports = self.reports[-240:]
        gaps = sorted(b - a for a, b in zip(self.reports, self.reports[1:]) if 0 < b - a < 0.02)
        return 1.0 / gaps[len(gaps) // 2] if len(gaps) >= 20 else None

    def split(self, keys, hid):
        """A von M1, B von M2 usw. trennen. Antwortet der Steuerkanal nicht, leuchten beide wie bei der Bridge."""
        now = time.monotonic()
        answers = now - self.hid_time < 0.3
        res = {k for k in keys if k not in TWINS} | {k for k in hid if not k.startswith("#")}
        seen = hid | self.hid_last                     # ein Paket genuegt, der Tastendruck selbst ist ja sicher
        for key, twin in TWINS.items():
            if key not in keys:
                self.unsure.pop(key, None)
                continue
            found = {name for name, mark in ((key, "#" + key), (twin, twin)) if mark in seen}
            if found:
                self.unsure.pop(key, None)
            elif not answers or now - self.unsure.setdefault(key, now) > 0.2:
                found = {key, twin}
            res |= found
        return res

    def ensure(self, usb):
        if usb != self.usb:                            # in der Liste wurde ein anderer Controller gewaehlt
            self.close()
            self.usb, self.error, self.retry = usb, None, 0.0
        if self.fd is not None or time.monotonic() < self.retry:
            return
        self.retry = time.monotonic() + 2.0
        path = find_pad_event(usb)
        if not path:
            self.error = "missing"
            return
        try:
            self.fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
        except PermissionError:
            self.error = "perm"
            return
        except OSError:
            self.error = "missing"
            return
        self.error = None
        self.state = empty_input()
        self.sync()
        self.feed = EvFeed(self.fd)
        self.feed.start()

    def sync(self):
        """Tatsaechlichen Zustand aller Sticks, Trigger und Tasten beim Kernel abfragen."""
        for code in ABSMAP:
            try:
                buf = bytearray(24)
                fcntl.ioctl(self.fd, (2 << 30) | (24 << 16) | (ord("E") << 8) | (0x40 + code), buf)
                self.set_abs(code, struct.unpack_from("i", buf, 0)[0])
            except OSError:
                pass
        try:
            buf = bytearray(96)                        # EVIOCGKEY: ein Bit je Taste
            fcntl.ioctl(self.fd, (2 << 30) | (96 << 16) | (ord("E") << 8) | 0x18, buf)
            self.keys = {name for code, name in KEYMAP.items() if buf[code // 8] >> (code % 8) & 1}
        except OSError:
            self.keys = set()

    def set_abs(self, code, val):
        name = ABSMAP[code]
        if name == "hx":
            self.state["hat"][0] = val
        elif name == "hy":
            self.state["hat"][1] = val
        else:
            self.state[name] = val

    def poll(self):
        """Gesammelte Ereignisse auswerten, danach den echten Zustand abfragen.
        Ist unterwegs etwas verloren gegangen, gilt nur der echte Zustand."""
        if self.fd is None:
            return
        trace, at = {"l": [], "r": []}, {"l": None, "r": None}
        tapped = set()                                 # auch Tasten zeigen, die schon wieder losgelassen sind
        if self.feed is None or self.feed.gone:
            self.close()
            return
        dropped = False
        chunks, lost = self.feed.take()
        if lost:                                       # zu alt und unvollstaendig: keine Messpunkte daraus
            chunks = []
        for d in chunks:
            for off in range(0, len(d) - 23, 24):
                sec, usec, et, code, val = struct.unpack_from("llHHi", d, off)
                if et == 0 and code == 3:              # SYN_DROPPED: Werte fehlen, bis zum Paketende verwerfen
                    dropped, at = True, {"l": None, "r": None}
                    continue
                if dropped:
                    if et == 0 and code == 0:          # danach echten Zustand holen, kein Messpunkt aus der Luecke
                        dropped = False
                        self.sync()
                    continue
                if et == 0 and code == 0:
                    self.reports.append(sec + usec / 1e6)
                if et == 1 and val and code in KEYMAP:
                    tapped.add(KEYMAP[code])
                elif et == 3 and code in (0, 1, 3, 4):
                    self.set_abs(code, val)
                    stick = "l" if code < 2 else "r"
                    at[stick] = self.state[stick + "x"], self.state[stick + "y"]
                elif et == 0 and code == 0:            # Ende eines Pakets: ein Messpunkt je bewegtem Stick
                    for stick, point in at.items():
                        if point:
                            trace[stick].append(point)
                    at = {"l": None, "r": None}
        self.sync()
        self.state["trace"] = trace                    # alle Messpunkte seit dem letzten Aufruf
        self.state["split"] = True
        self.state["buttons"] = sorted(self.split(self.keys | tapped, self.poll_hid()))


def read(path):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return ""


def usb_dir(sys_path):
    p = os.path.realpath(sys_path)
    while p and p != "/":
        if os.path.exists(p + "/idVendor"):
            return p
        p = os.path.dirname(p)
    return None


def find_controllers():
    """-> Liste von dicts: name, link, xinput, hidraw, usb"""
    found = {}
    for d in sorted(Path("/sys/class/hidraw").glob("hidraw*")):
        low = read(d / "device" / "uevent").lower()
        if "000020bc" not in low:
            continue
        pid = next((p for p in PIDS if "0000" + p in low), None)
        if not pid:
            continue
        usb = usb_dir(d / "device") or str(d)
        c = found.setdefault(usb, {"usb": usb, "link": PIDS[pid], "xinput": False, "hidraw": None,
                                   "name": read(usb + "/product") or "Beitong KP70B"})
        if "xinput" in low and not c["xinput"]:
            c["xinput"], c["hidraw"] = True, "/dev/" + d.name
    return list(found.values())


NOT_GAMES = {"services.exe", "rundll32.exe", "winedevice.exe", "plugplay.exe", "explorer.exe", "svchost.exe", "rpcss.exe",
             "tabtip.exe", "xalia.exe", "steam.exe", "steamwebhelper.exe", "conhost.exe", "start.exe",
             "wineboot.exe", "winemenubuilder.exe", "iexplore.exe", "cmd.exe", "crashpad_handler.exe",
             "unitycrashhandler64.exe", "gameoverlayui.exe", "steamservice.exe", "easyanticheat.exe",
             "easyanticheat_eos.exe", "gamescopereaper.exe", "crs-handler.exe", "crs-uploader.exe",
             "crashreportclient.exe", "pythonw.exe", "python.exe", "lsass.exe", "winedbg.exe", "epicgameslauncher.exe",
             "upc.exe", "ubisoftconnect.exe", "uplaywebcore.exe", "eadesktop.exe", "eabackgroundservice.exe",
             "battle.net.exe", "agent.exe", "galaxyclient.exe", "rockstarservice.exe", "launcher.exe"}
NOT_GAME_PARTS = ("helper", "crash", "updater", "uninstall", "overlay", "webview")


DS_SINK = "alsa_output.usb-Sony_Interactive_Entertainment_DualSense_Wireless_Controller-00.Direct__Direct__sink"


DS_OFF = bytes([0x05] + [0] * 10)


DS_VIB = bytes.fromhex("26f80300feff3f00000b00")


DS_LINE = re.compile(r"^\s*([0-9.]+) \[ds\] ([LR]) ((?:[0-9a-f]{2} ){10}[0-9a-f]{2}) ->")


def ds_damping(level):
    """Widerstand ueber den ganzen Weg, Staerke 1..8"""
    packed = sum((max(1, min(8, level)) - 1) << (3 * i) for i in range(10))
    return bytes([0x21, 0xFF, 0x03]) + packed.to_bytes(4, "little") + bytes(4)


def find_virtual_ds():
    """hidraw-Knoten des virtuellen DualSense der Bridge (oder None)"""
    for d in sorted(Path("/sys/class/hidraw").glob("hidraw*")):
        low = read(d / "device" / "uevent").lower()
        if "0000054c" in low and "00000ce6" in low and "kp70-bridge" in low:
            return "/dev/" + d.name
    return None


def haptic_test_tone():
    """Drei Stoesse von 0,2 s mit 70 Hz auf den Haptik-Kanaelen 3/4 (s16le, 4 Kanaele, 48 kHz)"""
    rate, a = 48000, array.array("h")
    for _ in range(3):
        for n in range(int(rate * 0.2)):
            v = int(32767 * 0.2 * math.sin(2 * math.pi * 70 * n / rate))
            a.extend((0, 0, v, v))
        a.extend([0] * (4 * int(rate * 0.3)))
    if sys.byteorder != "little":
        a.byteswap()
    return a.tobytes()


PROFILE_DEFAULTS = {"vib_scale": 70, "min_interval": 50, "rumble_scale": 100, "audio_scale": 100,
                    "ai_button": "touchpad", "back_button": "create"}
PROFILES_FILE = Path.home() / ".config" / "kp70" / "profiles.json"     # liest auch die Bridge


def load_profiles(settings):
    """Spielprofile -> {"default": {...}, "games": {Programmname: {...}}}. Gibt es die Datei noch nicht, kommen
    die bisherigen Reglerwerte aus den Einstellungen ins Standardprofil."""
    try:
        data = json.loads(PROFILES_FILE.read_text(encoding="utf-8"))
        games = data.get("games") if isinstance(data.get("games"), dict) else {}
        return {"default": dict(PROFILE_DEFAULTS, **(data.get("default") or {})),
                "games": {str(k): dict(PROFILE_DEFAULTS, **v) for k, v in games.items() if isinstance(v, dict)}}
    except (OSError, ValueError, AttributeError, TypeError):
        pass
    old = {}
    for key, default in PROFILE_DEFAULTS.items():
        value = settings.value(key, default)
        try:
            old[key] = value if isinstance(default, str) else int(value)
        except (TypeError, ValueError):
            old[key] = default
    return {"default": old, "games": {}}


def save_profiles(data):
    try:
        PROFILES_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = PROFILES_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
        tmp.replace(PROFILES_FILE)                     # die Bridge liest nie eine halbe Datei
        return True
    except OSError:
        return False


def profile_for(data, games):
    """Welches Profil gilt bei diesen laufenden Programmen? -> Programmname oder None fuer Standard"""
    running = {g.lower() for g in games}
    return next((g for g in sorted(data["games"]) if g.lower() in running), None)


def find_games():
    """Laufende Windows-Spiele (Proton/Wine) des eigenen Nutzers -> Liste von Programmnamen"""
    names = []
    for d in Path("/proc").iterdir():
        if not d.name.isdigit():
            continue
        try:
            first = (d / "cmdline").read_bytes().split(b"\0")[0].decode(errors="replace")
        except OSError:
            continue
        name = first.replace("\\", "/").rsplit("/", 1)[-1]
        low = name.lower()
        if low.endswith(".exe") and low not in NOT_GAMES and not any(x in low for x in NOT_GAME_PARTS) \
                and name not in names:
            names.append(name)
    return names


# ---------------------------------------------------------------- Fenster
NAV = [
    [("home", "home", "Übersicht")],
    [("triggers", "triggers", "Trigger"), ("vibration", "vibration", "Vibration"), ("sticks", "controller", "Sticks"),
     ("buttons", "mapping", "Tasten"), ("rgb", "rgb", "Beleuchtung")],
    [("games", "profiles", "Profile")],
    [("controller", "chip", "Mein Controller"), ("debug", "debug", "Fehlersuche")],
]
NAV_BOTTOM = [("settings", "settings", "Einstellungen")]
SIDE_EXPANDED, SIDE_COLLAPSED = 236, 76
PROFILE_DIR = Path.home() / ".config" / "kp70" / "profile-backups"
CURRENT = {"win": None}


def arrow_path(color):
    """Pfeil fuer Auswahlfelder als Bilddatei (Qt-Stylesheets brauchen dafuer eine Datei)."""
    d = Path.home() / ".cache" / "kp70"
    d.mkdir(parents=True, exist_ok=True)
    path = d / f"arrow-{color.lstrip('#')}.png"
    if not path.exists():
        make_icon("down", color, 44).pixmap(QSize(28, 28)).save(str(path))
    return str(path)


def state_text(st):
    if not st:
        return "-"
    mode, v = st[0], st[1]
    if str(mode).startswith("unbekannt"):
        return T("unbekannter Modus") + f" ({mode.split('_')[-1]})"
    names = dict(MODE_LABELS)
    if mode == "default":
        return T("Standard (kein Effekt)")
    params = EFFECT_PARAMS.get(mode, [])
    parts = [f"{T(p[1])} {int(x)} {p[5]}" for p, x in zip(params, v)]
    return T(names.get(mode, mode)) + ": " + ", ".join(parts)


class Window(QWidget):
    def __init__(self):
        super().__init__()
        CURRENT["win"] = self
        self.setObjectName("root")
        self.setWindowTitle("KP70 Bridge")
        self.settings = QSettings("kp70", "bridge-gui")
        self.tray, self.tray_ok = None, QSystemTrayIcon.isSystemTrayAvailable()
        self.quitting = False                          # True: Schliessen beendet die App, auch mit Tray
        self.proc = None
        self.helper = None
        self.helper_buf = b""
        self.pacat = None
        self.buf = b""
        self.controllers = None                        # None = noch nie gesucht, damit die Liste sicher gefuellt wird
        self.running = False
        self.charge_step = -1
        self.charge_side = "R"
        self.charge_ds = False
        self.rec = []
        self.scenes = []
        self.own_until = 0.0
        self.replay_events = []
        self.replay_t0 = 0.0
        self.t_base = None
        self.dot_color = "#9a9a9a"
        self.reader = PadReader()
        self.bridge_input = empty_input()
        self.bridge_eff = {}
        self.bridge_grip = (0, 0)
        self.local_eff = {"L": None, "R": None}
        self.views = {"L": [], "R": []}
        self.trig_views = []
        self.info_key = None
        self.profile_state = None
        self.setup = {}                                # fuellt refresh_setup()
        self.sock = QLocalSocket(self)
        self.sock.readyRead.connect(self.sock_read)
        self.sock.connected.connect(self.sock_opened)
        self.sock.disconnected.connect(self.sock_closed)
        self.setup_proc = None
        self.toggles = []
        # Farbschema: "system" folgt der Einstellung des Desktops, "light"/"dark" sind fest gewaehlt
        self.theme_mode = str(self.settings.value("theme_mode", self.settings.value("theme", "system")))
        if self.theme_mode not in ("system", "light", "dark"):
            self.theme_mode = "system"
        self.theme = self.system_theme() if self.theme_mode == "system" else self.theme_mode
        hints = QApplication.styleHints()
        if hasattr(hints, "colorSchemeChanged"):        # ab Qt 6.5
            hints.colorSchemeChanged.connect(self.system_scheme_changed)
        self.collapsed = str(self.settings.value("sidebar_collapsed", "false")) == "true"
        self.style_name = str(self.settings.value("style", "adwaita"))
        if self.style_name not in STYLES:
            self.style_name = "adwaita"
        self.accent_name = str(self.settings.value("accent", "blue"))

        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # ---------------- Seitenleiste
        self.sidebar = QFrame()
        self.sidebar.setObjectName("sidebar")
        side = QVBoxLayout(self.sidebar)
        side.setContentsMargins(12, 14, 12, 14)
        side.setSpacing(4)
        top = QHBoxLayout()
        top.setContentsMargins(6, 0, 0, 0)             # Symbolmitte bei x = 38 px wie die Seiten-Symbole
        top.setSpacing(8)
        self.menu_btn = QToolButton()
        self.menu_btn.setObjectName("menu")
        self.menu_btn.setFixedSize(40, 40)
        self.menu_btn.setToolTip(T("Seitenleiste ein- oder ausklappen"))
        self.menu_btn.clicked.connect(self.toggle_sidebar)
        top.addWidget(self.menu_btn, 0, Qt.AlignmentFlag.AlignLeft)
        self.brand_icon = QLabel()
        self.brand_icon.setPixmap(app_icon().pixmap(QSize(26, 26)))
        top.addWidget(self.brand_icon)
        self.brand = QLabel("KP70 Bridge")
        self.brand.setObjectName("brand")
        top.addWidget(self.brand)
        top.addStretch(1)                              # haelt den Knopf links, auch wenn der Name ausgeblendet ist
        side.addLayout(top)
        side.addSpacing(12)
        self.nav = {}
        self.nav_text = {}
        self.page_keys = []
        self.nav_group = QButtonGroup(self)

        def nav_button(key, kind, text):
            b = QToolButton()
            b.setObjectName("nav")
            b.setCheckable(True)
            b.setProperty("kind", kind)
            b.setToolTip(T(text))
            b.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            b.setMinimumHeight(42)
            b.clicked.connect(lambda _c=False, k=key: self.show_page(k))
            self.nav_group.addButton(b)
            self.nav[key] = b
            self.nav_text[key] = T(text)
            self.page_keys.append(key)
            return b

        def separator():
            sep = QFrame()
            sep.setObjectName("sep")
            sep.setFixedHeight(1)
            side.addSpacing(6)
            side.addWidget(sep)
            side.addSpacing(6)

        for i, group in enumerate(NAV):
            if i:
                separator()
            for key, kind, text in group:
                side.addWidget(nav_button(key, kind, text))
        side.addSpacing(14)                            # Abstand bleibt, auch wenn das Fenster ganz niedrig ist
        side.addStretch(1)
        self.theme_row = QHBoxLayout()
        self.theme_row.setSpacing(12)
        self.theme_switch = ThemeSwitch()
        self.theme_switch.set_on(self.theme == "dark", animate=False)
        self.theme_switch.toggled.connect(self.set_theme_dark)
        self.theme_row.addWidget(self.theme_switch, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.theme_label = QLabel("")
        self.theme_label.setObjectName("muted")
        self.theme_row.addWidget(self.theme_label)
        self.theme_row.addStretch(1)
        side.addLayout(self.theme_row)
        separator()
        for key, kind, text in NAV_BOTTOM:
            side.addWidget(nav_button(key, kind, text))
        outer.addWidget(self.sidebar)

        # ---------------- rechter Bereich: Kopfzeile + Seiten
        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(0)
        head_wrap = QVBoxLayout()
        head_wrap.setContentsMargins(28, 16, 28, 0)
        head_wrap.setSpacing(4)
        hl = QHBoxLayout()
        hl.setSpacing(10)
        self.page_title = ElideLabel("")
        self.page_title.setObjectName("title")
        hl.addWidget(self.page_title, 1)
        prof_pill = QFrame()
        prof_pill.setObjectName("pill")
        prof_pill.setFixedHeight(40)
        prof_pill.setToolTip(T("Profil, das du auf den Seiten Trigger, Vibration und Tasten bearbeitest"))
        pl = QHBoxLayout(prof_pill)
        pl.setContentsMargins(14, 0, 8, 0)
        pl.setSpacing(6)
        pl.addWidget(icon_label("profiles", "#ffffff", 16))
        self.prof_combo = nice_combo(NiceCombo())
        self.prof_combo.setObjectName("device")
        self.prof_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.prof_combo.currentIndexChanged.connect(self.profile_combo)
        pl.addWidget(self.prof_combo)
        hl.addWidget(prof_pill)
        self.header = QFrame()                         # Controller und Zustand der Bridge
        self.header.setObjectName("pill")
        self.header.setFixedHeight(40)
        pl = QHBoxLayout(self.header)
        pl.setContentsMargins(10, 0, 16, 0)
        pl.setSpacing(4)
        self.badge = StatusBadge()
        pl.addWidget(self.badge)
        self.combo = nice_combo(NiceCombo())
        self.combo.setObjectName("device")
        self.combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.combo.currentIndexChanged.connect(self.update_buttons)
        pl.addWidget(self.combo)
        self.state = QLabel(T("gestoppt"))
        self.state.setObjectName("muted")
        pl.addWidget(self.state)
        hl.addWidget(self.header)
        self.start_btn = QPushButton(T("Start"))
        self.start_btn.setObjectName("start")
        self.start_btn.setFixedSize(110, 40)
        self.start_btn.clicked.connect(self.toggle)
        hl.addWidget(self.start_btn)
        head_wrap.addLayout(hl)
        self.ctrl_info = muted("")                     # nur sichtbar, wenn etwas fehlt
        self.ctrl_info.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.ctrl_info.hide()
        head_wrap.addWidget(self.ctrl_info)
        right.addLayout(head_wrap)
        self.stack = QStackedWidget()
        right.addWidget(self.stack, 1)
        outer.addLayout(right, 1)
        self.pages = {}

        self.profiles = load_profiles(self.settings)
        self.prof_current, self.prof_loading, self.games, self.bridge_profile = None, False, [], None
        self.prof_timer = QTimer(self)
        self.prof_timer.setSingleShot(True)
        self.prof_timer.setInterval(150)
        self.prof_timer.timeout.connect(self.profile_save)
        self.rate_t = 0.0
        self.sliders, self.specs, self.prof_titles = {}, [], []
        self.build_home()
        self.build_triggers()
        self.build_vibration()
        self.build_sticks()
        self.build_buttons()
        self.build_lighting()
        self.build_games()
        self.build_controller()
        self.build_debug()
        self.build_settings()
        self.profile_refresh()

        # ---------------- Timer
        self.replay_timer = QTimer(self)
        self.replay_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.replay_timer.setInterval(4)
        self.replay_timer.timeout.connect(self.replay_tick)
        self.charge_timer = QTimer(self)
        self.charge_timer.setInterval(80)
        self.charge_timer.timeout.connect(self.charge_tick)
        self.scan_timer = QTimer(self)
        self.scan_timer.setInterval(2000)
        self.scan_timer.timeout.connect(self.scan)
        self.scan_timer.start()
        self.game_timer = QTimer(self)
        self.game_timer.setInterval(3000)
        self.game_timer.timeout.connect(self.scan_games)
        self.game_timer.start()
        self.input_timer = QTimer(self)
        self.input_timer.setInterval(33)
        self.input_timer.timeout.connect(self.input_tick)
        self.input_timer.start()
        self.sock_timer = QTimer(self)
        self.sock_timer.setInterval(1500)
        self.sock_timer.timeout.connect(self.sock_try)
        self.sock_timer.start()

        self.apply_theme()
        self.glow_changed()
        self.view_changed()
        self.apply_sidebar()
        self.show_page("home")
        self.scan()
        self.set_running(False)
        self.scan_games()
        self.update_path_note()
        self.refresh_setup()
        self.sock_try()
        self.apply_close_mode()
        self.resize(1320, 880)
        if self.settings.value("first_start", "") != "done":
            QTimer.singleShot(0, self.first_start)     # erst wenn das Fenster zu sehen ist

    # ------------------------------------------------------------ Seiten
    def add_page(self, key, area):
        self.pages[key] = self.stack.count()
        self.stack.addWidget(area)

    def profile_card(self, kind):
        """Karte fuer Einstellungen, die zum gewaehlten Spielprofil gehoeren. Der Titel nennt das Profil."""
        frame, lay = card()
        row = QHBoxLayout()
        row.setSpacing(10)
        row.addWidget(icon_label(kind, "#ffffff", 22))
        head = QLabel("")
        head.setObjectName("cardtitle")
        row.addWidget(head, 1)
        lay.addLayout(row)
        self.prof_titles.append(head)
        return frame, lay

    def build_home(self):
        area, root = page(T("Übersicht"))
        self.st = {}                                   # Zustandsanzeigen; die meisten stehen unter Fehlersuche
        frame, lay = card(T("Live-Ansicht"), "controller")
        head = lay.itemAt(0).layout()                  # rechts in der Titelzeile
        self.depth = DepthSwitch()
        self.depth.set_on(str(self.settings.value("pad_front", "3d")) != "front", animate=False)
        self.depth.toggled.connect(self.view_changed)
        head.addWidget(self.depth)
        head.addSpacing(6)
        self.chips = {}
        for name, text, tip in (("front", "Vorne", "Vorderseite ein- oder ausblenden"),
                                ("back", "Hinten", "Rückseite ein- oder ausblenden"),
                                ("sides", "Seiten", "Seitenansichten mit LT und RT ein- oder ausblenden")):
            chip = Chip(T(text), T(tip))
            chip.requested.connect(lambda _on, n=name: self.part_wanted(n))
            self.chips[name] = chip
            head.addWidget(chip)
        lv, rv = ControllerSide(T("Links"), "left", "LT"), ControllerSide(T("Rechts"), "right", "RT")
        self.panel = PadPanel(lv, rv)
        self.pads = (self.panel.front, self.panel.back)
        self.side_views = [lv, rv]
        self.views["L"].append(lv)
        self.views["R"].append(rv)
        self.trig_views += [lv, rv]
        lay.addWidget(self.panel)
        self.hint_pad = T("Sticks und Tasten werden angezeigt, sobald die Bridge läuft "
                          "(ohne Bridge fehlt das Leserecht auf das Eingabegerät).")
        self.hint_ai = T("Die AI-Taste wird erst mit laufender Bridge angezeigt "
                         "(ohne Bridge fehlt das Leserecht auf den Steuerkanal). Abhilfe: unter Übersicht → "
                         "Automatisch starten auf \"Einrichtung aktualisieren\" klicken.")
        self.input_hint = muted(self.hint_pad)
        self.input_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.input_hint.hide()
        lay.addWidget(self.input_hint)
        root.addWidget(frame)

        row = QHBoxLayout()
        row.setSpacing(16)
        frame, lay = card(T("Automatisch starten"), "power")
        self.tog_xinput, self.tog_bridge = Toggle(), Toggle()
        self.toggles += [self.tog_xinput, self.tog_bridge]
        self.tog_xinput.requested.connect(lambda on: self.setup_change("xinput", on))
        self.tog_bridge.requested.connect(lambda on: self.setup_change("bridge", on))
        for tog, title, text, tip in (
                (self.tog_xinput, "XInput-Modus halten", "Der Controller startet immer im richtigen Modus.",
                 "Der KP70B bleibt beim Einschalten im XInput-Modus und springt nicht mehr in einen anderen "
                 "Modus. Es läuft nichts im Hintergrund: eine udev-Regel stellt beim Anstecken einmal die "
                 "Abfrage, die Windows auch stellt."),
                (self.tog_bridge, "Als DualSense starten",
                 "Die Bridge startet von selbst, sobald der Controller da ist, auch ohne diese App.",
                 "Spiele sehen dann immer einen DualSense. Die App verbindet sich mit der laufenden Bridge; Start "
                 "und Stopp oben gehen ohne Passwort. Bei Spielen mit Audio-Haptik muss Steam nach der Bridge "
                 "starten, also nach dem Einschalten des Controllers.")):
            line, _ = switch_line(tog, T(title), T(text), T(tip))
            lay.addLayout(line)
        self.setup_note = muted("")
        lay.addWidget(self.setup_note)
        self.setup_update_btn = QPushButton(T("Einrichtung aktualisieren"))
        self.setup_update_btn.clicked.connect(self.setup_refresh)
        self.setup_update_btn.hide()
        lay.addWidget(self.setup_update_btn, 0, Qt.AlignmentFlag.AlignLeft)
        note = muted(T("Vorher zeigt ein Fenster, was angelegt wird. Ausschalten entfernt alles wieder."))
        note.setToolTip(T("Ohne App geht das Entfernen auch mit \"sudo python3 kp70_setup.py uninstall all\"."))
        lay.addWidget(note)
        lay.addStretch(1)
        row.addWidget(frame, 1)
        frame, lay = card(T("Gerade"), "controller")
        grid = QGridLayout()
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(10)
        for i, (key, text) in enumerate((("game", "Spiel"), ("profile", "Profil"))):
            grid.addWidget(muted(T(text)), i, 0)
            value = ElideLabel("-")
            value.setObjectName("value")
            self.st[key] = value
            grid.addWidget(value, i, 1)
        grid.setColumnStretch(1, 1)
        lay.addLayout(grid)
        lay.addStretch(1)
        links = QHBoxLayout()
        links.setSpacing(4)
        for key, text in (("games", "Profile"), ("debug", "Fehlersuche")):
            b = QPushButton(T(text) + "  \u203a")
            b.setObjectName("ghost")
            b.clicked.connect(lambda _c=False, k=key: self.show_page(k))
            links.addWidget(b)
        links.addStretch(1)
        lay.addLayout(links)
        row.addWidget(frame, 1)
        root.addLayout(row)
        root.addStretch(1)
        self.add_page("home", area)

    def build_triggers(self):
        area, root = page(T("Trigger"), T("Adaptive Trigger: wie Effekte aus Spielen ankommen, Effekte ausprobieren "
                                          "und Modi dauerhaft im Controller speichern."))
        frame, lay = card(T("Live"), "triggers")
        sides = []
        for side, text, trig in (("L", "Links", "LT"), ("R", "Rechts", "RT")):
            v = ControllerSide(T(text), "left" if side == "L" else "right", trig)
            self.views[side].append(v)
            self.trig_views.append(v)
            self.side_views.append(v)
            sides.append(v)
        lay.addWidget(SidePair(*sides))
        lay.addWidget(muted(T("Der Controller hat eine eigene Totzone; die ersten Prozent des Wegs meldet er noch "
                              "als 0.")))
        root.addWidget(frame)

        frame, lay = self.profile_card("triggers")
        lay.addLayout(self.slider_grid([("vib_scale", "Trigger-Vibration", 0, 150, 70, "%", 100),
                                        ("min_interval", "Trigger-Takt", 10, 100, 50, "ms", 1000)]))
        lay.addWidget(muted(T("Trigger-Vibration = Stärke, mit der Vibrationseffekte aus Spielen ankommen. "
                              "Trigger-Takt = kürzester Abstand zwischen zwei Trigger-Befehlen; kleiner folgt dem "
                              "Spiel genauer, sendet aber mehr Befehle.")))
        root.addWidget(frame)

        frame, lay = card(T("Effekt testen"), "settings")
        row = QHBoxLayout()
        row.addWidget(muted(T("Seite")))
        self.side_group = QButtonGroup(self)
        for i, (code, text) in enumerate((("L", "Links"), ("R", "Rechts"), ("both", "Beide"))):
            rb = QRadioButton(T(text))
            rb.setProperty("side", code)
            rb.setChecked(code == "R")
            self.side_group.addButton(rb, i)
            row.addWidget(rb)
        row.addStretch(1)
        lay.addLayout(row)
        self.test_editor = EffectEditor(self.settings, "test")
        lay.addWidget(self.test_editor)
        row = QGridLayout()                            # gleiche Spalten wie im EffectEditor
        row.setColumnMinimumWidth(0, 170)
        row.addWidget(QLabel(T("Dauer")), 0, 0)
        self.test_secs = QSlider(Qt.Orientation.Horizontal)
        self.test_secs.setRange(1, 10)
        self.test_secs.setValue(int(self.settings.value("test/secs", 4, type=int)))
        secs_lab = QLabel(f"{self.test_secs.value()} s")
        secs_lab.setObjectName("value")
        secs_lab.setMinimumWidth(56)
        secs_lab.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.test_secs.valueChanged.connect(lambda v: (secs_lab.setText(f"{v} s"),
                                                       self.settings.setValue("test/secs", v)))
        row.addWidget(self.test_secs, 0, 1)
        row.addWidget(secs_lab, 0, 2)
        lay.addLayout(row)
        row = QHBoxLayout()
        row.setSpacing(10)
        self.test_btns = []
        for text, fn, name in ((T("Testen"), self.test_effect, "primary"), (T("Aus"), self.test_off, ""),
                               (T("Aufladen (Vorführung)"), self.charge, "")):
            b = QPushButton(text)
            if name:
                b.setObjectName(name)
            b.setMinimumHeight(40)
            b.clicked.connect(fn)
            self.test_btns.append(b)
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        self.path_note = muted("")
        lay.addWidget(self.path_note)
        root.addWidget(frame)

        frame, lay = card(T("Im Controller speichern"), "chip")
        lay.addWidget(muted(T("Trigger-Modi dauerhaft im Controller speichern. Sie gelten dann immer, auch ohne "
                              "Bridge und in Spielen ohne DualSense-Unterstützung.")))
        grid = QGridLayout()
        grid.setSpacing(10)
        self.prof_tiles = {"L": Tile("triggers", T("Linker Trigger"), "-"),
                           "R": Tile("triggers", T("Rechter Trigger"), "-")}
        grid.addWidget(self.prof_tiles["L"], 0, 0)
        grid.addWidget(self.prof_tiles["R"], 0, 1)
        lay.addLayout(grid)
        row = QHBoxLayout()
        self.prof_read_btn = QPushButton(T("Auslesen"))
        self.prof_read_btn.clicked.connect(self.profile_read)
        row.addWidget(self.prof_read_btn)
        self.prof_status = muted(T("Noch nicht ausgelesen."))
        row.addWidget(self.prof_status, 1)
        lay.addLayout(row)
        lay.addWidget(section(T("Neu einstellen")))
        grid = QGridLayout()
        grid.setHorizontalSpacing(28)
        grid.setVerticalSpacing(8)
        self.prof_editors = {}
        for col, (side, text) in enumerate((("L", "Linker Trigger"), ("R", "Rechter Trigger"))):
            head = QLabel(T(text))
            head.setObjectName("value")
            grid.addWidget(head, 0, col)
            ed = EffectEditor(self.settings, f"profile_{side}", mode="default")
            self.prof_editors[side] = ed
            grid.addWidget(ed, 1, col)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        lay.addLayout(grid)
        row = QHBoxLayout()
        row.setSpacing(10)
        self.prof_write_btn = QPushButton(T("Dauerhaft speichern"))
        self.prof_write_btn.setObjectName("primary")
        self.prof_write_btn.clicked.connect(self.profile_write)
        row.addWidget(self.prof_write_btn)
        self.prof_default_btn = QPushButton(T("Auf Standard zurücksetzen"))
        self.prof_default_btn.clicked.connect(self.profile_default)
        row.addWidget(self.prof_default_btn)
        self.prof_restore_btn = QPushButton(T("Letzte Sicherung zurückschreiben"))
        self.prof_restore_btn.clicked.connect(self.profile_restore)
        row.addWidget(self.prof_restore_btn)
        row.addStretch(1)
        lay.addLayout(row)
        lay.addWidget(muted(T("Vor jedem Schreiben wird der bisherige Zustand ausgelesen und unter "
                              "~/.config/kp70/profile-backups gesichert. Rückweg: \"Letzte Sicherung zurückschreiben\" "
                              "oder \"Auf Standard zurücksetzen\" (sendet genau das, was Beitongs App bei "
                              "\"Default\" sendet).")))
        lay.addWidget(muted(T("Wichtig: Ein gespeicherter Modus überlagert die Effekte der Bridge. Zum Spielen mit "
                              "der Bridge beide Trigger auf Standard lassen. Geprüft sind Druckpunkt und "
                              "Vibration, Widerstand im Speicher noch nicht.")))
        self.prof_note = muted("")
        lay.addWidget(self.prof_note)
        root.addWidget(frame)
        root.addStretch(1)
        self.add_page("triggers", area)

    def build_vibration(self):
        area, root = page(T("Vibration"), T("Griff-Motoren und Audio-Haptik."))
        frame, lay = self.profile_card("vibration")
        lay.addLayout(self.slider_grid([("rumble_scale", "Griff-Vibration", 0, 200, 100, "%", 100),
                                        ("audio_scale", "Audio-Haptik", 0, 200, 100, "%", 100)]))
        lay.addWidget(muted(T("Griff-Vibration: Motorwerte, die das Spiel sendet. Audio-Haptik: Spiele, die ihre "
                              "Haptik als Ton an den DualSense schicken (z. B. Final Fantasy XVI); die Bridge macht "
                              "daraus Stöße der Griff-Motoren.")))
        root.addWidget(frame)
        frame, lay = card(T("Testen"), "settings")
        row = QHBoxLayout()
        row.setSpacing(10)
        for text, fn in ((T("Griff schwer"), lambda: self.grip(200, 0)), (T("Griff fein"), lambda: self.grip(0, 200))):
            b = QPushButton(text)
            b.setMinimumHeight(42)
            b.clicked.connect(fn)
            self.test_btns.append(b)
            row.addWidget(b)
        self.audio_btn = QPushButton(T("Audio-Haptik"))
        self.audio_btn.setMinimumHeight(42)
        self.audio_btn.setToolTip(T("Drei kurze Stöße auf den virtuellen Audio-Sink. Nur bei laufender Bridge."))
        self.audio_btn.clicked.connect(self.audio_test)
        row.addWidget(self.audio_btn)
        lay.addLayout(row)
        lay.addWidget(muted(T("Schwer = großer Motor links, fein = kleiner Motor rechts.")))
        root.addWidget(frame)
        root.addStretch(1)
        self.add_page("vibration", area)

    def build_sticks(self):
        area, root = page(T("Sticks"), T("Drift, Rauschen und Rundheit der Sticks prüfen."))
        frame, lay = card(T("Stick-Test"), "controller")
        row = QHBoxLayout()
        row.setSpacing(20)
        self.stick_tests = {"l": StickTest(T("Linker Stick")), "r": StickTest(T("Rechter Stick"))}
        for view in self.stick_tests.values():
            row.addWidget(view, 1)
        lay.addLayout(row)
        lay.addWidget(muted(T("Losgelassen sollte der Stick nahe 0 % stehen, sonst driftet er. Ein Punkt ist ein "
                              "einzelner Messwert, die Skala reicht von -32767 bis 32767. Die Lupe zeigt die "
                              "Messwerte der letzten 1,5 Sekunden vergrößert, der Rahmen im Kreis zeigt, wo. "
                              "Änderungen unter 8 Punkten filtert der Linux-Treiber heraus.")))
        lay.addWidget(muted(T("Rundheit: Den Stick langsam einmal am Rand im Kreis führen. Die Fläche zeigt, wie weit er "
                              "in jede Richtung kommt. Gibt der Controller rund aus, liegt sie auf dem Kreis, gibt er "
                              "eckig aus, ragt sie in den Diagonalen hinaus.")))
        root.addWidget(frame)
        root.addWidget(wip_card("Stick-Totzonen sind im Controller gespeichert. Die Befehle dafür sind noch nicht "
                                "entschlüsselt.", ("Stick-Totzonen auslesen und einstellen", "Ansprechkurve")))
        root.addStretch(1)
        self.add_page("sticks", area)

    def build_buttons(self):
        area, root = page(T("Tasten"), T("Alle Tasten prüfen und festlegen, was AI- und BACK-Taste im Spiel tun."))
        frame, lay = card(T("Tasten-Check"), "mapping")
        head = lay.itemAt(0).layout()
        reset = QPushButton(T("Zurücksetzen"))
        reset.setObjectName("ghost")
        reset.setToolTip(T("Alle Haken entfernen und neu prüfen"))
        reset.clicked.connect(lambda: self.button_check.reset())
        head.addWidget(reset)
        self.button_check = ButtonCheck()
        lay.addWidget(self.button_check)
        self.check_note = muted("")
        lay.addWidget(self.check_note)
        root.addWidget(frame)
        frame, lay = self.profile_card("mapping")
        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(10)
        self.map_combos = {}
        for i, (key, label, opts) in enumerate((
                ("back_button", "BACK-Taste", (("create", "Create-Taste"), ("touchpad", "Touchpad-Klick"),
                                               ("both", "Touchpad-Klick und Create"))),
                ("ai_button", "AI-Taste (Mitte)", (("touchpad", "Touchpad-Klick"), ("off", "nichts"))))):
            grid.addWidget(QLabel(T(label)), i, 0)
            cb = nice_combo(NiceCombo())
            for val, text in opts:
                cb.addItem(T(text), val)
            cb.currentIndexChanged.connect(lambda _i, k=key, c=cb: self.map_changed(k, c))
            self.map_combos[key] = cb
            grid.addWidget(cb, i, 1)
        grid.setColumnMinimumWidth(0, 170)
        grid.setColumnStretch(2, 1)
        lay.addLayout(grid)
        lay.addWidget(muted(T("Was der virtuelle DualSense meldet. Viele Spiele legen die Karte auf den Touchpad-Klick "
                              "(z. B. Final Fantasy XVI). Die PS-Taste liegt auf FN.")))
        root.addWidget(frame)
        root.addWidget(wip_card("Tasten im Controller umbelegen geht bisher nur mit Beitongs App. Die Befehle dafür "
                                "sind noch nicht entschlüsselt.", ("Tasten umbelegen", "Rücktasten M1 bis M6 belegen",
                                                                   "Trigger-Totzone einstellen")))
        root.addStretch(1)
        self.add_page("buttons", area)

    def build_lighting(self):
        area, root = page(T("Beleuchtung"), T("RGB-Licht des KP70B."))
        root.addWidget(wip_card("Der KP70B hat eine RGB-Beleuchtung. Die Befehle dafür sind noch nicht "
                                "entschlüsselt. Geplant ist, sie unter Windows bei Beitongs App mitzuschneiden.",
                                ("Farbe und Helligkeit", "Effekte (Atmen, Farbwechsel)", "Licht aus", "Akkustand")))
        root.addStretch(1)
        self.add_page("rgb", area)

    def build_games(self):
        area, root = page(T("Profile"), T("Jedes Spiel kann eigene Einstellungen haben. Läuft ein Spiel mit eigenem "
                                          "Profil, gilt dieses, sonst Standard. Die Bridge erkennt das Spiel selbst, "
                                          "auch ohne offene App."))
        frame, lay = card()
        row = QHBoxLayout()
        row.setSpacing(24)
        left = QVBoxLayout()
        left.setSpacing(8)
        self.prof_list = QListWidget()
        self.prof_list.setFixedWidth(280)
        self.prof_list.setMinimumHeight(260)
        self.prof_list.currentRowChanged.connect(self.profile_row)
        left.addWidget(self.prof_list, 1)
        self.prof_add_btn = QPushButton(T("Laufendes Spiel hinzufügen"))
        self.prof_add_btn.clicked.connect(self.profile_add)
        left.addWidget(self.prof_add_btn)
        self.prof_del_btn = QPushButton(T("Profil entfernen"))
        self.prof_del_btn.clicked.connect(self.profile_remove)
        left.addWidget(self.prof_del_btn)
        row.addLayout(left)
        right = QVBoxLayout()
        right.setSpacing(10)
        self.prof_head = QLabel("")
        self.prof_head.setObjectName("cardtitle")
        right.addWidget(self.prof_head)
        self.prof_when = muted("")
        right.addWidget(self.prof_when)
        self.prof_info = QLabel("")
        self.prof_info.setWordWrap(True)
        right.addWidget(self.prof_info)
        links = QHBoxLayout()
        links.setSpacing(8)
        for key, text in (("triggers", "Trigger"), ("vibration", "Vibration"), ("buttons", "Tasten")):
            b = QPushButton(T(text) + "  \u203a")
            b.clicked.connect(lambda _c=False, k=key: self.show_page(k))
            links.addWidget(b)
        links.addStretch(1)
        right.addLayout(links)
        self.prof_reset_btn = QPushButton("")
        self.prof_reset_btn.clicked.connect(self.reset_sliders)
        right.addWidget(self.prof_reset_btn, 0, Qt.AlignmentFlag.AlignLeft)
        right.addWidget(muted(T("Eingestellt wird auf den Seiten Trigger, Vibration und Tasten. Dort gilt immer das "
                                "Profil, das oben rechts gewählt ist. Änderungen wirken sofort, auch im laufenden "
                                "Spiel.")))
        right.addStretch(1)
        row.addLayout(right, 1)
        lay.addLayout(row)
        root.addWidget(frame)
        root.addStretch(1)
        self.add_page("games", area)

    def build_controller(self):
        area, root = page(T("Mein Controller"), T("Was Linux über den gewählten Controller weiß."))
        frame, lay = card(T("Geräteinformationen"), "chip")
        grid = QGridLayout()
        grid.setSpacing(10)
        self.info_tiles = {}
        for i, (key, kind, title) in enumerate((
                ("name", "controller", "Name"), ("maker", "about", "Hersteller"), ("link", "usb", "Verbindung"),
                ("ids", "chip", "VID:PID"), ("fw", "chip", "Firmware-Version (USB)"), ("mode", "settings", "Modus"),
                ("hidraw", "chip", "Steuerkanal"), ("event", "controller", "Eingabegerät"),
                ("usb", "usb", "USB"), ("serial", "about", "Seriennummer"), ("rate", "triggers", "Abfragerate"),
                ("battery", "power", "Akku"))):
            t = Tile(kind, T(title), "-")
            self.info_tiles[key] = t
            grid.addWidget(t, i // 3, i % 3)
        self.info_tiles["rate"].setToolTip(T("Wie oft der Controller neue Werte schickt. Gemessen an den Zeitstempeln "
                                             "des Kernels, während sich ein Stick bewegt. Nur ohne laufende Bridge."))
        lay.addLayout(grid)
        root.addWidget(frame)
        frame, lay = card(T("Funktionen"), "check")
        grid = QGridLayout()
        grid.setSpacing(10)
        for i, (kind, title, state) in enumerate((
                ("triggers", "Adaptive Trigger", "ok"), ("vibration", "Griff-Vibration", "ok"),
                ("vibration", "Audio-Haptik (über die Bridge)", "ok"), ("chip", "Trigger-Modi dauerhaft", "ok"),
                ("profiles", "Profile pro Spiel", "ok"), ("mapping", "Rücktasten M1 bis M6 erkennen", "ok"),
                ("rgb", "RGB-Beleuchtung", "wip"), ("mapping", "Tasten umbelegen", "wip"),
                ("controller", "Totzonen (Sticks, Trigger)", "wip"), ("power", "Akkustand", "wip"),
                ("controller", "Gyro", "wip"), ("chip", "Firmware-Update", "nein"))):
            t = Tile(kind, T(title), "", chevron=False)
            lab = QLabel({"ok": "✓", "wip": "WIP", "nein": "–"}[state])
            lab.setObjectName({"ok": "ok", "wip": "wip", "nein": "muted"}[state])
            t.layout().addWidget(lab, 0, Qt.AlignmentFlag.AlignVCenter)
            grid.addWidget(t, i // 3, i % 3)
        lay.addLayout(grid)
        lay.addWidget(muted(T("Firmware-Updates sind bewusst nicht vorgesehen, dafür bleibt Beitongs eigene App "
                              "zuständig.")))
        root.addWidget(frame)
        root.addStretch(1)
        self.add_page("controller", area)

    def build_debug(self):
        area, root = page(T("Fehlersuche"), T("Wenn ein Effekt im Spiel nicht ankommt."))
        frame, lay = card(T("Zustand der Bridge"), "debug")
        strip = StatStrip((("out", "triggers", "Signale vom Spiel"), ("trig", "triggers", "Trigger"),
                           ("grip", "vibration", "Griff-Motoren"), ("sink", "vibration", "Audio-Haptik")))
        self.st.update(strip.values)
        lay.addWidget(strip)
        lay.addWidget(muted(T("Wird angezeigt, solange die Bridge läuft.")))
        root.addWidget(frame)
        frame, lay = card(T("Testbefehle senden an"), "debug")
        self.path_group = QButtonGroup(self)
        self.path_direct = QRadioButton(T("den Controller direkt"))
        self.path_direct.setChecked(True)
        self.path_ds = QRadioButton(T("den virtuellen DualSense (wie ein Spiel, nur bei laufender Bridge)"))
        self.path_group.addButton(self.path_direct, 0)
        self.path_group.addButton(self.path_ds, 1)
        self.path_group.idToggled.connect(lambda *_: self.update_path_note())
        lay.addWidget(self.path_direct)
        lay.addWidget(self.path_ds)
        lay.addWidget(muted(T("Gilt für die Knöpfe unter Testen. Klappt ein Effekt direkt, aber nicht über den "
                              "virtuellen DualSense, liegt der Fehler in der Bridge. Klappt beides, liegt es am Spiel.")))
        root.addWidget(frame)
        frame, lay = card(T("Aufgezeichnete Spielszenen"), "log")
        lay.addWidget(muted(T("Solange die Bridge läuft, wird jede Folge von Trigger-Effekten aus dem Spiel "
                              "mitgeschrieben. Einfach spielen, danach hier die Szene auswählen und mit denselben "
                              "Zeitabständen noch einmal abspielen.")))
        self.scene_list = QListWidget()
        self.scene_list.setMinimumHeight(160)
        self.scene_list.currentRowChanged.connect(lambda *_: self.update_buttons())
        lay.addWidget(self.scene_list)
        self.replay_btn = QPushButton(T("Ausgewählte Szene abspielen"))
        self.replay_btn.clicked.connect(self.replay)
        lay.addWidget(self.replay_btn, 0, Qt.AlignmentFlag.AlignLeft)
        root.addWidget(frame)
        frame, lay = card(T("Protokoll"), "log")
        lay.addWidget(muted(T("Ausgaben der Bridge seit dem letzten Start.")))
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(2000)
        self.log.setMinimumHeight(320)
        lay.addWidget(self.log, 1)
        root.addWidget(frame, 1)
        self.add_page("debug", area)

    def build_settings(self):
        area, root = page(T("Einstellungen"))
        frame, lay = card(T("Sprache"), "settings")
        row = QHBoxLayout()
        self.lang_combo = nice_combo(NiceCombo())
        self.lang_combo.addItem("Deutsch", "de")
        self.lang_combo.addItem("English", "en")
        self.lang_combo.setCurrentIndex(1 if LANG == "en" else 0)
        self.lang_combo.currentIndexChanged.connect(self.change_language)
        row.addWidget(self.lang_combo)
        row.addStretch(1)
        lay.addLayout(row)
        self.lang_note = muted("")
        lay.addWidget(self.lang_note)
        root.addWidget(frame)
        frame, lay = card(T("Darstellung"), "settings")
        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(10)
        self.style_combo = nice_combo(NiceCombo())
        for key, text in STYLE_NAMES:
            self.style_combo.addItem(T(text), key)
        self.style_combo.setCurrentIndex(max(0, self.style_combo.findData(self.style_name)))
        self.style_combo.currentIndexChanged.connect(self.style_changed)
        self.accent_combo = nice_combo(NiceCombo())
        for key, text, rgb in ACCENTS:
            self.accent_combo.addItem(dot_icon(rgb), T(text), key)
        self.accent_combo.setCurrentIndex(max(0, self.accent_combo.findData(self.accent_name)))
        self.accent_combo.currentIndexChanged.connect(self.style_changed)
        self.accent_combo.setEnabled(self.style_name != "violet")
        self.glow_combo = nice_combo(NiceCombo())
        for text, val in (("Rot", "#ff3b30"), ("Akzentfarbe", ""), ("Blau", "#3d8bff"),
                          ("Grün", "#2fd27a"), ("Weiß", "#ffffff")):
            self.glow_combo.addItem(T(text), val)
        saved = str(self.settings.value("glow_color", "#ff3b30"))
        self.glow_combo.setCurrentIndex(max(0, next((i for i in range(self.glow_combo.count())
                                                     if self.glow_combo.itemData(i) == saved), 0)))
        self.glow_combo.currentIndexChanged.connect(self.glow_changed)
        self.scheme_combo = nice_combo(NiceCombo())
        for key, text in (("system", "Wie das System"), ("light", "Hell"), ("dark", "Dunkel")):
            self.scheme_combo.addItem(T(text), key)
        self.scheme_combo.setCurrentIndex(max(0, self.scheme_combo.findData(self.theme_mode)))
        self.scheme_combo.currentIndexChanged.connect(lambda _i: self.set_theme_mode(self.scheme_combo.currentData()))
        for i, (text, widget) in enumerate((("Farbschema", self.scheme_combo), ("Stil", self.style_combo),
                                            ("Akzentfarbe", self.accent_combo), ("Gedrückte Tasten", self.glow_combo))):
            grid.addWidget(QLabel(T(text)), i, 0)
            grid.addWidget(widget, i, 1)
        grid.setColumnMinimumWidth(0, 170)
        grid.setColumnStretch(2, 1)
        lay.addLayout(grid)
        lay.addWidget(muted(T("Der Schalter unten in der Seitenleiste wechselt direkt zwischen hell und dunkel. Die "
                              "Akzentfarbe gilt im Stil Schlicht. Gedrückte Tasten leuchten in der Live-Ansicht in "
                              "dieser Farbe.")))
        root.addWidget(frame)
        frame, lay = card(T("App"), "controller")
        self.tog_desktop = Toggle()                    # nicht in self.toggles: die sperrt die Einrichtung
        self.tog_desktop.set_on(DESKTOP_FILE.is_file(), animate=False)
        self.tog_desktop.requested.connect(self.desktop_entry)
        line, self.desktop_note = switch_line(
            self.tog_desktop, T("Im Anwendungsmenü anzeigen"),
            T("Legt {path} an. Damit erscheint die App mit eigenem Symbol im Startmenü und in der Fensterleiste.")
            .format(path="~/.local/share/applications/kp70-bridge.desktop"))
        lay.addLayout(line)
        self.tog_tray = Toggle()
        self.tog_tray.requested.connect(self.set_close_to_tray)
        self.tog_tray.setEnabled(self.tray_ok)
        line, _ = switch_line(self.tog_tray, T("Beim Schließen im Hintergrund weiterlaufen"), self.tray_text())
        lay.addLayout(line)
        root.addWidget(frame)
        frame, lay = card(f"KP70 Bridge {VERSION}", "about")
        lay.addWidget(muted(T("Macht den Beitong KP70B unter Linux zu einem DualSense: adaptive Trigger, Vibration "
                              "und Audio-Haptik in Spielen, die den DualSense unterstützen.")))
        lay.addWidget(muted(T("Inoffizielles Projekt, nicht mit Beitong oder Sony verbunden. DualSense ist eine "
                              "Marke von Sony Interactive Entertainment.")))
        lay.addWidget(muted(T("Lizenz: GPL-3.0 oder neuer")))
        root.addWidget(frame)
        root.addStretch(1)
        self.add_page("settings", area)

    def slider_grid(self, specs):
        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(14)
        for i, (key, text, lo, hi, default, unit, div) in enumerate(specs):
            self.specs.append((key, text, lo, hi, default, unit, div))
            grid.addWidget(QLabel(T(text)), i, 0)
            sl = QSlider(Qt.Orientation.Horizontal)
            sl.setRange(lo, hi)
            sl.setSingleStep(5)
            sl.setPageStep(10)
            sl.setMinimumHeight(26)
            sl.setValue(default)                       # die echten Werte setzt profile_show
            lab = QLabel(f"{sl.value()} {unit}")
            lab.setObjectName("value")
            lab.setMinimumWidth(64)
            lab.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            sl.valueChanged.connect(lambda v, k=key, la=lab, u=unit, d=div: self.slider_changed(k, v, la, u, d))
            self.sliders[key] = sl
            grid.addWidget(sl, i, 1)
            grid.addWidget(lab, i, 2)
        grid.setColumnMinimumWidth(0, 170)
        grid.setColumnStretch(1, 1)
        return grid

    # ------------------------------------------------------------ Aussehen und Navigation
    def colors(self):
        return theme_colors(self.style_name, self.theme, self.accent_name)

    def paintEvent(self, _event):
        c = self.colors()
        p = QPainter(self)
        w, h = float(self.width()), float(self.height())
        g = QLinearGradient(0, 0, w, h)
        for pos, col in zip((0.0, 0.55, 1.0), c["bg"]):
            g.setColorAt(pos, qc(col))
        p.fillRect(self.rect(), g)
        big = max(w, h)
        if any(col[3] for col in c["glow"]):           # weiche Farbflecken nur im Stil "violet"
            for (fx, fy, fr), col in zip(((0.88, 0.05, 0.55), (0.25, 1.0, 0.6), (0.55, 0.45, 0.35)), c["glow"]):
                rg = QRadialGradient(QPointF(w * fx, h * fy), big * fr)
                rg.setColorAt(0, qc(col))
                rg.setColorAt(1, qc(col, 0))
                p.fillRect(self.rect(), rg)
        p.end()

    def apply_theme(self):
        c = self.colors()
        app = QApplication.instance()
        pal = QPalette()
        for role, key in ((QPalette.ColorRole.Window, "popup"), (QPalette.ColorRole.Base, "popup"),
                          (QPalette.ColorRole.AlternateBase, "popup"), (QPalette.ColorRole.Button, "popup"),
                          (QPalette.ColorRole.WindowText, "text"), (QPalette.ColorRole.Text, "text"),
                          (QPalette.ColorRole.ButtonText, "text"), (QPalette.ColorRole.ToolTipBase, "popup"),
                          (QPalette.ColorRole.ToolTipText, "text"), (QPalette.ColorRole.Highlight, "accent"),
                          (QPalette.ColorRole.HighlightedText, "on_accent"),
                          (QPalette.ColorRole.PlaceholderText, "muted")):
            pal.setColor(role, qc(c[key]))
        for role in (QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText, QPalette.ColorRole.WindowText):
            pal.setColor(QPalette.ColorGroup.Disabled, role, qc(c["muted"]))
        app.setPalette(pal)
        try:
            arrow = arrow_path(qc(c["muted"]).name())
        except OSError:
            arrow = ""
        app.setStyleSheet(make_qss(c, arrow))
        text = qc(c["text"]).name()
        for b in self.nav.values():
            b.setIcon(make_icon(b.property("kind"), text, 96))
            b.setIconSize(QSize(22, 22))
        self.menu_btn.setIcon(make_icon("menu", text, 96))
        self.menu_btn.setIconSize(QSize(22, 22))
        for lab in self.findChildren(QLabel):
            kind = lab.property("icon_kind")
            if kind:
                size = lab.width() - 4
                col = qc(c["muted"]).name() if kind == "chevron" else qc(c["accent"]).name()
                lab.setPixmap(make_icon(kind, col, 96).pixmap(QSize(size, size)))
        self.badge.icon_color = text
        self.badge.update()
        self.theme_label.setText(T("Dunkles Design") if self.theme == "dark" else T("Helles Design"))
        for widget in (*self.trig_views, *self.toggles, *self.pads, *self.chips.values(), self.button_check,
                       self.tog_desktop, self.tog_tray, *self.stick_tests.values()):
            widget.set_colors(c)
        self.update()

    @staticmethod
    def system_theme():
        """Hell oder dunkel laut Desktop. Qt 6.5+ kennt das Farbschema, sonst entscheidet die Fensterfarbe."""
        scheme = getattr(QApplication.styleHints(), "colorScheme", None)
        names = getattr(Qt, "ColorScheme", None)
        if scheme and names:
            value = scheme()
            if value == names.Dark:
                return "dark"
            if value == names.Light:
                return "light"
        return "dark" if QApplication.palette().color(QPalette.ColorRole.Window).lightness() < 128 else "light"

    def system_scheme_changed(self, *_):
        if self.theme_mode == "system":
            self.show_theme(self.system_theme())

    def show_theme(self, theme):
        self.theme = theme
        self.theme_switch.set_on(theme == "dark")
        self.apply_theme()

    def set_theme_dark(self, on):
        """Schalter in der Seitenleiste: legt hell oder dunkel fest."""
        self.set_theme_mode("dark" if on else "light")

    def set_theme_mode(self, mode):
        self.theme_mode = mode
        self.settings.setValue("theme_mode", mode)
        if hasattr(self, "scheme_combo"):
            self.scheme_combo.blockSignals(True)
            self.scheme_combo.setCurrentIndex(max(0, self.scheme_combo.findData(mode)))
            self.scheme_combo.blockSignals(False)
        self.show_theme(self.system_theme() if mode == "system" else mode)

    def apply_sidebar(self):
        """Eingeklappt bleiben alle Symbole an derselben Stelle wie ausgeklappt: gleicher Knopf-Stil, nur ohne
        Text. So steht das Symbol immer am linken Rand des Knopfs und springt beim Umschalten nicht."""
        for key, b in self.nav.items():
            b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            b.setText("" if self.collapsed else "  " + self.nav_text[key].replace("&", "&&"))
        self.brand.setVisible(not self.collapsed)
        self.brand_icon.setVisible(not self.collapsed)
        self.theme_label.setVisible(not self.collapsed)
        self.theme_switch.set_compact(self.collapsed)
        self.theme_row.setContentsMargins(5 if self.collapsed else 8, 0, 0, 8)
        self.sidebar.setFixedWidth(SIDE_COLLAPSED if self.collapsed else SIDE_EXPANDED)

    def toggle_sidebar(self):
        self.collapsed = not self.collapsed
        self.settings.setValue("sidebar_collapsed", "true" if self.collapsed else "false")
        self.apply_sidebar()

    def showEvent(self, event):
        super().showEvent(event)
        QTimer.singleShot(0, self.fit_width)

    def fit_width(self):
        """Der Seitenbereich bekommt eine Mindestbreite, in die jede Seite ganz passt, denn waagrecht wird nicht
        gescrollt. Mit ausgeklappter Seitenleiste ist das Fenster mindestens 1000 breit, die Mindesthoehe gibt die
        Seitenleiste vor. Qt meldet beides aus dem Layout an den Fenstermanager, auch nach dem Ein- und Ausklappen.
        Erst nach dem Anzeigen gesetzt, weil die Seiten dann ihre echte Breite kennen."""
        area = self.stack.currentWidget()
        widest = max(self.stack.widget(i).widget().minimumSizeHint().width() for i in range(self.stack.count()))
        bar = area.width() - area.viewport().width()
        around = self.width() - self.stack.width() + SIDE_EXPANDED - self.sidebar.width()
        room = self.screen().availableGeometry().width() - around
        self.stack.setMinimumWidth(min(room, max(widest + bar, 1000 - around)))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        cap = max(220, round(self.height() * 0.42))    # Live-Ansicht nimmt hoechstens so viel Hoehe
        if hasattr(self, "panel") and cap != self.panel.cap:
            self.panel.cap = cap
            self.panel.arrange()

    def show_page(self, key):
        self.stack.setCurrentIndex(self.pages[key])
        self.page_title.setText(self.stack.widget(self.pages[key]).property("page_title") or "")
        self.nav[key].setChecked(True)
        if key == "triggers" and self.profile_state is None and not self.running and self.current() and \
                self.helper is not None and self.helper.state() == QProcess.ProcessState.Running:
            self.profile_read()                        # nur ohne neue Passwortabfrage automatisch

    def set_dot(self, color):
        self.dot_color = color
        self.badge.set_color(color)

    def part_wanted(self, name):
        """Vorne, Hinten oder Seiten in der Live-Ansicht an- oder abgewaehlt"""
        parts = toggle_part(self.panel.parts, name)
        self.settings.setValue("pad_parts", "+".join(x for x in PAD_PARTS if x in parts))
        self.view_changed()

    def view_changed(self, _i=None):
        parts = parse_parts(self.settings.value("pad_parts", "+".join(PAD_PARTS)))
        flat = not self.depth.on
        self.settings.setValue("pad_front", "front" if flat else "3d")
        for name, chip in self.chips.items():
            if chip.on != (name in parts):
                chip.set_on(name in parts, animate=self.isVisible())
            chip.setEnabled(not flat)                  # 2D zeigt immer dasselbe
            chip.update()
        self.panel.set_parts(parts, flat)

    def map_changed(self, key, cb):
        if not self.prof_loading:
            self.profile_values()[key] = cb.currentData()
            self.profile_changed()

    # ------------------------------------------------------------ Spielprofile
    def profile_values(self, name=False):
        """Werte des gewaehlten Profils (name=False) bzw. des genannten (None = Standard)"""
        name = self.prof_current if name is False else name
        return self.profiles["games"].get(name, self.profiles["default"]) if name else self.profiles["default"]

    def profile_active(self):
        """Welches Profil gilt gerade? -> Programmname oder None. Bei laufender Bridge sagt sie es selbst."""
        if self.running and self.bridge_profile is not None:
            return self.bridge_profile or None
        return profile_for(self.profiles, self.games)

    def profile_changed(self):
        self.prof_timer.start()                        # beim Ziehen eines Reglers nicht jedes Mal schreiben
        self.profile_summary()

    def profile_save(self):
        if save_profiles(self.profiles):
            self.send("profiles reload")

    def profile_keys(self):
        return [None] + sorted(self.profiles["games"], key=str.lower)

    def profile_refresh(self):
        """Liste, Auswahl oben und Uebersicht neu aufbauen. Das gerade geltende Profil ist markiert."""
        active = self.profile_active()
        keys = self.profile_keys()
        if self.prof_current not in keys:
            self.prof_current = None
        for widget in (self.prof_list, self.prof_combo):
            widget.blockSignals(True)
        self.prof_list.clear()
        self.prof_combo.clear()
        for key in keys:
            text = key or T("Standard")
            self.prof_list.addItem(text + ("   \u25cf " + T("gilt gerade") if key == active else ""))
            self.prof_combo.addItem(text)
        self.prof_list.setCurrentRow(keys.index(self.prof_current))
        self.prof_combo.setCurrentIndex(keys.index(self.prof_current))
        for widget in (self.prof_list, self.prof_combo):
            widget.blockSignals(False)
        missing = [g for g in self.games if g not in self.profiles["games"]]
        self.prof_add_btn.setEnabled(bool(missing))
        self.prof_add_btn.setToolTip(T("Legt ein Profil für {name} an.").format(name=missing[0]) if missing else
                                     T("Starte zuerst das Spiel, dann erscheint es hier."))
        self.profile_show()
        self.profile_summary()

    def profile_row(self, row):
        """Auswahl in der Liste der Seite Profile"""
        keys = self.profile_keys()
        if 0 <= row < len(keys):
            self.profile_select(keys[row])

    def profile_combo(self, index):
        """Auswahl oben in der Kopfzeile"""
        keys = self.profile_keys()
        if 0 <= index < len(keys):
            self.profile_select(keys[index])

    def profile_select(self, key):
        self.prof_current = key
        index = self.profile_keys().index(key)
        for widget, setter in ((self.prof_list, "setCurrentRow"), (self.prof_combo, "setCurrentIndex")):
            widget.blockSignals(True)
            getattr(widget, setter)(index)
            widget.blockSignals(False)
        self.profile_show()

    def profile_show(self):
        """Werte des gewaehlten Profils in die Regler, ohne dabei zu speichern"""
        values, name = self.profile_values(), self.prof_current
        self.prof_loading = True
        for key, sl in self.sliders.items():
            sl.setValue(int(values.get(key, PROFILE_DEFAULTS[key])))
        for key, cb in self.map_combos.items():
            cb.setCurrentIndex(max(0, cb.findData(values.get(key, PROFILE_DEFAULTS[key]))))
        self.prof_loading = False
        title = T("Im Spiel") + "  ·  " + T("Profil {name}").format(name=name or T("Standard"))
        for head in self.prof_titles:
            head.setText(title)
        self.prof_head.setText(name or T("Standard"))
        self.prof_when.setText(T("Gilt, solange {name} läuft.").format(name=name) if name else
                               T("Gilt, wenn kein Spiel mit eigenem Profil läuft."))
        self.prof_info.setText(self.profile_text(values))
        self.prof_del_btn.setEnabled(bool(name))
        self.prof_reset_btn.setText(T("Werte von Standard übernehmen") if name else T("Standardwerte"))

    def profile_text(self, v):
        names = {"touchpad": T("Touchpad-Klick"), "off": T("nichts"), "create": T("Create-Taste"),
                 "both": T("Touchpad-Klick und Create")}
        return T("Trigger-Vibration {a} % · Trigger-Takt {b} ms · Griff-Vibration {c} % · Audio-Haptik {d} %\n"
                 "AI-Taste: {e} · BACK-Taste: {f}").format(
            a=v["vib_scale"], b=v["min_interval"], c=v["rumble_scale"], d=v["audio_scale"],
            e=names.get(v["ai_button"], v["ai_button"]), f=names.get(v["back_button"], v["back_button"]))

    def profile_add(self):
        missing = [g for g in self.games if g not in self.profiles["games"]]
        if missing:
            self.profiles["games"][missing[0]] = dict(self.profiles["default"])
            self.prof_current = missing[0]
            self.profile_refresh()
            self.profile_changed()

    def profile_remove(self):
        question = T("Profil für {name} entfernen? Danach gilt dort wieder Standard.").format(name=self.prof_current)
        if self.prof_current and self.confirm(T("Profil entfernen"), question):
            self.profiles["games"].pop(self.prof_current, None)
            self.prof_current = None
            self.profile_refresh()
            self.profile_changed()

    def profile_summary(self):
        """Kachel auf der Uebersicht: welches Profil gerade gilt"""
        self.st["profile"].setText(self.profile_active() or T("Standard"))
        if hasattr(self, "prof_info"):
            self.prof_info.setText(self.profile_text(self.profile_values()))

    def style_changed(self, _i=None):
        self.style_name = self.style_combo.currentData() or "adwaita"
        self.accent_name = self.accent_combo.currentData() or "blue"
        self.accent_combo.setEnabled(self.style_name != "violet")
        self.settings.setValue("style", self.style_name)
        self.settings.setValue("accent", self.accent_name)
        self.apply_theme()
        self.glow_changed()                            # "Akzentfarbe" folgt dem neuen Stil

    def desktop_entry(self, on):
        """Eintrag im Anwendungsmenue anlegen oder entfernen (nur die eigene Datei im eigenen Ordner)."""
        def q(text):
            return '"' + str(text).replace("\\", "\\\\").replace('"', '\\"').replace("`", "\\`").replace("$", "\\$") + '"'
        if APPIMAGE:
            command = q(APPIMAGE)
        else:                                          # sys.executable: dort ist PySide6 installiert, auch im venv
            command = f"{q(sys.executable or PYTHON)} {q(Path(__file__).resolve())}"
        try:
            if on:
                DESKTOP_FILE.parent.mkdir(parents=True, exist_ok=True)
                DESKTOP_FILE.write_text(
                    "[Desktop Entry]\nType=Application\nName=KP70 Bridge\n"
                    f"Comment={T('Beitong KP70B als DualSense unter Linux')}\n"
                    f"Exec={command}\nIcon={APP_ICON}\nTerminal=false\n"
                    "Categories=Game;Settings;HardwareSettings;\nStartupWMClass=kp70-bridge\nX-KP70-Bridge=true\n",
                    encoding="utf-8")
            elif DESKTOP_FILE.is_file() and "X-KP70-Bridge=true" in DESKTOP_FILE.read_text(encoding="utf-8"):
                DESKTOP_FILE.unlink()
        except OSError as e:
            self.desktop_note.setText(T("Fehlgeschlagen: {error}").format(error=e))
        self.tog_desktop.set_on(DESKTOP_FILE.is_file())

    # ------------------------------------------------------------ Systembereich (Tray)
    def tray_text(self):
        if not self.tray_ok:
            return T("Kein Systembereich gefunden. Die App wird beim Schließen beendet.")
        return T("Das Fenster verschwindet, die Bridge läuft weiter. Öffnen und Beenden über das Symbol im "
                 "Systembereich.")

    def set_close_to_tray(self, on):
        self.settings.setValue("on_close", "tray" if on else "quit")
        self.apply_close_mode()

    def apply_close_mode(self):
        """Das Symbol im Systembereich gibt es nur, solange Schliessen das Fenster dorthin legt."""
        on = self.tray_ok and self.settings.value("on_close", "tray") == "tray"
        self.tog_tray.set_on(on, animate=self.isVisible())
        if on and self.tray is None:
            self.make_tray()
        if self.tray is not None:
            self.tray.setVisible(on)
        self.update_buttons()

    def make_tray(self):
        self.tray = QSystemTrayIcon(app_icon(), self)
        self.tray.setToolTip("KP70 Bridge")
        menu = QMenu(self)
        menu.addAction(T("Fenster öffnen")).triggered.connect(self.show_from_tray)
        self.tray_run = menu.addAction(T("Stopp") if self.running else T("Start"))
        self.tray_run.triggered.connect(self.toggle)
        self.tray_run.setEnabled(self.start_btn.isEnabled())
        menu.addSeparator()
        menu.addAction(T("Beenden")).triggered.connect(self.quit_app)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self.tray_clicked)

    def tray_clicked(self, reason):
        if reason != QSystemTrayIcon.ActivationReason.Trigger:
            return
        if self.isActiveWindow():                      # vorne: verstecken, sonst nach vorne holen
            self.hide()
        else:
            self.show_from_tray()

    def show_from_tray(self):
        self.showNormal() if self.isMinimized() else self.show()
        self.raise_()
        self.activateWindow()

    def quit_app(self):
        """Wirklich beenden, auch wenn das Fenster gerade im Systembereich liegt"""
        self.quitting = True
        self.shutdown()
        QApplication.quit()

    def running_hint(self):
        if self.proc is None:
            return T("Läuft als Dienst. Die App kann geschlossen werden, die Bridge läuft weiter.")
        if self.tray is not None and self.tray.isVisible():
            return T("Beim Schließen bleibt die App im Systembereich, die Bridge läuft weiter.")
        return T("Die Bridge läuft, solange diese App offen ist.")

    def first_start(self):
        """Beim ersten Start: Eintrag im Anwendungsmenue? Was passiert beim Schliessen?"""
        box = QDialog(self)
        box.setWindowTitle("KP70 Bridge")
        box.setMinimumWidth(480)
        lay = QVBoxLayout(box)
        lay.setContentsMargins(24, 22, 24, 20)
        lay.setSpacing(16)
        head = QLabel(T("Willkommen bei KP70 Bridge"))
        head.setObjectName("value")
        lay.addWidget(head)
        lay.addWidget(muted(T("Zwei Fragen vorab. Beides lässt sich später unter Einstellungen → App ändern.")))
        menu_tog, tray_tog = Toggle(), Toggle()
        for tog, on, title, text in (
                (menu_tog, True, T("Im Anwendungsmenü anzeigen"),
                 T("Die App erscheint mit eigenem Symbol in der Suche und lässt sich an die Leiste anheften.")),
                (tray_tog, self.tray_ok, T("Beim Schließen im Hintergrund weiterlaufen"), self.tray_text())):
            tog.set_colors(self.colors())
            tog.set_on(on, animate=False)
            tog.requested.connect(tog.set_on)
            line, _ = switch_line(tog, title, text)
            lay.addLayout(line)
        tray_tog.setEnabled(self.tray_ok)
        done = QPushButton(T("Fertig"))
        done.setObjectName("start")
        done.setFixedHeight(38)
        done.clicked.connect(box.accept)
        lay.addWidget(done, 0, Qt.AlignmentFlag.AlignRight)
        box.exec()                                     # auch Schliessen ueber das Fenster-X uebernimmt die Schalter
        self.settings.setValue("first_start", "done")
        if menu_tog.on != DESKTOP_FILE.is_file():
            self.desktop_entry(menu_tog.on)
        self.set_close_to_tray(tray_tog.on)

    def glow_changed(self, _i=None):
        val = self.glow_combo.currentData() or ""
        self.settings.setValue("glow_color", val)
        for pad in self.pads:
            pad.set_glow_color(val)

    def change_language(self, _index):
        global LANG
        lang = self.lang_combo.currentData()
        self.settings.setValue("lang", lang)
        if self.running:
            self.lang_note.setText(T("Wird beim nächsten Start der App übernommen."))
            return
        LANG = lang
        geo, maxed = self.geometry(), self.isMaximized()
        # zuerst das neue Fenster: Es steht dann in CURRENT, und das Schliessen dieses Fensters beendet die App nicht
        win = Window()
        win.setGeometry(geo)
        win.show_page("settings")
        win.showMaximized() if maxed else win.show()
        self.quitting = True
        self.close()
        self.deleteLater()

    # ------------------------------------------------------------ Controller und Status
    def scan(self):
        cons = find_controllers()
        if self.controllers is not None and [(c["usb"], c["xinput"], c["hidraw"]) for c in cons] == \
                [(c["usb"], c["xinput"], c["hidraw"]) for c in self.controllers]:
            return
        keep = self.current().get("usb") if self.current() else None
        self.controllers = cons
        self.combo.blockSignals(True)
        self.combo.clear()
        for c in cons:
            short = "KP70B" if "KP70" in c["name"].upper() else c["name"]
            self.combo.addItem(f"{short}  ·  {T(c['link'])}")
            self.combo.setItemData(self.combo.count() - 1, c["name"], Qt.ItemDataRole.ToolTipRole)
        if not cons:
            self.combo.addItem(T("Kein Controller gefunden"))
        for i, c in enumerate(cons):
            if c["usb"] == keep:
                self.combo.setCurrentIndex(i)
        self.combo.blockSignals(False)
        self.update_buttons()

    def scan_games(self):
        if self.isVisible() and self.hidden():
            return
        games = find_games()
        self.st["game"].setText("  ·  ".join(games[:3]) if games else T("keines erkannt"))
        if games != self.games:
            self.games = games
            self.profile_refresh()

    def refresh_info(self):
        c = self.current()
        key = (c["usb"], c["hidraw"], self.running) if c else (None, None, self.running)
        if key == self.info_key:
            return
        self.info_key = key
        t = self.info_tiles
        if not c:
            for k in t:
                t[k].set_text("-")
            return
        usb = c["usb"] if os.path.isdir(c["usb"]) else None
        vid, pid = usb_attr(usb, "idVendor"), usb_attr(usb, "idProduct")
        bcd = usb_attr(usb, "bcdDevice")
        speed = usb_attr(usb, "speed")
        t["name"].set_text(c["name"])
        t["maker"].set_text(usb_attr(usb, "manufacturer") or "-")
        t["link"].set_text(T(c["link"]))
        t["ids"].set_text(f"0x{vid.upper()}:0x{pid.upper()}" if vid else "-")
        try:
            fw = f"{int(bcd[:2], 16)}.{bcd[2:]}" if len(bcd) == 4 else (bcd or "-")
        except ValueError:
            fw = bcd
        t["fw"].set_text(fw)
        t["mode"].set_text("XInput" if c["xinput"] else T("anderer Modus (nicht XInput)"))
        t["hidraw"].set_text(c["hidraw"] or "-")
        t["event"].set_text(find_pad_event(usb) or "-")
        t["usb"].set_text(T("{speed} Mbit/s, Bus {bus} Gerät {dev}").format(
            speed=speed, bus=usb_attr(usb, "busnum"), dev=usb_attr(usb, "devnum")) if speed else "-")
        t["serial"].set_text(usb_attr(usb, "serial") or T("keine"))
        t["battery"].set_text(T("wird noch nicht ausgelesen"))

    def update_path_note(self):
        self.path_note.setText(T("Die Tests gehen über den virtuellen DualSense (Seite Fehlersuche).")
                               if self.via_ds() else T("Die Tests gehen direkt an den Controller."))

    def set_info(self, text, problem=True):
        """Hinweis zum Controller: bei einem Problem unter der Kopfzeile, sonst nur als Tooltip"""
        self.ctrl_info.setText(text)
        self.ctrl_info.setVisible(problem)
        self.header.setToolTip(text)

    def update_buttons(self):
        c = self.current()
        if self.running:
            self.start_btn.setEnabled(True)
            self.set_info(self.running_hint())
        elif not c:
            self.start_btn.setEnabled(False)
            self.set_info(T("Controller einschalten bzw. Kabel oder Dongle anstecken. "
                                     "Die Liste aktualisiert sich von selbst."))
        elif not c["xinput"]:
            self.start_btn.setEnabled(False)
            self.set_info(T("Gefunden, aber nicht im XInput-Modus. Die Bridge braucht den XInput-Modus "
                                     "(Übersicht → Automatisch starten → XInput-Modus halten)."))
        else:
            self.start_btn.setEnabled(True)
            self.set_info(T("Bereit") + f" · XInput · {T(c['link'])} · {c['hidraw']}", problem=False)
        self.combo.setEnabled(not self.running and bool(self.controllers))
        ready = self.running or bool(c and c["xinput"])
        for b in self.test_btns:
            b.setEnabled(ready)
        self.audio_btn.setEnabled(self.running)
        self.replay_btn.setEnabled(self.running and self.scene_list.currentRow() >= 0)
        self.path_ds.setEnabled(self.running)
        if not self.running and self.path_ds.isChecked():
            self.path_direct.setChecked(True)
        prof_ok = bool(c and c["xinput"]) and not self.running
        for b in (self.prof_read_btn, self.prof_write_btn, self.prof_default_btn):
            b.setEnabled(prof_ok)
        self.prof_restore_btn.setEnabled(prof_ok and self.last_backup() is not None)
        if self.running:
            self.prof_note.setText(T("Zum Lesen und Schreiben des Speichers die Bridge stoppen."))
        if self.tray is not None:
            self.tray_run.setEnabled(self.start_btn.isEnabled())
        self.update_path_note()
        self.refresh_info()

    def set_running(self, on, text=None):
        self.running = on
        self.start_btn.setText(T("Stopp") if on else T("Start"))
        self.start_btn.setObjectName("stop" if on else "start")
        self.start_btn.style().unpolish(self.start_btn)
        self.start_btn.style().polish(self.start_btn)
        self.state.setText(text or (T("läuft") if on else T("gestoppt")))
        if self.tray is not None:
            self.tray.setToolTip("KP70 Bridge · " + self.state.text())
            self.tray_run.setText(T("Stopp") if on else T("Start"))
        self.set_dot("#d9a300" if on else "#9a9a9a")
        if not on:
            self.bridge_profile = None
            for pad in self.pads:
                pad.set_active(False)
            for key, lab in self.st.items():
                if key not in ("game", "profile"):
                    lab.setText("-")
        self.update_buttons()

    # ------------------------------------------------------------ Bridge
    def service_mode(self):
        return bool(self.setup.get("bridge"))

    def systemctl(self, verb):
        proc = QProcess(self)
        proc.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)

        def done(code, _status):
            out = bytes(proc.readAll().data()).decode(errors="replace").strip()
            if code != 0:
                self.log.appendPlainText(f"systemctl {verb} {SERVICE}: " + (out or T("fehlgeschlagen")))
                self.state.setText(T("Fehler, siehe Protokoll"))
                self.set_dot("#9a9a9a")
            elif verb == "stop":
                self.sock_closed()

        proc.finished.connect(done)
        proc.start("systemctl", [verb, SERVICE])

    def start(self):
        c = self.current()
        if not c or not c["xinput"]:
            return
        if self.service_mode():
            self.stop_helper()
            self.state.setText(T("startet …"))
            self.set_dot("#d9a300")
            self.systemctl("start")
            QTimer.singleShot(700, self.sock_try)
            return
        if not BRIDGE.is_file():
            QMessageBox.warning(self, "KP70 Bridge", T("{name} liegt nicht im Ordner {folder}.").format(
                name=BRIDGE.name, folder=BRIDGE.parent))
            return
        if os.geteuid() == 0:
            QMessageBox.warning(self, "KP70 Bridge", T("Bitte als normaler Nutzer starten, nicht mit sudo."))
            return
        self.stop_helper()
        args = [PYTHON, "-u", for_root(BRIDGE), "--control", "--user", str(os.getuid()), "--rumble", "hid",
                "--kp-hidraw", c["hidraw"]]
        save_profiles(self.profiles)
        args += ["--profiles", str(PROFILES_FILE)]      # die Bridge waehlt das Profil zum laufenden Spiel
        self.log.clear()
        self.scenes = []
        self.scene_list.clear()
        self.t_base = None
        self.buf = b""
        self.proc = QProcess(self)
        self.proc.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.proc.readyReadStandardOutput.connect(self.read_output)
        self.proc.finished.connect(self.finished)
        self.proc.errorOccurred.connect(self.proc_error)
        self.proc.start("pkexec", args)
        self.set_running(True, T("startet, bitte Passwort bestätigen"))

    def stop(self):
        if self.proc is None and self.sock_connected():
            self.state.setText(T("wird beendet"))
            self.charge_timer.stop()
            self.replay_timer.stop()
            self.systemctl("stop")
            return
        if self.proc is None:
            return
        self.state.setText(T("wird beendet"))
        self.charge_timer.stop()
        self.replay_timer.stop()
        self.send("quit")
        proc = self.proc
        QTimer.singleShot(3000, lambda: proc.closeWriteChannel() if proc is self.proc else None)

    def read_output(self):
        self.buf += bytes(self.proc.readAllStandardOutput().data())
        self.handle_buffer()

    def handle_buffer(self):
        while b"\n" in self.buf:
            raw, self.buf = self.buf.split(b"\n", 1)
            line = raw.decode(errors="replace").rstrip()
            if line.startswith("@hello ") or line.startswith("@profile "):
                continue
            if line.startswith("@input "):
                try:
                    d = json.loads(line[7:])
                    self.bridge_input = d.get("in") or empty_input()
                    self.bridge_eff = {k: (m, vals) for k, (m, vals) in (d.get("eff") or {}).items()}
                    self.bridge_grip = tuple(d.get("grip") or (0, 0))
                except (ValueError, TypeError):
                    pass
                continue
            if line.startswith("@status "):
                try:
                    self.show_status(json.loads(line[8:]))
                except ValueError:
                    pass
            elif line:
                self.log.appendPlainText(line)
                m = DS_LINE.match(line)
                if m and time.monotonic() > self.own_until:
                    self.record(float(m.group(1)), m.group(2), m.group(3).replace(" ", ""))
                    self.update_buttons()
                if "Virtueller DualSense erstellt" in line:
                    self.state.setText(T("läuft"))
                    self.set_dot("#2e9e5b")
                    for pad in self.pads:
                        pad.set_active(True)

    def show_status(self, s):
        if "profile" in s and s["profile"] != self.bridge_profile:
            self.bridge_profile = s["profile"]
            self.profile_refresh()
        age = s.get("out_age")
        if age is None:
            self.st["out"].setText(T("noch keine"))
        elif age < 2:
            self.st["out"].setText(T("gerade aktiv"))
        elif age < 90:
            self.st["out"].setText(T("zuletzt vor {n} s").format(n=int(age)))
        else:
            self.st["out"].setText(T("zuletzt vor {n} min").format(n=int(age // 60)))
        self.st["sink"].setText(T(SINK_NAMES.get(s.get("sink"), str(s.get("sink")))) if s.get("audio") else T("aus"))
        self.st["trig"].setText(T("links {l} · rechts {r}").format(
            l=T(MODE_NAMES.get(s.get("L"), str(s.get("L")))), r=T(MODE_NAMES.get(s.get("R"), str(s.get("R"))))))
        grip = s.get("grip") or [0, 0]
        self.st["grip"].setText(T("aus") if not any(grip) else
                                T("schwer {h}  ·  fein {f}").format(h=grip[0], f=grip[1]))

    def finished(self, code, _status):
        rest = self.buf.decode(errors="replace").strip()
        if rest:
            self.log.appendPlainText(rest)
        self.proc = None
        self.bridge_eff = {}
        self.bridge_grip = (0, 0)
        self.set_running(False)
        if code in (126, 127):
            self.log.appendPlainText(T("Start abgebrochen: Passwortabfrage nicht bestätigt."))
        elif code != 0:
            self.log.appendPlainText(T("Bridge beendet mit Code {code}.").format(code=code))
            self.show_page("debug")

    def proc_error(self, _err):
        if self.proc is not None and self.proc.state() == QProcess.ProcessState.NotRunning:
            self.log.appendPlainText(T("pkexec konnte nicht gestartet werden (Paket polkit installiert?)."))
            self.proc = None
            self.set_running(False)
            self.show_page("debug")

    # ------------------------------------------------------------ Hilfsprozess (ohne Bridge, als root)
    def helper_send(self, line):
        """Befehl an den Direktmodus der Bridge (startet ihn bei Bedarf, einmal Passwort)."""
        if self.helper is None or self.helper.state() == QProcess.ProcessState.NotRunning:
            c = self.current()
            if not c or not c["xinput"] or not BRIDGE.is_file():
                return False
            self.helper_buf = b""
            self.helper = QProcess(self)
            self.helper.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
            self.helper.readyReadStandardOutput.connect(self.helper_output)
            self.helper.start("pkexec", [PYTHON, "-u", for_root(BRIDGE), "--direct", "--kp-hidraw", c["hidraw"]])
        self.helper.write((line + "\n").encode())
        return True

    def direct(self, line):
        """Testbefehl direkt an den KP70B: ueber die laufende Bridge, sonst ueber den Direktmodus."""
        if (self.proc is not None and self.proc.state() == QProcess.ProcessState.Running) or self.sock_connected():
            self.send(line)
        else:
            self.helper_send(line)

    def helper_output(self):
        if self.helper is None:
            return
        self.helper_buf += bytes(self.helper.readAllStandardOutput().data())
        while b"\n" in self.helper_buf:
            raw, self.helper_buf = self.helper_buf.split(b"\n", 1)
            line = raw.decode(errors="replace").rstrip()
            if line.startswith("@profile "):
                try:
                    self.on_profile(json.loads(line[9:]))
                except ValueError:
                    pass
            elif line:
                self.log.appendPlainText(line)
                if line.startswith("[!]") and "profile" in line.lower():
                    self.prof_status.setText(line)

    def stop_helper(self):
        if self.helper is not None and self.helper.state() != QProcess.ProcessState.NotRunning:
            self.helper.write(b"quit\n")
            self.helper.closeWriteChannel()
            self.helper.waitForFinished(2000)
        self.helper = None

    # ------------------------------------------------------------ Tests
    def via_ds(self):
        return self.running and self.path_ds.isChecked()

    def ds_write(self, side, block=None, motors=None):
        """Einen DualSense-Output-Report an den virtuellen DualSense schreiben, so wie ein Spiel."""
        node = find_virtual_ds()
        if not node:
            self.log.appendPlainText(T("Virtueller DualSense nicht gefunden."))
            return False
        self.own_until = max(self.own_until, time.monotonic() + 0.5)
        r = bytearray(48)
        r[0] = 0x02
        if block is not None:
            if side in ("R", "both"):
                r[1] |= 0x04
                r[11:22] = block
            if side in ("L", "both"):
                r[1] |= 0x08
                r[22:33] = block
        if motors is not None:
            r[1] |= 0x01
            r[3], r[4] = motors[1], motors[0]              # [3] fein, [4] schwer
        try:
            fd = os.open(node, os.O_WRONLY | os.O_NONBLOCK)
            try:
                os.write(fd, bytes(r))
            finally:
                os.close(fd)
            return True
        except OSError as e:
            self.log.appendPlainText(T("Kein Schreibzugriff auf {node} ({err}). Der Test über den virtuellen "
                                       "DualSense braucht Zugriff wie ein Spiel.").format(node=node, err=e.strerror))
            self.show_page("debug")
            return False

    def trig(self, mode, seconds, *vals):
        side = self.side()
        if self.via_ds():
            if self.ds_write(side, ds_block(mode, vals)):
                QTimer.singleShot(int(seconds * 1000), lambda: self.ds_write(side, DS_OFF))
        else:
            self.set_local(side, mode, vals, seconds)
            self.direct(f"test trig {side} {mode} {seconds} " + " ".join(str(v) for v in vals))

    def test_effect(self):
        self.charge_timer.stop()
        self.trig(self.test_editor.mode(), self.test_secs.value(), *self.test_editor.values())

    def test_off(self):
        self.charge_timer.stop()
        self.trig("default", 0.1)

    def scene_text(self, sc):
        names = {0x26: T("Vibration"), 0x21: T("Widerstand"), 0x25: T("Druckpunkt")}
        parts = []
        for side, label in (("R", T("rechts")), ("L", T("links"))):
            kinds = []
            for _t, s, block in sc:
                n = names.get(int(block[:2], 16))
                if s == side and n and n not in kinds:
                    kinds.append(n)
            if kinds:
                parts.append(f"{label} {' + '.join(kinds)}")
        clock = time.strftime("%H:%M:%S", time.localtime(self.t_base + sc[0][0]))
        return (f"{clock}   ·   {sc[-1][0] - sc[0][0]:.1f} s   ·   " + T("{n} Befehle").format(n=len(sc))
                + "   ·   " + (", ".join(parts) or T("nur Aus-Befehle")))

    def audio_test(self):
        """Testton auf die Haptik-Kanaele des virtuellen Sinks spielen (als Nutzer, ohne Root)."""
        if self.pacat is not None and self.pacat.state() != QProcess.ProcessState.NotRunning:
            return
        self.pacat = QProcess(self)
        proc = self.pacat

        def feed():
            proc.write(haptic_test_tone())
            proc.closeWriteChannel()

        def failed(_err):
            self.log.appendPlainText(T("pacat konnte nicht gestartet werden (Paket libpulse installiert?)."))

        proc.started.connect(feed)
        proc.errorOccurred.connect(failed)
        proc.start("pacat", ["--playback", "-d", DS_SINK, "--format=s16le", "--rate=48000", "--channels=4",
                             "--channel-map=front-left,front-right,rear-left,rear-right", "--raw",
                             "--latency-msec=20"])

    # ------------------------------------------------------------ Profil-Speicher
    def last_backup(self):
        try:
            files = sorted(PROFILE_DIR.glob("*.json"))
        except OSError:
            return None
        return files[-1] if files else None

    def profile_read(self):
        if self.running:
            return
        self.prof_status.setText(T("Lese den Speicher … (beim ersten Mal Passwort bestätigen)"))
        if not self.helper_send("profile read"):
            self.prof_status.setText(T("Kein Controller im XInput-Modus gefunden."))

    def profile_cmd(self, cfg):
        parts = []
        for side in ("L", "R"):
            mode, vals = cfg[side]
            parts.append(f"{side}={mode}" + (":" + ",".join(str(int(v)) for v in vals) if vals else ""))
        return "profile write " + " ".join(parts)

    def confirm(self, title, text):
        box = QMessageBox(self)
        box.setWindowTitle(title)
        box.setText(text)
        box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(QMessageBox.StandardButton.Cancel)
        return box.exec() == QMessageBox.StandardButton.Yes

    def profile_write(self):
        cfg = {s: (ed.mode(), ed.values()) for s, ed in self.prof_editors.items()}
        before = self.profile_state or {}
        text = (T("Bisher:") + f"\n  L: {state_text(before.get('L'))}\n  R: {state_text(before.get('R'))}\n\n"
                + T("Neu:") + f"\n  L: {state_text(list(cfg['L']))}\n  R: {state_text(list(cfg['R']))}"
                + "\n\n" + T("Der bisherige Zustand wird vorher gesichert. Rückweg: \"Letzte Sicherung "
                             "zurückschreiben\" oder \"Auf Standard zurücksetzen\".\n\nJetzt dauerhaft speichern?"))
        if not self.confirm(T("Dauerhaft speichern"), text):
            return
        self.prof_status.setText(T("Schreibe …"))
        self.helper_send(self.profile_cmd(cfg))

    def profile_default(self):
        text = T("Beide Trigger im Speicher auf Standard setzen (genau die Befehle, die Beitongs App bei "
                 "\"Default\" sendet)? Der bisherige Zustand wird vorher gesichert.")
        if not self.confirm(T("Auf Standard zurücksetzen"), text):
            return
        self.prof_status.setText(T("Schreibe …"))
        self.helper_send("profile default")

    def profile_restore(self):
        path = self.last_backup()
        if path is None:
            return
        try:
            data = json.loads(path.read_text())
            state = data["state"]
            cfg = {s: (state[s][0], state[s][1]) for s in ("L", "R")}
        except (OSError, ValueError, KeyError, TypeError):
            self.prof_status.setText(T("Sicherung nicht lesbar: {p}").format(p=path))
            return
        if any(m not in EFFECT_PARAMS and m != "default" for m, _v in cfg.values()):
            self.prof_status.setText(T("Die Sicherung enthält einen unbekannten Modus und wird nicht geschrieben."))
            return
        text = (T("Sicherung vom {t} zurückschreiben?").format(t=path.stem) +
                f"\n\n  L: {state_text(state['L'])}\n  R: {state_text(state['R'])}")
        if not self.confirm(T("Letzte Sicherung zurückschreiben"), text):
            return
        self.prof_status.setText(T("Schreibe …"))
        self.helper_send(self.profile_cmd(cfg))

    def on_profile(self, info):
        tag, state = info.get("tag"), info.get("state") or {}
        if not info.get("ok"):
            self.prof_status.setText(T("Speicher nicht vollständig lesbar."))
            return
        if tag == "before":
            try:
                PROFILE_DIR.mkdir(parents=True, exist_ok=True)
                path = PROFILE_DIR / (time.strftime("%Y-%m-%d_%H-%M-%S") + ".json")
                path.write_text(json.dumps({"state": state, "raw": info.get("raw")}, indent=1))
                self.log.appendPlainText(T("Sicherung gespeichert: {p}").format(p=path))
            except OSError as e:
                self.log.appendPlainText(T("Sicherung fehlgeschlagen: {e}").format(e=e))
            return
        self.profile_state = state
        for side in ("L", "R"):
            self.prof_tiles[side].set_text(state_text(state.get(side)))
            mode, vals = (state.get(side) or ["default", []])[:2]
            self.prof_editors[side].set_effect(mode, vals)
        if tag == "after":
            wanted = info.get("wanted")
            ok = wanted is None or all(state.get(s, [None])[0] == wanted[s][0] for s in ("L", "R"))
            self.prof_status.setText(T("Gespeichert und zur Kontrolle neu ausgelesen.") if ok else
                                     T("Geschrieben, aber der Speicher meldet etwas anderes. Bitte Protokoll ansehen."))
            self.log.appendPlainText("@profile " + json.dumps(info))
        else:
            self.prof_status.setText(T("Ausgelesen um {t}.").format(t=time.strftime("%H:%M:%S")))
        self.update_buttons()

    def current(self):
        i = self.combo.currentIndex()
        cons = self.controllers or []
        return cons[i] if 0 <= i < len(cons) else None

    def toggle(self):
        if self.running:
            self.stop()
        else:
            self.start()

    def send(self, line):
        if self.proc is not None and self.proc.state() == QProcess.ProcessState.Running:
            self.proc.write((line + "\n").encode())
        elif self.sock_connected():
            self.sock.write((line + "\n").encode())
            self.sock.flush()

    # ------------------------------------------------------------ Verbindung zur Dienst-Bridge
    def sock_connected(self):
        return self.sock.state() == QLocalSocket.LocalSocketState.ConnectedState

    def sock_try(self):
        if self.proc is not None or not self.service_mode():
            return
        path = self.setup.get("socket") or "/run/kp70/bridge.sock"
        if self.sock.state() == QLocalSocket.LocalSocketState.UnconnectedState and os.path.exists(path):
            self.sock.connectToServer(path)

    def sock_opened(self):
        self.stop_helper()
        self.buf = b""
        self.log.clear()
        self.scenes = []
        self.scene_list.clear()
        self.t_base = None
        self.set_running(True, T("läuft im Hintergrund"))
        self.set_dot("#2e9e5b")                        # der Socket entsteht erst, wenn der DualSense steht
        for pad in self.pads:
            pad.set_active(True)
        self.profile_save()                            # die Dienst-Bridge liest die Profile neu

    def sock_read(self):
        self.buf += bytes(self.sock.readAll().data())
        self.handle_buffer()

    def sock_closed(self):
        if self.proc is not None or not self.running:
            return
        self.bridge_eff = {}
        self.bridge_grip = (0, 0)
        self.set_running(False)

    # ------------------------------------------------------------ Autostart einrichten
    def refresh_setup(self):
        self.setup = setup_status() or {}
        st = self.setup
        self.tog_xinput.set_on(bool(st.get("xinput")), animate=False)
        self.tog_bridge.set_on(bool(st.get("bridge")), animate=False)
        busy = self.setup_proc is not None
        for t in self.toggles:
            t.setEnabled(bool(st) and not busy)
        if not st:
            self.setup_note.setText(T("{name} fehlt im Ordner der App, Einrichtung nicht möglich.").format(
                name=SETUP.name))
        elif st.get("bridge"):
            names = {"active": "läuft", "inactive": "wartet auf den Controller", "failed": "Fehler (siehe "
                     "journalctl -u kp70-bridge)", "activating": "startet", "deactivating": "wird beendet"}
            self.setup_note.setText(T("Eingerichtet für Nutzer {user}. Dienst: {state}.").format(
                user=st.get("user") or "?", state=T(names.get(st.get("service"), str(st.get("service"))))))
        else:
            self.setup_note.setText("")
        self.setup_update_btn.setVisible(bool(st.get("bridge_update") or st.get("xinput_update")))
        self.sock_try()

    def setup_files_text(self, files):
        return "\n".join(f"  {p}: {T(state)}" for p, state in files.items())

    def setup_refresh(self):
        """Vorhandene Einrichtung auf den Stand dieser App bringen"""
        self.setup_change("bridge" if self.setup.get("bridge") else "xinput", True)

    def setup_change(self, what, on):
        st = self.setup or {}
        if not st or self.setup_proc is not None:
            return
        if what == "bridge" and on and self.proc is not None:
            QMessageBox.information(self, "KP70 Bridge", T("Bitte zuerst die Bridge oben stoppen."))
            return
        xf, bf = st.get("xinput_files", {}), st.get("bridge_files", {})
        if what == "xinput" and on:
            args, title = ["install", "xinput"], T("XInput-Modus halten")
            change = T("Angelegt werden:") + "\n" + self.setup_files_text(xf)
        elif what == "xinput":
            args, title = ["uninstall", "all"], T("XInput-Modus halten")
            change = T("Gelöscht werden (auch der Bridge-Dienst, er braucht den XInput-Modus):") + "\n" + \
                self.setup_files_text({**xf, **bf})
        elif on:
            args, title = ["install", "bridge"], T("Als DualSense starten")
            change = (T("Angelegt bzw. aktualisiert werden:") + "\n" + self.setup_files_text(bf)
                      + ("" if st.get("xinput") else "\n" + self.setup_files_text(xf)))
        else:
            args, title = ["uninstall", "bridge"], T("Als DualSense starten")
            change = T("Der Dienst wird gestoppt, gelöscht werden:") + "\n" + self.setup_files_text(bf)
        text = (T("Hinter jeder Datei steht ihr Ist-Zustand.") + "\n\n" + change + "\n\n"
                + T("Rückweg: den Schalter wieder umlegen oder \"sudo python3 kp70_setup.py uninstall all\".")
                + "\n\n" + T("Fortfahren? (fragt einmal nach dem Passwort)"))
        if not self.confirm(title, text):
            return
        if what == "bridge" and not on and self.sock_connected():
            self.sock.abort()
        self.setup_proc = QProcess(self)
        self.setup_proc.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        proc = self.setup_proc

        def output():
            text_ = bytes(proc.readAllStandardOutput().data()).decode(errors="replace").rstrip()
            if text_:
                self.log.appendPlainText(text_)

        def done(code, _status):
            output()
            self.setup_proc = None
            if code in (126, 127):
                self.setup_note.setText(T("Abgebrochen: Passwortabfrage nicht bestätigt."))
            elif code != 0:
                self.setup_note.setText(T("Fehlgeschlagen, siehe Protokoll."))
            self.refresh_setup()
            if code == 0 and args == ["install", "bridge"] and not self.running:
                c = self.current()
                if c and c["xinput"]:                 # Controller ist schon da: Dienst gleich starten
                    self.start()
            self.update_buttons()
            if code not in (0, 126, 127):
                self.show_page("debug")

        proc.readyReadStandardOutput.connect(output)
        proc.finished.connect(done)
        for t in self.toggles:
            t.setEnabled(False)
        self.setup_note.setText(T("Richte ein …"))
        proc.start("pkexec", [PYTHON, for_root(SETUP)] + args)

    def hidden(self):
        """Fenster minimiert oder nicht zu sehen? Dann nichts auslesen und nichts zeichnen."""
        handle = self.windowHandle()
        return not self.isVisible() or self.isMinimized() or (handle is not None and not handle.isExposed())

    def input_tick(self):
        if self.hidden():
            if self.reader.fd is not None and self.running:
                self.reader.close()
            return
        if self.running:
            self.reader.close()                            # die Bridge greift das Geraet, Werte kommen von ihr
            self.reader.retry = time.monotonic() + 1.5
            inp, grip = self.bridge_input, self.bridge_grip
        else:
            c = self.current()
            if c:
                self.reader.ensure(c["usb"])
                self.reader.ensure_hid(c["hidraw"])
                self.reader.poll()
            else:
                self.reader.close()
            inp = self.reader.state if self.reader.fd is not None else empty_input()
            grip = (0, 0)
        no_pad = self.reader.error == "perm"
        no_ai = self.reader.fd is not None and self.reader.hid_error == "perm"
        if no_pad or no_ai:
            self.input_hint.setText(self.hint_pad if no_pad else self.hint_ai)
        self.input_hint.setVisible(not self.running and (no_pad or no_ai))
        for pad in self.pads:
            pad.set_input(inp, grip)
        for side, key in (("L", "lt"), ("R", "rt")):
            eff = self.effect_for(side)
            for v in self.views[side]:
                v.set_data(inp.get(key, 0), eff)
        color, state = self.panel.front.glow_color, pad_state(inp)
        for view in self.side_views:
            view.set_state(state, color)
        if self.button_check.isVisible():
            pressed = state[1] | {k for k, on in (("lt", inp.get("lt", 0) >= 200), ("rt", inp.get("rt", 0) >= 200)) if on}
            self.button_check.set_data(pressed, color, bool(inp.get("split")))
            self.check_note.setText(T("Bei laufender Bridge sind M1 bis M6 nicht von A, B, X, Y, L3 und R3 zu "
                                      "unterscheiden, und PROFILE fehlt. Für den ganzen Check die Bridge stoppen.")
                                    if self.running else T("Jede Taste einmal drücken, LT und RT ganz durch."))
        now = time.monotonic()
        if now - self.rate_t > 0.5:
            self.rate_t = now
            rate = None if self.running else self.reader.rate()
            self.info_tiles["rate"].set_text(T("nur ohne laufende Bridge") if self.running else
                                             f"\u2248 {rate:.0f} Hz" if rate else T("Stick bewegen zum Messen"))
        fast = any(v.isVisible() for v in self.stick_tests.values())
        if self.input_timer.interval() != (16 if fast else 33):
            self.input_timer.setInterval(16 if fast else 33)   # Stick-Test fluessig, sonst sparsam
        for stick, view in self.stick_tests.items():
            if view.isVisible():
                view.set_data(inp.get(stick + "x", 0), inp.get(stick + "y", 0), color,
                              (inp.get("trace") or {}).get(stick, ()))

    def effect_for(self, side):
        le = self.local_eff.get(side)
        if le and time.monotonic() < le[2]:
            return le[0], le[1]
        if self.running:
            return self.bridge_eff.get(side, ("default", []))
        return "default", []

    def set_local(self, side, mode, vals, seconds):
        for s in (("L", "R") if side == "both" else (side,)):
            self.local_eff[s] = (mode, list(vals), time.monotonic() + seconds)

    def slider_changed(self, key, value, label, unit, _div):
        label.setText(f"{value} {unit}")
        if not self.prof_loading:
            self.profile_values()[key] = value
            self.profile_changed()

    def side(self):
        b = self.side_group.checkedButton()
        return b.property("side") if b else "R"

    def grip(self, heavy, fine):
        if self.via_ds():
            if self.ds_write(None, motors=(heavy, fine)):
                QTimer.singleShot(1000, lambda: self.ds_write(None, motors=(0, 0)))
        else:
            self.direct(f"test grip {heavy} {fine} 1")

    def charge(self):
        self.charge_step = 0
        self.charge_side = self.side()
        self.charge_ds = self.via_ds()
        self.charge_timer.start()

    def charge_tick(self):
        n, step, side = 25, self.charge_step, self.charge_side
        self.charge_step += 1
        if self.charge_ds:                                 # der DualSense kennt nur 8 Stufen
            if step < n:
                if step == 0 or (1 + step * 8 // n) != (1 + (step - 1) * 8 // n):
                    self.ds_write(side, ds_damping(1 + step * 8 // n))
            elif step == n:
                self.ds_write(side, DS_VIB)
            elif step >= n + 5:
                self.ds_write(side, DS_OFF)
                self.charge_timer.stop()
            return
        if step < n:
            force = round(10 + 90 * step / (n - 1))
            self.set_local(side, "damping", (0, force), 0.5)
            self.direct(f"test trig {side} damping 0.5 0 {force}")
        elif step == n:
            self.set_local(side, "mg", (0, 100, 1, 40), 0.35)
            self.direct(f"test trig {side} mg 0.35 0 100 1 40")
        else:
            self.charge_timer.stop()

    def record(self, t, side, block):
        """Trigger-Befehl des Spiels einer Szene zuordnen (neue Szene nach 3 s Pause oder 30 s Laenge)."""
        if self.t_base is None:
            self.t_base = time.time() - t
        ev = (t, side, block)
        if self.scenes and t - self.scenes[0][-1][0] <= 3.0 and t - self.scenes[0][0][0] <= 30.0:
            self.scenes[0].append(ev)
            self.scene_list.item(0).setText(self.scene_text(self.scenes[0]))
        else:
            self.scenes.insert(0, [ev])
            self.scene_list.insertItem(0, self.scene_text(self.scenes[0]))
            while len(self.scenes) > 30:
                self.scenes.pop()
                self.scene_list.takeItem(self.scene_list.count() - 1)
        if self.scene_list.currentRow() < 0:
            self.scene_list.setCurrentRow(0)

    def replay(self):
        row = self.scene_list.currentRow()
        if not self.running or not 0 <= row < len(self.scenes):
            return
        ev = self.scenes[row]
        self.replay_events = [(t - ev[0][0], side, block) for t, side, block in ev]
        self.replay_t0 = time.monotonic()
        self.own_until = self.replay_t0 + self.replay_events[-1][0] + 1.0
        self.replay_timer.start()

    def replay_tick(self):
        now = time.monotonic() - self.replay_t0
        while self.replay_events and self.replay_events[0][0] <= now:
            _t, side, block = self.replay_events.pop(0)
            self.send(f"inject {side} {block}")
        if not self.replay_events:
            self.replay_timer.stop()
            for side in ("L", "R"):                        # sicher beenden, falls die Szene mitten im Effekt endet
                self.send(f"inject {side} {DS_OFF.hex()}")

    def reset_sliders(self):
        """Standard: Werkswerte. Spiel: Werte von Standard uebernehmen."""
        base = dict(self.profiles["default"]) if self.prof_current else dict(PROFILE_DEFAULTS)
        self.profile_values().update(base)
        self.profile_show()
        self.profile_changed()

    def closeEvent(self, event):
        if self.tray is not None and self.tray.isVisible() and not self.quitting:
            event.ignore()                             # in den Systembereich, die Bridge laeuft weiter
            self.hide()
            if self.settings.value("tray_hint", "") != "shown":
                self.settings.setValue("tray_hint", "shown")
                self.tray.showMessage("KP70 Bridge", T("Läuft im Hintergrund weiter. Öffnen und Beenden über das "
                                                       "Symbol im Systembereich."), app_icon(), 6000)
            return
        self.shutdown()
        event.accept()
        if CURRENT["win"] is self:                     # nach einem Sprachwechsel lebt das neue Fenster weiter
            QApplication.quit()

    def shutdown(self):
        """Bridge beenden und aufraeumen"""
        if self.tray is not None:
            self.tray.hide()
        for t in (self.scan_timer, self.game_timer, self.charge_timer, self.replay_timer, self.input_timer,
                  self.sock_timer):
            t.stop()
        if self.sock_connected():                      # die Dienst-Bridge laeuft weiter
            self.sock.disconnected.disconnect(self.sock_closed)
            self.sock.abort()
        self.stop_helper()
        self.reader.close()
        if self.proc is not None and self.proc.state() != QProcess.ProcessState.NotRunning:
            self.proc.finished.disconnect(self.finished)
            self.proc.readyReadStandardOutput.disconnect(self.read_output)
            self.send("quit")
            if not self.proc.waitForFinished(3000):
                self.proc.closeWriteChannel()
                self.proc.waitForFinished(3000)


INSTANCE = f"kp70-bridge-gui-{os.getuid()}"            # lokaler Socket, ueber den ein zweiter Start Bescheid gibt


def already_running():
    """Laeuft die App schon, vielleicht nur im Systembereich? Dann zeigt sie ihr Fenster statt eines zweiten."""
    sock = QLocalSocket()
    sock.connectToServer(INSTANCE)
    if not sock.waitForConnected(500):
        return False
    sock.disconnectFromServer()
    return True


def wait_for_second_start():
    QLocalServer.removeServer(INSTANCE)                # Rest eines abgestuerzten Starts
    server = QLocalServer(QApplication.instance())     # gehoert der App und lebt so lange wie sie
    server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)

    def knock():
        conn = server.nextPendingConnection()
        conn.disconnectFromServer()
        conn.deleteLater()
        if CURRENT["win"] is not None:
            CURRENT["win"].show_from_tray()

    server.newConnection.connect(knock)
    server.listen(INSTANCE)


def main():
    global LANG
    app = QApplication(sys.argv)
    app.setApplicationName("KP70 Bridge")
    if DESKTOP_FILE.is_file():                         # sonst meldet das Desktop-Portal einen unbekannten Namen
        app.setDesktopFileName("kp70-bridge")
    app.setWindowIcon(app_icon())
    app.setStyle("Fusion")                             # einheitliche Grundlage, Farben setzt das Stylesheet
    app.setQuitOnLastWindowClosed(False)               # im Systembereich laeuft die App ohne Fenster weiter
    lang = str(QSettings("kp70", "bridge-gui").value("lang", "") or "")
    if lang not in ("de", "en"):                       # erster Start: Sprache des Systems, sonst Englisch
        lang = "de" if QLocale.system().name().startswith("de") else "en"
    LANG = lang
    if already_running():
        os._exit(0)
    wait_for_second_start()
    Window().show()
    code = app.exec()
    # Qt und Python raeumen beim Beenden in unterschiedlicher Reihenfolge auf, das fuehrte beim Schliessen
    # zu einem Speicherzugriffsfehler. Die Bridge ist hier schon beendet (shutdown), die Einstellungen
    # werden gesichert, danach endet der Prozess ohne weiteres Aufraeumen.
    if CURRENT["win"] is not None:
        CURRENT["win"].settings.sync()
    sys.stdout.flush()
    if ROOT_DIR:
        shutil.rmtree(ROOT_DIR[0], ignore_errors=True)
    os._exit(code if isinstance(code, int) else 0)


if __name__ == "__main__":
    main()
