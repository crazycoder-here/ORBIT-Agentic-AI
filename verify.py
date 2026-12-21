import os
import time
import json
from pathlib import Path

try:
    import psutil
except Exception:
    psutil = None

try:
    import win32gui
    import win32process
except Exception:
    win32gui = None
    win32process = None


def _log(tool, ok, evidence):
    line = f"[VERIFY] {tool} -> {'PASS' if ok else 'FAIL'} {evidence}"
    print(line)
    try:
        from kilo_bridge import _log_build_step
        _log_build_step(line)
    except Exception:
        pass
    return line


def _result(tool, ok, evidence):
    _log(tool, ok, evidence)
    return {"ok": bool(ok), "verified": bool(ok), "evidence": str(evidence)}


def check_process(name):
    if not name or psutil is None:
        return False, "psutil unavailable"
    target = str(name).lower().replace(".exe", "")
    for proc in psutil.process_iter(["name"]):
        try:
            pname = (proc.info.get("name") or "").lower()
            if target in pname or pname.replace(".exe", "") == target:
                return True, f"process {pname} running (pid {proc.pid})"
        except Exception:
            continue
    return False, f"process {name} not running"


def check_window(title=None, process=None, timeout=2.0):
    deadline = time.time() + (timeout or 0)
    last = "no window found"
    while True:
        if win32gui is not None:
            matches = []
            def enum(hwnd, _):
                nonlocal last
                try:
                    if not win32gui.IsWindowVisible(hwnd):
                        return
                    t = win32gui.GetWindowText(hwnd).strip()
                    if not t:
                        return
                    pid = None
                    try:
                        _, pid = win32process.GetWindowThreadProcessId(hwnd)
                    except Exception:
                        pid = None
                    pname = ""
                    if pid is not None and psutil is not None:
                        try:
                            pname = psutil.Process(pid).name().lower()
                        except Exception:
                            pname = ""
                    if title and title.lower() in t.lower():
                        matches.append((t, pname, pid))
                    elif process and process.lower().replace(".exe", "") in pname:
                        matches.append((t, pname, pid))
                    elif (not title and not process):
                        matches.append((t, pname, pid))
                except Exception:
                    pass
            try:
                win32gui.EnumWindows(enum, None)
            except Exception:
                pass
            if matches:
                t, pname, pid = matches[0]
                return True, f"window '{t}' ({pname}, pid {pid})"
            last = f"no window matching title={title!r} process={process!r}"
        else:
            # fallback to process check
            if process:
                ok, ev = check_process(process)
                if ok:
                    return ok, ev
                last = ev
        if time.time() >= deadline:
            break
        time.sleep(0.4)
    if process:
        ok, ev = check_process(process)
        if ok:
            return ok, ev
    return False, last


def check_file(path, content=None, snippet=None):
    try:
        p = Path(path)
        if not p.exists() or not p.is_file():
            return False, f"file missing: {p}"
        size = p.stat().st_size
        if size <= 0:
            return False, f"file empty: {p} (0 bytes)"
        if content is not None:
            try:
                data = p.read_text(encoding="utf-8")
            except Exception:
                data = p.read_bytes().decode("utf-8", errors="replace")
            if data != content:
                return False, f"content mismatch: {p} ({size} bytes)"
        if snippet is not None and snippet not in (p.read_text(encoding="utf-8", errors="replace") if p.exists() else ""):
            return False, f"snippet not found: {p} ({size} bytes)"
        return True, f"file {p} exists, {size} bytes" + (" content matches" if content is not None else "")
    except Exception as e:
        return False, f"file check error: {e}"


def check_browser():
    # best-effort: any visible browser window
    if win32gui is None:
        return False, "win32gui unavailable"
    found = []
    browsers = {"chrome.exe", "msedge.exe", "brave.exe", "firefox.exe"}
    def enum(hwnd, _):
        try:
            if not win32gui.IsWindowVisible(hwnd):
                return
            t = win32gui.GetWindowText(hwnd).strip()
            if not t:
                return
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            pname = ""
            try:
                pname = psutil.Process(pid).name().lower() if psutil else ""
            except Exception:
                pname = ""
            if pname in browsers:
                found.append((t, pname))
        except Exception:
            pass
    try:
        win32gui.EnumWindows(enum, None)
    except Exception:
        pass
    if found:
        t, pname = found[0]
        return True, f"browser window '{t}' ({pname})"
    return False, "no browser window found"


def check_setting(read_fn, expected):
    try:
        val = read_fn()
        ok = (str(val).strip().lower() == str(expected).strip().lower())
        return ok, f"read-back={val!r} expected={expected!r}"
    except Exception as e:
        return False, f"read-back error: {e}"


def check_state(read_fn, expected):
    return check_setting(read_fn, expected)


def verify(tool, ok, evidence):
    return _result(tool, ok, evidence)


__all__ = [
    "check_process", "check_window", "check_file", "check_browser",
    "check_setting", "check_state", "verify", "_log",
]
