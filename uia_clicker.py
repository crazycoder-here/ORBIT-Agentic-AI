"""
uia_clicker.py — ORBIT UIA background click pipeline.
Proven recipe: Desktop(backend="uia") + descendants(control_type="Button") + el.invoke().
No physical cursor movement anywhere in this module. No SendInput. No pyautogui.
"""
import time
from typing import Any, Dict, List, Optional

from pywinauto import Desktop


def _get_windows(title_substr: str) -> list:
    """
    Return list of top-level UIA windows whose title contains title_substr (case-insensitive).
    Uses Desktop(backend="uia").windows() — the proven recipe; never raises ElementAmbiguousError.
    """
    query = (title_substr or "").strip().lower()
    try:
        all_wins = Desktop(backend="uia").windows()
    except Exception:
        return []
    return [w for w in all_wins
            if query in (w.window_text() or "").lower()
            and w.is_visible()
            and w.is_enabled()]


def find_window(title_substr: str) -> Optional[Any]:
    """Return the first visible+enabled window matching title_substr, or None."""
    wins = _get_windows(title_substr)
    return wins[0] if wins else None


def window_snapshot(title_substr: str) -> List[Dict[str, Any]]:
    """
    Return a flat list of UIA elements for the named window.
    Each dict: {name, automation_id, control_type, rect}
    """
    wins = _get_windows(title_substr)
    if not wins:
        return []
    result = []
    try:
        for el in wins[0].descendants():
            try:
                name = el.window_text() or ""
                aid  = el.automation_id() if hasattr(el, "automation_id") else ""
                ct   = str(el.element_info.control_type) if hasattr(el.element_info, "control_type") else ""
                rect = el.rectangle()
                result.append({
                    "name":          name,
                    "automation_id": aid,
                    "control_type":  ct,
                    "rect":          {"left": rect.left, "top": rect.top,
                                      "right": rect.right, "bottom": rect.bottom},
                })
            except Exception:
                pass
    except Exception:
        pass
    return result


def _find_element(win: Any, element_name: str, automation_id: Optional[str]) -> Optional[Any]:
    """
    Proven recipe: search Button descendants first (exact name, then case-insensitive),
    then all descendants, then fall back to automation_id.
    """
    name_exact  = (element_name or "").strip()
    name_lower  = name_exact.lower()

    # Pass 1: Buttons only — exact name
    try:
        for el in win.descendants(control_type="Button"):
            try:
                if (el.window_text() or "").strip() == name_exact:
                    return el
            except Exception:
                pass
    except Exception:
        pass

    # Pass 2: Buttons only — case-insensitive
    try:
        for el in win.descendants(control_type="Button"):
            try:
                if (el.window_text() or "").strip().lower() == name_lower:
                    return el
            except Exception:
                pass
    except Exception:
        pass

    # Pass 3: all descendants — case-insensitive name
    try:
        for el in win.descendants():
            try:
                if (el.window_text() or "").strip().lower() == name_lower:
                    return el
            except Exception:
                pass
    except Exception:
        pass

    # Pass 4: automation_id fallback across all descendants
    if automation_id:
        try:
            for el in win.descendants():
                try:
                    el_aid = el.automation_id() if hasattr(el, "automation_id") else ""
                    if el_aid == automation_id:
                        return el
                except Exception:
                    pass
        except Exception:
            pass

    return None


def _try_invoke(el) -> tuple:
    """UIA Invoke pattern. Returns (method_str, err_repr) — cursor-free."""
    try:
        el.invoke()
        return "uia-invoke", None
    except Exception as e:
        return None, repr(e)


def _try_legacy(el) -> tuple:
    """
    IAccessible LegacyIAccessible DoDefaultAction via comtypes UIA pattern.
    Returns (method_str, err_repr). Never calls click_input.
    """
    try:
        iface = el.element_info.element          # UIAutomationElement COM object
        # UIA pattern id 10018 = LegacyIAccessiblePattern
        pat = iface.GetCurrentPattern(10018)
        if pat is not None:
            pat.DoDefaultAction()
            return "uia-legacy", None
        return None, "LegacyIAccessible pattern not supported"
    except Exception as e:
        return None, repr(e)


def _try_bm_click(el) -> tuple:
    """
    BM_CLICK PostMessage — only when element has a real child HWND.
    Returns (method_str, err_repr). No cursor movement.
    """
    try:
        hwnd = el.handle
        if not hwnd:
            return None, "no hwnd"
        import win32api
        import win32con
        win32api.PostMessage(hwnd, win32con.BM_CLICK, 0, 0)
        return "bm-click", None
    except Exception as e:
        return None, repr(e)


def click_element(
    window_title: str,
    element_name: str,
    automation_id: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Find element in window UIA tree, actuate via Invoke -> legacy -> BM_CLICK.
    Returns {ok, method, ms, error}. Never raises, never moves cursor.
    error contains repr of last exception when ok=False.
    """
    t0 = time.perf_counter()

    wins = _get_windows(window_title)
    if not wins:
        ms = int((time.perf_counter() - t0) * 1000)
        return {"ok": False, "method": None, "ms": ms,
                "error": f"window not found: {window_title!r}"}

    win = wins[0]
    el = _find_element(win, element_name, automation_id)
    if el is None:
        ms = int((time.perf_counter() - t0) * 1000)
        return {"ok": False, "method": None, "ms": ms,
                "error": f"element not found: {element_name!r} in {window_title!r}"}

    # (a) Invoke pattern
    mech, err = _try_invoke(el)
    if mech:
        ms = int((time.perf_counter() - t0) * 1000)
        return {"ok": True, "method": mech, "ms": ms, "error": None}
    last_err = err

    # (b) IAccessible legacy
    mech, err = _try_legacy(el)
    if mech:
        ms = int((time.perf_counter() - t0) * 1000)
        return {"ok": True, "method": mech, "ms": ms, "error": None}
    last_err = err

    # (c) BM_CLICK PostMessage
    mech, err = _try_bm_click(el)
    if mech:
        ms = int((time.perf_counter() - t0) * 1000)
        return {"ok": True, "method": mech, "ms": ms, "error": None}
    last_err = err

    ms = int((time.perf_counter() - t0) * 1000)
    return {"ok": False, "method": None, "ms": ms, "error": last_err}
