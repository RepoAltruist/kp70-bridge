# KP70 Bridge

[English](README.md) · **Deutsch**

![Lizenz: GPL-3.0](https://img.shields.io/badge/license-GPL--3.0-blue)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776ab)
![Plattform: Linux](https://img.shields.io/badge/platform-Linux-lightgrey)
![Status: Test](https://img.shields.io/badge/status-testing-orange)

Den **Beitong KP70B** unter Linux als **DualSense** nutzen, mit adaptiven Triggern, Vibration und
Audio-Haptik, dazu eine Oberfläche mit Live-Ansicht, Tests und Profilen pro Spiel.

Spiele schicken Effekte für adaptive Trigger nur an einen DualSense. KP70 Bridge gibt den KP70B
gegenüber Spielen als DualSense aus und übersetzt jeden Effekt in die eigenen Befehle des KP70B.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/home-de-dark.png">
  <img alt="KP70 Bridge: Übersicht mit Live-Ansicht" src="docs/home-de-light.png">
</picture>

> [!WARNING]
> **Frühe Testversion.** Bisher nur mit einem KP70B über den **Funk-Dongle** und das **USB-Kabel**
> unter **CachyOS (KDE Plasma, Wayland)** getestet. Bluetooth und andere Distributionen sind ungetestet.
> Bitte melden, was geht und was nicht, siehe [Rückmeldung](#rückmeldung).

## So funktioniert es

```mermaid
flowchart TD
    game[Spiel / Steam]
    ds[Virtueller DualSense]
    sink[Virtuelles Audiogerät]
    bridge[KP70 Bridge]
    pad[KP70B]
    game <-->|"Eingaben,<br>Trigger-Effekte,<br>Vibration"| ds
    game -->|Haptik als Ton| sink
    ds <--> bridge
    sink --> bridge
    bridge <-->|"Eingaben, Trigger-<br>und Motorbefehle"| pad
```

- Die Bridge liest den KP70B über den Linux-Treiber `xpad` und legt über den Kernel einen
  virtuellen DualSense an (`uhid`, `hid-playstation`). Das echte Xbox-Eingabegerät wird vor Spielen
  versteckt, damit kein Spiel zwei Controller sieht.
- Trigger-Effekte und Vibration, die ein Spiel an den DualSense schickt, werden zu Befehlen für den
  KP70B. Der Profilspeicher des Controllers wird dabei nicht beschrieben.
- Spiele, die Haptik als Tonspur schicken (zum Beispiel Final Fantasy XVI), spielen sie auf einem
  virtuellen PipeWire-Gerät ab. Die Bridge macht aus dem Pegel Stöße der Griff-Motoren.

## Funktionen

| Funktion | Was sie macht |
|---|---|
| **Adaptive Trigger** | Druckpunkt, Vibration, Dämpfung, Stärke einstellbar |
| **Vibration und Audio-Haptik** | Griff-Motoren aus der Vibration des Spiels und aus Haptik-Ton |
| **Trigger-Modi im Controller** | Gespeicherte Trigger-Modi auslesen und neue speichern, vorher wird gesichert |
| **Profile pro Spiel** | Erkennt das laufende Spiel (die `.exe`) und schaltet die Einstellungen automatisch um |
| **Live-Ansicht** | 2D und 3D, von vorn, hinten und von den Seiten, jede Eingabe sofort |
| **Tests** | Trigger, Vibration, Sticks (Drift, Rauschen, Rundheit), alle Tasten inklusive M1 bis M6, PROFILE und AI |
| **Autostart** | Hält den Controller im XInput-Modus und startet die Bridge, sobald er auftaucht, jederzeit entfernbar |
| **Oberfläche** | Hell und dunkel (folgt dem System), zwei Designs, Deutsch und Englisch, läuft im Systembereich weiter |

## Voraussetzungen

- Linux auf x86_64 mit systemd, udev und polkit
- `python3` des Systems. Damit läuft die Bridge als root, sie braucht nur die Standardbibliothek. Für die
  App bringt die AppImage ihr eigenes Python und Qt mit.
- PipeWire mit `pipewire-pulse` (`pactl`, `parec`), nur für die Audio-Haptik
- Kernel-Module `xpad`, `uhid` und `hid_playstation` (in gängigen Kerneln enthalten)

## Schnellstart

1. `KP70_Bridge-<Version>-x86_64.AppImage` unter [Releases](../../releases) herunterladen und dorthin legen,
   wo sie bleiben soll, zum Beispiel nach `~/Applications`. Der Menüeintrag zeigt auf diesen Ort.
2. Ausführbar machen und als **normaler Nutzer** starten, nicht mit sudo:
   ```
   chmod +x KP70_Bridge-*-x86_64.AppImage
   ./KP70_Bridge-*-x86_64.AppImage
   ```
   In den meisten Dateimanagern geht das auch über *Eigenschaften → Als Programm ausführen* und Doppelklick.
3. Unter *Übersicht → Automatisch starten* **XInput-Modus halten** einschalten. Der KP70B muss für
   alles Weitere im XInput-Modus sein.
4. Oben auf **Start** klicken. Die Bridge braucht Root-Rechte, deshalb fragt das System einmal nach
   dem Passwort (pkexec).

Beim ersten Start fragt die App, ob sie ins Anwendungsmenü soll und was beim Schließen des Fensters
passiert. Standard: Sie läuft im Systembereich weiter, die Bridge also auch, und beim Spielen wird
nichts gezeichnet. **Beenden** im Menü des Symbols stoppt die Bridge und räumt auf: Trigger aus,
virtueller DualSense und Audiogerät entfernt. Beides lässt sich unter *Einstellungen → App* ändern.

## Aus dem Quellcode starten

Braucht Python 3.10 oder neuer und PySide6 (Qt 6) mit QtSvg:

| Distribution | PySide6 installieren |
|---|---|
| Arch, CachyOS, Manjaro | `sudo pacman -S pyside6` |
| Fedora | `sudo dnf install python3-pyside6` |
| Debian 13, Ubuntu 26.04 und neuer | `sudo apt install python3-pyside6.qtwidgets python3-pyside6.qtsvg python3-pyside6.qtnetwork` |

```
git clone https://github.com/RepoAltruist/kp70-bridge.git
cd kp70-bridge
python3 kp70_gui.py
```

Ohne PySide6-Paket (zum Beispiel Ubuntu 24.04) kommt es in eine eigene Python-Umgebung, und die App
startet mit deren Python. Unter Debian und Ubuntu braucht das vorher `python3-venv`.

```
python3 -m venv ~/.local/share/kp70-bridge/venv
~/.local/share/kp70-bridge/venv/bin/pip install PySide6
~/.local/share/kp70-bridge/venv/bin/python kp70_gui.py
```

Der Menüeintrag nutzt dann dasselbe Python. `bash appimage/build.sh` baut die AppImage selbst.

## Autostart

Unter *Übersicht → Automatisch starten*:

- **XInput-Modus halten:** Eine udev-Regel stellt dem Controller beim Anstecken dieselbe Abfrage, die
  auch Windows stellt. Danach bleibt er im XInput-Modus. Dafür läuft kein Dienst.
- **Als DualSense starten:** Die Bridge läuft als systemd-Dienst und startet, sobald der Controller
  auftaucht, auch ohne die App.

Bevor etwas angelegt wird, zeigt ein Fenster jede Datei. Ohne App geht es auch so:

```
python3 kp70_setup.py status
sudo python3 kp70_setup.py install xinput
sudo python3 kp70_setup.py install bridge
sudo python3 kp70_setup.py uninstall all     # entfernt alles wieder
```

## Bekannte Grenzen

- Bei Spielen mit Audio-Haptik muss Steam **nach** der Bridge starten, also nach dem Einschalten
  des Controllers.
- Bei laufender Bridge sind M1 bis M6 nicht von A, B, X, Y, L3 und R3 zu unterscheiden. Für den
  vollständigen Tastentest die Bridge stoppen.
- Noch nicht umgesetzt: RGB-Beleuchtung, Akkustand, Stick-Totzonen und Tastenbelegung am
  Controller. Die Befehle dafür sind noch nicht entschlüsselt.

## Fehlersuche

- In der App: Seite **Fehlersuche**
- AppImage startet nicht, weil FUSE fehlt: `./KP70_Bridge-*-x86_64.AppImage --appimage-extract-and-run`
- Bridge als Dienst: `journalctl -u kp70-bridge -n 50`
- XInput-Regel: `journalctl -t kp70-msos -n 10`

## Rückmeldung

Rückmeldungen gerne unter [Issues](../../issues), am besten mit:

- Distribution und Desktop
- Verbindung: Dongle, Kabel oder Bluetooth
- getestete Spiele und was funktioniert hat
- dem Text von der Seite **Fehlersuche**

## Aufbau

| Datei | Zweck |
|---|---|
| `kp70_gui.py` | Oberfläche |
| `kp70_bridge.py` | Bridge: KP70B ↔ virtueller DualSense |
| `kp70_setup.py` | Autostart einrichten und entfernen |
| `kp70_pad_view.py` | Controller-Grafiken der Live-Ansicht |
| `kp70_buttons.py` | Diagnose: zeigt, welche Signale eine Taste sendet |
| `assets/` | Controller-Grafiken (SVG) |
| `appimage/build.sh` | Baut die AppImage |

Die App speichert ihre Einstellungen in `~/.config/kp70/`, auf Wunsch dazu einen Menü-Eintrag in
`~/.local/share/applications/`.

## Rechtliches

Inoffizielles Projekt, nicht verbunden mit Beitong oder Sony. „DualSense“ und „PlayStation“ sind
Marken von Sony Interactive Entertainment. Das Protokoll des KP70B wurde für die Interoperabilität
selbst mitgelesen. Das Projekt enthält keine Firmware und keinen Code von Beitong.

Lizenz: [GPL-3.0 oder neuer](LICENSE)
