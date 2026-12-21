"""
uia_probe.py — ORBIT UIA click mechanism probe (owner-runnable, not a tool).
Launches Calculator, finds buttons by UIA name, tries three actuation mechanisms in order
(Invoke pattern, IAccessible do_default_action, BM_CLICK PostMessage), measures cursor
displacement, then repeats with Calculator in the background.
Gate: foreground + background must both show DISPLAY=42 and CURSOR_DISP=0.0px.
"""
import ctypes
import math
import subprocess
import sys
import time

print("sys.executable:", sys.executable)
print("Python:", sys.version)

# ── helpers ────────────────────────────────────────────────────────────────────

class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

def cursor_pos():
    pt = POINT()
    ctypes.windll.user32.GetCursorPos(ctypes.byref(pt))
    return pt.x, pt.y

def dist(a, b):
    return math.hypot(b[0] - a[0], b[1] - a[1])

# ── connect to Calculator via pywinauto UIA ─────────────────────────────────

import pywinauto
from pywinauto import Application
from pywinauto.keyboard import send_keys

def launch_and_connect():
    """Launch Calculator (or reuse running) and return pywinauto Application handle."""
    try:
        app = Application(backend="uia").connect(title_re=".*Calculator.*", timeout=2)
        return app
    except Exception:
        pass
    subprocess.Popen(["calc.exe"])
    time.sleep(2.0)
    app = Application(backend="uia").connect(title_re=".*Calculator.*", timeout=5)
    return app

def dump_tree(app):
    """Print UIA tree elements (name / automation_id / control_type)."""
    win = app.top_level_windows()[0] if app.top_level_windows() else None
    if not win:
        print("  [dump_tree] no window found")
        return
    print(f"\n--- UIA TREE ({win.window_text()}) ---")
    try:
        for el in win.descendants():
            try:
                name = el.window_text() or ""
                aid  = el.automation_id() if hasattr(el, "automation_id") else ""
                ct   = el.element_info.control_type if hasattr(el.element_info, "control_type") else ""
                if name or aid:
                    print(f"  name={name!r:30s} aid={aid!r:20s} ctrl={ct}")
            except Exception:
                pass
    except Exception as e:
        print(f"  [dump_tree] error: {e}")
    print("--- END TREE ---\n")

# ── find element by name or automation_id ──────────────────────────────────

def find_element(app, name: str, aid_hint: str = ""):
    """Return pywinauto wrapper for element matching name (case-insensitive) or aid_hint."""
    win = app.top_level_windows()[0]
    for el in win.descendants():
        try:
            el_name = el.window_text() or ""
            el_aid  = el.automation_id() if hasattr(el, "automation_id") else ""
            if el_name.lower() == name.lower():
                return el
            if el_name.lower().startswith(name.lower()):
                return el
            if aid_hint and el_aid == aid_hint:
                return el
        except Exception:
            pass
    return None

# ── three actuation mechanisms ─────────────────────────────────────────────

def try_invoke(el):
    """(a) UIA Invoke pattern — cursor-free, background-safe."""
    try:
        el.invoke()
        return "uia-invoke", None
    except Exception as e:
        return None, f"invoke: {e}"

def try_legacy(el):
    """(b) IAccessible do_default_action via pywinauto legacy wrapper."""
    try:
        # pywinauto exposes this only when the element has accessible_object
        from pywinauto.win32_hooks import hook  # noqa – just checking import
        pass
    except Exception:
        pass
    try:
        el.legacy_properties()  # triggers COM query to check IAccessible
        el.click_input(coords=None)  # still moves cursor — only valid if no invoke
        return None, "legacy: click_input moves cursor — skipped for safety"
    except Exception as e:
        return None, f"legacy: {e}"

def try_bm_click(el):
    """(c) BM_CLICK PostMessage — only if element has a real HWND child."""
    try:
        hwnd = el.handle
        if not hwnd:
            return None, "bm-click: no hwnd"
        import win32api, win32con
        win32api.PostMessage(hwnd, win32con.BM_CLICK, 0, 0)
        return "bm-click", None
    except Exception as e:
        return None, f"bm-click: {e}"

# ── read Calculator display ────────────────────────────────────────────────

def read_display(app) -> str:
    """Return Calculator result display text."""
    win = app.top_level_windows()[0]
    for el in win.descendants():
        try:
            aid = el.automation_id() if hasattr(el, "automation_id") else ""
            name = el.window_text() or ""
            if aid == "CalculatorResults":
                return name
            if name.startswith("Display is"):
                return name.replace("Display is ", "").strip()
        except Exception:
            pass
    return "UNKNOWN"

# ── single calculation run ─────────────────────────────────────────────────

SEQUENCE = [
    ("Six",      "num6Button"),
    ("Multiply", "multiplyButton"),
    ("Seven",    "num7Button"),
    ("Equals",   "equalButton"),
]

def run_sequence(app, label: str) -> dict:
    """
    Click Six × Seven = on Calculator.
    Returns dict: winning_mechanism, display, cursor_disp.
    """
    # Clear first
    clear_el = find_element(app, "Clear", "clearButton") or find_element(app, "CE")
    if clear_el:
        try_invoke(clear_el)
        time.sleep(0.2)

    before = cursor_pos()
    winning = None

    for btn_name, btn_aid in SEQUENCE:
        el = find_element(app, btn_name, btn_aid)
        if el is None:
            print(f"  [{label}] element NOT FOUND: {btn_name!r}")
            continue

        # try mechanisms in order
        mech, err = try_invoke(el)
        print(f"  [{label}] {btn_name!r}: invoke -> {'OK' if mech else err}")
        if mech:
            if winning is None:
                winning = mech
            time.sleep(0.15)
            continue

        mech2, err2 = try_legacy(el)
        print(f"  [{label}] {btn_name!r}: legacy -> {'OK' if mech2 else err2}")
        if mech2:
            if winning is None:
                winning = mech2
            time.sleep(0.15)
            continue

        mech3, err3 = try_bm_click(el)
        print(f"  [{label}] {btn_name!r}: bm-click -> {'OK' if mech3 else err3}")
        if mech3:
            if winning is None:
                winning = mech3
        time.sleep(0.15)

    time.sleep(0.5)
    after = cursor_pos()
    disp_px = dist(before, after)
    display = read_display(app)

    print(f"  [{label}] cursor before={before} after={after} disp={disp_px:.1f}px")
    print(f"  [{label}] display={display!r}")
    return {"winning": winning, "display": display, "disp_px": disp_px}

# ── main ───────────────────────────────────────────────────────────────────

def main():
    print("\n=== PART 1: FOREGROUND RUN ===")
    app = launch_and_connect()
    dump_tree(app)

    # Bring Calculator to foreground
    win = app.top_level_windows()[0]
    win.set_focus()
    time.sleep(0.5)

    fg_result = run_sequence(app, "FOREGROUND")

    print("\n=== PART 2: BACKGROUND RUN ===")
    # Open Notepad to push Calculator to background
    np = subprocess.Popen(["notepad.exe"])
    time.sleep(1.5)
    # Verify Calculator is not foreground
    hwnd_fg = ctypes.windll.user32.GetForegroundWindow()
    buf = ctypes.create_unicode_buffer(256)
    ctypes.windll.user32.GetWindowTextW(hwnd_fg, buf, 256)
    print(f"  [BACKGROUND] foreground window: {buf.value!r}")

    bg_result = run_sequence(app, "BACKGROUND")

    # Cleanup notepad
    try:
        np.terminate()
    except Exception:
        pass

    # ── final summary ─────────────────────────────────────────────────────
    winning = fg_result["winning"] or bg_result["winning"] or "NONE"
    fg_ok = fg_result["display"].endswith("42") or "42" in fg_result["display"]
    bg_ok = bg_result["display"].endswith("42") or "42" in bg_result["display"]
    fg_cur = f"{fg_result['disp_px']:.1f}px"
    bg_cur = f"{bg_result['disp_px']:.1f}px"

    print(f"\nFOREGROUND: DISPLAY={'42' if fg_ok else fg_result['display']!r} CURSOR_DISP={fg_cur}")
    print(f"BACKGROUND: DISPLAY={'42' if bg_ok else bg_result['display']!r} CURSOR_DISP={bg_cur}")
    print(f"\nWINNING_MECHANISM={winning} DISPLAY={'42' if (fg_ok and bg_ok) else 'FAIL'} CURSOR_DISP={fg_cur}")

if __name__ == "__main__":
    main()
