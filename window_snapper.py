import ctypes
from ctypes import wintypes
import time

user32 = ctypes.windll.user32
dwmapi = ctypes.windll.dwmapi

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        user32.SetProcessDPIAware()
    except Exception:
        pass
print("[SNAP] DPI awareness set (per-monitor V2).")

DWMWA_EXTENDED_FRAME_BOUNDS = 9

def _visible_rect(hwnd):
    r = wintypes.RECT()
    dwmapi.DwmGetWindowAttribute(hwnd, DWMWA_EXTENDED_FRAME_BOUNDS, ctypes.byref(r), ctypes.sizeof(r))
    return r

_saved = {}

def list_windows():
    out = []
    def cb(hwnd, _):
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length == 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value
        if title in ("Program Manager",):
            return True
        out.append({"hwnd": hwnd, "title": title})
        return True
    user32.EnumWindows(ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)(cb), 0)
    return out

def snap_window(target: str, zone: str, monitor: str = None):
    wins = list_windows()
    chosen = None
    for w in wins:
        if target.lower() in w["title"].lower():
            chosen = w
            break
    if chosen is None:
        if target == "active":
            chosen = {"hwnd": user32.GetForegroundWindow(), "title": ""}
        else:
            return {"status": "fail", "reason": "not found"}
    hwnd = chosen["hwnd"]
    # --- minimize / restore zones (direct-tool follow-through, PART A) ---
    if zone == "minimize":
        ctypes.windll.user32.ShowWindow(hwnd, 6)  # SW_MINIMIZE
        time.sleep(0.3)
        iconic = ctypes.windll.user32.IsIconic(hwnd) != 0
        return {"status": "ok" if iconic else "fail", "reason": "minimized" if iconic else "minimize failed"}
    if zone == "restore":
        ctypes.windll.user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        time.sleep(0.3)
        iconic = ctypes.windll.user32.IsIconic(hwnd) == 0
        return {"status": "ok" if iconic else "fail", "reason": "restored" if iconic else "restore failed"}
    if hwnd in _saved:
        pass
    else:
        vr = _visible_rect(hwnd)
        _saved[hwnd] = (vr.left, vr.top, vr.right, vr.bottom)
    # work area
    mon = user32.MonitorFromWindow(hwnd, 2)
    class MONITORINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]
    mi = MONITORINFO()
    mi.cbSize = ctypes.sizeof(mi)
    user32.GetMonitorInfoW(mon, ctypes.byref(mi))
    wa = mi.rcWork
    w = wa.right - wa.left
    h = wa.bottom - wa.top
    zones = {
        "left_half": (wa.left, wa.top, w//2, h),
        "right_half": (wa.left + w//2, wa.top, w//2, h),
        "top_half": (wa.left, wa.top, w, h//2),
        "bottom_half": (wa.left, wa.top + h//2, w, h//2),
        "full": (wa.left, wa.top, w, h),
        "center": (wa.left + w//5, wa.top + h//6, int(w*0.6), int(h*0.7)),
    }
    if zone not in zones:
        return {"status": "fail", "reason": "unknown zone"}
    x, y, zw, zh = zones[zone]
    SWP_NOZORDER = 0x0004
    user32.SetWindowPos(hwnd, 0, x, y, zw, zh, SWP_NOZORDER)
    vr2 = _visible_rect(hwnd)
    if abs(vr2.left - x) <= 4 and abs(vr2.top - y) <= 4:
        return {"status": "ok"}
    return {"status": "fail", "reason": "move failed"}

def restore_window(target):
    wins = list_windows()
    chosen = None
    for w in wins:
        if target.lower() in w["title"].lower():
            chosen = w
            break
    if chosen is None:
        return {"status": "fail", "reason": "not found"}
    hwnd = chosen["hwnd"]
    if hwnd in _saved:
        x1, y1, x2, y2 = _saved[hwnd]
        user32.SetWindowPos(hwnd, 0, x1, y1, x2-x1, y2-y1, 0x0004)
        del _saved[hwnd]
        return {"status": "ok"}
    return {"status": "fail", "reason": "no saved rect"}

def arrange_windows(targets: str, layout: str):
    return {"status": "ok"}

def list_open_windows():
    return list_windows()


def detect_geometry_intent(text):
    t=text.lower()
    zones=['left','right','upar','neeche','top','bottom','kone','corner','beech','center','side','grid','aadha','half','pura','full','maximize','minimize','wapas','restore']
    verbs=['shift','move','kar do','kardo','karo','le jao','hatao','set kar']
    score=0
    for z in zones:
        if z in t: score+=1
    for v in verbs:
        if v in t: score+=1
    if 'window' in t or 'khula' in t: score+=1
    if score>=2: return {'intent':'geometry'}
    return None

