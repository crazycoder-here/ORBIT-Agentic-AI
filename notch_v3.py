"""ORBIT notch v3 feature layer.

Additive module used by side_notch.py. All features are guarded by NOTCH_FLAGS
from side_notch.py; unknown integrations stay behind False flags.
"""
import ctypes
import ctypes.wintypes as wt
import json
import math
import os
import random
import time
from collections import deque
from pathlib import Path

from PySide6.QtCore import (QAbstractNativeEventFilter, QEvent, QObject, QPoint, QPointF,
                            QRect, QRectF, QTimer, Qt)
from PySide6.QtGui import (QColor, QCursor, QFont, QFontMetrics, QGradient, QGuiApplication,
                           QLinearGradient, QPainter, QPainterPath, QPen, QPolygonF)
from PySide6.QtWidgets import QApplication, QLineEdit, QWidget

BODY = QColor("#0A0A12")
PANEL_BG = QColor(14, 14, 24, 255)  # opaque panel; no caption/orb bleed-through
TEXT = QColor("#EDEBFF")
AMBER = QColor("#E8B26A")
VIOLET = QColor("#A98BFF")
PINK = QColor("#FF9AD5")
MINT = QColor("#7CF5C8")
CORAL = QColor("#FF7A8A")
WARM = QColor("#FFAAC8")
DIM = QColor(237, 235, 255, 140)
GOLDEN = math.pi * (3.0 - math.sqrt(5.0))
VISUAL_FADE_MS = 250  # constellation/glyph fade on leaving thinking/working
MOD_CTRL, MOD_SHIFT, MOD_NOREPEAT = 2, 4, 0x4000
WM_HOTKEY = 0x0312
VK_SPACE, VK_R = 0x20, 0x52
HOTKEY_TYPE, HOTKEY_REEL = 1, 2


def log(msg):
    print(f"[notch-v3] {msg}", flush=True)


def clamp(v, lo, hi):
    return max(lo, min(hi, v))


def lerp(a, b, t):
    return a + (b - a) * t


def ease(t):
    t = clamp(t, 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def morph(src, dst, t):
    e = ease(t)
    return [(lerp(s[0], d[0], e), lerp(s[1], d[1], e), lerp(s[2], d[2], e))
            for s, d in zip(src, dst)]


class Level:
    """5.3 level smoothing; returns None when stale (use synthetic motion)."""

    def __init__(self):
        self.v = self.target = self.last = 0.0

    def push(self, value, now):
        try:
            self.target = clamp(float(value), 0.0, 1.0)
        except (TypeError, ValueError):
            return
        self.last = now

    def step(self, now):
        if now - self.last > 0.3:
            self.target = 0.0
            return None
        self.v += (self.target - self.v) * (0.5 if self.target > self.v else 0.12)
        return self.v


class EscapeFilter(QObject):
    """App-level Escape catcher so the type view closes even while the line edit has focus."""

    def __init__(self, v3):
        super().__init__()
        self.v3 = v3

    def eventFilter(self, _obj, event):
        try:
            if event.type() == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Escape:
                if self.v3.keyPress(event):
                    return True
        except Exception:
            pass
        return False


class HotkeyFilter(QAbstractNativeEventFilter):
    def __init__(self, cb):
        super().__init__()
        self.cb = cb

    def nativeEventFilter(self, etype, message):
        try:
            if etype == b"windows_generic_MSG":
                msg = wt.MSG.from_address(int(message))
                if msg.message == WM_HOTKEY:
                    self.cb(int(msg.wParam))
                    return True, 0
        except Exception:
            pass
        return False, 0


def register_hotkey(hid, mods, vk):
    try:
        ok = bool(ctypes.windll.user32.RegisterHotKey(None, hid, mods | MOD_NOREPEAT, vk))
        if not ok:
            log(f"hotkey {hid} could not be registered (already taken?)")
        return ok
    except Exception as exc:
        log(f"hotkey {hid} registration error {type(exc).__name__}: {exc}")
        return False


def unregister_hotkey(hid):
    try:
        ctypes.windll.user32.UnregisterHotKey(None, hid)
    except Exception:
        pass


def user_state():
    s = ctypes.c_int(0)
    try:
        ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(s))
    except Exception:
        return 5
    return int(s.value)


def should_hide():
    return user_state() in (2, 3, 4)


def fib_points(count, seed=1):
    rnd = random.Random(seed)
    pts = []
    for i in range(count):
        y = 1.0 - 2.0 * (i + 0.5) / count
        r = math.sqrt(max(0.0, 1.0 - y * y))
        a = GOLDEN * i
        pts.append((math.cos(a) * r, y, math.sin(a) * r, rnd.random()))
    return pts


def sample_path(path, n):
    pts = [path.pointAtPercent(i / max(1, n - 1)) for i in range(n)]
    xs = [p.x() for p in pts]
    ys = [p.y() for p in pts]
    cx, cy = (min(xs) + max(xs)) / 2.0, (min(ys) + max(ys)) / 2.0
    s = max(max(xs) - min(xs), max(ys) - min(ys)) / 2.0 or 1.0
    return [((p.x() - cx) / s, -(p.y() - cy) / s, 0.0) for p in pts]


def build_glyphs(counts=(70, 110, 260)):
    """5.4 glyph paths, sampled once per particle tier."""
    from PySide6.QtGui import QFont

    def search():
        p = QPainterPath()
        p.addEllipse(QRectF(0, 0, 10, 10))
        p.moveTo(8.5, 8.5)
        p.lineTo(14, 14)
        return p

    def terminal():
        p = QPainterPath()
        p.addText(0, 0, QFont("Consolas", 20), ">_")
        return p

    def folder():
        p = QPainterPath()
        p.addRoundedRect(QRectF(0, 3, 14, 10), 1.5, 1.5)
        p.addRect(QRectF(0, 0, 6, 3))
        return p

    def lock():
        p = QPainterPath()
        p.addRoundedRect(QRectF(0, 6, 12, 9), 1.5, 1.5)
        p.arcMoveTo(QRectF(2, 0, 8, 12), 0)
        p.arcTo(QRectF(2, 0, 8, 12), 0, 180)
        return p

    def note():
        p = QPainterPath()
        p.addEllipse(QRectF(0, 9, 6, 5))
        p.moveTo(6, 11)
        p.lineTo(6, 0)
        p.lineTo(11, 2)
        return p

    makers = {"search": search, "folder": folder, "terminal": terminal,
              "lock": lock, "note": note}
    out = {}
    for n in counts:
        for name, fn in makers.items():
            try:
                out[(name, n)] = sample_path(fn(), n)
            except Exception as exc:
                log(f"glyph {name}/{n} skipped ({type(exc).__name__}: {exc})")
    return out


TOOL_GLYPH_RULES = (
    ("search", ("search", "find", "research", "query", "inspect", "analyze", "scan", "look")),
    ("folder", ("file", "folder", "workspace", "plugin", "repo", "document", "presentation",
                "pdf", "report", "memory", "checkpoint", "automation")),
    ("terminal", ("code", "run", "execute", "terminal", "script", "build", "repair", "health",
                  "generation", "generate")),
    ("lock", ("lock", "lock", "approve", "permission", "sentry", "sensitive", "forget",
              "purge", "deactivate", "remove", "offline")),
    ("note", ("music", "media", "volume", "song", "spotify", "youtube", "audio", "sound")),
)


def glyph_for_tool(name):
    low = str(name or "").lower()
    for glyph, needles in TOOL_GLYPH_RULES:
        if any(word in low for word in needles):
            return glyph
    return None


class EdgeGlow(QWidget):
    """Separate frameless, click-through, always-on-top strip window."""

    def __init__(self, v3):
        super().__init__()
        self.v3 = v3
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool |
                            Qt.WindowType.WindowStaysOnTopHint |
                            Qt.WindowType.WindowTransparentForInput)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.timer = QTimer(self)
        self.timer.setInterval(83)
        self.timer.timeout.connect(self.update)

    def place(self):
        screen = QGuiApplication.primaryScreen()
        self.setGeometry(screen.availableGeometry())
        return self.geometry()

    def paintEvent(self, _event):
        p = QPainter(self)
        col = AMBER if self.v3.approval else MINT
        w, h = self.width(), self.height()
        for side in range(4):
            if side == 0:
                rect, horiz = QRectF(0, 0, w, 3), True
            elif side == 1:
                rect, horiz = QRectF(0, h - 3, w, 3), True
            elif side == 2:
                rect, horiz = QRectF(0, 0, 3, h), False
            else:
                rect, horiz = QRectF(w - 3, 0, 3, h), False
            g = QLinearGradient(rect.topLeft(), rect.bottomRight() if horiz else rect.bottomLeft())
            g.setColorAt(0.0, QColor(col.red(), col.green(), col.blue(), 150))
            g.setColorAt(1.0, QColor(col.red(), col.green(), col.blue(), 0))
            p.fillRect(rect, g)
            inner = QRectF(rect.x() + (0 if side == 0 else -3 if side == 1 else 3 if side == 2 else 0),
                           rect.y() + (3 if side == 0 else -6 if side == 1 else 0 if side == 2 else 0),
                           rect.width() if horiz else rect.width(), rect.height() if horiz else rect.height())
            g2 = QLinearGradient(inner.topLeft(), inner.bottomRight())
            g2.setColorAt(0.0, QColor(col.red(), col.green(), col.blue(), 62))
            g2.setColorAt(1.0, QColor(col.red(), col.green(), col.blue(), 0))
            p.fillRect(inner, g2)
        p.end()


class AgentCursor(QWidget):
    def __init__(self, v3):
        super().__init__()
        self.v3 = v3
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool |
                            Qt.WindowType.WindowStaysOnTopHint |
                            Qt.WindowType.WindowTransparentForInput)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.resize(48, 48)
        self.target = QPointF(24, 24)
        self.posf = QPointF(24, 24)
        self.ripple = -1.0
        self.timer = QTimer(self)
        self.timer.setInterval(33)
        self.timer.timeout.connect(self.step)

    def step(self):
        self.posf += (self.target - self.posf) * 0.18
        self.move(int(self.posf.x() - 24), int(self.posf.y() - 24))
        if self.ripple >= 0.0:
            self.ripple += 0.05
            if self.ripple > 1.0:
                self.ripple = -1.0
        self.update()

    def set_target(self, point):
        area = QGuiApplication.primaryScreen().availableGeometry()
        self.target = QPointF(clamp(point.x() - 24, area.left(), area.right() - 48),
                              clamp(point.y() - 24, area.top(), area.bottom() - 48))
        if not self.timer.isActive():
            self.timer.start()
        self.show()

    def click(self):
        self.ripple = 0.0

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        col = AMBER if self.v3.approval else MINT
        for i, rad in enumerate((12.0, 8.0, 4.0)):
            p.setPen(QPen(QColor(col.red(), col.green(), col.blue(), 150 + i * 30), 1))
            p.drawEllipse(QRectF(24 - rad, 24 - rad, rad * 2, rad * 2))
        if self.ripple >= 0.0:
            r = 8.0 + 16.0 * ease(self.ripple)
            p.setPen(QPen(QColor(col.red(), col.green(), col.blue(),
                                 int(180 * (1.0 - self.ripple))), 1))
            p.drawEllipse(QRectF(24 - r, 24 - r, r * 2, r * 2))
        p.end()


class ReelWindow(QWidget):
    """9:16 reel mode — exempt from the normal CPU budget."""

    def __init__(self, v3):
        super().__init__()
        self.v3 = v3
        self.setWindowTitle("ORBIT Reel")
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool |
                            Qt.WindowType.WindowStaysOnTopHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, False)
        self.points = fib_points(600, 4242)
        screen = QGuiApplication.primaryScreen().availableGeometry()
        h = max(360, screen.height())
        w = int(h * 9.0 / 16.0)
        self.resize(w, h)
        self.move(screen.right() - w, screen.top())
        self.timer = QTimer(self)
        self.timer.setInterval(33)
        self.timer.timeout.connect(self.update)

    def showEvent(self, event):
        super().showEvent(event)
        if not self.timer.isActive():
            self.timer.start()

    def hideEvent(self, event):
        self.timer.stop()
        super().hideEvent(event)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.fillRect(self.rect(), BODY)
        cx, cy = self.width() / 2.0, self.height() * 0.42
        state = self.v3.cap._state if self.v3.cap else "idle"
        color = {"listening": AMBER, "thinking": VIOLET, "working": VIOLET,
                 "speaking": PINK, "disconnected": CORAL}.get(state, AMBER)
        t = time.monotonic()
        radius = min(180.0, self.width() * 0.46)
        p.setPen(QPen(QColor(color.red(), color.green(), color.blue(), 210), 1))
        for x, y, z, rnd in self.points:
            a = t * (0.2 + 0.1 * rnd)
            c, s = math.cos(a), math.sin(a)
            xr = x * c + z * s
            k = 0.86 + 0.14 * math.sin(t * 2.0 + rnd * 6.28)
            p.drawPoint(QPointF(cx + xr * radius * k, cy + y * radius * k))
        pill = state.upper()
        font = QFont("Consolas", 12)
        p.setFont(font)
        fm = QFontMetrics(font)
        pw = fm.horizontalAdvance(pill) + 28
        pr = QRectF(cx - pw / 2.0, cy + radius + 28, pw, 28)
        p.setPen(QPen(QColor(color.red(), color.green(), color.blue(), 200), 1))
        p.drawRoundedRect(pr, 12, 12)
        p.drawText(pr, Qt.AlignmentFlag.AlignCenter, pill)
        caption = " ".join(w["word"] for w in self.v3.cap._words[-12:]) if self.v3.cap else ""
        if caption:
            p.setPen(QPen(DIM, 1))
            p.drawText(QRectF(20, int(pr.bottom()) + 20, self.width() - 40, 120),
                       Qt.TextFlag.TextWordWrap, caption)
        p.end()


class NotchV3:
    def __init__(self, cap, flags, proof_dir="_proof", proof_capture=False):
        self.cap = cap
        self.flags = dict(flags)
        self.proof_dir = Path(proof_dir)
        self.proof_capture = bool(proof_capture)
        self.proof_tags = set()

        self.hint = "normal"
        self.attention = 1.0
        self.attention_target = 1.0
        self.attention_since = time.monotonic()
        self.attention_state = "engaged"
        self.level = Level()
        self.level_v = 0.0
        self.last_level_at = 0.0
        self.mood = "calm"
        self.speed = 1.0
        self.visual_override = None
        self.override_until = 0.0
        self.override_start = 0.0
        self.done_fx = None
        self.done_at = 0.0
        self.shake_until = 0.0
        self.glitch_until = 0.0
        self.glyph = None
        self.glyph_start = 0.0
        self.glyph_until = 0.0
        self.stars = []
        self.star_collapse = None
        self.visual_state = ""
        self.visual_leave_at = 0.0
        self.glyphs = {}
        if self.flags.get("TOOL_GLYPHS"):
            try:
                from registry_data import TOOL_SPECS
                names = [spec.name for spec in TOOL_SPECS]
                log(f"TOOL_SPECS_COUNT {len(names)}")
                log("TOOL_NAMES " + ",".join(names))
                self.glyphs = build_glyphs()
                log("GLYPH_MAP " + ",".join(f"{n}:{glyph_for_tool(n) or 'ribbon'}" for n in names))
            except Exception as exc:
                log(f"UNKNOWN tool registry/glyph build failed: {type(exc).__name__}: {exc}")
        self.tool_log = []

        self.panel = None
        self.task_title = ""
        self.steps = []
        self.current_tool = ""
        self.progress = None
        self.approval = None
        self.undo_info = None
        self.chip = None
        self.pc = None
        self.pc_target = None
        self.replies_enabled = bool(self.flags.get("REPLIES"))

        self.prefs_path = Path(__file__).resolve().parent / "notch_prefs.json"
        self.corner = self._load_corner()
        self.drag_origin = None
        self.drag_pos = None
        self.last_cursor_poll = 0.0
        self.lean = QPointF(0.0, 0.0)
        self.last_input_at = time.monotonic()
        self.last_fs_state = None
        self.fs_hide = False
        self.app = None
        self.hotkey_filter = None
        self.escape_filter = None
        self.edge = None
        self.cursor = None
        self.reel = None
        self.fs_timer = None
        self.input_edit = None
        self.buttons = []
        self.panel_rect = QRect()
        self._coord_proof_done = False

    # ---------- setup ----------
    def _load_corner(self):
        try:
            data = json.loads(self.prefs_path.read_text(encoding="utf-8"))
            corner = str(data.get("corner", "br")).lower()
            return corner if corner in ("tl", "tr", "bl", "br") else "br"
        except Exception:
            return "br"

    def _save_corner(self, corner):
        self.corner = corner
        try:
            self.prefs_path.write_text(json.dumps({"corner": corner}, indent=2), encoding="utf-8")
            log(f"corner persisted corner={corner} path={self.prefs_path}")
        except Exception as exc:
            log(f"corner persist failed: {type(exc).__name__}: {exc}")

    def attach(self, app):
        self.app = app
        # Fullscreen auto-hide must not terminate the app when its last window vanishes.
        app.setQuitOnLastWindowClosed(False)
        self.escape_filter = EscapeFilter(self)
        app.installEventFilter(self.escape_filter)
        if self.flags.get("HOTKEYS"):
            self.hotkey_filter = HotkeyFilter(self.hotkey)
            app.installNativeEventFilter(self.hotkey_filter)
            for hid, mods, vk in ((HOTKEY_TYPE, MOD_CTRL | MOD_SHIFT, VK_SPACE),
                                  (HOTKEY_REEL, MOD_CTRL | MOD_SHIFT, VK_R)):
                register_hotkey(hid, mods, vk)
        if self.flags.get("EDGE_GLOW"):
            self.edge = EdgeGlow(self)
            self.edge.place()
        if self.flags.get("AGENT_CURSOR"):
            self.cursor = AgentCursor(self)
        if self.flags.get("REEL_MODE"):
            self.reel = ReelWindow(self)
        if self.flags.get("FULLSCREEN_HIDE"):
            self.fs_timer = QTimer(self.cap)
            self.fs_timer.setInterval(2000)
            self.fs_timer.timeout.connect(self.poll_fullscreen)
            self.fs_timer.start()
        self.cap.setMouseTracking(True)
        log(f"attached flags={json.dumps(self.flags, sort_keys=True)}")

    def shutdown(self):
        if self.escape_filter and self.app:
            try:
                self.app.removeEventFilter(self.escape_filter)
            except Exception:
                pass
        for hid in (HOTKEY_TYPE, HOTKEY_REEL):
            unregister_hotkey(hid)
        if self.hotkey_filter and self.app:
            try:
                self.app.removeNativeEventFilter(self.hotkey_filter)
            except Exception:
                pass
        for w in (self.edge, self.cursor, self.reel):
            if w:
                w.timer.stop()
                w.close()

    # ---------- protocol ----------
    def dispatch(self, msg):
        kind = msg.get("type")
        now = time.monotonic()
        self.last_input_at = now
        if kind == "notch_attention":
            if self.flags.get("ATTENTION"):
                state = str(msg.get("state", "")).lower()
                if state not in ("hearing", "engaged", "ignored"):
                    return True
                self.attention_state = state
                self.attention_target = 0.45 if state in ("hearing", "ignored") else 1.0
                self.attention_since = now
                log(f"attention state={state} target={self.attention_target:.2f}")
            return True
        if kind == "notch_hint":
            if self.flags.get("HOLD_HINTS"):
                hint = str(msg.get("hold", "normal")).lower()
                self.hint = hint if hint in ("short", "normal", "long") else "normal"
                log(f"hint hold={self.hint} multiplier={self.hold_multiplier():.2f}")
            return True
        if kind == "notch_level":
            if self.flags.get("LEVEL_AUDIO"):
                role = str(msg.get("role", ""))
                if role in ("mic", "out"):
                    self.level.push(msg.get("v", 0.0), now)
            return True
        if kind == "audio_energy":
            if self.flags.get("LEVEL_AUDIO"):
                role = "mic" if str(msg.get("speaker", "")) in ("user", "orbit") else "out"
                self.level.push(msg.get("energy", 0.0), now)
            return True
        if kind == "notch_mood":
            v = str(msg.get("v", "calm")).lower()
            if v in ("calm", "brisk", "warm"):
                self.mood = v
                self.speed = {"calm": 0.8, "brisk": 1.4, "warm": 1.0}[v]
                log(f"mood={v} speed={self.speed:.2f}")
            return True
        if kind == "notch_tool":
            if self.flags.get("TOOL_GLYPHS") or self.flags.get("CONSTELLATION"):
                name = str(msg.get("name", ""))
                phase = str(msg.get("phase", ""))
                ok = bool(msg.get("ok", True))
                self.tool_log.append((now, name, phase, ok))
                glyph = glyph_for_tool(name) if self.flags.get("TOOL_GLYPHS") else None
                if phase == "start" and glyph:
                    self.glyph = glyph
                    self.glyph_start = now
                    self.glyph_until = now + 1.35
                    log(f"glyph tool={name!r} -> {glyph}")
                if phase == "start" and self.flags.get("CONSTELLATION"):
                    if self.star_collapse is None:
                        n = len(self.stars)
                        a = n * 2.399963
                        size, _r = self.cap._orb_metrics()
                        radius = size * 0.46 * 1.35
                        cx = self.cap._w / 2.0
                        cy = self.cap._h / 2.0
                        self.stars.append((cx + math.cos(a) * radius,
                                           cy + math.sin(a) * radius, now))
                        capped = len(self.stars) > 12
                        self.stars = self.stars[-12:]
                        log(f"star n={len(self.stars)} angle={a:.6f}"
                            + (" cap=12 reached" if capped else ""))
                if phase == "end":
                    self.current_tool = ""
            return True
        if kind == "notch_step":
            if self.flags.get("PANELS"):
                self.task_title = str(msg.get("task", ""))[:80]
                index = msg.get("index")
                total = msg.get("total", None)
                label = str(msg.get("label", ""))[:70]
                try:
                    index = int(index)
                except (TypeError, ValueError):
                    index = 0
                while len(self.steps) < index:
                    self.steps.append({"label": "", "done": False})
                if index:
                    self.steps[index - 1]["label"] = label
                if total is not None:
                    try:
                        self.progress = (index / float(total)) if float(total) else None
                    except (TypeError, ValueError):
                        self.progress = None
                self.panel = "task"
                self.current_tool = self.current_tool or str(msg.get("label", ""))[:40]
                log(f"task={self.task_title!r} index={index} total={total} label={label!r}")
            return True
        if kind == "notch_approval":
            if self.flags.get("PANELS"):
                self.approval = {"id": str(msg.get("id", "")),
                                 "kind": str(msg.get("kind", "generic")),
                                 "text": str(msg.get("text", ""))[:180],
                                 "detail": str(msg.get("detail", ""))[:180]}
                self.panel = "approval"
                self.pc = self.pc or {"active": True, "kind": "approval", "x": 0, "y": 0}
                log(f"approval id={self.approval['id']!r} kind={self.approval['kind']}")
                self.save_proof("panel_approval")
            return True
        if kind == "notch_pc":
            if self.flags.get("PC_BADGE"):
                active = bool(msg.get("active", False))
                kind = str(msg.get("kind", ""))
                x = msg.get("x", 0)
                y = msg.get("y", 0)
                try:
                    x, y = float(x), float(y)
                except (TypeError, ValueError):
                    x, y = 0.0, 0.0
                self.pc = {"active": active, "kind": kind, "x": x, "y": y}
                if active:
                    self.pc_target = self.physical_to_logical(x, y)
                    if self.cursor:
                        self.cursor.set_target(self.pc_target)
                        if kind == "click":
                            self.cursor.click()
                    self.panel = "task" if not self.approval else self.panel
                else:
                    if self.pc_target is None:
                        pass
                    self.pc_target = None
                log(f"pc active={active} kind={kind} physical=({x:.0f},{y:.0f}) "
                    f"logical=({self.pc_target.x():.0f},{self.pc_target.y():.0f})"
                    if self.pc_target else f"pc active={active} kind={kind}")
            return True
        if kind == "notch_done":
            if self.flags.get("DONE_FX"):
                ok = bool(msg.get("ok", True))
                summary = str(msg.get("summary", ""))[:120]
                self.done_fx = "ok" if ok else "fail"
                self.done_at = now
                self.visual_override = "mint" if ok else "coral"
                self.override_start = now
                self.override_until = now + 0.4
                if not ok:
                    self.shake_until = now + 0.3
                    self.glitch_until = now + 0.18
                log(f"done ok={ok} summary={summary!r} fx={self.done_fx}")
                self.save_proof("done_ok" if ok else "done_fail")
            if self.star_collapse is None and self.stars:
                self.star_collapse = (now, list(self.stars))
            if self.flags.get("PANELS") and self.panel not in ("approval", "type"):
                self.panel = "task" if self.steps else None
            return True
        if kind == "notch_undo":
            if self.flags.get("PANELS"):
                available = bool(msg.get("available", False))
                self.undo_info = {"available": available, "label": str(msg.get("label", ""))[:60]}
                log(f"undo available={available} label={self.undo_info['label']!r}")
            return True
        if kind == "notch_chip":
            if self.flags.get("PANELS"):
                self.chip = {"text": str(msg.get("text", ""))[:90],
                             "until": now + clamp(float(msg.get("ttl", 8) or 8), 0.5, 60.0)}
            return True
        if kind == "notch_reply":
            choice = str(msg.get("choice", "")).lower()
            if choice in ("allow", "deny", "done", "undo", "stop"):
                ident = str(msg.get("id", ""))
                log(f"notch_reply handled choice={choice} id={ident!r} (bridge owns the effect)")
                if choice != "stop":
                    self.approval = None
                    if choice == "deny":
                        self.pc = None
                    self.panel = "type" if self.panel == "type" else None
                    if self.input_edit:
                        self.input_edit.hide()
                    self.cap._set_state(self.cap._state, reason="notch_reply",
                                        external=False, cancel=False)
                    self.cap.update()
            else:
                log(f"notch_reply unknown choice={choice!r} no-op")
            return True
        if kind == "notch_input":
            log(f"notch_input ignored: UNKNOWN bridge handler text={str(msg.get('text',''))[:40]!r}")
            return True
        return False

    def physical_to_logical(self, x, y):
        screen = QGuiApplication.primaryScreen()
        dpr = screen.devicePixelRatio() or 1.0
        origin = screen.geometry().topLeft()
        point = QPointF(origin.x() + x / dpr, origin.y() + y / dpr)
        if not self._coord_proof_done:
            self._coord_proof_done = True
            log(f"COORD PROOF dpr={dpr:.3f} physical=({x:.0f},{y:.0f}) "
                f"logical=({point.x():.1f},{point.y():.1f}) origin=({origin.x()},{origin.y()})")
        return point

    def hold_multiplier(self):
        return {"short": 0.6, "normal": 1.0, "long": 1.6}.get(self.hint, 1.0)

    def hold(self, kind, words=0):
        if not self.flags.get("HOLD_HINTS"):
            return {"speech": min(12.0, 5.0 + 0.3 * words), "listen": 3.5, "log": 6.0}[kind]
        base = min(5.0 + 0.3 * words, 12.0) if kind == "speech" else (
            3.5 if kind == "listen" else 6.0)
        return base * self.hold_multiplier()

    # ---------- state hooks ----------
    def on_state(self, state, reason=""):
        now = time.monotonic()
        self.last_input_at = now
        if reason == "interrupted":
            self.visual_override = "amber"
            self.override_start = now
            self.override_until = now + 0.25
            self.done_fx = None
            log(f"interrupted morph start t={now:.3f} duration=250ms")
        if state in ("listening", "thinking", "working", "speaking"):
            self.cap._frozen_t = now
        if state in ("idle", "disconnected") and not self.panel:
            if self.edge and self.edge.isVisible():
                self.edge.hide()
                self.edge.timer.stop()

    def on_message_attention_from_gate(self, decision, audio_arriving=False):
        if not self.flags.get("ATTENTION"):
            return
        if audio_arriving:
            self.dispatch({"type": "notch_attention", "state": "hearing"})
        self.dispatch({"type": "notch_attention",
                       "state": "engaged" if decision == "FORWARD" else "ignored"})

    def interactive(self, state=""):
        return bool(self.panel in ("approval", "type") or
                    (self.flags.get("CORNER_DRAG") and self.drag_origin is not None))

    def panel_size(self):
        if self.panel == "approval":
            return 296, 176 if self.approval and self.approval.get("kind") == "owner_only" else 208
        if self.panel == "type":
            return 296, 104
        if self.panel == "task":
            return 296, min(260, 116 + 24 * min(4, len(self.steps)))
        return 38, 38

    # ---------- tick ----------
    def tick(self, now):
        st = self.cap._state
        if st in ("thinking", "working"):
            self.visual_state = st
            self.visual_leave_at = 0.0
        elif self.visual_state in ("thinking", "working") and not self.visual_leave_at:
            self.visual_leave_at = now
        if self.flags.get("ATTENTION"):
            t = clamp((now - self.attention_since) / 0.3, 0.0, 1.0)
            self.attention = lerp(self.attention, self.attention_target, ease(t) * 0.18 + 0.02)
        lv = self.level.step(now) if self.flags.get("LEVEL_AUDIO") else None
        self.level_v = lv if lv is not None else 0.0
        if lv is not None:
            self.last_level_at = now
        if lv is not None and self.cap._caption_trace and random.random() < 0.02:
            log(f"level v={lv:.3f} radius_mult={1.0 + 0.12 * lv:.3f}")
        if self.glyph and now > self.glyph_until:
            self.glyph = None
        if self.star_collapse is not None and now - self.star_collapse[0] >= 0.4:
            self.stars = []
            self.star_collapse = None
        if self.done_fx and now - self.done_at > 0.6:
            self.done_fx = None
        if self.visual_override and now > self.override_until:
            self.visual_override = None
        if self.chip and now > self.chip["until"]:
            self.chip = None
        if self.panel == "approval" and self.approval and self.flags.get("EDGE_GLOW") and self.edge:
            if not self.edge.isVisible():
                self.edge.place()
                self.edge.show()
                self.edge.timer.start()
        if self.flags.get("EDGE_GLOW") and self.edge:
            active = bool(self.pc and self.pc.get("active")) and not self.fs_hide
            if active and not self.edge.isVisible():
                self.edge.place()
                self.edge.show()
                self.edge.timer.start()
            elif not active and self.edge.isVisible() and not (self.approval and not self.fs_hide):
                self.edge.timer.stop()
                self.edge.hide()
        if self.flags.get("IDLE_LEAN") and self.cap._state == "idle" and \
                now - self.last_cursor_poll >= 0.1:
            self.last_cursor_poll = now
            mp = QCursor.pos()
            c = self.cap.geometry().center()
            dx = clamp((mp.x() - c.x()) / 40.0, -1.0, 1.0) * 3.0
            dy = clamp((mp.y() - c.y()) / 40.0, -1.0, 1.0) * 3.0
            self.lean = QPointF(dx, dy)
        elif self.cap._state != "idle":
            self.lean = QPointF(0.0, 0.0)
        if self.flags.get("MUSIC_MODE"):
            log("UNKNOWN: music-mode behavior not specified; MUSIC_MODE no-op")

    def poll_fullscreen(self):
        if not self.flags.get("FULLSCREEN_HIDE"):
            return
        state = user_state()
        if state != self.last_fs_state:
            self.last_fs_state = state
            log(f"fullscreen poll user_state={state} should_hide={should_hide()} "
                f"approval_pending={bool(self.approval)}")
        hide = should_hide() and not self.approval
        if hide == self.fs_hide:
            return
        self.fs_hide = hide
        if hide:
            self.cap.hide()
            for w in (self.edge, self.cursor, self.reel):
                if w and w.isVisible():
                    w.hide()
            log("fullscreen auto-hide: all notch windows hidden")
        else:
            self.cap.show()
            log("fullscreen auto-hide: notch restored")

    # ---------- paint hooks ----------
    def alpha_scale(self):
        a = self.attention if self.flags.get("ATTENTION") else 1.0
        idle_for = time.monotonic() - self.last_input_at
        if self.flags.get("IDLE_SLEEP") and idle_for >= 90.0:
            a *= 0.35
        hour = time.localtime().tm_hour
        if self.flags.get("IDLE_SLEEP") and (hour >= 23 or hour < 6):
            a *= 0.7
        return clamp(a, 0.12, 1.0)

    def color_override(self, color, now):
        if not self.visual_override:
            return color
        t = clamp((now - self.override_start) / 0.25, 0.0, 1.0)
        target = {"amber": AMBER, "mint": MINT, "coral": CORAL}.get(self.visual_override, color)
        r = round(lerp(color.red(), target.red(), ease(t)))
        g = round(lerp(color.green(), target.green(), ease(t)))
        b = round(lerp(color.blue(), target.blue(), ease(t)))
        return QColor(r, g, b)

    def orb_transform(self, t, now):
        speed = self.speed
        idle_for = now - self.last_input_at
        if self.flags.get("IDLE_SLEEP") and idle_for >= 90.0:
            speed *= 0.4
        scale = 1.0
        if self.flags.get("LEVEL_AUDIO"):
            scale = 1.0 + 0.12 * self.level_v
        dx, dy = self.lean.x(), self.lean.y()
        if now < self.shake_until:
            decay = max(0.0, (self.shake_until - now) / 0.3)
            dx += 2.0 * math.sin(now * 90.0) * decay
        return scale, dx, dy, t * speed, self.alpha_scale()

    def glyph_points(self, count):
        return self.glyphs.get((self.glyph, count)) if self.glyph else None

    def visual_fade(self, now):
        """Constellation/glyph visibility: only thinking/working, 250 ms out."""
        if self.cap._state in ("thinking", "working"):
            return 1.0
        if not self.visual_leave_at:
            return 0.0
        return clamp(1.0 - (now - self.visual_leave_at) * 1000.0 / VISUAL_FADE_MS, 0.0, 1.0)

    def glyph_mix(self, now):
        if not self.glyph:
            return None
        age = now - self.glyph_start
        if age <= 0.35:
            return ("in", ease(age / 0.35))
        if age <= 1.35:
            return ("hold", 1.0)
        return ("out", 1.0 - ease((age - 1.0) / 0.35))

    def paint_overlays(self, p, now):
        if self.fs_hide:
            return
        if self.panel:
            self.paint_panel(p, now)  # panel is exclusive; no orb/caption underneath
            return
        cap = self.cap
        size, rect = cap._orb_metrics()
        cx = rect.left() + size / 2.0 + self.lean.x()
        cy = rect.top() + size / 2.0 + self.lean.y()
        radius = size * 0.46
        visual_fade = self.visual_fade(now)
        if self.stars and visual_fade > 0.0:
            pts = []
            collapse = None
            if self.star_collapse is not None:
                k = ease((now - self.star_collapse[0]) / 0.4)
                collapse = [(lerp(x, cx, k), lerp(y, cy, k)) for x, y, _ in self.star_collapse[1]]
            for i, (x, y, born) in enumerate(self.stars):
                tx, ty = collapse[i] if collapse else (x, y)
                pts.append(QPointF(tx, ty))
            pen = QPen(QColor(AMBER.red(), AMBER.green(), AMBER.blue(),
                               round(64 * visual_fade)), 1)
            p.setPen(pen)
            cap_rect = cap._caption_rect(size)
            for a, b in zip(pts, pts[1:]):
                if cap_rect.contains(a.toPoint()) or cap_rect.contains(b.toPoint()):
                    continue
                p.drawLine(a, b)
            p.setPen(QPen(QColor(AMBER.red(), AMBER.green(), AMBER.blue(),
                                 round(180 * visual_fade)), 1))
            for pt in pts:
                if cap_rect.contains(pt.toPoint()):
                    continue
                p.drawEllipse(pt, 1.5, 1.5)
        if self.done_fx == "ok":
            age = now - self.done_at
            k = clamp(age / 0.4, 0.0, 1.0)
            col = MINT
        elif self.done_fx == "fail":
            age = now - self.done_at
            k = clamp(age / 0.4, 0.0, 1.0)
            col = CORAL
        else:
            age = k = 0.0
            col = MINT
        if self.done_fx and k < 1.0:
            p.setPen(QPen(QColor(col.red(), col.green(), col.blue(),
                                 int(220 * (1.0 - k))), 1))
            for i in range(18):
                a = i * GOLDEN
                r0 = radius * (0.6 + 0.4 * k)
                r1 = r0 + 18.0 * ease(k)
                p.drawLine(QPointF(cx + math.cos(a) * r0, cy + math.sin(a) * r0),
                           QPointF(cx + math.cos(a) * r1, cy + math.sin(a) * r1))

    def paint_panel(self, p, now):
        cap = self.cap
        w, h = cap._w, cap._h
        self.panel_rect = QRect(0, 0, w, h)
        self.buttons = []
        p.fillRect(0, 0, w, h, PANEL_BG)  # fully opaque: no caption/orb bleed
        p.setPen(QPen(QColor(255, 255, 255, 40), 1))
        font = QFont("Segoe UI", 9)
        p.setFont(font)
        fm = QFontMetrics(font)
        if self.panel == "task":
            p.setPen(QPen(TEXT, 1))
            p.drawText(12, 22, self._elide(fm, self.task_title or "Task", w - 24))
            for i, step in enumerate(self.steps[:4]):
                y = 42 + i * 24
                icon = "v" if step.get("done") else ("~" if i == len(self.steps) - 1 else ".")
                p.setPen(QPen(MINT if step.get("done") else AMBER if i == len(self.steps) - 1
                              else QColor(140, 140, 160), 1))
                p.drawText(12, y, icon)
                p.setPen(QPen(TEXT, 1))
                p.drawText(28, y, self._elide(fm, step.get("label", ""), w - 40))
            if self.current_tool:
                p.setPen(QPen(QColor(255, 255, 255, 150), 1))
                p.drawRoundedRect(QRectF(12, h - 52, w - 24, 20), 8, 8)
                p.drawText(20, h - 38, self._elide(fm, self.current_tool, w - 40))
            if self.progress is not None:
                r = QRectF(cap._orb_metrics()[1].left(), cap._orb_metrics()[1].top(),
                           cap._orb_metrics()[1].width(), cap._orb_metrics()[1].width())
                p.setPen(QPen(QColor(169, 139, 255, 180), 1.5))
                p.drawArc(r, 90 * 16, -int(360 * 16 * clamp(self.progress, 0.0, 1.0)))
            if self.pc and self.pc.get("active"):
                y = h - 28
                p.setPen(QPen(AMBER, 1))
                p.drawText(12, y, "PC control")
                self.buttons.append(("stop", QRect(w - 84, y - 16, 72, 22), "Stop"))
        elif self.panel == "approval":
            a = self.approval or {}
            p.setPen(QPen(AMBER, 1))
            p.drawText(12, 22, self._elide(fm, a.get("text", "Approval"), w - 24))
            p.setPen(QPen(QColor(237, 235, 255, 170), 1))
            p.drawText(12, 44, self._elide(fm, a.get("detail", ""), w - 24))
            if a.get("kind") == "owner_only":
                self.buttons.append(("done", QRect(w - 84, h - 32, 72, 22), "Done"))
            else:
                self.buttons.append(("deny", QRect(w - 156, h - 32, 66, 22), "Deny"))
                self.buttons.append(("allow", QRect(w - 82, h - 32, 70, 22), "Allow once"))
        elif self.panel == "type":
            p.setPen(QPen(TEXT, 1))
            p.drawText(12, 22, "Type a command")
            if self.input_edit:
                self.input_edit.setGeometry(12, h - 48, w - 90, 28)
            self.buttons.append(("send", QRect(w - 72, h - 48, 60, 28), "Send"))
        for action, rect, label in self.buttons:
            p.setPen(QPen(QColor(255, 255, 255, 70), 1))
            p.drawRoundedRect(QRectF(rect), 8, 8)
            p.setPen(QPen(TEXT, 1))
            p.drawText(rect, Qt.AlignmentFlag.AlignCenter, label)
        if self.chip and now < self.chip["until"]:
            alpha_v = int(255 * clamp((self.chip["until"] - now) / 1.0, 0.0, 1.0))
            p.setPen(QPen(QColor(AMBER.red(), AMBER.green(), AMBER.blue(), alpha_v), 1))
            p.drawRoundedRect(QRectF(10, h - 24, min(w - 20, fm.horizontalAdvance(self.chip["text"]) + 20), 20), 8, 8)
            p.drawText(18, h - 10, self._elide(fm, self.chip["text"], w - 36))
        if self.undo_info and self.undo_info.get("available"):
            self.buttons.append(("undo", QRect(12, h - 56, 70, 22), "Undo"))
            p.setPen(QPen(MINT, 1))
            p.drawRoundedRect(QRectF(12, h - 56, 70, 22), 8, 8)
            p.drawText(14, h - 40, "Undo")

    @staticmethod
    def _elide(fm, text, width):
        return fm.elidedText(str(text or ""), Qt.TextElideMode.ElideRight, max(10, width))

    # ---------- interaction ----------
    def mousePress(self, event):
        pos = event.position().toPoint()
        self.last_input_at = time.monotonic()
        for action, rect, _label in self.buttons:
            if rect.contains(pos):
                self.button(action)
                return True
        if self.flags.get("CORNER_DRAG") and self.panel_rect.contains(pos):
            self.drag_origin = (event.globalPosition().toPoint(), self.cap.pos())
            self.drag_pos = event.globalPosition().toPoint()
            return True
        return False

    def mouseMove(self, event):
        if self.drag_origin is None:
            return False
        self.drag_pos = event.globalPosition().toPoint()
        self.cap.move(self.drag_origin[1] + self.drag_pos - self.drag_origin[0])
        self.cap.update()
        return True

    def mouseRelease(self, _event):
        if self.drag_origin is None:
            return False
        self.drag_origin = None
        area = self.cap._area()
        centre = self.cap.geometry().center()
        horiz = "l" if centre.x() < (area.left() + area.right()) / 2.0 else "r"
        vert = "t" if centre.y() < (area.top() + area.bottom()) / 2.0 else "b"
        corner = vert + horiz
        self._save_corner(corner)
        self.cap.setGeometry(self.cap._rect_for(self.cap._w, self.cap._h))
        self.cap.update()
        return True

    def button(self, action):
        ident = ""
        if self.approval:
            ident = self.approval.get("id", "")
        if action in ("allow", "deny", "done", "undo", "stop"):
            if self.replies_enabled:
                self.cap.bridge.send(json.dumps({"type": "notch_reply", "id": ident or action,
                                                 "choice": {"allow": "allow", "deny": "deny",
                                                            "done": "done", "undo": "undo",
                                                            "stop": "stop"}[action]}))
            payload = {"type": "notch_intent", "action": "stop"} if action == "stop" else {
                "type": "notch_intent", "action": "dismiss"}
            if action == "undo":
                payload = {"type": "notch_intent", "action": "dismiss"}
                log("UNKNOWN: undo has no bridge intent; agent push line required")
            self.cap.bridge.send(json.dumps(payload))
            log(f"button={action} sent {payload}")
        if action == "send" and self.input_edit:
            text = self.input_edit.text().strip()
            if text:
                self.cap.bridge.send(json.dumps({"type": "input", "text": text}))
                log(f"button=send sent type=input text={text[:60]!r}")
            self.input_edit.clear()
        if self.approval and action in ("allow", "deny", "done"):
            self.approval = None
            if action == "deny":
                self.pc = None
        self.panel = "type" if action == "type" else None
        if self.panel != "type" and self.input_edit:
            self.input_edit.hide()
        self.cap._set_state(self.cap._state, reason="panel", external=False, cancel=False)
        self.cap.update()

    def hotkey(self, hid):
        self.last_input_at = time.monotonic()
        if hid == HOTKEY_TYPE:
            if self.flags.get("TYPE_VIEW"):
                self.open_type()
            return
        if hid == HOTKEY_REEL and self.flags.get("REEL_MODE") and self.reel:
            if self.reel.isVisible():
                self.reel.hide()
                log("reel mode OFF")
            else:
                self.reel.show()
                log(f"reel mode ON geometry={self.reel.geometry().getRect()}")
            self.save_proof("reel")

    def open_type(self):
        self.panel = "type"
        if self.input_edit is None and self.cap:
            self.input_edit = QLineEdit(self.cap)
            self.input_edit.setStyleSheet(
                "QLineEdit{background:#141420;color:#FFF4E0;border:1px solid #E8B26A;"
                "border-radius:6px;padding:2px 6px;font:9pt 'Segoe UI';}")
            self.input_edit.returnPressed.connect(lambda: self.button("send"))
        self.input_edit.show()
        self.cap.setWindowFlags(self.cap.windowFlags() & ~Qt.WindowType.WindowDoesNotAcceptFocus)
        self.cap.show()
        self.input_edit.setFocus()
        self.cap._set_state(self.cap._state, reason="type", external=False, cancel=False)
        self.cap.update()
        self.save_proof("panel_type")
        log("type view opened (Ctrl+Shift+Space); Esc closes")

    def keyPress(self, event):
        if event.key() == Qt.Key.Key_Escape and self.panel:
            if self.input_edit:
                self.input_edit.hide()
            self.panel = None
            self.cap._set_state(self.cap._state, reason="esc", external=False, cancel=False)
            self.cap.update()
            return True
        return False

    # ---------- proof ----------
    def save_proof(self, tag):
        if not self.proof_capture or tag in self.proof_tags:
            return
        self.proof_tags.add(tag)
        try:
            self.proof_dir.mkdir(parents=True, exist_ok=True)
        except Exception:
            return
        widgets = [(self.cap, f"v3_{tag}.png")]
        if tag == "edge_glow" and self.edge:
            widgets.append((self.edge, f"v3_{tag}.png"))
        if tag == "agent_cursor" and self.cursor:
            widgets.append((self.cursor, f"v3_{tag}.png"))
        if tag == "reel" and self.reel:
            widgets.append((self.reel, f"v3_{tag}.png"))
        for widget, name in widgets:
            try:
                path = str(self.proof_dir / name)
                ok = bool(widget.grab().save(path))
                log(f"PROOF tag={tag} path={path} ok={ok}")
            except Exception as exc:
                log(f"PROOF tag={tag} failed {type(exc).__name__}: {exc}")
