"""Foreground-app context for the notch. Windows only, ctypes only (no extra install).
Context key = exe name (+ optional site host from the Chrome bridge). No keyword guessing from window titles.
Call get_context() from a 1-second QTimer: it costs microseconds and is far less fragile than WinEvent hooks."""
import os

if os.name == "nt":
    import ctypes
    from ctypes import wintypes

    _u, _k = ctypes.windll.user32, ctypes.windll.kernel32

    class _LASTINPUT(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]

    # 64-bit Windows: without these, handles get truncated to 32 bits and calls fail randomly
    _u.GetForegroundWindow.restype = wintypes.HWND
    _u.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    _u.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    _u.GetLastInputInfo.argtypes = [ctypes.POINTER(_LASTINPUT)]
    _k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _k.OpenProcess.restype = wintypes.HANDLE
    _k.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                              ctypes.POINTER(wintypes.DWORD)]
    _k.CloseHandle.argtypes = [wintypes.HANDLE]
    _k.GetTickCount.restype = wintypes.DWORD


def _exe(pid):
    h = _k.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(520)
        n = wintypes.DWORD(520)
        ok = _k.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n))
        return os.path.basename(buf.value).lower() if ok else ""
    finally:
        _k.CloseHandle(h)


def _idle_seconds():
    li = _LASTINPUT(ctypes.sizeof(_LASTINPUT), 0)
    if not _u.GetLastInputInfo(ctypes.byref(li)):
        return 0
    return ((_k.GetTickCount() - li.dwTime) & 0xFFFFFFFF) / 1000


def get_context(extra="", away_after=180):
    """-> {'key', 'exe', 'title', 'idle_s', 'kind'}. kind is 'idle' (no window / away) or 'app'.
    The notch overrides kind with 'working' / 'approval' while ORBIT runs a task or waits for a yes/no.
    'title' is for local use only - never send it to an LLM."""
    empty = {"key": "", "exe": "", "title": "", "idle_s": 0, "kind": "idle"}
    if os.name != "nt":
        return empty
    hwnd = _u.GetForegroundWindow()
    if not hwnd:
        return empty
    pid = wintypes.DWORD()
    _u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    title = ctypes.create_unicode_buffer(256)
    _u.GetWindowTextW(hwnd, title, 256)
    exe, idle = _exe(pid.value), _idle_seconds()
    key = exe + ("|" + extra if extra else "")
    return {"key": key, "exe": exe, "title": title.value, "idle_s": idle,
            "kind": "idle" if (not exe or idle > away_after) else "app"}
