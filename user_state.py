"""
user_state.py
User-state detection for ORBIT visibility & Do-Not-Disturb policy.
Detects: MEDIA (media actually playing), ACTIVE (user at desktop), IDLE (no input 5+ min).
Defaults to BACKGROUND (safer) if detection is unreliable and logs it.

Checked by ORBIT before any front-bringing action and before speaking non-urgent reports.
"""
import time
import ctypes
from ctypes import wintypes
from core.paths import BUILD_LOG_PATH



def _log_build_step(step: str):
    timestamp = time.strftime("%Y-%m-%d %H:%M:%S")
    entry = f"\n### {timestamp}\n- {step}\n"
    try:
        BUILD_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with open(BUILD_LOG_PATH, "a", encoding="utf-8") as f:
            f.write(entry)
    except Exception:
        pass


# Windows API for idle time
user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

class LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]


def get_idle_seconds() -> float:
    """Return seconds since last user input (mouse/keyboard)."""
    try:
        lii = LASTINPUTINFO()
        lii.cbSize = ctypes.sizeof(LASTINPUTINFO)
        if user32.GetLastInputInfo(ctypes.byref(lii)):
            tick_now = kernel32.GetTickCount()
            diff = tick_now - lii.dwTime
            if diff < 0:
                diff = 0
            return diff / 1000.0
    except Exception:
        pass
    return -1.0  # unreliable


def _foreground_fullscreen() -> bool:
    """Return True if the foreground window covers the whole screen."""
    try:
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return False
        rect = wintypes.RECT()
        if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            return False
        width = rect.right - rect.left
        height = rect.bottom - rect.top
        screen_w = user32.GetSystemMetrics(0)
        screen_h = user32.GetSystemMetrics(1)
        return width >= screen_w and height >= screen_h
    except Exception:
        return False


MEDIA_PROCESS_NAMES = {
    "vlc.exe", "vlc", "mpv.exe", "mpv", "potplayer.exe", "potplayermini64.exe",
    "spotify.exe", "spotify", "winamp.exe", "wmplayer.exe", "iTunes.exe",
    "mpc-hc.exe", "mpc-hc64.exe", "kodi.exe",
}
BROWSER_PROCESS_NAMES = {
    "chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe",
    "iexplore.exe",
}


def _media_process_running() -> bool:
    """Heuristic: a known media player process is running."""
    try:
        import psutil
        for proc in psutil.process_iter(["name"]):
            try:
                name = (proc.info.get("name") or "").lower()
                if name in MEDIA_PROCESS_NAMES:
                    return True
            except Exception:
                continue
    except Exception:
        pass
    return False


def _active_audio_playing() -> bool:
    """Return True if any audio session is currently in the active (playing) state."""
    try:
        from pycaw.pycaw import AudioUtilities
        for sess in AudioUtilities.GetAllSessions():
            try:
                if sess.State == 1:
                    return True
            except Exception:
                continue
    except Exception:
        pass
    return False


def _media_audio_session_active():
    """Return (True, process_name) if a media/browser process has an active audio session."""
    names = MEDIA_PROCESS_NAMES | BROWSER_PROCESS_NAMES
    try:
        from pycaw.pycaw import AudioUtilities
        for sess in AudioUtilities.GetAllSessions():
            try:
                if sess.State != 1:
                    continue
                proc = sess.Process
                name = (proc.name() if proc else "").lower()
                if name in names:
                    return True, name
            except Exception:
                continue
    except Exception:
        pass
    return False, ""


def detect_user_state() -> dict:
    """
    Detect current user state.
    Returns dict: {"state": "MEDIA"|"ACTIVE"|"IDLE", "reliable": bool, "idle_seconds": float, "notes": str}
    """
    idle = get_idle_seconds()
    reliable = idle >= 0
    fullscreen = _foreground_fullscreen()
    media_proc = _media_process_running()
    media_audio, media_audio_name = _media_audio_session_active()
    active_audio = _active_audio_playing()

    notes = []
    if not reliable:
        notes.append("idle detection unavailable")
    if fullscreen:
        notes.append("foreground fullscreen")
    if media_proc:
        notes.append("media process running")
    if media_audio:
        notes.append(f"active media audio: {media_audio_name}")
    if active_audio:
        notes.append("active audio session")

    # MEDIA MODE: media actually playing. An app merely open does NOT count.
    if media_audio or (fullscreen and active_audio):
        state = "MEDIA"
    elif idle >= 300:
        state = "IDLE"
    else:
        state = "ACTIVE"

    return {
        "state": state,
        "reliable": reliable,
        "idle_seconds": idle,
        "fullscreen": fullscreen,
        "media_process": media_proc,
        "media_audio": media_audio,
        "active_audio": active_audio,
        "notes": "; ".join(notes) if notes else "ok",
    }


def should_bring_to_front() -> bool:
    """ORBIT checks this before any front-bringing action."""
    st = detect_user_state()
    if st["state"] == "MEDIA":
        _log_build_step(f"Visibility: MEDIA mode - keeping work in background ({st['notes']})")
        return False
    if not st["reliable"]:
        _log_build_step(f"Visibility: detection unreliable ({st['notes']}); defaulting to background")
        return False
    return True  # ACTIVE or IDLE: front allowed


def should_speak_non_urgent() -> bool:
    """ORBIT checks this before speaking non-urgent reports."""
    st = detect_user_state()
    if st["state"] == "MEDIA":
        _log_build_step(f"Visibility: MEDIA mode - deferring non-urgent speech ({st['notes']})")
        return False
    return True


# --- Self-test: log detected state every 10s for 1 minute ---
def selftest(duration_seconds: int = 60, interval_seconds: int = 10) -> list:
    """Run a self-test logging detected state; returns list of states."""
    results = []
    end = time.time() + duration_seconds
    _log_build_step(f"user_state self-test started ({duration_seconds}s, {interval_seconds}s interval)")
    while time.time() < end:
        st = detect_user_state()
        results.append(st)
        _log_build_step(f"SELFTEST: state={st['state']} reliable={st['reliable']} idle={st['idle_seconds']:.1f}s notes={st['notes']}")
        time.sleep(interval_seconds)
    _log_build_step("user_state self-test completed")
    return results


if __name__ == "__main__":
    selftest()
