# KP70 Bridge

**English** · [Deutsch](README.de.md)

![License: GPL-3.0](https://img.shields.io/badge/license-GPL--3.0-blue)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776ab)
![Platform: Linux](https://img.shields.io/badge/platform-Linux-lightgrey)
![Status: testing](https://img.shields.io/badge/status-testing-orange)

Use the **Beitong KP70B** on Linux as a **DualSense**, with adaptive triggers, rumble and audio
haptics, plus a desktop app for live view, tests and per-game profiles.

Games only send adaptive-trigger effects to a DualSense. KP70 Bridge presents the KP70B to games as
one and translates every effect into the KP70B's own commands.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/home-dark.png">
  <img alt="KP70 Bridge: home page with live view" src="docs/home-light.png">
</picture>

> [!WARNING]
> **Early test version.** So far tested with one KP70B on the **wireless dongle** and the **USB cable**
> under **CachyOS (KDE Plasma, Wayland)** only. Bluetooth and other distributions are untested.
> Please report what works and what doesn't, see [Feedback](#feedback).

## How it works

```mermaid
flowchart TD
    game[Game / Steam]
    ds[Virtual DualSense]
    sink[Virtual audio device]
    bridge[KP70 Bridge]
    pad[KP70B]
    game <-->|"inputs, trigger<br>effects, rumble"| ds
    game -->|haptics as audio| sink
    ds <--> bridge
    sink --> bridge
    bridge <-->|"inputs, trigger and<br>motor commands"| pad
```

- The bridge reads the KP70B through the Linux driver `xpad` and creates a virtual DualSense
  through the kernel (`uhid`, `hid-playstation`). The real Xbox input device is hidden from games,
  so no game sees two controllers.
- Trigger effects and rumble that a game sends to the DualSense become KP70B commands. The
  controller's own profile memory is left untouched.
- Games that send haptics as an audio track (for example Final Fantasy XVI) play it on a virtual
  PipeWire device. The bridge turns its level into grip motor pulses.

## Features

| Feature | What it does |
|---|---|
| **Adaptive triggers** | Pressure point, vibration, damping, with adjustable strength |
| **Rumble and audio haptics** | Grip motors from game rumble and from haptics audio |
| **Trigger modes in the controller** | Read the controller's stored trigger modes and store new ones, with a backup first |
| **Per-game profiles** | Detects the running game (its `.exe`) and switches settings automatically |
| **Live view** | 2D and 3D, from the front, back and sides, every input as it happens |
| **Tests** | Triggers, rumble, sticks (drift, noise, roundness), every button including M1 to M6, PROFILE and AI |
| **Autostart** | Keeps the controller in XInput mode and starts the bridge when it appears, removable at any time |
| **App** | Light and dark (follows the system), two designs, English and German, keeps running in the system tray |

## Requirements

- Linux on x86_64 with systemd, udev and polkit
- `python3` from the system. The bridge runs as root with it and needs nothing beyond the standard library.
  The AppImage brings its own Python and Qt for the app.
- PipeWire with `pipewire-pulse` (`pactl`, `parec`), only for audio haptics
- Kernel modules `xpad`, `uhid` and `hid_playstation` (part of common kernels)

## Quick start

1. Download `KP70_Bridge-<version>-x86_64.AppImage` under [Releases](../../releases) and move it to where it
   should stay, for example `~/Applications`. The menu entry points to this place.
2. Make it executable and start it as a **normal user**, not with sudo:
   ```
   chmod +x KP70_Bridge-*-x86_64.AppImage
   ./KP70_Bridge-*-x86_64.AppImage
   ```
   In most file managers this also works with *Properties → Allow executing as program* and a double-click.
3. Switch on **Keep XInput mode** under *Home → Start automatically*. The KP70B has to be in
   XInput mode for everything else.
4. Click **Start** at the top. The bridge needs root, so the system asks for your password once
   (pkexec).

On first start the app asks whether to add itself to the application menu and what closing the window
should do. By default it keeps running in the system tray, so the bridge keeps running while you play
and nothing is drawn. **Quit** in the tray menu stops the bridge and cleans up: triggers off, virtual
DualSense and audio device removed. Both can be changed under *Settings → App*.

## Run from source

Needs Python 3.10 or newer and PySide6 (Qt 6) with QtSvg:

| Distribution | Install PySide6 |
|---|---|
| Arch, CachyOS, Manjaro | `sudo pacman -S pyside6` |
| Fedora | `sudo dnf install python3-pyside6` |
| Debian 13, Ubuntu 26.04 and newer | `sudo apt install python3-pyside6.qtwidgets python3-pyside6.qtsvg python3-pyside6.qtnetwork` |

```
git clone https://github.com/RepoAltruist/kp70-bridge.git
cd kp70-bridge
python3 kp70_gui.py
```

Without a PySide6 package (for example Ubuntu 24.04), install it into a separate Python environment
and start the app with that Python. On Debian and Ubuntu this needs `python3-venv` first.

```
python3 -m venv ~/.local/share/kp70-bridge/venv
~/.local/share/kp70-bridge/venv/bin/pip install PySide6
~/.local/share/kp70-bridge/venv/bin/python kp70_gui.py
```

The menu entry then uses the same Python. `bash appimage/build.sh` builds the AppImage yourself.

## Autostart

Under *Home → Start automatically*:

- **Keep XInput mode:** A udev rule sends the controller the same query Windows sends when it is
  plugged in. It then stays in XInput mode. No service runs for this.
- **Start as DualSense:** The bridge runs as a systemd service and starts as soon as the controller
  appears, even without the app.

Before anything is created, a window lists every file. Without the app:

```
python3 kp70_setup.py status
sudo python3 kp70_setup.py install xinput
sudo python3 kp70_setup.py install bridge
sudo python3 kp70_setup.py uninstall all     # removes everything again
```

## Known limitations

- For games with audio haptics, Steam has to start **after** the bridge, that is after the
  controller is switched on.
- While the bridge runs, M1 to M6 cannot be told apart from A, B, X, Y, L3 and R3. Stop the bridge
  for the full button check.
- Not done yet: RGB lighting, battery level, stick deadzones and button remapping on the
  controller. Their commands are not decoded yet.

## Troubleshooting

- In the app: the **Troubleshooting** page
- AppImage does not start because FUSE is missing: `./KP70_Bridge-*-x86_64.AppImage --appimage-extract-and-run`
- Bridge as a service: `journalctl -u kp70-bridge -n 50`
- XInput rule: `journalctl -t kp70-msos -n 10`

## Feedback

Reports are welcome in [Issues](../../issues). Please include:

- distribution and desktop
- connection: dongle, cable or Bluetooth
- the games you tried, and what worked
- the text from the **Troubleshooting** page

## Project structure

| File | Purpose |
|---|---|
| `kp70_gui.py` | Desktop app |
| `kp70_bridge.py` | Bridge: KP70B ↔ virtual DualSense |
| `kp70_setup.py` | Set up and remove autostart |
| `kp70_pad_view.py` | Controller drawings for the live view |
| `kp70_buttons.py` | Diagnostics: shows which signals a button sends |
| `assets/` | Controller drawings (SVG) |
| `appimage/build.sh` | Builds the AppImage |

The app stores its settings in `~/.config/kp70/`, and a menu entry in `~/.local/share/applications/` if you
switch that on. Code comments are in German.

## Legal

Unofficial project, not affiliated with Beitong or Sony. "DualSense" and "PlayStation" are
trademarks of Sony Interactive Entertainment. The KP70B protocol was observed for interoperability.
This project contains no Beitong firmware or code.

License: [GPL-3.0 or later](LICENSE)
