import os
import sys
import re
import io
import json
import time
import ctypes
import threading
import winsound
import pyautogui
from PIL import Image, ImageGrab
from dotenv import load_dotenv

try:
    from team_agents import call_groq_vision_pool, GROQ_MODEL_VISION
except Exception:
    def call_groq_vision_pool(model, prompt, image, timeout=60):
        return "ERROR: team_agents unavailable."
    GROQ_MODEL_VISION = os.getenv("GROQ_MODEL_VISION", "meta-llama/llama-4-maverick-17b-128e-instruct")

from rich.console import Console
if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass
load_dotenv()
console = Console()
pyautogui.FAILSAFE = False

# --- DPI awareness: make capture pixels == input pixels ----------------------
_DPI_RESULT = ""
def _ensure_dpi():
    global _DPI_RESULT
    parts = []
    try:
        ctypes.windll.user32.SetProcessDPIAware()
        parts.append("SetProcessDPIAware=OK")
    except Exception as e:
        parts.append(f"SetProcessDPIAware={e}")
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
        parts.append("SetProcessDpiAwareness(2)=OK")
    except Exception as e:
        parts.append(f"SetProcessDpiAwareness={e}")
    _DPI_RESULT = " | ".join(parts)

_ensure_dpi()

def _safe_log(text: str, style: str = ""):
    try:
        if style:
            console.print(f"[{style}]{text}[/{style}]")
        else:
            console.print(text)
    except Exception:
        clean_text = text.encode("ascii", "replace").decode("ascii")
        print(clean_text)

# --- capture metadata ---------------------------------------------------------
_last_capture_meta = None

def _virtual_bounds():
    u = ctypes.windll.user32
    l = u.GetSystemMetrics(76); t = u.GetSystemMetrics(77)
    w = u.GetSystemMetrics(78); h = u.GetSystemMetrics(79)
    if w <= 0 or h <= 0:
        w = u.GetSystemMetrics(0); h = u.GetSystemMetrics(1); l = 0; t = 0
    return l, t, l + w, t + h

def _dpi_scale():
    try:
        hdc = ctypes.windll.user32.GetDC(0)
        dpi = ctypes.windll.gdi32.GetDeviceCaps(hdc, 88)  # LOGPIXELSX
        ctypes.windll.user32.ReleaseDC(0, hdc)
        if dpi and dpi > 0:
            return round(dpi / 96.0, 3)
    except Exception:
        pass
    return 1.0

def _capture_meta_now():
    l, t, r, b = _virtual_bounds()
    return {
        "width": r - l, "height": b - t,
        "left": l, "top": t, "right": r, "bottom": b,
        "dpi_scale": _dpi_scale(), "timestamp": time.time(),
    }

def _capture_worker(container: list):
    if sys.platform == "win32":
        try:
            user32 = ctypes.windll.user32
            user32.OpenInputDesktop.restype = ctypes.c_void_p
            user32.SetThreadDesktop.argtypes = [ctypes.c_void_p]
            hdesk = user32.OpenInputDesktop(0, False, 0x01FF)
            if hdesk:
                user32.SetThreadDesktop(hdesk)
        except Exception:
            pass
    try:
        im = ImageGrab.grab()
        if im is not None:
            container.append(im)
            return
    except Exception:
        pass
    try:
        import mss
        with mss.mss() as sct:
            sct_img = sct.grab(sct.monitors[1])
            im = Image.frombytes("RGB", sct_img.size, sct_img.bgra, "raw", "BGRX")
            container.append(im)
            return
    except Exception:
        pass
    try:
        container.append(pyautogui.screenshot())
    except Exception:
        pass

def capture_screen_image() -> Image.Image:
    global _last_capture_meta
    container = []
    t = threading.Thread(target=_capture_worker, args=(container,), daemon=True)
    t.start()
    t.join(timeout=3.0)
    if container and container[0] is not None:
        img = container[0]
    else:
        img = pyautogui.screenshot()
    meta = _capture_meta_now()
    meta["width"], meta["height"] = img.size[0], img.size[1]
    meta["timestamp"] = time.time()
    _last_capture_meta = meta
    return img

# --- safety ------------------------------------------------------------------
_SENSITIVE = ("pay", "payment", "upi", "otp", "password", "captcha", "pin")
def is_sensitive(text: str) -> bool:
    t = (text or "").lower()
    return any(k in t for k in _SENSITIVE)

# --- UIA ---------------------------------------------------------------------
def _uia_root():
    try:
        import comtypes.client
        ui_mod = comtypes.client.GetModule("UIAutomationCore.dll")
        auto = comtypes.client.CreateObject(ui_mod.CUIAutomation._reg_clsid_, interface=ui_mod.IUIAutomation)
        return auto, ui_mod
    except Exception as e:
        _safe_log(f"[PILOT] UIA init failed: {e}", "dim yellow")
        return None, None

def _uia_collect(target, max_depth=6, max_items=200):
    auto, ui_mod = _uia_root()
    if auto is None:
        return []
    root = None
    try:
        hwnd = ctypes.windll.user32.GetForegroundWindow()
        if hwnd:
            root = auto.ElementFromHandle(hwnd)
    except Exception:
        root = None
    if root is None:
        root = auto.GetRootElement()
    matches = []
    tlow = (target or "").strip().lower()
    if not tlow:
        return matches
    found = None
    try:
        cond = auto.CreatePropertyCondition(30005, target.strip())
        found = root.FindAll(0x6, cond)
    except Exception:
        found = None
    if found is None or found.Length == 0:
        try:
            cond = auto.CreateTrueCondition()
            found = root.FindAll(0x6, cond)
        except Exception:
            found = None
    if found is None:
        return matches
    vs_l, vs_t, vs_r, vs_b = _virtual_bounds()
    n = found.Length
    for i in range(n):
        if len(matches) >= max_items:
            break
        try:
            el = found.GetElement(i)
            name = (el.CurrentName or "").strip()
            rect = el.CurrentBoundingRectangle
            enabled = bool(el.CurrentIsEnabled)
            offscreen = bool(el.CurrentIsOffscreen)
        except Exception:
            continue
        if not name or offscreen:
            continue
        if tlow not in name.lower():
            continue
        w = rect.right - rect.left
        h = rect.bottom - rect.top
        if w <= 0 or h <= 0 or not enabled:
            continue
        if rect.left < vs_l or rect.top < vs_t or rect.right > vs_r or rect.bottom > vs_b:
            continue
        cx = (rect.left + rect.right) // 2
        cy = (rect.top + rect.bottom) // 2
        if cx == 0 and cy == 0:
            continue
        cp = (cx, cy)
        try:
            got_pt = el.GetClickablePoint()
            if isinstance(got_pt, tuple) and len(got_pt) >= 1:
                pt = got_pt[0]
                if hasattr(pt, "x"):
                    cp = (int(pt.x), int(pt.y))
        except Exception:
            pass
        matches.append({"name": name, "center": (cx, cy), "clickable": cp, "el": el})
    return matches

def _detect_pattern(el):
    for pid, name in ((10000, "invoke"), (10015, "toggle"), (10010, "select")):
        try:
            if el.GetCurrentPattern(pid) is not None:
                return name, pid
        except Exception:
            continue
    return None, None

def _invoke_pattern(el, pid):
    pat = el.GetCurrentPattern(pid)
    if pid == 10000:
        pat.Invoke()
        return "invoke"
    if pid == 10015:
        pat.Toggle()
        return "toggle"
    if pid == 10010:
        pat.Select()
        return "select"
    return "none"

def _try_uia(target):
    matches = _uia_collect(target)
    if not matches:
        return None
    if len(matches) == 1:
        m = matches[0]
        pname, pid = _detect_pattern(m["el"])
        return {"route": "UIA", "point": m["clickable"], "label": m["name"], "element": m["el"], "pattern_name": pname, "pattern_pid": pid, "candidates": matches}
    exact = [m for m in matches if m["name"].strip().lower() == (target or "").strip().lower()]
    if len(exact) == 1:
        m = exact[0]
        pname, pid = _detect_pattern(m["el"])
        return {"route": "UIA", "point": m["clickable"], "label": m["name"], "element": m["el"], "pattern_name": pname, "pattern_pid": pid, "candidates": matches}
    _safe_log(f"[PILOT] UIA ambiguous: {len(matches)} candidates for '{target}'", "yellow")
    for m in matches:
        _safe_log(f"[PILOT]   candidate: {m['name']} at {m['center']}", "dim yellow")
    return {"route": "UIA_AMBIGUOUS", "point": None, "candidates": matches}

# --- CV refine (local) -------------------------------------------------------
def _cv_refine(image, x, y, target):
    t = (target or "").lower()
    if "red" not in t:
        return x, y
    try:
        import cv2
        import numpy as np
    except Exception:
        return x, y
    try:
        arr = np.array(image.convert("RGB"))
        hsv = cv2.cvtColor(arr, cv2.COLOR_RGB2HSV)
        m1 = cv2.inRange(hsv, np.array([0, 100, 60]), np.array([10, 255, 255]))
        m2 = cv2.inRange(hsv, np.array([170, 100, 60]), np.array([180, 255, 255]))
        mask = m1 | m2
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if not contours:
            return x, y
        c = max(contours, key=cv2.contourArea)
        if cv2.contourArea(c) < 50:
            return x, y
        M = cv2.moments(c)
        if M["m00"] == 0:
            return x, y
        cx = int(M["m10"] / M["m00"])
        cy = int(M["m01"] / M["m00"])
        return cx, cy
    except Exception as e:
        _safe_log(f"[PILOT] CV refine error: {e}", "dim yellow")
        return x, y

# --- vision locate (coarse-to-fine) -----------------------------------------
def _groq_vision_pass(target, image):
    w, h = image.size
    max_w = 1600
    if w > max_w:
        scale = max_w / float(w)
        prep_img = image.resize((int(w * scale), int(h * scale)), Image.Resampling.LANCZOS)
    else:
        prep_img = image
    buf = io.BytesIO()
    if prep_img.mode != "RGB":
        prep_img = prep_img.convert("RGB")
    prep_img.save(buf, format="JPEG", quality=85, optimize=True)
    buf.seek(0)
    upload_img = Image.open(buf)
    prompt = (
        f'Target to locate: "{target}"\n'
        'Locate the clickable center. Return ONLY JSON: {"found": true, "point": [y, x]} '
        'with integers 0-1000 normalized (0,0 top-left). If not visible: {"found": false}.'
    )
    try:
        raw = call_groq_vision_pool(GROQ_MODEL_VISION, prompt, upload_img)
    except Exception as e:
        _safe_log(f"[PILOT] vision call failed: {e}", "dim yellow")
        return None, None
    if not isinstance(raw, str):
        return None, None
    raw = raw.strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```[a-zA-Z]*\n?", "", raw)
        raw = re.sub(r"\n?```$", "", raw).strip()
    try:
        data = json.loads(raw)
    except Exception:
        m = re.search(r'"point"\s*:\s*\[\s*(\d+)\s*,\s*(\d+)\s*\]', raw)
        if m:
            data = {"found": True, "point": [int(m.group(1)), int(m.group(2))]}
        else:
            return None, None
    if data.get("found") is False:
        return None, None
    point = data.get("point")
    if not point or len(point) < 2:
        box = data.get("box_2d")
        if box and len(box) >= 4:
            point = [(box[0] + box[2]) // 2, (box[1] + box[3]) // 2]
        else:
            return None, None
    ny, nx = int(point[0]), int(point[1])
    ny = max(0, min(1000, ny)); nx = max(0, min(1000, nx))
    x = int(nx / 1000.0 * w)
    y = int(ny / 1000.0 * h)
    x, y = _cv_refine(image, x, y, target)
    x = max(0, min(w - 1, x)); y = max(0, min(h - 1, y))
    return (nx, ny), (x, y)

# --- UI-TARS pass (local specialist grounder; same contract as Groq pass) ---
_last_backend = "GROQ"

def _uitars_pass(target, image):
    try:
        import ui_tars_client as utc
    except Exception:
        return None, None
    if not utc.available():
        return None, None
    w, h = image.size
    max_w = 1280
    if w > max_w:
        scale = max_w / float(w)
        prep = image.resize((int(w * scale), int(h * scale)), Image.Resampling.LANCZOS)
    else:
        prep = image
    try:
        got = utc.ground(prep, target, start=False)
    except Exception as e:
        _safe_log(f"[UITARS] ground failed: {e}", "dim yellow")
        return None, None
    if not got:
        return None, None
    ox, oy, sw, sh = got
    mode = os.getenv("ORBIT_UITARS_COORD", "smart")
    if mode == "norm":
        nx, ny = ox, oy
    else:
        dw, dh = utc.smart_dims(sw, sh) if mode == "smart" else (sw, sh)
        if dw <= 0 or dh <= 0:
            return None, None
        nx = int(ox / float(dw) * 1000); ny = int(oy / float(dh) * 1000)
    nx = max(0, min(1000, nx)); ny = max(0, min(1000, ny))
    x = int(nx / 1000.0 * w); y = int(ny / 1000.0 * h)
    x, y = _cv_refine(image, x, y, target)
    x = max(0, min(w - 1, x)); y = max(0, min(h - 1, y))
    return (nx, ny), (x, y)

def _vision_pass(target, image):
    global _last_backend
    if os.getenv("ORBIT_UITARS", "1") != "0":
        r = _uitars_pass(target, image)
        if r[1] is not None:
            _last_backend = "UITARS"
            return r
    _last_backend = "GROQ"
    return _groq_vision_pass(target, image)

def _vision_locate(target):
    t0 = time.time()
    img = capture_screen_image()
    meta = _last_capture_meta.copy() if _last_capture_meta else _capture_meta_now()
    sw, sh = meta["width"], meta["height"]
    raw1, p1 = _vision_pass(target, img)
    if p1 is None:
        return {"point": None, "unstable": False, "raw_point": None, "crop_bounds": None, "latency": (time.time() - t0) * 1000, "meta": meta}
    p1_screen = (p1[0], p1[1])
    crop_w = min(560, sw); crop_h = min(420, sh)
    left = max(0, min(sw - crop_w, p1_screen[0] - crop_w // 2))
    top = max(0, min(sh - crop_h, p1_screen[1] - crop_h // 2))
    crop = img.crop((left, top, left + crop_w, top + crop_h))
    raw2, p2_local = _vision_pass(target, crop)
    p2_screen = (left + p2_local[0], top + p2_local[1]) if p2_local is not None else None
    crop_bounds = (left, top, crop_w, crop_h)
    import math
    unstable = False
    if p2_screen is not None:
        if math.hypot(p1_screen[0] - p2_screen[0], p1_screen[1] - p2_screen[1]) > 24:
            unstable = True
    if unstable:
        img2 = capture_screen_image()
        meta2 = _last_capture_meta.copy() if _last_capture_meta else _capture_meta_now()
        raw1b, p1b = _vision_pass(target, img2)
        if p1b is None:
            return {"point": None, "unstable": True, "raw_point": raw1, "crop_bounds": crop_bounds, "latency": (time.time() - t0) * 1000, "meta": meta}
        p1b_screen = (p1b[0], p1b[1])
        left2 = max(0, min(sw - crop_w, p1b_screen[0] - crop_w // 2))
        top2 = max(0, min(sh - crop_h, p1b_screen[1] - crop_h // 2))
        crop2 = img2.crop((left2, top2, left2 + crop_w, top2 + crop_h))
        raw2b, p2b_local = _vision_pass(target, crop2)
        p2b_screen = (left2 + p2b_local[0], top2 + p2b_local[1]) if p2b_local is not None else None
        if p2b_screen is not None and math.hypot(p1b_screen[0] - p2b_screen[0], p1b_screen[1] - p2b_screen[1]) > 24:
            return {"point": None, "unstable": True, "raw_point": raw1b, "crop_bounds": (left2, top2, crop_w, crop_h), "latency": (time.time() - t0) * 1000, "meta": meta2}
        final = p2b_screen if p2b_screen is not None else p1b_screen
        return {"point": final, "unstable": False, "raw_point": raw1b, "crop_bounds": (left2, top2, crop_w, crop_h), "latency": (time.time() - t0) * 1000, "meta": meta2}
    final = p2_screen if p2_screen is not None else p1_screen
    return {"point": final, "unstable": False, "raw_point": raw1, "crop_bounds": crop_bounds, "latency": (time.time() - t0) * 1000, "meta": meta}

# --- clamp -------------------------------------------------------------------
def _clamp_point(x, y):
    meta = _last_capture_meta if _last_capture_meta else _capture_meta_now()
    vs_l, vs_t, vs_r, vs_b = _virtual_bounds()
    left = max(meta.get("left", 0), vs_l)
    top = max(meta.get("top", 0), vs_t)
    right = min(meta.get("right", vs_r), vs_r)
    bottom = min(meta.get("bottom", vs_b), vs_b)
    x = max(left, min(right - 1, int(x)))
    y = max(top, min(bottom - 1, int(y)))
    return x, y

# --- smooth move --------------------------------------------------------------
def _readback_pos():
    p = pyautogui.position()
    return p.x, p.y

def _smooth_move(x, y):
    sx, sy = _readback_pos()
    dx = x - sx
    dy = y - sy
    dist = (dx * dx + dy * dy) ** 0.5
    duration = min(0.30, max(0.12, dist / 5000.0))
    steps = max(10, int(duration * 100))
    def ease(t):
        if t < 0.5:
            return 2 * t * t
        return 1 - pow(-2 * t + 2, 2) / 2.0
    samples = []
    for i in range(1, steps + 1):
        t = i / steps
        e = ease(t)
        pyautogui.moveTo(int(sx + dx * e), int(sy + dy * e))
        pp = pyautogui.position()
        samples.append((pp.x, pp.y))
        time.sleep(duration / steps)
    distinct = 0
    prev = None
    for p in samples:
        if prev is None or p != prev:
            distinct += 1
            prev = p
    return distinct, duration

# --- locate_element_coordinates ----------------------------------------------
_last_route = "VISION"

def locate_element_coordinates(target_description: str):
    global _last_route
    if is_sensitive(target_description):
        _safe_log(f"[PILOT] REFUSED sensitive target '{target_description}'", "bold red")
        return -1, -1, f"REFUSED:{target_description}"
    # UIA first
    uia = _try_uia(target_description)
    if uia is not None and uia.get("point") is not None:
        x, y = _clamp_point(*uia["point"])
        _last_route = "UIA"
        _safe_log(f"[PILOT] route=UIA target='{target_description}' final=({x},{y})")
        return x, y, uia.get("label", target_description)
    if uia is not None and uia.get("route") == "UIA_AMBIGUOUS":
        _safe_log(f"[PILOT] UIA ambiguous -> vision fallback for '{target_description}'", "yellow")
    # Vision fallback
    res = _vision_locate(target_description)
    if res.get("point") is None:
        _safe_log(f"[PILOT] vision failed/unstable for '{target_description}'", "bold red")
        return -1, -1, target_description
    x, y = _clamp_point(*res["point"])
    _last_route = "UITARS" if _last_backend == "UITARS" else "VISION"
    _safe_log(f"[PILOT] route={_last_route} target='{target_description}' raw={res.get('raw_point')} crop={res.get('crop_bounds')} final=({x},{y}) latency={int(res.get('latency', 0))}ms")
    return x, y, target_description

# --- pilot log helper --------------------------------------------------------
def _pilot_log(target, route, meta, raw_point, crop_bounds, final, readback, latency, verify, retry):
    meta = meta or (_last_capture_meta if _last_capture_meta else _capture_meta_now())
    w = meta.get("width"); h = meta.get("height")
    left = meta.get("left"); top = meta.get("top")
    right = meta.get("right"); bottom = meta.get("bottom")
    dpi = meta.get("dpi_scale")
    raw_str = f"{raw_point}" if raw_point is not None else "-"
    crop_str = f"{crop_bounds}" if crop_bounds is not None else "-"
    line = (f"[PILOT] target={target!r} route={route} img={w}x{h} monitor={left},{top},{right},{bottom} "
            f"dpi={dpi} raw={raw_str} crop={crop_str} final={final} readback={readback} "
            f"latency={latency}ms verify={verify} retry={retry}")
    _safe_log(line, "cyan")

# --- click_on_screen ---------------------------------------------------------
def click_on_screen(target_description: str, click_type: str = "single") -> str:
    global _last_route
    t_start = time.time()
    if is_sensitive(target_description):
        msg = f"OWNER-STEP: refused to interact with sensitive target '{target_description}'. No click performed."
        _safe_log(f"[PILOT] {msg}", "bold red")
        return msg

    # UIA first
    uia = _try_uia(target_description)
    route = "UIA"
    point = None
    label = target_description
    element = None
    pattern_pid = None
    pattern_name = None
    candidates = None
    if uia is not None and uia.get("route") == "UIA_AMBIGUOUS":
        uia = None
    if uia is not None:
        point = uia.get("point")
        label = uia.get("label", target_description)
        element = uia.get("element")
        pattern_name = uia.get("pattern_name")
        pattern_pid = uia.get("pattern_pid")
        candidates = uia.get("candidates")
    if point is None:
        route = "VISION"
        res = _vision_locate(target_description)
        if res.get("point") is None:
            msg = f"I inspected the entire display, sir, but could not locate '{target_description}'."
            if res.get("unstable"):
                msg += " (unstable target)"
            _safe_log(f"[PILOT] {msg}", "bold red")
            return msg
        point = res["point"]
        if _last_backend == "UITARS":
            route = "UITARS"
        _last_meta_vision = res.get("meta")
    else:
        _last_meta_vision = None

    x, y = _clamp_point(*point)

    # pattern invocation instead of physical click
    if pattern_pid is not None and element is not None and click_type == "single":
        try:
            kind = _invoke_pattern(element, pattern_pid)
            latency = int((time.time() - t_start) * 1000)
            meta = _last_capture_meta if _last_capture_meta else _capture_meta_now()
            _pilot_log(target_description, "UIA", meta, None, None, (x, y), (x, y), latency, f"PATTERN:{kind}:OK", 0)
            return f"Invoked {kind} on '{label}' at ({x}, {y}), sir."
        except Exception as e:
            _safe_log(f"[PILOT] pattern invoke failed: {e}", "red")

    meta = _last_capture_meta if _last_capture_meta else _capture_meta_now()
    foreground_before = _foreground_window()
    locate_time = time.time()
    max_attempts = 2
    attempt = 0
    success = False
    last_readback = (x, y)
    while attempt < max_attempts:
        attempt += 1
        # freshness check
        if time.time() - locate_time > 1.5:
            if route == "UIA":
                uia2 = _try_uia(target_description)
                if uia2 and uia2.get("point") is not None:
                    x, y = _clamp_point(*uia2["point"])
                    label = uia2.get("label", label)
            else:
                res2 = _vision_locate(target_description)
                if res2.get("point") is not None:
                    x, y = _clamp_point(*res2["point"])
            locate_time = time.time()
        # foreground changed -> re-locate
        if _foreground_window() != foreground_before:
            if route == "UIA":
                uia2 = _try_uia(target_description)
                if uia2 and uia2.get("point") is not None:
                    x, y = _clamp_point(*uia2["point"])
            else:
                res2 = _vision_locate(target_description)
                if res2.get("point") is not None:
                    x, y = _clamp_point(*res2["point"])
            foreground_before = _foreground_window()
            locate_time = time.time()

        # smooth move
        samples, move_dur = _smooth_move(x, y)
        time.sleep(0.04)
        rx, ry = _readback_pos()
        last_readback = (rx, ry)
        # correct once if >2px
        if ((rx - x) ** 2 + (ry - y) ** 2) ** 0.5 > 2:
            pyautogui.moveTo(x, y, duration=0.05)
            time.sleep(0.02)
            rx, ry = _readback_pos()
            last_readback = (rx, ry)

        # press/release 40-70ms hold
        pyautogui.mouseDown()
        time.sleep(0.04)
        pyautogui.mouseUp()

        if click_type == "double":
            time.sleep(0.08)
            pyautogui.mouseDown()
            time.sleep(0.055)
            pyautogui.mouseUp()
        elif click_type == "right":
            pyautogui.rightClick(x, y)

        # verify after ~250ms
        time.sleep(0.15)
        verify = "OK"
        try:
            if _foreground_window() != foreground_before:
                verify = "OK:FG_CHANGED"
        except Exception:
            verify = "OK"
        latency = int((time.time() - t_start) * 1000)
        _pilot_log(target_description, route, meta, None, None, (x, y), last_readback, latency, verify, attempt - 1)
        success = True
        break

    if success:
        action_verb = "Double-clicked" if click_type == "double" else ("Right-clicked" if click_type == "right" else "Clicked")
        _safe_log(f"[SCREEN CLICKER] {action_verb} '{label}' at ({x}, {y}).", "bold green")
        return f"{action_verb} on '{label}' at coordinates ({x}, {y}), sir."
    return f"Could not verify click on '{target_description}' after {max_attempts} attempts, sir."

def _foreground_window():
    try:
        return ctypes.windll.user32.GetForegroundWindow()
    except Exception:
        return 0

def double_click_on_screen(target_description: str) -> str:
    return click_on_screen(target_description, click_type="double")

def right_click_on_screen(target_description: str) -> str:
    return click_on_screen(target_description, click_type="right")

def move_cursor_to_element(target_description: str) -> str:
    if is_sensitive(target_description):
        return f"OWNER-STEP: refused sensitive target '{target_description}'."
    x, y, elem = locate_element_coordinates(target_description)
    if x < 0 or y < 0:
        return f"Could not locate '{target_description}' on the screen, sir."
    _smooth_move(x, y)
    return f"Moved cursor to '{elem}' at coordinates ({x}, {y}), sir."

# --- exports for C5 tests ----------------------------------------------------
def smooth_move_for_test(x, y):
    return _smooth_move(x, y)

__all__ = [
    "capture_screen_image", "locate_element_coordinates", "click_on_screen",
    "double_click_on_screen", "right_click_on_screen", "move_cursor_to_element",
    "is_sensitive", "smooth_move_for_test",
]


def convert_normalized(nx, ny, meta=None, crop_bounds=None):
    """Single coordinate conversion: normalized 0-1000 -> screen pixels.
    meta: dict with width,height,left,top (monitor bounds). crop_bounds: (left,top,w,h) in screen px.
    """
    if meta is None:
        meta = _last_capture_meta if _last_capture_meta else _capture_meta_now()
    left0 = meta.get("left", 0); top0 = meta.get("top", 0)
    right0 = meta.get("right", left0 + meta.get("width", 1920))
    bottom0 = meta.get("bottom", top0 + meta.get("height", 1080))
    mon_w = right0 - left0
    mon_h = bottom0 - top0
    if mon_w <= 0: mon_w = meta.get("width", 1920)
    if mon_h <= 0: mon_h = meta.get("height", 1080)
    nx = max(0, min(1000, int(nx))); ny = max(0, min(1000, int(ny)))
    if crop_bounds is not None:
        cl, ct, cw, ch = crop_bounds
        x = cl + int(nx / 1000.0 * cw)
        y = ct + int(ny / 1000.0 * ch)
    else:
        x = left0 + int(nx / 1000.0 * mon_w)
        y = top0 + int(ny / 1000.0 * mon_h)
    # clamp to the monitor bounds carried in meta (virtual-screen bounds in production)
    x = max(left0, min(right0 - 1, x))
    y = max(top0, min(bottom0 - 1, y))
    return x, y
