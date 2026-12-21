"""ORBIT side capsule — bottom-right particle-orb notch. Run: py side_notch.py."""
import argparse, base64, ctypes, json, math, os, random, socket, sys, time
from urllib.parse import urlparse

from PySide6.QtCore import (QEasingCurve, QPointF, QRect, QRectF, QSharedMemory, Qt,
                            QThread, QTimer, Signal)
from PySide6.QtGui import (QColor, QCursor, QFont, QFontInfo, QFontMetrics, QPainter,
                           QPainterPath, QPen, QPixmap, QPolygonF)
from PySide6.QtWidgets import QApplication, QWidget

DEFAULT_URL = "ws://127.0.0.1:7777/ws"
INSTANCE_NAME = "orbit_side_notch_v2_2026_11_24"

MARGIN = 16
ORB_ICON, ORB_TEXT, ORB_EXPANDED = 30, 22, 120
ORB_PAD, PAD_L, PAD_R, GAP, PAD_V = 4, 14, 14, 8, 4
MIN_W = ORB_ICON + 2 * ORB_PAD
MIN_H = MIN_W
HARD_CAP_W = 340
CAP_RATIO = 0.28
MAX_LINES = 3
REFRESH_INTERVAL = 0.10
TICK_MS, IDLE_TICK_MS = 33, 83
ACTIVE_TICK_MS = 42  # 24 fps for active states without caption work; CPU budget
SPEAK_CAPTION_TICK_MS = 42  # 24 fps while speaking with a caption; trade-off for CPU budget
EXPAND_MS, COLLAPSE_MS = 220, 180
ACCENT_MS, TEXT_FADE_MS = 250, 120

# Live caption timing — tweak here.
HOLD_AFTER_SPEECH_BASE = 5.0
HOLD_AFTER_SPEECH_PER_WORD = 0.3
HOLD_AFTER_SPEECH_MAX = 12.0
HOLD_AFTER_LISTEN = 3.5
HOLD_AFTER_LOG = 6.0
HOVER_RELEASE_HOLD = 2.0
MIN_DWELL = 0.6
WORD_REVEAL_MS = 60
WORD_FAST_MS = 25
WORD_FADE_MS = 120
CAPTION_FADE_MS = 250
ROLLING_WORDS = 40
RESIZE_STEP = 16
CAPTION_CACHE_PAD = 3
CAPTION_DYNAMIC_WORDS = 2
THINKING_MIN_MS = 800
V3_VISUAL_FADE_MS = 250

BODY_COLOR = QColor("#0A0A12")
BORDER_COLOR = QColor(255, 255, 255, 36)  # rgba(255,255,255,0.14)
TEXT_COLOR = QColor("#EDEBFF")
CAPTION_DIM = QColor("#EDEBFF")
CAPTION_BRIGHT = QColor("#FFF4E0")
CAPTION_PINK = QColor("#FFC7E8")
BORDER_PEN = QPen(BORDER_COLOR, 1)

ACCENTS = {
    "idle": (QColor("#E8B26A"), QColor("#E8B26A")),
    "listening": (QColor("#E8B26A"), QColor("#E8B26A")),
    "thinking": (QColor("#A98BFF"), QColor("#A98BFF")),
    "working": (QColor("#A98BFF"), QColor("#A98BFF")),
    "speaking": (QColor("#FF9AD5"), QColor("#FF9AD5")),
    "disconnected": (QColor("#FF7A8A"), QColor("#FF7A8A")),
    "log": (QColor("#E8B26A"), QColor("#E8B26A")),
}

ALPHA_RANGES = {
    "idle": (30, 150),
    "listening": (48, 244),
    "thinking": (52, 246),
    "working": (52, 246),
    "speaking": (56, 250),
    "disconnected": (31, 102),
    "log": (36, 170),
}

PROOF_STATES = ("idle", "listening", "thinking", "working", "speaking", "disconnected", "log")
_GOLDEN_ANGLE = math.pi * (3.0 - math.sqrt(5.0))

# ORBIT notch v3 feature flags. Facts confirmed by source are on by default.
# UNKNOWN integrations stay off and log a no-op instead of inventing a protocol.
NOTCH_FLAGS = {
    "ATTENTION": True,       # presence gate FORWARD/BLOCK -> engaged/ignored
    "HOLD_HINTS": True,      # notch_hint 0.6/1.0/1.6
    "LEVEL_AUDIO": True,     # notch_level / audio_energy -> radius 1+0.12*v
    "TOOL_GLYPHS": True,     # build once at startup, 70/110/260 tiers
    "CONSTELLATION": True,   # golden-angle stars, cap 12
    "PANELS": True,          # task / approval / type views
    "TYPE_VIEW": True,       # Ctrl+Shift+Space
    "APPROVAL": True,
    "PC_BADGE": True,
    "DONE_FX": True,
    "EDGE_GLOW": True,
    "AGENT_CURSOR": True,
    "FULLSCREEN_HIDE": True,
    "IDLE_SLEEP": True,
    "IDLE_LEAN": True,
    "CORNER_DRAG": True,
    "REEL_MODE": True,       # Ctrl+Shift+R, CPU-exempt while toggled
    "HOTKEYS": True,
    "MUSIC_MODE": False,     # UNKNOWN: music-mode behavior is unspecified -> no-op
    "REPLIES": False,        # UNKNOWN: no id-based approval registry in bridge
}
# Live-caption contract: one QTimer, bottom-right anchor, no extra overlays.
# v3 is the default; ORBIT_NOTCH_V3=0 is the only rollback opt-out.
V3_ENABLED = os.environ.get("ORBIT_NOTCH_V3", "1") != "0"
try:
    from notch_v3 import NotchV3
    _V3_IMPORT_ERROR = ""
except Exception as _v3_exc:
    NotchV3 = None
    _V3_IMPORT_ERROR = f"{type(_v3_exc).__name__}: {_v3_exc}"


def log(msg):
    print(f"[notch] {msg}", flush=True)


def speech_hold(words):
    return min(HOLD_AFTER_SPEECH_MAX,
               HOLD_AFTER_SPEECH_BASE + HOLD_AFTER_SPEECH_PER_WORD * max(0, words))


def mix_color(a, b, t):
    t = max(0.0, min(1.0, t))
    return QColor(round(a.red() + (b.red() - a.red()) * t),
                  round(a.green() + (b.green() - a.green()) * t),
                  round(a.blue() + (b.blue() - a.blue()) * t))


def alpha(color, value):
    out = QColor(color)
    out.setAlpha(max(0, min(255, int(value))))
    return out


def make_font():
    font = QFont("Segoe UI Variable", 9)
    if not QFontInfo(font).exactMatch():
        font = QFont("Segoe UI", 9)
    return font


def fibonacci_sphere(count, seed):
    """Fibonacci sphere points plus stable per-particle jitter/phase/random."""
    rnd = random.Random(seed)
    points = []
    for i in range(count):
        y = 1.0 - 2.0 * (i + 0.5) / count
        ring = math.sqrt(max(0.0, 1.0 - y * y))
        theta = _GOLDEN_ANGLE * i
        x, z = math.cos(theta) * ring, math.sin(theta) * ring
        points.append((x, y, z,
                       rnd.uniform(-1.0, 1.0),
                       rnd.uniform(-1.0, 1.0),
                       rnd.random() * 2.0 * math.pi,
                       rnd.random()))
    return points


def spray_points(count, seed):
    rnd = random.Random(seed)
    return [(rnd.uniform(-1.0, 1.0), rnd.random()) for _ in range(count)]


def speaking_fields(points):
    """Precompute sin/cos terms for the speaking displacement field."""
    out = []
    for x, y, z, _jx, _jy, _phase, rnd in points:
        out.append((x, y, z, rnd,
                    math.sin(4.0 * x), math.cos(4.0 * x),
                    math.sin(3.0 * y), math.cos(3.0 * y),
                    math.sin(5.0 * z), math.cos(5.0 * z)))
    return out


def particle_count(size):
    if size <= 34:
        return 70
    if size <= 70:
        return 110
    return 260


def send_frame(sock, op, data):
    data = data if isinstance(data, bytes) else data.encode("utf-8")
    mask = os.urandom(4)
    n = len(data)
    head = bytearray([0x80 | op])
    if n < 126:
        head.append(0x80 | n)
    elif n < 65536:
        head.append(0x80 | 126)
        head += n.to_bytes(2, "big")
    else:
        head.append(0x80 | 127)
        head += n.to_bytes(8, "big")
    sock.sendall(bytes(head) + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))


def pop_frame(buf):
    if len(buf) < 2:
        return None
    b0, b1 = buf[0], buf[1]
    op, masked, ln, i = b0 & 0x0F, bool(b1 & 0x80), b1 & 0x7F, 2
    if ln == 126:
        if len(buf) < 4:
            return None
        ln, i = int.from_bytes(buf[2:4], "big"), 4
    elif ln == 127:
        if len(buf) < 10:
            return None
        ln, i = int.from_bytes(buf[2:10], "big"), 10
    if masked:
        i += 4
    end = i + ln
    if len(buf) < end:
        return None
    mask = buf[i - 4:i] if masked else None
    data = bytes(buf[j] ^ mask[(j - i) % 4] for j in range(i, end)) if masked else bytes(buf[i:end])
    del buf[:end]
    return op, data


def click_through(widget, enabled):
    if sys.platform != "win32":
        return
    try:
        u = ctypes.windll.user32
        u.GetWindowLongPtrW.restype = ctypes.c_ssize_t
        u.SetWindowLongPtrW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_ssize_t]
        hwnd = ctypes.c_void_p(int(widget.winId()))
        ex = u.GetWindowLongPtrW(hwnd, -20) | 0x80000
        u.SetWindowLongPtrW(hwnd, -20, (ex | 0x20) if enabled else (ex & ~0x20))
    except Exception:
        pass


class Bridge(QThread):
    got = Signal(str)
    connected = Signal()
    lost = Signal(str)

    def __init__(self, url):
        super().__init__()
        self.url = url
        self.alive = True
        self.sock = None

    def stop(self):
        self.alive = False
        if self.sock is not None:
            try:
                self.sock.close()
            except Exception:
                pass

    def send(self, text):
        """Client -> server text frame for notch v3 replies / typed input."""
        sock = self.sock
        if sock is None:
            return False
        try:
            send_frame(sock, 0x1, text if isinstance(text, str) else str(text))
            return True
        except Exception:
            return False

    def _sleep(self, seconds):
        # One blocking wait instead of 20 wakeups/s while disconnected.
        time.sleep(seconds)

    def run(self):
        delay = 1.0
        while self.alive:
            try:
                self._session()
                delay = 1.0
            except Exception as exc:
                if self.alive:
                    self.lost.emit(f"{type(exc).__name__}: {exc}")
                self._sleep(delay)
                delay = min(10.0, delay * 2)

    def _session(self):
        pr = urlparse(self.url)
        host, port = pr.hostname or "127.0.0.1", pr.port or 80
        sock = socket.create_connection((host, port), 3)
        self.sock = sock
        sock.settimeout(4.0)
        key = base64.b64encode(os.urandom(16)).decode()
        req = (f"GET {pr.path or '/'} HTTP/1.1\r\nHost: {host}:{port}\r\n"
               f"Upgrade: websocket\r\nConnection: Upgrade\r\n"
               f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n")
        sock.sendall(req.encode())
        buf = bytearray()
        while b"\r\n\r\n" not in buf:
            chunk = sock.recv(4096)
            if not chunk:
                raise ConnectionError("handshake eof")
            buf += chunk
        _, _, rest = bytes(buf).partition(b"\r\n\r\n")
        buf = bytearray(rest)
        sock.settimeout(0.2)
        self.connected.emit()
        while self.alive:
            try:
                chunk = sock.recv(65536)
            except socket.timeout:
                continue
            if not chunk:
                raise ConnectionError("server closed")
            buf += chunk
            while True:
                frame = pop_frame(buf)
                if frame is None:
                    break
                op, data = frame
                if op == 1:
                    self.got.emit(data.decode("utf-8", "replace"))
                elif op == 8:
                    raise ConnectionError("ws close")
                elif op == 9:
                    send_frame(sock, 0xA, data)
        sock.close()


class Capsule(QWidget):
    def __init__(self, url, stats_ms=0, proof_state="", proof_dir="_proof",
                 caption_trace=False, v3_flags=None, v3_proof=False):
        super().__init__()
        self.setWindowTitle("ORBIT Notch")
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool |
                            Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setFont(make_font())
        self._fm = QFontMetrics(self.font())

        self._w, self._h = 0, 0  # force the first _apply_size to set a real rect
        self._from_w = self._from_h = self._to_w = self._to_h = 0
        self._animating, self._anim_start, self._anim_ms = False, 0.0, EXPAND_MS
        self._pending_geom_tag = ""
        self._state = "idle"
        self._text, self._prev_text, self._text_at = "", "", 0.0
        self._accent_from = ACCENTS["idle"][0]
        self._accent_to = ACCENTS["idle"][0]
        self._accent_at = 0.0
        self._hold_until = 0.0
        self._pending_log = None
        self._incoming_logs = self._refreshes = 0
        self._last_log_at = 0.0
        self._stats_ms = stats_ms
        self._stats_at = time.monotonic()
        self._stats_logs = self._stats_refreshes = 0
        self._last_reason = ""
        self._frozen_t = time.monotonic()
        self._disconnect_active_until = 0.0

        self._caption_trace = bool(caption_trace)
        self._state_entered_at = time.monotonic()
        self._last_turn_event_at = 0.0
        self._last_turn_event = ""
        self._turn_active = False
        self._turn_boundary = False
        self._assistant_words = 0
        self._word_seq = 0
        self._word_queue = []
        self._words = []
        self._active_role = ""
        self._thinking_until = 0.0
        self._pending_assistant = []
        self._last_chunk = {"user": "", "assistant": ""}
        self._next_reveal_at = 0.0
        self._last_reveal_at = 0.0
        self._caption_lines = []
        self._caption_key = None
        self._caption_needed_w = 0
        self._caption_line_count = 1
        self._caption_line_h = self._fm.height()
        self._caption_ascent = self._fm.ascent()
        self._caption_space = self._fm.horizontalAdvance(" ")
        self._caption_pixmap = QPixmap()
        self._caption_cache_key = None
        self._caption_cache_rebuilds = 0
        self._caption_dynamic = []
        self._caption_resize_key = None
        self._caption_width_step = 0
        self._caption_step_lines = 1
        self._pending_collapse_at = 0.0
        self._collapse_stage = ""
        self._caption_fade_at = 0.0
        self._fade_frozen = 0.0
        self._hovered = False
        self._hover_since = 0.0
        self._resize_count = 0
        self._layout_count = 0
        self._caption_pens = {
            name: [alpha(color, round(i * 255 / 16.0)) for i in range(17)]
            for name, color in (("dim", CAPTION_DIM), ("bright", CAPTION_BRIGHT),
                                ("pink", CAPTION_PINK))
        }
        self._caption_pens = {
            name: [QPen(c, 1) for c in row] for name, row in self._caption_pens.items()
        }

        self._proof_state = proof_state if proof_state in ACCENTS else ""
        self._proof_dir = proof_dir
        self._proof_done = False
        self._shown_at = time.monotonic()

        # Precomputed once: Fibonacci sphere sets for the three orb tiers.
        self._sphere_cache = {
            70: fibonacci_sphere(70, 20261124),
            110: fibonacci_sphere(110, 20261125),
            260: fibonacci_sphere(260, 20261126),
        }
        self._spray_cache = spray_points(ORB_EXPANDED // 14 + 2, 20261127)
        self._speaking_cache = {n: speaking_fields(self._sphere_cache[n]) for n in self._sphere_cache}
        self._orb_pens_cache = {}

        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)

        self.bridge = Bridge(url)
        self.bridge.got.connect(self._on_message)
        self.bridge.connected.connect(self._on_connected)
        self.bridge.lost.connect(self._on_lost)

        self.v3 = None
        if V3_ENABLED and NotchV3 is not None:
            try:
                self.v3 = NotchV3(self, dict(v3_flags or NOTCH_FLAGS), proof_dir, v3_proof)
                log(f"v3 ready flags_on={sorted(k for k, v in self.v3.flags.items() if v)}")
            except Exception as exc:
                log(f"UNKNOWN: v3 init failed {type(exc).__name__}: {exc}")
        elif _V3_IMPORT_ERROR:
            log(f"UNKNOWN: v3 unavailable {_V3_IMPORT_ERROR}")

        if self._proof_state:
            self._state = self._proof_state
            self._set_text(self._state.capitalize())
            self._hold_until = time.monotonic() + 3600.0
            self._accent_from = self._accent_to = ACCENTS[self._state][0]
            self._apply_size(*self._compute_target(force_expanded=True))
        else:
            self._apply_size(*self._compute_target())
        click_through(self, True)
        self._print_geom("proof-start" if self._proof_state else "idle-start")

    # ---------- geometry ----------
    def _area(self):
        return (self.screen() or QApplication.primaryScreen()).availableGeometry()

    def _cap(self):
        area = self._area()
        return (max(MIN_W, min(HARD_CAP_W, int(area.width() * CAP_RATIO))),
                max(MIN_H, area.height() - 2 * MARGIN))

    def _rect_for(self, w, h):
        area = self._area()
        cap_w, cap_h = self._cap()
        w, h = max(1, min(w, cap_w, area.width())), max(1, min(h, cap_h, area.height()))
        corner = self.v3.corner if self.v3 else "br"
        ax = area.left() + MARGIN if corner[1] == "l" else area.right() - MARGIN
        ay = area.top() + MARGIN if corner[0] == "t" else area.bottom() - MARGIN
        x = ax if corner[1] == "l" else ax - w + 1
        y = ay if corner[0] == "t" else ay - h + 1
        x = max(area.left(), min(x, area.right() - w + 1))
        y = max(area.top(), min(y, area.bottom() - h + 1))
        return QRect(x, y, w, h)

    def _apply_size(self, w, h):
        cap_w, cap_h = self._cap()
        w, h = max(MIN_W, min(w, cap_w)), max(MIN_H, min(h, cap_h))
        if w == self._w and h == self._h:
            return
        self._w, self._h = w, h
        self.setGeometry(self._rect_for(w, h))

    def _wrap(self, text, max_width):
        text = " ".join(str(text).split())
        if not text:
            return [""]
        words = text.split(" ")
        lines, cur, i = [], "", 0
        while i < len(words):
            word = words[i]
            candidate = word if not cur else f"{cur} {word}"
            if self._fm.horizontalAdvance(candidate) <= max_width:
                cur = candidate
                i += 1
                continue
            if cur:
                lines.append(cur)
                cur = ""
                if len(lines) >= MAX_LINES:
                    rest = " ".join(words[i:])
                    lines[-1] = self._fm.elidedText(f"{lines[-1]} {rest}".strip(),
                                                    Qt.TextElideMode.ElideRight, max_width)
                    return lines
                continue
            lines.append(self._fm.elidedText(word, Qt.TextElideMode.ElideRight, max_width))
            i += 1
            if len(lines) >= MAX_LINES:
                rest = " ".join(words[i:])
                if rest:
                    lines[-1] = self._fm.elidedText(f"{lines[-1]} {rest}",
                                                    Qt.TextElideMode.ElideRight, max_width)
                return lines
        if cur:
            lines.append(cur)
        if len(lines) > MAX_LINES:
            kept = lines[:MAX_LINES]
            kept[-1] = self._fm.elidedText(" ".join(lines[MAX_LINES - 1:]),
                                           Qt.TextElideMode.ElideRight, max_width)
            return kept
        return lines

    def _caption_text_width(self):
        cap_w, _cap_h = self._cap()
        return max(24, cap_w - (PAD_L + ORB_TEXT + GAP + PAD_R))

    def _line_width(self, line):
        space = self._caption_space
        return (sum(word.get("w", self._fm.horizontalAdvance(display))
                    for word, display in line)
                + space * max(0, len(line) - 1))

    def _wrap_caption_words(self, words, max_w, space):
        lines, widths, cur, cur_w = [], [], [], 0
        for word in words:
            tw = word["w"]
            candidate = cur_w + (space if cur else 0) + tw
            if cur and candidate > max_w:
                lines.append(cur)
                widths.append(cur_w)
                cur, cur_w = [word], tw
            else:
                cur.append(word)
                cur_w = candidate
        if cur:
            lines.append(cur)
            widths.append(cur_w)
        return lines, widths

    def _ensure_caption_layout(self):
        max_w = self._caption_text_width()
        key = (tuple((word["seq"], word["role"], word["word"]) for word in self._words), max_w)
        if key == self._caption_key:
            return
        self._caption_key = key
        self._layout_count += 1
        self._caption_line_h = self._fm.height()
        self._caption_ascent = self._fm.ascent()
        space = self._fm.horizontalAdvance(" ")
        self._caption_space = space
        for word in self._words:
            word["display"] = word["word"]  # never elide a live word
            word["w"] = self._fm.horizontalAdvance(word["display"])
        words = list(self._words)
        while len(words) > 1:
            lines, _widths = self._wrap_caption_words(words, max_w, space)
            if len(lines) <= MAX_LINES:
                break
            words.pop(0)  # shed the OLDEST words, never the newest
        if words != self._words:
            self._words = words
        for idx, word in enumerate(self._words):
            word["idx"] = idx
        lines, widths = self._wrap_caption_words(self._words, max_w, space)
        for row, line in enumerate(lines):
            x = 0
            for word in line:
                word["line"] = row
                word["x"] = x
                x += word["w"] + space
        self._caption_lines = [[(word, word["display"]) for word in line] for line in lines]
        self._caption_needed_w = max(widths, default=0)
        self._caption_line_count = len(lines) or 1
        self._caption_cache_key = None

    def _live_target(self, min_step=0):
        cap_w, cap_h = self._cap()
        side = PAD_L + ORB_TEXT + GAP + PAD_R
        if self._words:
            self._ensure_caption_layout()
            needed = self._caption_needed_w
            lines = self._caption_line_count
        else:
            needed, lines = 0, 1
        min_w = ORB_TEXT + 2 * ORB_PAD
        raw_w = max(min_w, side + needed) if needed else min_w
        step = max(min_step, int(math.ceil(raw_w / float(RESIZE_STEP)) * RESIZE_STEP))
        w = min(cap_w, step)
        h = min(cap_h, max(ORB_TEXT + 2 * ORB_PAD,
                           lines * self._fm.height() + 2 * max(PAD_V, ORB_PAD)))
        return w, h, step

    def _compute_target(self, state=None, text=None, force_expanded=False):
        state = state or self._state
        text = self._text if text is None else text
        cap_w, cap_h = self._cap()
        if state in ("idle", "disconnected") and not force_expanded:
            return MIN_W, MIN_H
        if self._words and not force_expanded and state != "log":
            w, h, _step = self._live_target()
            return w, h

        orb = ORB_EXPANDED
        if not force_expanded:
            small_side = PAD_L + ORB_TEXT + GAP + PAD_R
            small_lines = self._wrap(text, max(24, cap_w - small_side))
            if len(small_lines) < MAX_LINES and len(text) < 90:
                orb = ORB_TEXT

        pad_v = ORB_PAD if orb <= ORB_TEXT else 6
        side = PAD_L + orb + GAP + PAD_R
        lines = self._wrap(text, max(24, cap_w - side))
        text_w = max(self._fm.horizontalAdvance(line) for line in lines)
        min_w = orb + 2 * ORB_PAD
        w = max(min_w, side + text_w)
        h = max(orb + 2 * pad_v, len(lines) * self._fm.height() + 2 * max(PAD_V, pad_v))
        return min(cap_w, w), min(cap_h, h)

    def _animate_to(self, w, h, tag=""):
        cap_w, cap_h = self._cap()
        w, h = max(MIN_W, min(w, cap_w)), max(MIN_H, min(h, cap_h))
        if self._animating and w == self._to_w and h == self._to_h:
            return
        if not self._animating and w == self._w and h == self._h:
            return
        self._from_w, self._from_h = self._w, self._h
        self._to_w, self._to_h = w, h
        self._pending_geom_tag = tag
        self._anim_ms = EXPAND_MS if w > self._w or h > self._h else COLLAPSE_MS
        self._anim_start = time.monotonic()
        self._animating = True
        self._resize_count += 1
        if self._caption_trace:
            log(f"RESIZE_TARGET n={self._resize_count} tag={tag or self._state} "
                f"w={w} h={h} from={self._from_w}x{self._from_h} t={self._anim_start:.3f}")

    def _orb_metrics(self):
        w, h = self._w, self._h
        icon_only = self._state in ("idle", "disconnected") and not self._proof_state
        if icon_only:
            size = min(ORB_ICON, w - 2 * ORB_PAD, h - 2 * ORB_PAD)
        elif h >= ORB_EXPANDED + 8:
            size = min(ORB_EXPANDED, h - 12, w - PAD_L - PAD_R)
        else:
            size = min(ORB_TEXT, h - 8, w - PAD_L - PAD_R)
        size = max(12, int(size))
        x = PAD_L if not icon_only else (w - size) / 2.0
        y = (h - size) / 2.0
        return size, QRectF(x, y, size, size)

    def _print_geom(self, tag):
        area, geom = self._area(), self.geometry()
        cap_w, _ = self._cap()
        log(f"{tag} availableGeometry: x={area.x()} y={area.y()} w={area.width()} h={area.height()} "
            f"right={area.right()} bottom={area.bottom()}")
        log(f"{tag} geometry: x={geom.x()} y={geom.y()} w={geom.width()} h={geom.height()} "
            f"right={geom.right()} bottom={geom.bottom()} inside={area.contains(geom)} cap_w={cap_w}")

    # ---------- state ----------
    def _set_interval(self, ms):
        if self.timer.interval() != ms:
            self.timer.setInterval(ms)

    def _set_accent(self, state):
        target = ACCENTS.get(state, ACCENTS["idle"])[0]
        self._accent_from = self._color_now()
        self._accent_to = target
        self._accent_at = time.monotonic()

    def _color_now(self, at=None):
        now = time.monotonic() if at is None else at
        t = (now - self._accent_at) / (ACCENT_MS / 1000.0)
        return mix_color(self._accent_from, self._accent_to, t)

    def _set_text(self, text):
        text = str(text or "")
        if text == self._text:
            return
        self._prev_text, self._text, self._text_at = self._text, text, time.monotonic()

    def _clear_caption(self):
        self._word_queue.clear()
        self._words.clear()
        self._active_role = ""
        self._last_chunk = {"user": "", "assistant": ""}
        self._caption_key = None
        self._caption_lines = []
        self._caption_needed_w = 0
        self._caption_line_count = 1
        self._caption_pixmap = QPixmap()
        self._caption_cache_key = None
        self._caption_dynamic = []
        self._caption_resize_key = None
        self._caption_width_step = 0
        self._caption_step_lines = 1
        self._next_reveal_at = 0.0
        self._turn_active = False
        self._turn_boundary = False
        self._assistant_words = 0

    def _cancel_collapse(self, reason):
        if not self._pending_collapse_at and not self._collapse_stage:
            return
        if self._caption_trace:
            log(f"COLLAPSE cancelled by {reason} t={time.monotonic():.3f}")
        self._pending_collapse_at = 0.0
        self._collapse_stage = ""
        self._caption_fade_at = 0.0

    def _maybe_caption_resize(self):
        if not self._words or (self._state in ("idle", "disconnected") and not self._proof_state):
            return
        self._ensure_caption_layout()
        lines = self._caption_line_count
        min_step = self._caption_width_step if lines == self._caption_step_lines else 0
        w, h, step = self._live_target(min_step=min_step)
        self._caption_width_step, self._caption_step_lines = step, lines
        key = (lines, step)
        if key == self._caption_resize_key:
            return
        self._caption_resize_key = key
        self._animate_to(w, h, tag="caption")

    def _set_state(self, state, text="", reason="", external=True, cancel=True):
        state = {"done": "log", "error": "log"}.get(state, state)
        if state not in ACCENTS:
            state = "log" if text else "idle"
        now = time.monotonic()

        if external and state == "idle" and (self._turn_active or self._pending_collapse_at
                                             or self._collapse_stage or self._words
                                             or self._word_queue):
            return

        if state == "disconnected":
            if self._state == "disconnected":
                self._last_reason = reason or self._last_reason
                return
            self._last_reason = reason or "FUI unavailable"
            self._pending_collapse_at = 0.0
            self._collapse_stage = ""
            self._caption_fade_at = 0.0
            self._clear_caption()
            log(f"state=disconnected ({self._last_reason}) - retrying")
            self._state = state
            self._state_entered_at = now
            if self._caption_trace:
                log(f"STATE state=disconnected t={now:.3f} reason={reason or 'bridge'}")
            self._frozen_t = now
            self._disconnect_active_until = 0.0
            self._set_text("")
            self._set_accent(state)
            if self.v3 is not None and getattr(self.v3, "fs_timer", None) is not None:
                self.v3.fs_timer.stop()
            click_through(self, True)
            target = self._compute_target(state, "")
            current = (self._to_w, self._to_h) if self._animating else (self._w, self._h)
            if target != current:
                self._animate_to(*target, tag="disconnected")
            else:
                self._print_geom("disconnected")
            if self._animating:
                self._set_interval(TICK_MS)
                if not self.timer.isActive():
                    self.timer.start()
            else:
                self.timer.stop()
            self.update()
            return

        self._disconnect_active_until = 0.0
        if cancel and state != "idle":
            self._cancel_collapse(f"state:{state}")
        changed = state != self._state
        if self._proof_state:
            label = state.capitalize() if state != "log" else (text or "latest log")
        elif state == "log":
            label = text or "latest log"
        else:
            label = ""
        if changed:
            self._state_entered_at = now
            if self._caption_trace:
                log(f"STATE state={state} t={now:.3f} reason={reason or 'source'}")
            self._set_accent(state)
        self._state = state
        self._set_text(label)
        click_through(self, state in ("idle", "disconnected"))
        if changed or state == "log" or self._proof_state:
            target = self._compute_target(state, label)
            current_target = (self._to_w, self._to_h) if self._animating else (self._w, self._h)
            tag = state if (changed or state == "log" or self._proof_state) else ""
            if target != current_target:
                self._animate_to(*target, tag=tag)
            elif tag:
                self._print_geom(tag)
            if self._words:
                _w, _h, step = self._live_target(min_step=self._caption_width_step)
                self._caption_width_step = step
                self._caption_step_lines = self._caption_line_count
                self._caption_resize_key = (self._caption_line_count, step)
        if state == "log":
            _hm = self.v3.hold_multiplier() if self.v3 is not None else 1.0
            self._hold_until = now + HOLD_AFTER_LOG * _hm
            self._pending_collapse_at = now + HOLD_AFTER_LOG * _hm
            self._collapse_stage = ""
            self._caption_fade_at = 0.0
        self._sync_timer(now)
        self.update()

    def _handle_transcript(self, role, chunk, final=False):
        role = "assistant" if str(role).lower() in ("assistant", "orbit", "output") else "user"
        text = " ".join(str(chunk or "").split())
        if not text:
            return
        now = time.monotonic()
        if role == "assistant" and now < self._thinking_until:
            self._pending_assistant.append((text, bool(final), now))
            if self._caption_trace:
                log(f"THINKING_GATE queued text={text[:40]!r} remaining="
                    f"{self._thinking_until - now:.3f}s")
            return
        if role != self._active_role:
            previous = self._active_role
            self._clear_caption()
            self._active_role = role
            self._turn_active = True
            if self._caption_trace:
                log(f"CAPTION_CLEAR role_switch from={previous or 'none'} to={role} t={now:.3f}")
        self._cancel_collapse(f"{role} word")
        self._turn_active = True
        self._turn_boundary = False
        previous = self._last_chunk.get(role, "")
        cumulative = bool(previous and text.startswith(previous))
        if cumulative:
            delta = text[len(previous):].strip()
            self._last_chunk[role] = text
        else:
            delta = text
            self._last_chunk[role] = (previous + " " + text).strip()
        words = delta.split()
        if not words:
            return

        state = "speaking" if role == "assistant" else "listening"
        self._set_state(state, reason=f"transcript:{role}", external=False, cancel=False)
        hold_mult = self.v3.hold_multiplier() if self.v3 is not None else 1.0
        if role == "assistant":
            self._assistant_words += len(words)
        else:
            if self._pending_assistant and now < self._thinking_until:
                self._pending_assistant.clear()
                self._thinking_until = 0.0
                if self._caption_trace:
                    log(f"THINKING_GATE cancelled by user word t={now:.3f}")
            self._pending_collapse_at = now + HOLD_AFTER_LISTEN * hold_mult
            self._collapse_stage = ""
            self._caption_fade_at = 0.0
            if self._caption_trace:
                log(f"HOLD listen until_ts={self._pending_collapse_at:.3f} "
                    f"hold={HOLD_AFTER_LISTEN * hold_mult:.2f}s mult={hold_mult:.2f} t={now:.3f}")

        for word in words:
            self._word_seq += 1
            self._word_queue.append({"seq": self._word_seq, "word": word, "role": role,
                                     "arrival_ts": now, "reveal_at": now,
                                     "paint_ts": None, "idx": 0, "final": bool(final)})
        if not self._word_queue:
            self._next_reveal_at = now
        if self._caption_trace:
            log(f"CHUNK role={role} words={len(words)} cumulative={cumulative} "
                f"queue={len(self._word_queue)} t={now:.3f}")

    def _handle_turn(self, event):
        event = "interrupted" if "interrupt" in str(event).lower() else "turn_complete"
        now = time.monotonic()
        if event == self._last_turn_event and now - self._last_turn_event_at < 0.25:
            return
        self._last_turn_event, self._last_turn_event_at = event, now
        if not (self._turn_active or self._words or self._word_queue or self._pending_assistant):
            return
        self._cancel_collapse(f"turn:{event}")
        self._turn_boundary = True
        if event == "interrupted":
            self._clear_caption()
            self._pending_assistant.clear()
            self._thinking_until = 0.0
            self._pending_collapse_at = 0.0
            if self._caption_trace:
                log(f"CAPTION_CLEAR reason=barge_in t={now:.3f}")
            self.update()
            return
        # A completed turn is a hard caption boundary: no old words survive into
        # the next role, and THINKING is shown before any assistant word.
        self._clear_caption()
        self._thinking_until = now + THINKING_MIN_MS / 1000.0
        self._pending_collapse_at = 0.0
        self._collapse_stage = ""
        self._caption_fade_at = 0.0
        self._set_state("thinking", reason="turn_complete", external=False, cancel=True)
        if self._caption_trace:
            log(f"THINKING_MIN start dur={THINKING_MIN_MS}ms until_ts="
                f"{self._thinking_until:.3f} t={now:.3f}")

    def _on_connected(self):
        log("connected to FUI")
        if self.v3 is not None and getattr(self.v3, "fs_timer", None) is not None:
            self.v3.fs_timer.start()
        self._set_state("idle")

    def _on_lost(self, reason):
        self._set_state("disconnected", reason=reason)

    def _on_message(self, raw):
        try:
            data = json.loads(raw)
        except Exception:
            return
        if not isinstance(data, dict):
            return
        kind = data.get("type")
        if kind == "log":
            self._pending_log = str(data.get("text", ""))
            self._incoming_logs += 1
        elif kind == "notch_state":
            detail = (data.get("heard") or data.get("action") or data.get("result") or
                      data.get("error") or data.get("detail") or "")
            self._set_state(str(data.get("state", "idle")), detail)
            if self.v3 is not None and self.v3.flags.get("PANELS"):
                st = str(data.get("state", "")).lower()
                if st in ("working", "running", "planning", "executing") and data.get("step") is not None:
                    self.v3.dispatch({"type": "notch_step", "task": str(detail or "Task"),
                                      "index": data.get("step"),
                                      "total": data.get("max_steps") or data.get("total"),
                                      "label": str(data.get("action") or detail or "")})
        elif kind == "voice_state":
            raw_state = str(data.get("state", "")).lower()
            state = "listening" if raw_state in ("ptt", "listening", "handsfree") else (
                "thinking" if "think" in raw_state else (
                    "working" if "work" in raw_state else (
                        "speaking" if "speak" in raw_state else "idle")))
            self._set_state(state, str(data.get("text", "")))
        elif kind == "notch_transcript":
            self._handle_transcript(data.get("role", ""), data.get("text", ""),
                                    bool(data.get("final", False)))
        elif kind == "notch_turn":
            self._handle_turn(data.get("event", ""))
        elif kind == "turn_complete":
            self._handle_turn("turn_complete")
        elif kind == "barge_in":
            self._handle_turn("interrupted")

        if self.v3 is not None:
            self.v3.dispatch(data)
        # A settled idle caps its timer; any bridge traffic must wake it so
        # logs, panels, transcripts, and state changes are still processed.
        self._sync_timer(time.monotonic())

    def _apply_pending_log(self, now):
        if self._pending_log is None or now - self._last_log_at < REFRESH_INTERVAL:
            return
        text = self._pending_log
        self._pending_log = None
        self._last_log_at = now
        self._refreshes += 1
        self._cancel_collapse("log")
        if self._caption_trace:
            hold_mult = self.v3.hold_multiplier() if self.v3 is not None else 1.0
            log(f"LOG text={text[:70]!r} t={now:.3f} hold={HOLD_AFTER_LOG * hold_mult:.2f}s "
                f"mult={hold_mult:.2f}")
        self._set_state("log", text, reason="bridge", external=False, cancel=False)

    # ---------- timer + paint ----------
    def _sync_timer(self, now):
        if not self.isVisible():
            return
        if self._proof_state and not self._proof_done:
            interval = TICK_MS
        elif self._animating or self._word_queue or self._collapse_stage:
            interval = TICK_MS
        elif self._state == "speaking" and self._words and not self._proof_state:
            interval = SPEAK_CAPTION_TICK_MS
        elif self._state == "disconnected" and not self._proof_state:
            if now < self._disconnect_active_until:
                interval = TICK_MS
            else:
                self._frozen_t = now
                self.timer.stop()
                self.update(self._orb_dirty_rect())
                return
        elif self._state in ("listening", "thinking", "working", "speaking"):
            interval = ACTIVE_TICK_MS
        elif self._words and now - self._last_reveal_at < (WORD_FADE_MS + 60) / 1000.0:
            interval = TICK_MS
        elif self._state == "log" and now - self._text_at < TEXT_FADE_MS / 1000.0:
            interval = TICK_MS
        else:
            v3_active = self.v3 is not None and (
                bool(self.v3.panel) or
                bool(getattr(getattr(self.v3, "edge", None), "isVisible", lambda: False)()) or
                bool(getattr(getattr(self.v3, "cursor", None), "isVisible", lambda: False)()) or
                bool(getattr(getattr(self.v3, "reel", None), "isVisible", lambda: False)()))
            if (self._state == "idle" and not self._proof_state and not self._words
                    and not self._word_queue and not self._pending_log
                    and not self._pending_assistant and not v3_active):
                self._frozen_t = now
                self.timer.stop()
                self.update()
                return
            interval = IDLE_TICK_MS
        self._set_interval(interval)
        if not self.timer.isActive():
            self.timer.start()

    def _orb_dirty_rect(self):
        _size, rect = self._orb_metrics()
        return QRect(int(rect.left()) - 3, int(rect.top()) - 3,
                     int(rect.width()) + 7, int(rect.height()) + 7)

    def _caption_rect(self, size=None):
        if not self._caption_lines:
            return QRect()
        if size is None:
            size, _rect = self._orb_metrics()
        text_x = int(PAD_L + size + GAP)
        line_h = self._caption_line_h
        top = (self._h - len(self._caption_lines) * line_h) / 2.0
        need_w = self._caption_needed_w
        return QRect(text_x - 2, max(0, int(top) - 2),
                     min(max(1, self._w - text_x + 2), need_w + 6),
                     min(self._h, len(self._caption_lines) * line_h + 4))

    def _caption_dynamic_rect(self, size):
        if not self._caption_dynamic or not self._caption_lines:
            return QRect()
        x0 = int(PAD_L + size + GAP)
        line_h = self._caption_line_h
        top = (self._h - len(self._caption_lines) * line_h) / 2.0
        rect = QRect()
        for word in self._caption_dynamic:
            r = QRect(x0 + int(word.get("x", 0)),
                      int(top + word.get("line", 0) * line_h) - 1,
                      max(1, int(word.get("w", 0)) + 4), line_h + 2)
            rect = r if rect.isNull() else rect.united(r)
        return rect

    def _poll_hover(self, now):
        if not (self._hovered or self._pending_collapse_at or self._collapse_stage):
            self._hovered = False
            self._hover_since = 0.0
            return
        geom = self.geometry()
        inside = geom.contains(QCursor.pos())
        if inside == self._hovered:
            if self._hovered and self._collapse_stage == "fade":
                self._caption_fade_at = now - self._fade_frozen * (CAPTION_FADE_MS / 1000.0)
            return
        self._hovered = inside
        if inside:
            self._hover_since = now
            if self._collapse_stage == "fade":
                self._fade_frozen = max(0.0, min(1.0,
                    (now - self._caption_fade_at) / (CAPTION_FADE_MS / 1000.0)))
            if self._caption_trace:
                log(f"HOVER enter t={now:.3f} pending={max(0.0, self._pending_collapse_at - now):.2f}s")
            return
        if self._caption_trace:
            log(f"HOVER leave t={now:.3f}")
        if self._pending_collapse_at or self._collapse_stage:
            self._pending_collapse_at = now + HOVER_RELEASE_HOLD
            self._collapse_stage = ""
            self._caption_fade_at = now
            if self._caption_trace:
                log(f"COLLAPSE hover-release t={self._pending_collapse_at:.3f} "
                    f"hold={HOVER_RELEASE_HOLD:.2f}s")

    def _reveal_due(self, now):
        if not self._word_queue or now < self._next_reveal_at:
            return
        backlog = len(self._word_queue)
        fast = backlog > 3
        interval = WORD_FAST_MS if fast else WORD_REVEAL_MS
        # Drain a small batch per tick when backlog is large; otherwise timer
        # granularity plus resize paint pushes the last word past 300 ms.
        for _ in range(min(6 if fast else 1, len(self._word_queue))):
            word = self._word_queue.pop(0)
            word["reveal_at"] = now
            self._words.append(word)
            if len(self._words) > ROLLING_WORDS:
                self._words.pop(0)
            self._last_reveal_at = now
            if self._caption_trace:
                log(f"APPEND seq={word['seq']} role={word['role']} word={word['word']!r} "
                    f"shown={len(self._words)} queue={len(self._word_queue)} t={now:.3f}")
        self._next_reveal_at = now + interval / 1000.0 if self._word_queue else 0.0
        self._maybe_caption_resize()

    def _update_regions(self):
        if self._animating:
            self.update()
            return
        self.update(self._orb_dirty_rect())
        if self._caption_lines and self._state not in ("idle", "disconnected"):
            cache_stale = self._caption_cache_key != self._caption_key
            if cache_stale or self._collapse_stage == "fade":
                self.update(self._caption_rect())
            else:
                size, _rect = self._orb_metrics()
                self.update(self._caption_dynamic_rect(size))
        elif self._text and self._state not in ("idle", "disconnected"):
            _size, rect = self._orb_metrics()
            x = max(0, int(rect.right()) - 2)
            self.update(QRect(x, 0, max(1, self._w - x), self._h))

    def _tick(self):
        now = time.monotonic()
        if self.v3 is not None:
            # Idle has no caption work; leave v3 dormant unless one of its
            # own overlays is active. The flag default is unchanged.
            v3_busy = (self._state != "idle" or self.v3.panel or
                       (self.v3.edge is not None and self.v3.edge.isVisible()))
            if v3_busy:
                self.v3.tick(now)
            if self.v3.panel:
                pw, ph = self.v3.panel_size()
                if not self._animating and (self._w, self._h) != (pw, ph):
                    self._animate_to(pw, ph, tag=f"v3-{self.v3.panel}")
            elif getattr(self, "_v3_panel_was", False):
                self._set_state(self._state, reason="v3-panel-close", external=False, cancel=False)
                # A panel close reuses the same state, so _set_state skips its
                # size pass. Restore the capsule/caption geometry explicitly.
                if self._words:
                    w, h, _step = self._live_target(min_step=self._caption_width_step)
                    self._caption_width_step = w
                else:
                    w, h = self._compute_target(self._state)
                self._animate_to(w, h, tag="v3-panel-close")
            self._v3_panel_was = bool(self.v3.panel)
        if self._animating:
            t = min(1.0, (now - self._anim_start) / (self._anim_ms / 1000.0))
            eased = QEasingCurve(QEasingCurve.Type.OutBack).valueForProgress(t)
            w = round(self._from_w + (self._to_w - self._from_w) * eased)
            h = round(self._from_h + (self._to_h - self._from_h) * eased)
            self._apply_size(w, h)
            if t >= 1.0:
                self._animating = False
                self._apply_size(self._to_w, self._to_h)
                if self._pending_geom_tag:
                    self._print_geom(self._pending_geom_tag)
                    self._pending_geom_tag = ""

        self._poll_hover(now)
        self._apply_pending_log(now)
        if self._pending_assistant and now >= self._thinking_until:
            queued = self._pending_assistant
            self._pending_assistant = []
            self._thinking_until = 0.0
            if self._caption_trace:
                log(f"THINKING_MIN release chunks={len(queued)} t={now:.3f}")
            for text, final, _arrival in queued:
                self._handle_transcript("assistant", text, final)
        self._reveal_due(now)

        if self._pending_collapse_at and self._hovered:
            ready_at = max(self._pending_collapse_at, self._state_entered_at + MIN_DWELL)
            if now >= ready_at and not getattr(self, "_hover_hold_logged", False):
                self._hover_hold_logged = True
                if self._caption_trace:
                    log(f"COLLAPSE held by hover t={now:.3f} pending={self._pending_collapse_at:.3f}")
        else:
            self._hover_hold_logged = False
        if self._pending_collapse_at and not self._hovered:
            ready_at = max(self._pending_collapse_at, self._state_entered_at + MIN_DWELL)
            if now >= ready_at:
                if not self._collapse_stage:
                    self._collapse_stage = "fade"
                    self._caption_fade_at = now
                    if self._caption_trace:
                        log(f"COLLAPSE fade start t={now:.3f} duration={CAPTION_FADE_MS}ms")
                elif self._collapse_stage == "fade" and now - self._caption_fade_at >= CAPTION_FADE_MS / 1000.0:
                    self._collapse_stage = "shrink"
                    self._pending_collapse_at = 0.0
                    if self._caption_trace:
                        log(f"COLLAPSE shrink t={now:.3f}")
                    self._clear_caption()
                    self._set_state("idle", reason="collapse", external=False, cancel=False)
                    if self._caption_trace:
                        log(f"COLLAPSE idle t={time.monotonic():.3f}")

        if self._stats_ms and now - self._stats_at >= self._stats_ms / 1000.0:
            dt = now - self._stats_at
            di = self._incoming_logs - self._stats_logs
            dr = self._refreshes - self._stats_refreshes
            log(f"STATS incoming={di} ui_refreshes={dr} elapsed={dt:.2f}s "
                f"rate={dr / dt if dt else 0:.2f}/s resizes={self._resize_count} "
                f"layouts={self._layout_count} caches={self._caption_cache_rebuilds} "
                f"words={len(self._words)} queue={len(self._word_queue)}")
            self._stats_at, self._stats_logs, self._stats_refreshes = now, self._incoming_logs, self._refreshes

        if self._proof_state and not self._proof_done and now - self._shown_at >= 0.30:
            self._save_proof()

        self._sync_timer(now)
        self._update_regions()

    def _make_alpha_pens(self, color, low, high, size):
        key = (color.red(), color.green(), color.blue(), low, high, size)
        cached = self._orb_pens_cache.get(key)
        if cached is not None:
            return cached
        width = 1.0 if size <= 34 else (1.15 if size <= 70 else 1.4)
        pens = []
        for i in range(4):
            a = round(low + (high - low) * i / 3.0)
            pen = QPen(QColor(color.red(), color.green(), color.blue(), a), width)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pens.append(pen)
        self._orb_pens_cache[key] = pens
        return pens

    @staticmethod
    def _level(value):
        return max(0, min(3, int(value * 3.0 + 1e-6)))

    @staticmethod
    def _rot_y(x, z, c, s):
        return x * c + z * s, -x * s + z * c

    def _v3_blend(self, i, xr, yr, count, now):
        if self.v3 is None:
            return xr, yr
        if self.v3.glitch_until > now and random.random() < 0.15:
            xr += random.uniform(-3.0, 3.0)
            yr += random.uniform(-3.0, 3.0)
        if not self.v3.glyph:
            return xr, yr
        fade = self.v3.visual_fade(now)
        if fade <= 0.0:
            return xr, yr
        gp = self.v3.glyph_points(count)
        gm = self.v3.glyph_mix(now)
        if gp and gm and i < len(gp):
            k = gm[1] * fade
            xr += (gp[i][0] - xr) * k
            yr += (gp[i][1] - yr) * k
        return xr, yr

    def _draw_orb(self, p, rect, size, state, color, t):
        visual = "idle" if state == "log" else state
        now = t
        if self.v3 is not None:
            color = self.v3.color_override(color, now)
        count = particle_count(size)
        points = self._sphere_cache[count]
        buckets = [QPolygonF() for _ in range(4)]
        lo, hi = ALPHA_RANGES.get(state, ALPHA_RANGES["idle"])
        if self.v3 is not None:
            a = self.v3.alpha_scale()
            lo, hi = int(lo * a), int(hi * a)
        pens = self._make_alpha_pens(color, lo, hi, size)
        radius = size * 0.46
        cx = rect.left() + size / 2.0
        cy = rect.top() + size / 2.0
        if self.v3 is not None:
            scale, dx, dy, vt, _alpha = self.v3.orb_transform(t, now)
            radius *= scale
            cx += dx
            cy += dy
            t = vt

        if visual in ("idle", "listening", "disconnected"):
            ang = 0.0 if visual == "disconnected" else (t * (0.15 if visual == "idle" else 0.3))
            c, s = math.cos(ang), math.sin(ang)
            breath = (1.0 + 0.045 * math.sin(t * 1.3)) if visual == "listening" else 1.0
            shell_lo, shell_hi = (0.86, 1.0) if visual == "listening" else (0.92, 0.92)
            for i, (x, y, z, _jx, _jy, phase, _rnd) in enumerate(points):
                xr, zr = self._rot_y(x, z, c, s)
                depth = (zr + 1.0) * 0.5
                if visual == "listening":
                    rf = (shell_lo + (shell_hi - shell_lo) * depth) * breath
                    shimmer = 0.5 + 0.5 * math.sin(t * 3.0 + phase)
                    level = self._level(depth * (0.72 + 0.28 * shimmer))
                elif visual == "disconnected":
                    rf = 0.92
                    level = self._level(depth)
                else:
                    rf = shell_lo
                    level = self._level(depth)
                bx, by = self._v3_blend(i, xr, y, count, now)
                buckets[level].append(QPointF(cx + bx * radius * rf, cy + by * radius * rf))

        elif visual in ("thinking", "working"):
            c, s = math.cos(t * 0.35), math.sin(t * 0.35)
            phase = t * 0.7
            for i, (_x, _y, _z, jx, jy, _phase, _rnd) in enumerate(points):
                u = i / count * 2.0 * math.pi
                X = (math.sin(3.0 * u + phase) + 0.55 * math.sin(5.0 * u - phase * 1.3)
                     + 0.035 * jx)
                Y = (0.9 * math.sin(2.0 * u + phase * 0.8) + 0.3 * math.cos(4.0 * u + phase)
                     + 0.035 * jy)
                Z = 0.8 * math.cos(3.0 * u - phase * 0.6)
                xr, zr = self._rot_y(X, Z, c, s)
                depth = (zr / 1.6 + 1.0) * 0.5
                bx, by = self._v3_blend(i, X, Y, count, now)
                buckets[self._level(depth)].append(
                    QPointF(cx + bx * radius * 0.58, cy + by * radius * 0.58))

        else:  # speaking: displaced blob + falling spray
            wave = math.sin(t * 5.5)
            amp = 0.55 + 0.45 * wave * wave
            squash = 1.0 - 0.06 * (0.5 + 0.5 * wave)
            c1, s1 = math.cos(t * 3.1), math.sin(t * 3.1)
            c2, s2 = math.cos(t * 4.2), math.sin(t * 4.2)
            c3, s3 = math.cos(t * 5.3), math.sin(t * 5.3)
            c, s = math.cos(t * 0.22), math.sin(t * 0.22)
            for i, (x, y, z, rnd, s4x, c4x, s3y, c3y, s5z, c5z) in enumerate(self._speaking_cache[count]):
                d = (0.12 * (s4x * c1 + c4x * s1)
                     + 0.10 * (s3y * c2 - c3y * s2)
                     + 0.09 * (s5z * c3 + c5z * s3))
                k = (0.88 + d * amp * 1.6) * (0.92 + 0.08 * rnd)
                xr, zr = self._rot_y(x * k, z * k, c, s)
                depth = (zr + 1.0) * 0.5
                bx, by = self._v3_blend(i, xr, y * k * squash, count, now)
                buckets[self._level(depth)].append(
                    QPointF(cx + bx * radius, cy + by * radius))

            # Caption-visible speaking runs at 24 fps; halve the falling spray
            # density to keep the orb/caption composite inside the CPU budget.
            spray_n = 0 if self._words else max(1, count // 14)
            for sx, offset in self._spray_cache[:spray_n]:
                ph = (t * 0.6 + offset) % 1.0
                px = cx + sx * radius * (0.5 + 0.35 * ph)
                py = cy + radius * (0.32 + 1.5 * ph)
                buckets[0 if ph > 0.45 else 1].append(QPointF(px, py))

        for bucket, pen in zip(buckets, pens):
            p.setPen(pen)
            p.drawPoints(bucket)

    def _draw_text(self, p, size, t):
        text_x = PAD_L + size + GAP
        fade = max(0.0, min(1.0, (t - self._text_at) / (TEXT_FADE_MS / 1000.0)))
        max_width = max(24, self._w - text_x - PAD_R)
        lines = self._wrap(self._text, max_width)
        line_h = self._fm.height()
        top = (self._h - len(lines) * line_h) / 2.0
        p.setPen(QPen(alpha(TEXT_COLOR, 255 * fade)))
        for i, line in enumerate(lines):
            p.drawText(int(text_x), int(top + i * line_h + self._fm.ascent()), line)

    def _log_word_paint(self, word, now):
        if word.get("paint_ts") is not None:
            return
        word["paint_ts"] = now
        if self._caption_trace:
            lag = (now - word["arrival_ts"]) * 1000.0
            log(f"WORD seq={word['seq']} role={word['role']} "
                f"word={word['word']!r} arrival_ts={word['arrival_ts']:.3f} "
                f"painted_ts={now:.3f} lag_ms={lag:.1f}")

    def _caption_word_spec(self, word, fade):
        newest = len(self._words) - 1
        if word.get("idx", -1) == newest:
            pen_name, value = "bright", 255.0 * fade
        else:
            pen_name = "pink" if word["role"] == "assistant" else "dim"
            age = min(1.0, max(0.0, (word.get("idx", 0) - (newest - 7)) / 7.0))
            value = 255.0 * (0.22 + 0.33 * age) * fade
        level = max(1, min(16, int(round(value * 16.0 / 255.0))))
        return pen_name, level, value

    def _rebuild_caption_cache(self, now):
        self._caption_cache_rebuilds += 1
        if not self._caption_lines:
            self._caption_pixmap = QPixmap()
            self._caption_cache_key = self._caption_key
            self._caption_dynamic = []
            return
        self._ensure_caption_layout()
        pad = CAPTION_CACHE_PAD
        pw = max(1, int(math.ceil(self._caption_needed_w)) + 2 * pad)
        ph = max(1, len(self._caption_lines) * self._caption_line_h + 2 * pad)
        pixmap = QPixmap(pw, ph)
        pixmap.fill(BODY_COLOR)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        dynamic = []
        for word in reversed(self._words):
            fade = (now - word["reveal_at"]) / (WORD_FADE_MS / 1000.0)
            if fade < 1.0:
                dynamic.append(word)
                if len(dynamic) >= CAPTION_DYNAMIC_WORDS:
                    break
        dynamic_ids = {word["seq"] for word in dynamic}
        for row, line in enumerate(self._caption_lines):
            y = pad + row * self._caption_line_h + self._caption_ascent
            for word, display in line:
                if word["seq"] in dynamic_ids:
                    continue
                # Settled words keep their final tint in the cache; only the
                # newest two are repainted per frame while fading in.
                pen_name, level, _value = self._caption_word_spec(word, 1.0)
                painter.setPen(self._caption_pens[pen_name][level])
                painter.drawText(pad + int(word.get("x", 0)), y, display)
                self._log_word_paint(word, now)
        painter.end()

        self._caption_pixmap = pixmap
        self._caption_cache_key = self._caption_key
        self._caption_dynamic = dynamic

    def _draw_caption(self, p, size, now):
        if not self._caption_lines:
            return
        self._ensure_caption_layout()
        if self._caption_cache_key != self._caption_key or self._caption_pixmap.isNull():
            self._rebuild_caption_cache(now)
        collapse_alpha = 1.0
        if self._collapse_stage == "fade":
            elapsed = max(0.0, now - self._caption_fade_at)
            collapse_alpha = max(0.0, 1.0 - elapsed / (CAPTION_FADE_MS / 1000.0))
        x0 = int(PAD_L + size + GAP)
        top = (self._h - len(self._caption_lines) * self._caption_line_h) / 2.0
        pad = CAPTION_CACHE_PAD
        fading_out = collapse_alpha < 1.0
        if fading_out:
            p.save()
            p.setOpacity(collapse_alpha)
        else:
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        p.drawPixmap(x0 - pad, int(top) - pad, self._caption_pixmap)
        if not fading_out:
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        for word in self._caption_dynamic:
            fade = max(0.0, min(1.0,
                    (now - word["reveal_at"]) / (WORD_FADE_MS / 1000.0)))
            pen_name, level, value = self._caption_word_spec(word, fade)
            if value <= 12.0:
                continue
            p.setPen(self._caption_pens[pen_name][level])
            p.drawText(x0 + int(word.get("x", 0)),
                       int(top + word.get("line", 0) * self._caption_line_h
                           + self._caption_ascent),
                       word.get("display", word["word"]))
            self._log_word_paint(word, now)
        if fading_out:
            p.restore()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = self._w, self._h

        now = time.monotonic()
        static = (self._state == "disconnected" and not self._proof_state
                  and not self._animating and not self.timer.isActive())
        t = self._frozen_t if static else now
        color = self._color_now(t)

        path = QPainterPath()
        path.addRoundedRect(QRectF(0.5, 0.5, w - 1, h - 1), h / 2.0, h / 2.0)
        p.fillPath(path, BODY_COLOR)
        p.setPen(BORDER_PEN)
        p.drawPath(path)

        size, orb_rect = self._orb_metrics()
        panel_open = self.v3 is not None and bool(self.v3.panel)
        p.save()
        p.setClipPath(path)
        if panel_open:
            # Panel and caption are exclusive views: no orb, no caption bleed.
            self.v3.paint_overlays(p, now)
        else:
            self._draw_orb(p, orb_rect, size, self._state, color, t)
            if self.v3 is not None:
                self.v3.paint_overlays(p, now)
            if self._words:
                self._draw_caption(p, size, now)  # always topmost
            elif self._state not in ("idle", "disconnected") and self._text:
                self._draw_text(p, size, now)
        p.restore()
        p.end()

    def _save_proof(self):
        self._proof_done = True
        os.makedirs(self._proof_dir, exist_ok=True)
        path = os.path.join(self._proof_dir, f"orb_{self._state}.png")
        ok = self.grab().save(path)
        size, _rect = self._orb_metrics()
        log(f"PROOF state={self._state} orb={size} path={path} ok={ok}")
        self._print_geom(f"proof-{self._state}")
        QApplication.quit()

    # ---------- lifecycle ----------
    def showEvent(self, event):
        super().showEvent(event)
        self._shown_at = time.monotonic()
        self._sync_timer(self._shown_at)

    def hideEvent(self, event):
        self.timer.stop()
        super().hideEvent(event)

    def mousePressEvent(self, event):
        if self.v3 is not None and self.v3.mousePress(event):
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.v3 is not None and self.v3.mouseMove(event):
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self.v3 is not None and self.v3.mouseRelease(event):
            return
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        if self.v3 is not None and self.v3.keyPress(event):
            return
        super().keyPressEvent(event)

    def closeEvent(self, event):
        self.timer.stop()
        if self.v3 is not None:
            self.v3.shutdown()
        self.bridge.stop()
        self.bridge.wait(1000)
        super().closeEvent(event)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default=os.environ.get("ORBIT_BRIDGE_URL", DEFAULT_URL))
    parser.add_argument("--stats-ms", type=int, default=0)
    parser.add_argument("--print-colors", action="store_true")
    parser.add_argument("--proof-state", choices=PROOF_STATES, default="")
    parser.add_argument("--proof-dir", default="_proof")
    parser.add_argument("--caption-trace", action="store_true")
    parser.add_argument("--v3-proof", action="store_true")
    parser.add_argument("--instance", default=INSTANCE_NAME)
    args = parser.parse_args()

    if args.print_colors:
        for name, (a, _b) in ACCENTS.items():
            lo, hi = ALPHA_RANGES[name]
            log_line = f"{name}: {a.name()} alpha={lo / 255:.2f}-{hi / 255:.2f}"
            print(log_line)
        for line in (f"caption-dim: {CAPTION_DIM.name()}",
                     f"caption-bright: {CAPTION_BRIGHT.name()}",
                     f"caption-pink: {CAPTION_PINK.name()}",
                     f"holds: speech={HOLD_AFTER_SPEECH_BASE}+"
                     f"{HOLD_AFTER_SPEECH_PER_WORD}/word(max {HOLD_AFTER_SPEECH_MAX}) "
                     f"listen={HOLD_AFTER_LISTEN} log={HOLD_AFTER_LOG} "
                     f"hover={HOVER_RELEASE_HOLD} min_dwell={MIN_DWELL}"):
            print(line)
        return 0

    app = QApplication(sys.argv)
    shared = QSharedMemory(args.instance)
    if not shared.create(1):  # another live instance already owns this segment
        return 0

    cap = Capsule(args.url, args.stats_ms, args.proof_state, args.proof_dir,
                  args.caption_trace, v3_proof=args.v3_proof)
    if cap.v3 is not None:
        cap.v3.attach(app)
    cap.show()
    log(f"pid={os.getpid()} instance={args.instance}")
    if not cap._proof_state:
        cap.bridge.start()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
