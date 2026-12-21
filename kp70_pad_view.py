#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Controller-Zeichnung mit Live-Eingaben fuer kp70_gui.py (PySide6, Qt Widgets).

PadArt  zeichnet den Controller in einen vorhandenen QPainter (so nutzt es GamepadView).
PadView ist ein eigenstaendiges Widget darum herum, z. B. fuer die Vorschau.

Ansichten (VIEWS): "3d" = plastisch, "front" = 2D von vorne mit LT/RT, "back" = Rueckseite.
Die SVG-Dateien liegen im Ordner assets neben dieser Datei.

Vorschau ohne Controller:
    python3 kp70_pad_view.py          # 3D
    python3 kp70_pad_view.py front    # 2D
    python3 kp70_pad_view.py back     # Rueckseite
"""
import functools
import math
import re
import sys
from pathlib import Path

from PySide6.QtCore import QByteArray, QPointF, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QPolygonF, QTransform
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication, QSizePolicy, QWidget

ASSETS = Path(__file__).resolve().parent / "assets"

# Alle Wege in SVG-Einheiten
VIEWS = {
    "3d": {
        "file": "controller-3d.svg",
        "lean": (17, 26),          # Stick gekippt: Grad in Ruhe und zusaetzlich bei Vollausschlag
        "height": 127,             # Hoehe der Kappe ueber ihrem Drehpunkt, bestimmt den Weg
        "edge": (51, 23, 24),      # Kappe: Radius der Oberseite, Woelbung, Dicke (8.5 = 1 mm)
        "bumper": 8,               # LB/RB tauchen hinter das Gehaeuse
        "trigger": 0,              # LT/RT sind in dieser Ansicht nicht gezeichnet
        "press": 4, "shrink": 1.0,     # Tasten gehen nach unten
        "dpad": (581, 543, 112),       # Mitte und Radius der Scheibe
        "rock": True,                  # Steuerkreuz wippt
        "angle": 20,                   # Blickwinkel: so schraeg schauen wir auf das Gehaeuse
        "grip_y": 780,
    },
    "front": {
        "file": "controller-2d.svg",
        "cap": 38, "lean": None,       # Kappe wird nur verschoben, so weit bei Vollausschlag
        "bumper": 8, "trigger": 36,    # LT/RT sind wie in echt ab etwa 50 % nicht mehr zu sehen
        "press": 0, "shrink": 0.93,    # von vorne gesehen werden Tasten etwas kleiner
        "dpad": (588.12, 695, 106.5),
        "rock": False,                 # in 2D leuchten nur die Pfeiltasten
        "angle": 0,
        "grip_y": 900,
    },
    "back": {
        "file": "controller-back.svg",     # von hinten gesehen liegt die rechte Seite links im Bild
        "bumper": 4, "trigger": 22,        # Grad, um die sich LT/RT bei vollem Druck drehen
        "press": 0, "shrink": 0.95,
        "unit": 0.68,                      # Massstab gegenueber den anderen Zeichnungen
        "grip_y": 700, "grip_x": (948, 52),
    },
}

# Das Steuerkreuz dreht sich um einen Punkt 1 cm unter der Scheibe und wandert oben bis zu 1 mm
DPAD_DEPTH, DPAD_REACH = 85, 8.5
GLOW_MARGIN = 40    # so weit darf der Schein ueber die Zeichenflaeche hinausragen

# Farben im SVG, die beim Druecken durch die Leuchtfarbe ersetzt werden
FACE_COLOR = "#3c3c3c"     # Oberseite von Tasten, LB/RB und Stick-Kappen


def _circle(start, stop, step, offset=0.0):
    """(cos, sin) fuer die Winkel start, start + step ... in Grad. Die Sticks werden bei jeder Bewegung neu
    gezeichnet, die Winkel sind aber immer dieselben, darum stehen sie einmal in Tabellen."""
    return tuple((math.cos(math.radians(d + offset)), math.sin(math.radians(d + offset)))
                 for d in range(start, stop, step))


EVERY_4 = _circle(0, 360, 4, 0.5)
EVERY_6 = _circle(0, 360, 6)
RIB_PROFILE = _circle(-75, 76, 15)
TRIGGER_COLOR = "#242424"  # LT/RT (nur Ansicht von vorne)
FACET_COLOR = "#2a2a2b"    # obere Flaeche von LB/RB in 2D, leuchtet etwas dunkler, damit die Kante bleibt

# Name -> ID im SVG
BUMPERS = {"lb": "bumper-left", "rb": "bumper-right"}
BUTTONS = {
    "a": "button-a", "b": "button-b", "x": "button-x", "y": "button-y",
    "back": "button-back", "start": "button-start", "ai": "button-center",
}
DPAD = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}
STICK_CLICKS = {"l3": "left", "r3": "right"}
PADDLES = {"m1": "button-m1", "m2": "button-m2", "m3": "button-m3", "m4": "button-m4"}
EXTRAS = {"xl": "left", "xr": "right"}                                 # Zusatztasten oben neben LB/RB
BACK_BUTTONS = {"fn": "button-fn", "profile": "button-profile"}        # nur auf der Rueckseite
ALL_BUTTONS = [*BUMPERS, *BUTTONS, *DPAD, *STICK_CLICKS, *PADDLES, *EXTRAS, *BACK_BUTTONS]


def _clamp(value, low, high):
    return max(low, min(high, float(value)))


def _load_svg(text):
    svg = QSvgRenderer(QByteArray(text.encode("utf-8")))
    if not svg.isValid():
        raise RuntimeError("Das Controller-SVG laesst sich nicht laden")
    return svg


def _lit(text, name):
    """SVG-Text mit leuchtenden Bedienelementen"""
    return (text.replace(FACE_COLOR, name).replace(TRIGGER_COLOR, name)
            .replace(FACET_COLOR, QColor(name).darker(122).name()))


class _Art:
    """Gemeinsames: Zeichenflaeche und Zwischenspeicher fuer Teile, die sich selten aendern."""
    _box = None

    def _to_svg(self, painter, scale):
        painter.scale(scale, scale)
        painter.translate(-self._box.topLeft())

    def _cached(self, name, key, scale, ratio, draw, margin=0):
        """Bild aus dem Zwischenspeicher, bei neuem Schluessel mit draw(painter) neu gezeichnet."""
        if self._cache.get(name, (None,))[0] != key:
            pixmap = QPixmap(math.ceil((self._box.width() + 2 * margin) * scale * ratio),
                             math.ceil((self._box.height() + 2 * margin) * scale * ratio))
            pixmap.setDevicePixelRatio(ratio)
            pixmap.fill(Qt.GlobalColor.transparent)
            painter = QPainter(pixmap)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.translate(QPointF(margin * scale, margin * scale))
            self._to_svg(painter, scale)
            draw(painter)
            painter.end()
            self._cache[name] = (key, pixmap)
        return self._cache[name][1]


def _hull(points):
    """Konvexe Huelle von (x, y)-Punkten"""
    points = sorted(set(points))

    def half(seq):
        out = []
        for p in seq:
            while len(out) > 1 and ((out[-1][0] - out[-2][0]) * (p[1] - out[-2][1])
                                    - (out[-1][1] - out[-2][1]) * (p[0] - out[-2][0])) <= 0:
                out.pop()
            out.append(p)
        return out
    return half(points)[:-1] + half(points[::-1])[:-1]


@functools.cache
def _rod_arc(share):
    """(cos, sin) fuer den sichtbaren Bogen eines Stabs, share wie in _paint_rod"""
    first = math.degrees(math.acos(share))
    return tuple((math.cos(a), math.sin(a))
                 for a in (math.radians(first + (180 - 2 * first) * step / 16) for step in range(17)))


@functools.cache
def _cap_edge(flat, bulge, thickness):
    """Profil des 3D-Kappenrands: Scheiben (Radius, Hoehe, Grau) und Riffel (cos, sin, Radius, Hoehe).
    Die Hoehe wird beim Zeichnen noch mit dem Sinus der Neigung multipliziert."""
    def ring(degree):   # von der Unterkante (-90) ueber den Aussenrand (0) zur Oberseite (90)
        a = math.radians(degree)
        return flat + bulge * math.cos(a), thickness / 2 * (math.sin(a) - 1)
    slices = tuple((*ring(d), max(16, round(24 + 24 * math.cos(math.radians(d - 35))))) for d in range(-90, 91, 12))
    profile = tuple((math.cos(math.radians(d)), math.sin(math.radians(d)), *ring(d)) for d in range(84, -91, -12))
    return slices, profile


class _Axis:
    """Gekippte Scheibe in der Seitenansicht. Bildschirm: x vom Gehaeuse weg, y nach unten, z zum Betrachter.

    down und near sind die Kippwinkel in Grad nach unten und zum Betrachter hin."""

    def __init__(self, origin, down, near):
        ty, tz = math.tan(math.radians(down)), math.tan(math.radians(near))
        size = math.sqrt(1 + ty * ty + tz * tz)
        self.o = origin
        self.n = (1 / size, ty / size, tz / size)                        # zeigt aus der Scheibe heraus
        nx, ny, nz = self.n
        size = math.sqrt(1 - ny * ny)
        self.v = (-ny * nx / size, (1 - ny * ny) / size, -ny * nz / size)     # in der Scheibe nach unten
        vx, vy, vz = self.v
        self.w = (ny * vz - nz * vy, nz * vx - nx * vz, nx * vy - ny * vx)    # in der Scheibe zum Betrachter

    def at(self, down, near, out):
        """Punkt der Scheibe -> (x, y, z)"""
        (ox, oy), (vx, vy, vz), (wx, wy, wz), (nx, ny, nz) = self.o, self.v, self.w, self.n
        return (ox + down * vx + near * wx + out * nx,
                oy + down * vy + near * wy + out * ny,
                0.0 + down * vz + near * wz + out * nz)


class SideArt(_Art):
    """Controller von der Seite. LT/RT drehen sich um ihren Drehpunkt ins Gehaeuse, Sticks und Tasten gehen mit.

    controller-right.svg ist wie die linke Seite ausgerichtet und wird gespiegelt gezeichnet."""
    TRIGGER_PIVOT, TRIGGER_ANGLE = QPointF(525, 152), 22      # Grad bei voll gedruecktem Trigger
    STICK_ANGLE, STICK_LENGTH, STEM = 20, 95, 44              # Grad, Drehpunkt bis Kappe, Dicke des Stabs
    # Mitte der Kappe in Ruhe, dann Radius der Daumenflaeche, Woelbung und halbe Dicke
    STICKS = {"left": {"l": (760, 335, 52, 22, 20), "r": (740, 528, 48, 19, 18)},
              "right": {"l": (738, 349, 46, 18, 18), "r": (756, 532, 51, 20, 19)}}
    # Drehpunkt 1 cm tief im Gehaeuse, Abstand bis zur Scheibe, Kippwinkel in Grad
    DPAD_PIVOT, DPAD_DEPTH, DPAD_ANGLE = (587, 530), 99, 4.9
    DPAD_DISC, DPAD_STEM = 17, 69                             # Dicke der Scheibe, Radius des Stamms
    EXTRA_WAY = 4                                             # so weit gehen die Zusatztasten fuer L3/R3 nach unten
    TRIGGER_BOX = QRectF(298, 38, 400, 262)                   # Ausschnitt, wenn nur LT/RT zu sehen sind
    KEYS = {"left": (), "right": ("y", "x", "a", "b")}        # in Zeichenreihenfolge, X liegt hinter B

    def __init__(self, side):
        self._side = side
        self._text = (ASSETS / f"controller-{side}.svg").read_text(encoding="utf-8")
        self._svg = _load_svg(self._text)
        self._box = self._svg.viewBoxF()
        self._trigger_only = False
        self._cache = {}
        ids = ["top", "controls", "gap", "extra", "switch", "trigger", "bumper", "housing",
               *(f"btn-{key}{end}" for key in self.KEYS[side] for end in ("", "-in"))]
        missing = [i for i in ids if not self._svg.elementExists(i)]
        if missing:
            raise RuntimeError(f"In controller-{side}.svg fehlt: " + ", ".join(missing))
        self._bounds = {i: self._svg.boundsOnElement(i) for i in ids}
        self._on, self._on_color = None, None

    def set_trigger_only(self, on):
        """Nur LT/RT mit dem oberen Rand des Gehaeuses zeigen, ohne Sticks und Tasten"""
        if on != self._trigger_only:
            self._trigger_only = on
            self._box = self.TRIGGER_BOX if on else self._svg.viewBoxF()
            self._cache.clear()

    def fit(self, width, height):
        """Groesste Breite und Hoehe ohne Verzerrung"""
        scale = max(0.0, min(width / self._box.width(), height / self._box.height()))
        return self._box.width() * scale, self._box.height() * scale

    def paint(self, painter, width, ratio, color, trigger, sticks, buttons):
        """Mit dieser Breite ab (0, 0) zeichnen. trigger 0 bis 1, sticks und buttons wie bei PadArt."""
        if width <= 0:
            return
        if color.name() != self._on_color:
            self._on, self._on_color = _load_svg(_lit(self._text, color.name())), color.name()
        left = self._side == "left"
        trigger = _clamp(trigger, 0, 1)
        scale = width / self._box.width()
        key = (scale, ratio)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not left:
            painter.translate(QPointF(width, 0))
            painter.scale(-1, 1)
        painter.save()
        self._to_svg(painter, scale)
        if not self._trigger_only:
            ring = self._cached("controls", key, scale, ratio, lambda p: self._part(p, "controls"))
            far, near = ("r", "l") if left else ("l", "r")
            self._paint_stick(painter, far, sticks, buttons, color)
            if left:
                # Drehring des rechten Sticks, nur im Spalt hinter der Scheibe zu sehen
                self._polygon(painter, ((640, 440), (680, 447), (672, 626), (640, 632)), "#4a4a4a", "#363636", 2)
                self._paint_dpad(painter, buttons, color)
            self._paint_stick(painter, near, sticks, buttons, color, lambda: self._overlay(painter, scale, ring))
        self._part(painter, "gap")
        extra = ("xl" if left else "xr") in buttons
        self._part(painter, "extra", extra, dy=self.EXTRA_WAY if extra else 0)
        turn = {"pivot": self.TRIGGER_PIVOT, "angle": -self.TRIGGER_ANGLE * trigger}
        self._part(painter, "switch", **turn)  # Schalter Hall-Effekt/Klick, sitzt hinten am Trigger
        self._part(painter, "trigger", **turn)
        if trigger > 0:                        # leuchtet staerker, je weiter gedrueckt
            painter.save()
            painter.setOpacity(trigger)
            self._part(painter, "trigger", True, **turn)
            painter.restore()
        bumper = ("lb" if left else "rb") in buttons
        self._part(painter, "bumper", bumper, dy=8 if bumper else 0)
        painter.restore()
        housing = "top" if self._trigger_only else "housing"
        painter.drawPixmap(QPointF(0, 0), self._cached(
            "housing", key, scale, ratio, lambda p: self._part(p, housing)))
        self._to_svg(painter, scale)
        for name in () if self._trigger_only else self.KEYS[self._side]:     # ABXY sitzen auf dem Gehaeuse
            down = name in buttons                     # gedrueckt: eigene Zeichnung, in der sie im Loch steckt
            self._part(painter, f"btn-{name}-in" if down else f"btn-{name}", down)
        painter.restore()

    def _overlay(self, painter, scale, pixmap):
        """Fertiges Bild mitten in der Zeichnung auflegen"""
        painter.save()
        painter.translate(self._box.topLeft())
        painter.scale(1 / scale, 1 / scale)
        painter.drawPixmap(QPointF(0, 0), pixmap)
        painter.restore()

    @staticmethod
    def _polygon(painter, points, fill, line="#141414", width=2.5):
        pen = QPen(QColor(line), width)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(QColor(fill))
        painter.drawPolygon(QPolygonF([QPointF(p[0], p[1]) for p in points]))

    def _paint_stick(self, painter, stick, sticks, buttons, color, between=lambda: None):
        """Stab und Kappe. between zeichnet den Drehring: Er liegt vor dem Stab, aber hinter einer Kappe,
        die zum Betrachter kippt."""
        x, y = PadArt._on_circle(*sticks["left" if stick == "l" else "right"])
        near = -x if self._side == "left" else x           # nach aussen gedrueckt = zum Betrachter
        cx, cy, flat, bulge, half = self.STICKS[self._side][stick]
        pressed = stick + "3" in buttons
        length = self.STICK_LENGTH - (7 if pressed else 0)
        axis = _Axis((cx - self.STICK_LENGTH, cy), self.STICK_ANGLE * y, self.STICK_ANGLE * near)
        top = axis.at(0, 0, length)
        towards = axis.n[2] >= 0

        def stem():
            self._paint_rod(painter, axis, self.STEM / 2, 0, length - half,
                            ("#a9a9a9", "#cfcfcf", "#efefef"), "#808080")

        if towards:
            stem()
            between()
        self._paint_cap(painter, _Axis((top[0], top[1]), self.STICK_ANGLE * y, self.STICK_ANGLE * near),
                        flat, bulge, half, color if pressed else None)
        if not towards:
            stem()
            between()

    def _paint_rod(self, painter, axis, radius, start, end, fills, line):
        """Runder Stab entlang der Achse. Sichtbar ist die vordere Haelfte, beide Enden sind daher Ellipsenboegen."""
        nx, ny, nz = axis.n
        size = math.hypot(nx, ny)
        across = (-ny / size, nx / size)
        front = (-nz * nx / size, -nz * ny / size)

        def arc(height, share):
            center = axis.at(0, 0, height)
            for c, s in _rod_arc(share):
                yield (center[0] + radius * (c * across[0] + s * front[0]),
                       center[1] + radius * (c * across[1] + s * front[1]))
        for share, fill in zip((1.0, 0.72, 0.36), fills):
            self._polygon(painter, [*arc(end, share), *reversed(list(arc(start, share)))],
                          fill, line if share == 1 else fill, 2 if share == 1 else 0.5)

    def _paint_cap(self, painter, axis, flat, bulge, half, lit):
        """Runde Kappe mit gewoelbtem, geriffeltem Rand aus beliebiger Richtung"""
        n, outline = axis.n, []
        nx, ny, nz = n
        for dx, dy in EVERY_4:                             # aeusserster Punkt des Koerpers je Richtung
            along = sum((dx * nx, dy * ny, 0.0 * nz))
            fx, fy, fz = dx - along * nx, dy - along * ny, 0.0 - along * nz
            size = math.sqrt(sum((fx * fx, fy * fy, fz * fz))) or 1e-9
            reach = math.sqrt((bulge * size) ** 2 + (half * along) ** 2)
            outline.append((axis.o[0] + (flat * fx / size + (bulge * bulge * fx + half * half * along * nx) / reach),
                            axis.o[1] + (flat * fy / size + (bulge * bulge * fy + half * half * along * ny) / reach)))
        body = lit.darker(125).name() if lit else "#333333"
        self._polygon(painter, outline, body)
        ribs = QPainterPath()
        for c, s in EVERY_6:
            drawing = False
            for cos_a, sin_a in RIB_PROFILE:
                facing = ((c * axis.v[2] + s * axis.w[2]) * cos_a / bulge + n[2] * sin_a / half)
                if facing <= 0:
                    drawing = False
                    continue
                r = flat + bulge * cos_a
                p = axis.at(r * c, r * s, half * sin_a)
                if drawing:
                    ribs.lineTo(QPointF(p[0], p[1]))
                else:
                    ribs.moveTo(QPointF(p[0], p[1]))
                    drawing = True
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(lit.darker(190).name() if lit else "#5a5a5a"), 1.8))
        painter.drawPath(ribs)
        self._outline(painter, outline, 3)                 # deckt die Enden der Riffel ab
        if abs(n[2]) > 0.02:                               # Daumenflaeche oder Unterseite
            front = n[2] > 0
            r, height = (flat - 5, half) if front else (flat, -half)
            fill = (lit.name() if lit else FACE_COLOR) if front else "#262626"
            self._polygon(painter, [axis.at(r * c, r * s, height) for c, s in EVERY_6], fill)

    def _paint_dpad(self, painter, buttons, color):
        """Stamm und Scheibe mit vier Pfeiltasten, kippen als Einheit um einen Punkt im Gehaeuse"""
        down = ("down" in buttons) - ("up" in buttons)
        near = ("left" in buttons) - ("right" in buttons)
        share = self.DPAD_ANGLE / (math.hypot(down, near) or 1)
        # in Ruhe steht die Scheibe 4 Grad nach unten geneigt
        axis = _Axis(self.DPAD_PIVOT, 4 + down * share, near * share)
        depth, radius, face = self.DPAD_DEPTH, 101, self.DPAD_DEPTH + self.DPAD_DISC

        def circle(height):
            return [axis.at(radius * c, radius * s, height) for c, s in EVERY_6]
        shape = ((-32, -44), (-32, -92), (-18, -98), (18, -98), (32, -92), (32, -44), (20, -33), (-20, -33))
        keys = []
        for name, (dx, dy) in DPAD.items():
            spots = [(y * -dy + x * dx, y * -dx - x * dy) for x, y in shape]     # (nach unten, nach rechts)
            base = [axis.at(d, -rt, face) for d, rt in spots]
            # die Tasten steigen von der Mitte zum Rand hin an
            top = [axis.at(d, -rt, face + 5 + 14 * (-y - 33) / 65) for (d, rt), (_, y) in zip(spots, shape)]
            keys.append((sum(p[2] for p in base), name, base, top))

        def draw_keys():
            for _, name, base, top in sorted(keys):        # die ferne Taste zuerst
                self._paint_key(painter, base, top, color if name in buttons else None)

        def draw_stem():
            self._paint_rod(painter, axis, self.DPAD_STEM, 30, depth, ("#7c7c7c", "#8f8f8f", "#a6a6a6"), "#5f5f5f")

        away = axis.n[2] < 0
        if away:                                           # von hinten gesehen: Tasten hinter der Scheibe
            draw_keys()
        else:
            draw_stem()
        self._polygon(painter, _hull([p[:2] for p in circle(depth) + circle(face)]), "#a3a3a3", "#767676")
        if away:                                           # flache Unterseite
            self._polygon(painter, circle(depth), "#7f7f7f", "#666666", 1.5)
            draw_stem()
        else:
            if axis.n[2] > 0.02:
                self._polygon(painter, circle(face), "#b2b2b2", "#8a8a8a", 1.5)
            draw_keys()

    def _paint_key(self, painter, base, top, lit):
        """Pfeiltaste als Koerper: nur die Flaechen, die zum Betrachter zeigen"""
        side, face = (lit.darker(118).name(), lit.name()) if lit else ("#2c2c2c", FACE_COLOR)
        self._polygon(painter, _hull([p[:2] for p in base + top]), side)
        middle = [sum(p[i] for p in base + top) / (2 * len(base)) for i in range(3)]
        walls = [(base[i - 1], base[i], top[i], top[i - 1]) for i in range(len(base))]
        for points, fill in [(wall, side) for wall in walls] + [(top, face)]:
            a, b = ([points[k][i] - points[0][i] for i in range(3)] for k in (1, 2))
            normal = (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])
            outside = sum(n * (p - m) for n, p, m in zip(normal, points[0], middle))
            if normal[2] * outside > 1e-6:
                self._polygon(painter, points, fill, "#141414" if points is top else fill, 1.2 if points is top else 0.5)
        self._outline(painter, _hull([p[:2] for p in base + top]))

    @staticmethod
    def _outline(painter, points, width=2.5):
        pen = QPen(QColor("#141414"), width)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPolygon(QPolygonF([QPointF(p[0], p[1]) for p in points]))

    def _part(self, painter, name, on=False, dx=0.0, dy=0.0, pivot=None, angle=0.0):
        painter.save()
        painter.translate(QPointF(dx, dy))
        if pivot is not None:
            painter.translate(pivot)
            painter.rotate(angle)
            painter.translate(-pivot)
        (self._on if on else self._svg).render(painter, name, self._bounds[name])
        painter.restore()


class PadArt(_Art):
    """Zeichnet den Controller. Wirft OSError/RuntimeError, wenn das SVG fehlt oder nicht passt."""

    def __init__(self, view="3d"):
        self._view = VIEWS[view]
        self._text = (ASSETS / self._view["file"]).read_text(encoding="utf-8")
        self._svg = _load_svg(self._text)
        self._box = self._svg.viewBoxF()
        ids = self._ids()
        missing = [i for i in ids if not self._svg.elementExists(i)]
        body = re.search(r'<path id="body"[^>]* d="([^"]+)"', self._text)
        if missing or not body:
            raise RuntimeError("Im SVG fehlen: " + ", ".join(missing or ["body"]))
        self._bounds = {i: self._svg.boundsOnElement(i) for i in ids}
        self._body = body.group(1)
        self._on, self._on_color = None, None
        self._cache = {}        # Name -> (Schluessel, QPixmap)

    def _ids(self):
        ids = ["base", "dpad", *BUMPERS.values(), *BUTTONS.values(), *(f"dpad-{name}" for name in DPAD)]
        for side in ("left", "right"):
            ids.append(f"stick-{side}-cap")
            if self._view["trigger"]:
                ids += [f"trigger-{side}", f"extra-{side}"]
        return ids

    def paint(self, painter, width, height, ratio, color,
              sticks, triggers, buttons, glow=0.0, glow_color=None, grip=(0, 0)):
        """In die Flaeche (0, 0, width, height) zeichnen, zentriert und ohne Verzerrung.

        ratio     Bildschirmskalierung, also widget.devicePixelRatioF()
        color     Leuchtfarbe fuer Eingaben (QColor)
        sticks    {"left": (x, y), "right": (x, y)}, je -1 bis 1, y nach unten positiv
        triggers  {"left": 0 bis 1, "right": 0 bis 1}
        buttons   Menge der gedrueckten Tasten, Namen aus ALL_BUTTONS
        glow      0 bis 1: Schein um das Gehaeuse in glow_color
        grip      Griff-Motoren links/rechts, je 0 bis 255
        """
        box, view = self._box, self._view
        scale = min(width / box.width(), height / box.height())
        if scale <= 0:
            return
        self._use_color(color.name())
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.translate(QPointF(round((width - box.width() * scale) / 2),
                                  round((height - box.height() * scale) / 2)))

        if glow > 0.01:
            name = (glow_color or color).name()
            halo = self._cached("glow", (scale, ratio, name), scale, ratio,
                                lambda p: self._paint_glow(p, name), GLOW_MARGIN)
            painter.save()
            painter.setOpacity(min(1.0, glow))
            painter.drawPixmap(QPointF(-GLOW_MARGIN * scale, -GLOW_MARGIN * scale), halo)
            painter.restore()
        # Alles ausser den Sticks nur neu zeichnen, wenn sich eine Taste oder ein Trigger aendert
        pulled = tuple(round(_clamp(triggers[side], 0, 1), 2) for side in ("left", "right"))
        key = (scale, ratio, color.name(), frozenset(buttons), pulled if view["trigger"] else None)
        painter.drawPixmap(QPointF(0, 0), self._cached(
            "scene", key, scale, ratio, lambda p: self._paint_scene(p, scale, ratio, pulled, buttons)))

        self._to_svg(painter, scale)
        self._paint_sticks(painter, sticks, buttons)
        self._paint_grip(painter, grip, glow_color or color)
        painter.restore()

    # ---- intern ---------------------------------------------------------
    def _paint_sticks(self, painter, sticks, buttons):
        for click, side in STICK_CLICKS.items():
            x, y = self._on_circle(*sticks[side])
            self._paint_cap(painter, f"stick-{side}-cap", x, y, click in buttons)

    def _paint_base(self, painter, scale, ratio):
        painter.save()                         # zurueck auf Bildschirmmass fuer das fertige Gehaeuse-Bild
        painter.translate(self._box.topLeft())
        painter.scale(1 / scale, 1 / scale)
        painter.drawPixmap(QPointF(0, 0), self._cached(
            "base", (scale, ratio), scale, ratio, lambda p: self._part(p, "base")))
        painter.restore()

    def _paint_trigger(self, painter, side, value):
        """LT/RT taucht hinter das Gehaeuse und leuchtet staerker, je weiter er gedrueckt ist."""
        element, dy = f"trigger-{side}", value * self._view["trigger"]
        self._part(painter, element, dy=dy)
        if value > 0:
            painter.save()
            painter.setOpacity(value)
            self._part(painter, element, dy=dy, on=True)
            painter.restore()
        return dy

    def _paint_extra(self, painter, side, buttons):
        """Zusatztasten innen neben LB/RB, senden dasselbe wie L3/R3"""
        down = {"left": "xl", "right": "xr"}[side] in buttons
        self._part(painter, f"extra-{side}", dy=4 if down else 0, on=down)

    def _paint_scene(self, painter, scale, ratio, pulled, buttons):
        """Schultertasten, Gehaeuse, Tasten und Steuerkreuz."""
        view = self._view
        # hinter dem Gehaeuse: erst LT/RT, davor LB/RB
        for side, value in zip(("left", "right"), pulled):
            if not view["trigger"]:
                break
            self._paint_trigger(painter, side, value)
            self._paint_extra(painter, side, buttons)
        for name, element in BUMPERS.items():
            down = name in buttons
            self._part(painter, element, dy=view["bumper"] if down else 0, on=down)

        self._paint_base(painter, scale, ratio)
        for name, element in BUTTONS.items():
            down = name in buttons
            self._part(painter, element, dy=view["press"] if down else 0, on=down,
                       shrink=view["shrink"] if down else 1.0)
        self._paint_dpad(painter, buttons)

    def _use_color(self, name):
        if name != self._on_color:
            self._on = _load_svg(_lit(self._text, name))
            self._on_color = name

    def _part(self, painter, element, dx=0.0, dy=0.0, on=False, shrink=1.0):
        bounds = self._bounds[element]
        painter.save()
        painter.translate(QPointF(dx, dy))
        if shrink != 1.0:
            middle = bounds.center()
            painter.translate(middle)
            painter.scale(shrink, shrink)
            painter.translate(-middle)
        (self._on if on else self._svg).render(painter, element, bounds)
        painter.restore()

    def _paint_cap(self, painter, element, x, y, on):
        """Stick zeichnen. In 2D wird die Kappe nur verschoben.

        In 3D kippt der Stick um seinen Drehpunkt. Weil wir schraeg schauen, steht er schon in Ruhe nach
        oben geneigt: nach oben gedrueckt wandert er weit hinaus und wird flacher, nach unten gedrueckt
        zeigt er zu uns und die Kappe wird zum Kreis."""
        painter.save()
        if not self._view["lean"]:
            travel = self._view["cap"]
            painter.translate(QPointF(x * travel, y * travel))
        else:
            rest, more = self._view["lean"]
            height = self._view["height"]
            tx, ty = more * x, more * y - rest          # Neigung in Grad, Richtung auf dem Bildschirm
            angle = math.hypot(tx, ty)
            ux, uy = (tx / angle, ty / angle) if angle else (0.0, -1.0)
            sine = math.sin(math.radians(angle))
            middle = self._bounds[element].center()
            # im SVG sitzt die Kappe in Ruhestellung, deshalb nur den Unterschied dazu verschieben
            painter.translate(middle)
            painter.translate(QPointF(height * sine * ux,
                                      height * (sine * uy + math.sin(math.radians(rest)))))
            k = 1 - math.cos(math.radians(angle))       # um so viel wird die Kappe in dieser Richtung kuerzer
            oval = QTransform(1 - k * ux * ux, -k * ux * uy,
                              -k * ux * uy, 1 - k * uy * uy, 0, 0)
            self._paint_cap_edge(painter, oval, ux, uy, sine)
            painter.setTransform(oval, True)
            painter.translate(-middle)
        self._part(painter, element, on=on)
        painter.restore()

    def _paint_cap_edge(self, painter, oval, ux, uy, sine):
        """Rund gewoelbter, geriffelter Rand der Kappe. Je staerker sie gekippt ist, desto mehr sieht man
        von der Seite, die zu uns zeigt. (ux, uy) ist die Richtung der Neigung, sine ihr Sinus."""
        slices, profile = _cap_edge(*self._view["edge"])
        cosine = math.sqrt(1 - sine * sine)

        painter.setPen(Qt.PenStyle.NoPen)
        for radius, height, grey in slices:                       # Scheiben von unten nach oben
            shift = height * sine
            painter.save()
            painter.translate(QPointF(ux * shift, uy * shift))
            painter.setTransform(oval, True)
            painter.setBrush(QColor(grey, grey, grey))
            painter.drawEllipse(QPointF(0, 0), radius, radius)
            painter.restore()

        ribs = QPainterPath()
        for c, s in EVERY_6:
            facing = -(c * ux + s * uy) * sine
            drawing = False
            for cos_a, sin_a, radius, height in profile:
                shift = height * sine
                if cos_a * facing + sin_a * cosine <= 0:
                    break                                         # ab hier zeigt die Flaeche von uns weg
                point = oval.map(QPointF(radius * c, radius * s)) + QPointF(ux * shift, uy * shift)
                if drawing:
                    ribs.lineTo(point)
                else:
                    ribs.moveTo(point)
                    drawing = True
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor("#5a5a5a"), 2))
        painter.drawPath(ribs)

    def _paint_dpad(self, painter, buttons):
        """Steuerkreuz als eine Einheit um seinen tief liegenden Drehpunkt kippen, auch diagonal.

        Dabei wandert die ganze Scheibe zur gedrueckten Seite, und deren Rand senkt sich ab."""
        pressed = [name for name in DPAD if name in buttons]
        nx = sum(DPAD[name][0] for name in pressed)
        ny = sum(DPAD[name][1] for name in pressed)
        length = math.hypot(nx, ny) if self._view["rock"] else 0
        painter.save()
        if length:
            nx, ny = nx / length, ny / length
            cx, cy, radius = self._view["dpad"]
            sine = DPAD_REACH / DPAD_DEPTH
            k = 1 - math.sqrt(1 - sine * sine)                    # Verkuerzung in Kipprichtung
            slope = math.sin(math.radians(self._view["angle"]))   # Hoehe verschiebt das Bild nach oben
            painter.translate(QPointF(cx + DPAD_REACH * nx, cy + DPAD_REACH * ny + DPAD_DEPTH * k * slope))
            painter.setTransform(QTransform(1 - k * nx * nx, -k * nx * ny + sine * slope * nx,
                                            -k * nx * ny, 1 - k * ny * ny + sine * slope * ny, 0, 0), True)
            painter.translate(QPointF(-cx, -cy))
        self._part(painter, "dpad")
        if length:                                                # abgesenkte Seite liegt leicht im Schatten
            shade = QLinearGradient(QPointF(cx, cy), QPointF(cx + radius * nx, cy + radius * ny))
            shade.setColorAt(0, QColor(0, 0, 0, 0))
            shade.setColorAt(1, QColor(0, 0, 0, 55))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(shade)
            painter.drawEllipse(QPointF(cx, cy), radius, radius)
        for name in pressed:
            self._part(painter, f"dpad-{name}", on=True)
        painter.restore()

    def _paint_glow(self, painter, name):
        unit = self._view.get("unit", 1.0)
        lines = "".join(f'<path d="{self._body}" stroke-width="{n * unit}"/>' for n in range(20, 68, 6))
        svg = _load_svg('<svg xmlns="http://www.w3.org/2000/svg">'
                         f'<g id="glow" fill="none" stroke="{name}" stroke-opacity=".07" '
                         f'stroke-linejoin="round">{lines}</g></svg>')
        svg.render(painter, "glow", svg.boundsOnElement("glow"))

    def _paint_grip(self, painter, grip, color):
        """Griff-Vibration als Wellen neben den Griffen."""
        unit, (left, right) = self._view.get("unit", 1.0), self._view.get("grip_x", (128, 1372))
        for value, x in ((grip[0], left), (grip[1], right)):
            start = 135 if x < self._box.center().x() else -45
            if not value:
                continue
            color = QColor(color)
            color.setAlpha(round(90 + 165 * _clamp(value, 0, 255) / 255))
            pen = QPen(color)
            pen.setWidthF(6.5 * unit)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            for r in (60 * unit, 84 * unit):
                painter.drawArc(QRectF(x - r, self._view["grip_y"] - r, 2 * r, 2 * r), start * 16, 90 * 16)

    @staticmethod
    def _on_circle(x, y):
        """Ecken (1, 1) auf den Kreis holen, damit die Kappe im Ring bleibt."""
        x, y = _clamp(x, -1, 1), _clamp(y, -1, 1)
        length = math.hypot(x, y)
        return (x / length, y / length) if length > 1 else (x, y)


@functools.lru_cache(maxsize=4096)                    # die Rueckseite fragt immer dieselben Stellen ab
def _blend(table, x):
    """Wert aus einer Tabelle (x, Wert), glatt durch alle Stuetzstellen"""
    last = len(table) - 1
    for i in range(last):
        (x0, a), (x1, b) = table[i], table[i + 1]
        if x <= x1:
            (xp, p), (xn, n) = table[max(0, i - 1)], table[min(last, i + 2)]
            t, wide = max(0.0, (x - x0) / (x1 - x0)), x1 - x0
            ma, mb = (b - p) / (x1 - xp) * wide, (n - a) / (xn - x0) * wide     # Steigung an beiden Enden
            return ((2 * t ** 3 - 3 * t * t + 1) * a + (t ** 3 - 2 * t * t + t) * ma
                    + (3 * t * t - 2 * t ** 3) * b + (t ** 3 - t * t) * mb)
    return table[last][1]


class BackArt(PadArt):
    """Rueckseite: LT/RT mit Umschalter, LB/RB, Zusatztasten und die vier Ruecktasten.

    LT/RT sind Koerper und drehen sich um dieselbe Achse wie in der Seitenansicht. Masse fuer RT (links im Bild),
    LT wird gespiegelt. x nach rechts, y nach unten, z zum Betrachter; die Achse liegt bei y = HINGE, z = 0."""
    HINGE = 274
    EXTRA_WAY = 2.4                                    # so weit fahren die Zusatztasten ins Gehaeuse
    RIDGE = ((163, 258), (168, 247), (180, 238), (192, 230), (204, 220), (214, 210), (226, 203), (240, 200),
             (254, 201), (268, 206), (282, 210), (293, 214), (299, 222), (303, 242))            # Oberkante: y
    DEPTH = ((163, 10), (166, 34), (170, 53), (177, 76), (184, 92), (200, 114), (224, 129), (248, 135),
             (266, 132), (276, 125), (285, 112), (291, 92), (297, 66), (303, 36))               # Wand: z
    # vordere Kante der Fingerflaeche: gewoelbt wie die Unterkante von LB/RB, die dort anschliesst
    FRONT = ((163, 261), (172, 250), (184, 240), (204, 228), (226, 220), (244, 217), (268, 219), (290, 225), (303, 243))
    WINDOW = ((208, 237), (215, 234), (264, 234), (271, 237), (273, 268), (267, 275), (212, 275), (205, 268))
    SWITCH = ((217, 241), (261, 241), (265, 268), (213, 268))

    def __init__(self):
        super().__init__("back")
        low, high = self.RIDGE[0][0], self.RIDGE[-1][0]
        self._columns = [low + (high - low) * i / 34 for i in range(35)]

    def _ids(self):
        return ["base", *BUMPERS.values(), *PADDLES.values(), *BACK_BUTTONS.values(), "extra-left", "extra-right",
                "cover-left", "cover-right"]

    def _paint_sticks(self, painter, sticks, buttons):
        pass                                           # von hinten nicht zu sehen

    def _paint_scene(self, painter, scale, ratio, pulled, buttons):
        for name, element in BUMPERS.items():
            down = name in buttons
            self._part(painter, element, dy=self._view["bumper"] if down else 0, on=down)
        for side, value in zip(("left", "right"), pulled):
            painter.save()
            if side == "left":                         # von hinten gesehen rechts
                painter.translate(QPointF(1000, 0))
                painter.scale(-1, 1)
            self._paint_trigger_body(painter, value)
            painter.restore()
        self._paint_base(painter, scale, ratio)
        for side, name in (("left", "xl"), ("right", "xr")):
            down = name in buttons                     # Zusatztaste faehrt durch die Oeffnung ins Gehaeuse:
            self._part(painter, f"extra-{side}", dy=self.EXTRA_WAY if down else 0, on=down)
            if down:                                   # das Gehaeusestueck davor verdeckt ihren unteren Teil
                self._part(painter, f"cover-{side}")
        for name, element in (*PADDLES.items(), *BACK_BUTTONS.items()):
            down = name in buttons
            self._part(painter, element, on=down, shrink=self._view["shrink"] if down else 1.0)

    def _paint_trigger_body(self, painter, value):
        sine, cosine = (f(math.radians(self._view["trigger"] * value)) for f in (math.sin, math.cos))
        lit = QColor(self._on_color)

        def turn(x, y, z):
            return x, self.HINGE + (y - self.HINGE) * cosine + z * sine

        def wall(x, y):
            """Punkt auf der Rueckwand in Ruhe: oben laeuft sie zur Kante hin nach vorne"""
            top, depth = _blend(self.RIDGE, x), _blend(self.DEPTH, x)
            rise = min(1.0, max(0.0, (y - top) / 42))
            return turn(x, y, depth - 30 * min(1.0, depth / 90) * (1 - rise) ** 1.6)

        def shade(light):
            """Grau der Tasten, je nach Druck zur Leuchtfarbe hin gemischt, light 0 bis 2 mit 1 = Grundton"""
            grey, glow = 60, (lit.red(), lit.green(), lit.blue())
            mixed = [grey + (c - grey) * value for c in glow]
            shade = (c * light if light <= 1 else c + (255 - c) * (light - 1) for c in mixed)
            return QColor(*(round(_clamp(v, 0, 255)) for v in shade))

        def fill(points, color):
            painter.setPen(QPen(color, 0.8))           # gleichfarbiger Rand, damit keine Fugen entstehen
            painter.setBrush(color)
            painter.drawPolygon(QPolygonF([QPointF(*p) for p in points]))

        xs = self._columns
        ridge = [wall(x, _blend(self.RIDGE, x)) for x in xs]
        front = [turn(x, max(_blend(self.FRONT, x), _blend(self.RIDGE, x) + 3), 8) for x in xs]
        # Auflageflaeche fuer den Finger: erst zu sehen, wenn der Trigger sich nach unten dreht
        for i in range(len(xs) - 1):
            dip = 0.16 * math.exp(-((xs[i] - 244) / 24) ** 2)
            fill((front[i], front[i + 1], ridge[i + 1], ridge[i]), shade(1.22 - dip))
        outline = QColor("#141414")

        def contour(points):
            pen = QPen(outline, 2.5)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPolygon(QPolygonF([QPointF(*p) for p in points]))

        if value > 0.02:
            contour([*front, *ridge[::-1]])
        # Rueckwand in drei Reihen: gewoelbte Kante oben, darunter senkrecht ins Gehaeuse
        for i in range(len(xs) - 1):
            a, b = xs[i], xs[i + 1]
            ahead, behind = min(xs[-1], b + 9), max(xs[0], a - 9)          # ueber ein Stueck gemittelt, sonst Streifen
            slope = (_blend(self.DEPTH, ahead) - _blend(self.DEPTH, behind)) / (ahead - behind)
            facing = 1 / math.hypot(1, slope)          # wie weit die Flaeche zum Betrachter zeigt
            for upper, lower, light in ((0, 7, 1.2), (7, 16, 1.14), (16, 28, 1.07), (28, 42, 1.0), (42, 100, 0.93)):
                ya, yb = _blend(self.RIDGE, a), _blend(self.RIDGE, b)
                fill((wall(a, ya + upper), wall(b, yb + upper), wall(b, yb + lower), wall(a, ya + lower)),
                     shade(light * (0.62 + 0.38 * facing)))
        contour([wall(xs[0], 320), *ridge, wall(xs[-1], 320)])
        edge = QPen(shade(1.32), 1.6)
        edge.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(edge)                           # Lichtkante
        path = QPainterPath()
        path.moveTo(QPointF(ridge[3][0], ridge[3][1] + 2.5))
        for p in ridge[4:-4]:
            path.lineTo(QPointF(p[0], p[1] + 2.5))
        painter.drawPath(path)
        # Fenster mit dem Umschalter Hall-Effekt/Klick
        for points, color, width in ((self.WINDOW, shade(0.55), 1.2), (self.SWITCH, QColor("#b01a15"), 1.8)):
            pen = QPen(outline, width)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.setBrush(color)
            painter.drawPolygon(QPolygonF([QPointF(*wall(*p)) for p in points]))
        painter.setPen(QPen(QColor("#e8453f"), 1.8))
        for top, bottom in ((227, 225), (236, 234), (253, 256)):
            painter.drawLine(QPointF(*wall(top, 244)), QPointF(*wall(bottom, 265)))


def load_view(name):
    """Zeichnung zu einer Ansicht aus VIEWS"""
    return BackArt() if name == "back" else PadArt(name)


class PadView(QWidget):
    """Eigenstaendiges Widget: set_stick, set_trigger, set_button, reset."""

    def __init__(self, parent=None, view="3d", accent="#8b5cf6", show_values=False):
        super().__init__(parent)
        self._art = load_view(view)
        self._accent = QColor(accent)
        self._show_values = show_values
        self._clear()
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumSize(QSize(272, 182))

    def set_stick(self, side, x, y):
        self._change(self._sticks, side, (_clamp(x, -1, 1), _clamp(y, -1, 1)))

    def set_trigger(self, side, value):
        self._change(self._triggers, side, _clamp(value, 0, 1))

    def set_button(self, name, pressed):
        self._change(self._buttons, name, bool(pressed))

    def set_accent(self, color):
        self._accent = QColor(color)
        self.update()

    def reset(self):
        self._clear()
        self.update()

    def _clear(self):
        self._sticks = {"left": (0.0, 0.0), "right": (0.0, 0.0)}
        self._triggers = {"left": 0.0, "right": 0.0}
        self._buttons = dict.fromkeys(ALL_BUTTONS, False)

    def _change(self, store, key, value):
        if key not in store:
            raise KeyError(f"Unbekannt: {key!r}, erlaubt: {', '.join(store)}")
        if store[key] != value:
            store[key] = value
            self.update()   # Qt fasst mehrere Aufrufe zu einem Bild zusammen

    def sizeHint(self):
        return QSize(680, 453)

    def paintEvent(self, _event):
        painter = QPainter(self)
        height = self.height() - (44 if self._show_values else 0)
        self._art.paint(painter, self.width(), height, self.devicePixelRatioF(),
                        self._accent, self._sticks, self._triggers,
                        {name for name, down in self._buttons.items() if down})
        if self._show_values:
            painter.setPen(self.palette().windowText().color())
            for side, x in (("left", 0), ("right", self.width() / 2)):
                sx, sy = self._sticks[side]
                painter.drawText(QRectF(x, height, self.width() / 2, 44),
                                 Qt.AlignmentFlag.AlignCenter,
                                 f"X {sx:+.3f}   Y {sy:+.3f}   T {self._triggers[side]:.2f}")
        painter.end()


def _demo():
    app = QApplication(sys.argv)
    name = sys.argv[1] if len(sys.argv) > 1 else "3d"
    if name not in VIEWS:
        sys.exit("Ansichten: " + ", ".join(VIEWS))
    view = PadView(view=name, show_values=True)
    view.setWindowTitle("PadView - Vorschau")
    view.resize(1020, 724)
    tick = 0

    def step():
        nonlocal tick
        tick += 1
        angle = tick * 0.04
        view.set_stick("left", math.cos(angle), math.sin(angle))
        view.set_stick("right", math.sin(angle * 0.7), 0)
        view.set_trigger("left", (math.sin(angle) + 1) / 2)
        view.set_trigger("right", (math.cos(angle) + 1) / 2)
        active = ALL_BUTTONS[tick // 30 % len(ALL_BUTTONS)]
        for name in ALL_BUTTONS:
            view.set_button(name, name == active)

    timer = QTimer(view)
    timer.timeout.connect(step)
    timer.start(16)
    view.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(_demo())
