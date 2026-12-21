import os
import sys
import ctypes
import subprocess
import webbrowser
import asyncio
import psutil
import pyautogui
# Win32 GUI & Window Messaging
try:
    import win32gui
    import win32con
    import win32process
except ImportError:
    win32gui = None
# WinRT / Windows GSMTC Imports
try:
    from winsdk.windows.media.control import (
        GlobalSystemMediaTransportControlsSessionManager as MediaManager
    )
except ImportError:
    MediaManager = None
# Key Codes
VK_MEDIA_NEXT_TRACK = 0xB0
VK_MEDIA_PREV_TRACK = 0xB1
VK_MEDIA_STOP       = 0xB2
VK_MEDIA_PLAY_PAUSE = 0xB3
VK_VOLUME_MUTE      = 0xAD
VK_K                = 0x4B  # YouTube play/pause
VK_DOWN             = 0x28  # Scroll down / Next Short
VK_UP               = 0x26  # Scroll up / Prev Short
VK_LEFT             = 0x25  # Rewind 5s
VK_RIGHT            = 0x27  # Forward 5s
VK_J                = 0x4A  # Rewind 10s
VK_L                = 0x4C  # Fast forward 10s
VK_F                = 0x46  # Fullscreen
VK_T                = 0x54  # Theater mode
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP       = 0x0002
# Common process alias map for accurate Windows termination
APP_PROCESS_MAP = {
    "vs code": "code",
    "vscode": "code",
    "visual studio code": "code",
    "chrome": "chrome",
    "google chrome": "chrome",
    "edge": "msedge",
    "microsoft edge": "msedge",
    "firefox": "firefox",
    "brave": "brave",
    "spotify": "spotify",
    "discord": "discord",
    "notepad": "notepad",
    "calculator": "calculatorapp",
    "calc": "calculatorapp",
    "terminal": "windowsterminal",
    "task manager": "taskmgr",
    "word": "winword",
    "excel": "excel",
}
def _send_hardware_media_key(key_code: int):
    """Sends native hardware media key press."""
    ctypes.windll.user32.keybd_event(key_code, 0, KEYEVENTF_EXTENDEDKEY, 0)
    ctypes.windll.user32.keybd_event(key_code, 0, KEYEVENTF_EXTENDEDKEY | KEYEVENTF_KEYUP, 0)
def _find_browser_windows():
    """Finds all open browser window handles and titles."""
    browser_windows = []
    target_exes = ["chrome.exe", "msedge.exe", "brave.exe", "firefox.exe"]
    if win32gui is None:
        return browser_windows
    def enum_windows_callback(hwnd, extra):
        if win32gui.IsWindowVisible(hwnd):
            title = win32gui.GetWindowText(hwnd).strip()
            if title:
                try:
                    _, pid = win32process.GetWindowThreadProcessId(hwnd)
                    p = psutil.Process(pid)
                    if p.name().lower() in target_exes:
                        browser_windows.append((hwnd, p.name().lower(), title))
                except Exception:
                    pass
        return True
    win32gui.EnumWindows(enum_windows_callback, None)
    return browser_windows
def _send_key_to_browser(key_code: int) -> bool:
    """Sends a keystroke directly to background browser window without stealing focus."""
    windows = _find_browser_windows()
    if not windows or win32gui is None:
        return False
    target_hwnd = None
    for hwnd, name, title in windows:
        if "youtube" in title.lower() or "shorts" in title.lower():
            target_hwnd = hwnd
            break
    if not target_hwnd and windows:
        target_hwnd = windows[0][0]
    if target_hwnd:
        win32gui.PostMessage(target_hwnd, win32con.WM_KEYDOWN, key_code, 0)
        win32gui.PostMessage(target_hwnd, win32con.WM_KEYUP, key_code, 0)
        return True
    return False
def _send_browser_play_pause_background() -> bool:
    """Sends YouTube's native 'k' toggle key directly to browser window without stealing focus."""
    windows = _find_browser_windows()
    if not windows or win32gui is None:
        return False
    target_hwnd = None
    for hwnd, name, title in windows:
        if "youtube" in title.lower() or "shorts" in title.lower():
            target_hwnd = hwnd
            break
    if not target_hwnd and windows:
        target_hwnd = windows[0][0]
    if target_hwnd:
        win32gui.PostMessage(target_hwnd, win32con.WM_KEYDOWN, VK_K, 0)
        win32gui.PostMessage(target_hwnd, win32con.WM_KEYUP, VK_K, 0)
        win32gui.PostMessage(target_hwnd, win32con.WM_APPCOMMAND, 0, 0xE0000)
        return True
    return False
# --- Real-Time Active Playback State Inspector ---
async def _check_media_playing_async() -> bool:
    """Returns True ONLY if audio/video is actively in a PLAYING state via GSMTC."""
    if MediaManager is None:
        return False
    try:
        manager = await MediaManager.request_async()
        session = manager.get_current_session()
        if not session:
            sessions = manager.get_sessions()
            if sessions and len(sessions) > 0:
                session = sessions[0]
        if session:
            info = session.get_playback_info()
            if info:
                # 4 corresponds to GlobalSystemMediaTransportControlsSessionPlaybackStatus.PLAYING
                status = int(info.playback_status)
                return status == 4
    except Exception:
        pass
    return False
def is_media_actively_playing() -> bool:
    """Synchronous check to detect if background media is currently playing."""
    try:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        result = loop.run_until_complete(_check_media_playing_async())
        loop.close()
        return bool(result)
    except Exception:
        return False
# --- Episode 13: YouTube Navigation Tools ---
def navigate_shorts(direction: str = "next") -> str:
    """Scrolls YouTube Shorts or web feed hands-free."""
    cmd = direction.lower().strip()
    if cmd in ["next", "down", "forward"]:
        if _send_key_to_browser(VK_DOWN):
            return "Skipped to next Short, sir."
        pyautogui.press("down")
        return "Scrolled to next Short, sir."
    elif cmd in ["previous", "prev", "up", "back"]:
        if _send_key_to_browser(VK_UP):
            return "Returned to previous Short, sir."
        pyautogui.press("up")
        return "Scrolled to previous Short, sir."
    return "Direction must be 'next' or 'previous', sir."
def skip_video(direction: str = "next") -> str:
    """Skips to next or previous video in a YouTube playlist/queue."""
    cmd = direction.lower().strip()
    if cmd in ["next", "forward", "skip"]:
        pyautogui.hotkey("shift", "n")
        return "Playing next video, sir."
    elif cmd in ["previous", "prev", "back"]:
        pyautogui.hotkey("shift", "p")
        return "Playing previous video, sir."
    return "Invalid direction, sir."
def seek_video(action: str = "forward") -> str:
    """Seeks or fast-forwards/rewinds YouTube video by 10 seconds."""
    cmd = action.lower().strip()
    if cmd in ["forward", "fast_forward", "ahead"]:
        if _send_key_to_browser(VK_L):
            return "Advanced 10 seconds, sir."
        pyautogui.press("l")
        return "Skipped 10 seconds forward, sir."
    elif cmd in ["rewind", "back", "backward"]:
        if _send_key_to_browser(VK_J):
            return "Rewound 10 seconds, sir."
        pyautogui.press("j")
        return "Rewound 10 seconds, sir."
    return "Action must be 'forward' or 'rewind', sir."
def toggle_video_view(mode: str = "fullscreen") -> str:
    """Toggles Fullscreen or Theater mode in YouTube."""
    cmd = mode.lower().strip()
    if cmd in ["fullscreen", "full_screen", "full"]:
        if _send_key_to_browser(VK_F):
            return "Fullscreen toggled, sir."
        pyautogui.press("f")
        return "Fullscreen mode toggled, sir."
    elif cmd in ["theater", "theatre", "cinema"]:
        if _send_key_to_browser(VK_T):
            return "Theater mode toggled, sir."
        pyautogui.press("t")
        return "Theater mode toggled, sir."
    return "Mode must be 'fullscreen' or 'theater', sir."
# --- Native Async Media Controller ---
async def control_media(action: str) -> str:
    """Controls background system media playback (Spotify, YouTube, VLC)."""
    cmd = action.lower().strip().replace(" ", "_")
    session = None
    if MediaManager is not None:
        try:
            manager = await MediaManager.request_async()
            session = manager.get_current_session()
            if not session:
                sessions = manager.get_sessions()
                if sessions and len(sessions) > 0:
                    session = sessions[0]
        except Exception:
            session = None
    if session:
        try:
            if cmd in ["play", "pause", "play_pause", "resume", "toggle"]:
                await session.try_toggle_play_pause_async()
                return "Playback toggled, sir."
            elif cmd in ["next", "skip", "next_track"]:
                await session.try_skip_next_async()
                return "Skipped to next track, sir."
            elif cmd in ["previous", "prev", "previous_track", "back"]:
                await session.try_skip_previous_async()
                return "Playing previous track, sir."
            elif cmd in ["stop"]:
                await session.try_stop_async()
                return "Playback stopped, sir."
        except Exception:
            pass
    if cmd in ["play", "pause", "play_pause", "resume", "toggle"]:
        if _send_browser_play_pause_background():
            return "Toggled browser video playback, sir."
        _send_hardware_media_key(VK_MEDIA_PLAY_PAUSE)
        return "Playback toggled via hardware key, sir."
    elif cmd in ["next", "skip", "next_track"]:
        _send_hardware_media_key(VK_MEDIA_NEXT_TRACK)
        return "Skipped track, sir."
    elif cmd in ["previous", "prev", "previous_track", "back"]:
        _send_hardware_media_key(VK_MEDIA_PREV_TRACK)
        return "Previous track, sir."
    elif cmd in ["mute", "unmute", "toggle_mute"]:
        _send_hardware_media_key(VK_VOLUME_MUTE)
        return "Audio mute toggled, sir."
    return "No active media stream found to control, sir."
async def get_current_media_info() -> str:
    """Inspects active background media (Spotify, YouTube in Chrome/Edge, VLC) and returns track title."""
    if MediaManager is not None:
        try:
            manager = await MediaManager.request_async()
            session = manager.get_current_session()
            if not session:
                sessions = manager.get_sessions()
                if sessions and len(sessions) > 0:
                    session = sessions[0]
            if session:
                props = await session.try_get_media_properties_async()
                if props and props.title and len(props.title.strip()) > 0:
                    title = props.title.strip()
                    artist = props.artist.strip() if props.artist else ""
                    if artist:
                        return f"Currently playing '{title}' by {artist}, sir."
                    return f"Currently playing '{title}', sir."
        except Exception:
            pass
    windows = _find_browser_windows()
    for _, _, raw_title in windows:
        clean = raw_title.lower()
        if "youtube" in clean or "shorts" in clean:
            clean_title = raw_title
            for suffix in ["- Google Chrome", "- Microsoft Edge", "- Brave", "- YouTube"]:
                clean_title = clean_title.replace(suffix, "").strip()
            if clean_title.startswith("(") and ")" in clean_title:
                clean_title = clean_title.split(")", 1)[1].strip()
            if clean_title and clean_title.lower() != "youtube":
                return f"Currently playing YouTube video: '{clean_title}', sir."
    for proc in psutil.process_iter(['name']):
        try:
            if proc.name().lower() == "spotify.exe":
                for _, name, title in windows:
                    if name == "spotify.exe" and title and title.lower() != "spotify":
                        return f"Currently playing on Spotify: '{title}', sir."
        except Exception:
            pass
    return "No active media stream or video detected, sir."
# --- App Launch & Process Management Tools ---
def open_website(url: str):
    clean_url = url.strip()
    if not clean_url.startswith(("http://", "https://")):
        clean_url = "https://" + clean_url
    webbrowser.open(clean_url)
    import time as _t
    _t.sleep(1.0)
    from verify import check_browser, verify as _verify
    ok, ev = check_browser()
    res = _verify("open_website", ok, ev)
    res["message"] = (f"Opened {clean_url}" if ok else f"Failed to open {clean_url}: {ev}")
    return res
def open_application(app_name: str):
    """Open an app, then independently verify it is running."""
    import time as _t
    query = app_name.lower().strip()
    if query.endswith(".exe"):
        query = query[:-4]
    _app_aliases = {"file manager": "explorer", "file explorer": "explorer", "windows explorer": "explorer", "my computer": "explorer", "this pc": "explorer"}
    query = _app_aliases.get(query, query)
    # route 1: uwp/known protocols
    uwp_protocols = {
        "camera": "microsoft.windows.camera:", "webcam": "microsoft.windows.camera:",
        "calculator": "calculator:", "calc": "calculator:", "photos": "ms-photos:",
        "settings": "ms-settings:", "store": "ms-windows-store:", "spotify": "spotify:",
        "paint": "mspaint", "notepad": "notepad", "cmd": "cmd", "terminal": "wt",
        "explorer": "explorer", "task manager": "taskmgr", "taskmgr": "taskmgr",
    }
    # Part 3: Verb-as-App guard — validate against real targets BEFORE any spawn.
    # Call path: agent.py dispatch_tool_call:1844 -> open_application -> [validation] -> spawn.
    # Validation must happen before os.system / subprocess.Popen / os.startfile.
    _real_targets = set(uwp_protocols.keys())
    _real_targets.update(APP_PROCESS_MAP.keys())
    try:
        from window_snapper import list_windows as _list_windows
        for _w in _list_windows():
            _real_targets.add(_w.get("title", "").lower().strip())
    except Exception:
        pass
    if query not in _real_targets:
        # Slower Start Menu check only for queries not in fast sets.
        _found_in_start = False
        if sys.platform == "win32":
            _search_dirs = [
                r"C:\ProgramData\Microsoft\Windows\Start Menu\Programs",
                os.path.expandvars(r"%APPDATA%\Microsoft\Windows\Start Menu\Programs"),
                os.path.expandvars(r"%LOCALAPPDATA%\Programs"),
            ]
            for _directory in _search_dirs:
                if not os.path.exists(_directory):
                    continue
                for _root, _, _files in os.walk(_directory):
                    for _file in _files:
                        if _file.lower().endswith((".lnk", ".exe", ".url")):
                            _fn = _file.lower().rsplit(".", 1)[0]
                            if query == _fn:
                                _found_in_start = True
                                break
                    if _found_in_start:
                        break
                if _found_in_start:
                    break
        if not _found_in_start:
            return {"completed": False, "achieved": "",
                    "remaining": f"'{app_name}' is not a recognized installed app or open window; nothing launched"}
    launched = False
    if query in uwp_protocols:
        try:
            target = uwp_protocols[query]
            if target.endswith(":"):
                os.system(f"start {target}")
            else:
                subprocess.Popen(target, shell=True)
            launched = True
        except Exception:
            launched = False
    if not launched and sys.platform == "win32":
        search_dirs = [
            r"C:\ProgramData\Microsoft\Windows\Start Menu\Programs",
            os.path.expandvars(r"%APPDATA%\Microsoft\Windows\Start Menu\Programs"),
            os.path.expandvars(r"%LOCALAPPDATA%\Programs"),
        ]
        matches = []
        for directory in search_dirs:
            if not os.path.exists(directory):
                continue
            for root, _, files in os.walk(directory):
                for file in files:
                    if file.lower().endswith((".lnk", ".exe", ".url")):
                        file_name = file.lower().rsplit(".", 1)[0]
                        if query == file_name:
                            try:
                                os.startfile(os.path.join(root, file)); launched = True
                            except Exception:
                                pass
                            break
                        elif query in file_name:
                            matches.append(os.path.join(root, file))
                if launched:
                    break
            if launched:
                break
        if not launched and matches:
            try:
                os.startfile(matches[0]); launched = True
            except Exception:
                launched = False
        if not launched:
            try:
                ps_cmd = (
                    f"$app = Get-StartApps | Where-Object {{ $_.Name -like '*{query}*' }} | Select-Object -First 1; "
                    f"if ($app) {{ Start-Process explorer.exe -ArgumentList ('shell:AppsFolder\\' + $app.AppID) }}"
                )
                subprocess.Popen(["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps_cmd])
                launched = True
            except Exception:
                launched = False
    if not launched and sys.platform != "win32":
        try:
            subprocess.Popen([query]); launched = True
        except Exception:
            launched = False

    _t.sleep(1.0)
    from verify import check_window, check_process
    # process name guess
    proc_guess = APP_PROCESS_MAP.get(query, query)
    ok, ev = check_window(title=app_name, process=proc_guess, timeout=1.0)
    if not ok:
        # retry alternate route once
        try:
            subprocess.Popen(app_name, shell=True)
            _t.sleep(1.0)
        except Exception:
            pass
        ok, ev = check_window(title=app_name, process=proc_guess, timeout=1.0)
    from verify import verify as _verify
    res = _verify("open_application", ok, ev)
    res["message"] = (f"Launched {app_name}" if ok else f"Failed to launch {app_name}: {ev}")
    return res
def close_application(app_name: str):
    """Close an app, then independently verify it is gone."""
    import time as _t
    raw_query = app_name.lower().strip().replace(".exe", "")
    query = APP_PROCESS_MAP.get(raw_query, raw_query)
    protected = {"explorer.exe", "svchost.exe", "system", "idle", "csrss.exe", "python.exe", "cmd.exe"}
    current_pid = os.getpid()
    killed = 0
    for proc in psutil.process_iter(['pid', 'name']):
        try:
            pid = proc.info['pid']
            pname = (proc.info['name'] or "").lower()
            if pid == current_pid or pname in protected:
                continue
            if query == pname.replace(".exe", "") or query in pname:
                try:
                    for child in proc.children(recursive=True):
                        child.kill()
                except Exception:
                    pass
                proc.kill()
                killed += 1
        except Exception:
            continue
    if killed == 0:
        target_exe = query if query.endswith(".exe") else f"{query}.exe"
        try:
            output = subprocess.run(
                f'taskkill /F /T /IM "{target_exe}"',
                shell=True,
                capture_output=True,
                text=True
            )
            if output.returncode == 0:
                killed += 1
        except Exception:
            pass
    if killed == 0:
        try:
            ps_cmd = f'Get-Process | Where-Object {{ $_.MainWindowTitle -like "*{raw_query}*" }} | Stop-Process -Force'
            ps_run = subprocess.run(["powershell", "-Command", ps_cmd], capture_output=True, text=True)
            if ps_run.returncode == 0 and not ps_run.stderr:
                killed += 1
        except Exception:
            pass

    from verify import check_process, verify as _verify
    proc_guess = APP_PROCESS_MAP.get(raw_query, raw_query)
    target_exe = proc_guess if proc_guess.endswith(".exe") else f"{proc_guess}.exe"
    # retry taskkill up to 3 times until no process remains
    for _attempt in range(3):
        still, ev = check_process(proc_guess)
        if not still:
            break
        try:
            subprocess.run(f'taskkill /F /T /IM "{target_exe}"', shell=True, capture_output=True, text=True)
        except Exception:
            pass
        _t.sleep(1.0)
    still, ev = check_process(proc_guess)
    ok = not still
    evidence = f"{proc_guess} gone" if ok else ev
    res = _verify("close_application", ok, evidence)
    res["message"] = (f"Closed {app_name}, sir." if ok else f"Could not close {app_name}: still running ({evidence})")
    return res
def purge_background_tasks() -> str:
    target_signatures = [
        "crashpad_handler", "googleupdate", "microsoftedgeupdate", "edgeupdate",
        "epicwebhelper", "steamwebhelper", "discordhelper", "discordcanary",
        "cortana", "gamebarpresencewriter", "nvcontainer", "adobearm"
    ]
    protected = {"explorer.exe", "svchost.exe", "system", "python.exe"}
    initial_ram = psutil.virtual_memory().used
    killed_count = 0
    killed_names = set()
    for proc in psutil.process_iter(['pid', 'name']):
        try:
            pid = proc.info['pid']
            raw_name = proc.info['name'] or ""
            lower_name = raw_name.lower()
            if pid == os.getpid() or lower_name in protected:
                continue
            if any(sig in lower_name for sig in target_signatures):
                proc.kill()
                killed_count += 1
                killed_names.add(raw_name.replace(".exe", "").title())
        except Exception:
            continue
    freed_mb = max(0, int((initial_ram - psutil.virtual_memory().used) / (1024 * 1024)))
    if killed_count > 0:
        names_str = ", ".join(list(killed_names)[:3])
        return f"Terminated {killed_count} tasks including {names_str}, freeing {freed_mb} MB RAM, sir."
    return "Background tasks are already optimized, sir."
def type_text(text: str):
    """Type text into the currently focused input/search box."""
    import time as _t
    txt = str(text or "")
    # verify a foreground window exists before typing
    try:
        import win32gui
        hwnd = win32gui.GetForegroundWindow()
        if not hwnd or not win32gui.GetWindowText(hwnd).strip():
            from verify import verify as _verify
            r = _verify("type_text", False, "no focused window")
            r["message"] = "No focused window to type into."
            return r
    except Exception:
        pass
    try:
        _t.sleep(0.25)
        # Prefer clipboard paste: works for unicode/long text and is reliable
        try:
            import pyperclip
            old = None
            try:
                old = pyperclip.paste()
            except Exception:
                old = None
            pyperclip.copy(txt)
            _t.sleep(0.05)
            pyautogui.hotkey("ctrl", "v")
            _t.sleep(0.15)
        except Exception:
            # fallback to keystroke typing
            pyautogui.typewrite(txt, interval=0.01)
        from verify import verify as _verify
        r = _verify("type_text", True, "typed %d chars into active input" % len(txt))
        r["message"] = "Typed %d characters." % len(txt)
        return r
    except Exception as e:
        from verify import verify as _verify
        r = _verify("type_text", False, "typing failed: %s" % e)
        r["message"] = "Failed to type: %s" % e
        return r
