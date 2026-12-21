#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Baut die AppImage: Python und PySide6 kommen mit hinein, dazu die App aus diesem Ordner.
#
#   bash appimage/build.sh   Ergebnis: dist/KP70_Bridge-<Version>-x86_64.AppImage
#
# Braucht curl und Internet: Python von niess/python-appimage (relocatable, aus den manylinux-Abbildern),
# PySide6-Essentials von PyPI, appimagetool von AppImage. Kompiliert wird nichts, die AppImage laeuft
# deshalb ueberall dort, wo die mitgelieferten Qt-Bibliotheken laufen (PySide6 6.12: glibc 2.34 oder neuer).
set -euo pipefail

PY=3.12
cd "$(dirname "$0")/.."
version=$(sed -n 's/^VERSION = "\(.*\)"$/\1/p' kp70_gui.py)
work=build/appimage
app=$work/AppDir
out=dist/KP70_Bridge-$version-x86_64.AppImage
mkdir -p "$work" dist
rm -rf "$app" "$work/squashfs-root"

fetch() {
    curl -fL --retry 3 -o "$1" "$2"
    chmod +x "$1"
}

if [ ! -f "$work/python.AppImage" ]; then
    url=$(curl -fsSL "https://api.github.com/repos/niess/python-appimage/releases/tags/python$PY" \
        | grep -o "https://[^\"]*-cp${PY/./}-cp${PY/./}-manylinux2014_x86_64\.AppImage" | head -n 1 || true)
    if [ -z "$url" ]; then
        echo "Python-AppImage fuer Python $PY nicht gefunden" >&2
        exit 1
    fi
    fetch "$work/python.AppImage" "$url"
fi
if [ ! -f "$work/appimagetool" ]; then
    fetch "$work/appimagetool" https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage
fi

(cd "$work" && ./python.AppImage --appimage-extract >/dev/null)
mv "$work/squashfs-root" "$app"
PIP_USER=0 PYTHONNOUSERSITE=1 "$app/AppRun" -m pip install --disable-pip-version-check --no-warn-script-location \
    "PySide6-Essentials>=6.5"
"$app/AppRun" -s -c "import PySide6.QtWidgets, PySide6.QtSvg, PySide6.QtNetwork"

mkdir -p "$app/opt/kp70"
cp kp70_gui.py kp70_pad_view.py kp70_bridge.py kp70_setup.py LICENSE "$app/opt/kp70/"
cp -r assets "$app/opt/kp70/"
"$app/AppRun" -m compileall -q "$app/opt/kp70"

# Das AppRun der Python-AppImage bleibt als AppRun.python erhalten und startet die App
rm -rf "$app"/*.desktop "$app"/*.png "$app/.DirIcon" "$app/usr/share/applications" "$app/usr/share/metainfo"
mv "$app/AppRun" "$app/AppRun.python"
cat > "$app/AppRun" <<'EOF'
#!/bin/sh
HERE="$(dirname "$(readlink -f "$0")")"
unset PYTHONHOME PYTHONPATH
export PYTHONNOUSERSITE=1
exec "$HERE/AppRun.python" -s "$HERE/opt/kp70/kp70_gui.py" "$@"
EOF
chmod +x "$app/AppRun"

cat > "$app/kp70-bridge.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=KP70 Bridge
Comment=Beitong KP70B as DualSense on Linux
Exec=kp70-bridge
Icon=kp70-bridge
Categories=Game;Settings;HardwareSettings;
Terminal=false
StartupWMClass=kp70-bridge
EOF

# Symbol: die 2D-Ansicht des Controllers, quadratisch eingefasst, als PNG (daraus macht appimagetool .DirIcon)
QT_QPA_PLATFORM=offscreen "$app/AppRun.python" -s - assets/controller-2d.svg "$app/kp70-bridge.png" <<'EOF'
import re
import sys

from PySide6.QtCore import QByteArray, Qt
from PySide6.QtGui import QGuiApplication, QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

src, dst = sys.argv[1:3]
svg = open(src, encoding="utf-8").read()
x, y, w, h = map(float, re.search(r'viewBox="([^"]+)"', svg).group(1).split())
side = max(w, h)
box = f'viewBox="{x - (side - w) / 2:g} {y - (side - h) / 2:g} {side:g} {side:g}" width="256" height="256"'
svg, n = re.subn(r'viewBox="[^"]+" width="[^"]+" height="[^"]+"', box, svg, count=1)
if n != 1:
    sys.exit("Symbol: viewBox der Vorlage nicht gefunden")
gui = QGuiApplication([])
image = QImage(256, 256, QImage.Format.Format_ARGB32_Premultiplied)
image.fill(Qt.GlobalColor.transparent)
painter = QPainter(image)
QSvgRenderer(QByteArray(svg.encode())).render(painter)
painter.end()
if not image.save(dst):
    sys.exit("Symbol: PNG nicht geschrieben")
EOF

chmod -R a+rX "$app"                       # die Python-AppImage bringt Ordner mit 0700 mit

rm -f "$out"
ARCH=x86_64 APPIMAGE_EXTRACT_AND_RUN=1 "$work/appimagetool" "$app" "$out"
echo "Fertig: $out ($(du -h "$out" | cut -f1))"
