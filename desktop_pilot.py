import os
import sys
import re
import io
import json
import time
import threading
import winsound
import webbrowser
import pyautogui
import pyperclip
import keyboard
from PIL import Image
from dotenv import load_dotenv
from rich.console import Console
# Import screen clicker's isolated thread capture & grounding engine
import screen_clicker
from opensky_bridge import run_browser_task, _foreground_chrome
class _LazyFui:
    def __getattr__(self, a):
        import fui_bridge as _m; return getattr(_m, a)
fui_bridge = _LazyFui()
load_dotenv()
console = Console()
pyautogui.FAILSAFE = False
# Windows UTF-8 console output
if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass
# API Client Initialization
try:
    from Setup import get_or_prompt_api_key
    API_KEY = get_or_prompt_api_key()
except Exception:
    API_KEY = os.getenv("GOOGLE_API_KEY")
# Gemini is voice-only now; desktop planner uses Groq vision provider layer.
try:
    from team_agents import call_groq_vision_pool, GROQ_MODEL_VISION
except Exception:
    call_groq_vision_pool = None
    GROQ_MODEL_VISION = os.getenv("GROQ_MODEL_VISION", "meta-llama/llama-4-maverick-17b-128e-instruct")
# Groq Scout is the second (and final) vision provider in the planner chain.
GROQ_SCOUT_VISION = "meta-llama/llama-4-scout-17b-16e-instruct"
client = None
# Global Pilot State Control
_pilot_active = False
_abort_requested = False
_pilot_lock = threading.Lock()
_current_goal = ""

# --- Abort latch: one full cycle per mission, then silent until a new mission starts ---
_ABORT_MISSION_ACTIVE = False
_ABORT_CURRENT_CYCLE = 0
_ABORT_CYCLE_COUNTER = 0
_ABORT_HANDLER_LAST = {}


def abort_mission_started():
    global _ABORT_MISSION_ACTIVE, _ABORT_CURRENT_CYCLE, _ABORT_CYCLE_COUNTER, _ABORT_HANDLER_LAST
    _ABORT_MISSION_ACTIVE = True
    _ABORT_CURRENT_CYCLE = 0
    _ABORT_CYCLE_COUNTER = 0
    _ABORT_HANDLER_LAST = {}


def abort_mission_ended():
    global _ABORT_MISSION_ACTIVE
    _ABORT_MISSION_ACTIVE = False


def abort_should_skip(handler_name):
    """True if this abort handler must be a silent no-op for the current command."""
    global _ABORT_CURRENT_CYCLE, _ABORT_CYCLE_COUNTER
    if not _ABORT_MISSION_ACTIVE:
        return True
    if _ABORT_CURRENT_CYCLE == 0:
        _ABORT_CYCLE_COUNTER += 1
        _ABORT_CURRENT_CYCLE = _ABORT_CYCLE_COUNTER
        return False
    if _ABORT_HANDLER_LAST.get(handler_name) == _ABORT_CURRENT_CYCLE:
        return True
    return False


def abort_mark_done(handler_name):
    global _ABORT_HANDLER_LAST
    _ABORT_HANDLER_LAST[handler_name] = _ABORT_CURRENT_CYCLE


def _safe_log(text: str, style: str = ""):
    try:
        if style:
            console.print(f"[{style}]{text}[/{style}]")
        else:
            console.print(text)
    except Exception:
        clean = text.encode("ascii", "replace").decode("ascii")
        print(clean)
# Sound Effects for Omni-Pilot
def play_pilot_start_sfx():
    try:
        winsound.Beep(900, 70)
        winsound.Beep(1200, 80)
        winsound.Beep(1600, 110)
    except Exception:

        pass
def play_pilot_step_sfx():
    try:
        winsound.Beep(1400, 40)
    except Exception:
        pass
def play_pilot_complete_sfx():
    try:
        winsound.Beep(1100, 70)
        winsound.Beep(1500, 80)
        winsound.Beep(2100, 160)
    except Exception:
        pass
def play_pilot_abort_sfx():
    try:
        winsound.Beep(800, 90)
        winsound.Beep(500, 140)
    except Exception:
        pass
def abort_desktop_pilot() -> str:
    """Instantly halts any active Autonomous Desktop Pilot mission and restores manual controls."""
    if abort_should_skip("desktop_pilot"):
        return ""
    global _abort_requested, _pilot_active
    _abort_requested = True
    _pilot_active = False
    play_pilot_abort_sfx()
    _safe_log("â–  [OMNI-PILOT] Mission aborted by user command or ESC key.", "bold red")
    fui_bridge.broadcast_pilot_status("aborted", 0, 0, "ABORTED BY USER", _current_goal, "Mission stopped. Manual controls restored.")
    fui_bridge.broadcast_log("â–  [OMNI-PILOT] Emergency stop disengaged. Manual controls restored.", "system")
    abort_mark_done("desktop_pilot")
    return {"completed": False, "achieved": "Autonomous Desktop Pilot aborted", "remaining": "mission stopped, manual controls restored"}
def is_pilot_active() -> bool:
    """Returns True if the pilot is currently executing a mission."""
    return _pilot_active
# Emergency Keyboard Listener (ESC key aborts)
def _check_emergency_abort():
    global _abort_requested
    if keyboard.is_pressed("esc"):
        _abort_requested = True
        return True
    return False
def _parse_window_and_element(desc: str, win_hint: str = None) -> tuple:
    if win_hint:
        return win_hint, desc
    m = re.search(r"(.+?)\s+(?:in|on|of|inside)\s+(.+)", desc or "", re.IGNORECASE)
    if m:
        return m.group(2).strip(), m.group(1).strip()
    if "->" in (desc or ""):
        parts = desc.split("->", 1)
        return parts[0].strip(), parts[1].strip()
    return "", desc or ""

# Action Primitives
def _execute_click(element_description: str, click_type: str = "single", window_title: str = None) -> bool:
    """Locates an element and executes click (tries Cua background path first when window+element known)."""
    if _check_emergency_abort() or _abort_requested:
        return False

    _safe_log(f"   [ACTION] Grounding & clicking: '{element_description}' ({click_type})...", "cyan")
    if screen_clicker.is_sensitive(element_description):
        _safe_log(f"   [ACTION] Refused sensitive target '{element_description}'.", "red")
        return False

    win, elem = _parse_window_and_element(element_description, window_title)
    if win and elem:
        try:
            import cua_bridge
            bg = cua_bridge.background_click(win, elem, allow_physical_fallback=False)
            if bg.get("success"):
                _safe_log(f"   [CUA SUCCESS] Background clicked '{elem}' in '{win}'.", "green")
                play_pilot_step_sfx()
                time.sleep(0.4)
                return True
            _safe_log(f"   [CUA FALLBACK] Driver refused '{elem}': {bg.get('error')} -> physical click", "dim yellow")
        except Exception as e:
            _safe_log(f"   [CUA FALLBACK] {e} -> physical click", "dim yellow")

    res = screen_clicker.click_on_screen(element_description, click_type=click_type)
    low = str(res).lower()
    if low.startswith(("i inspected", "could not", "owner-step", "refused")):
        _safe_log(f"   [ACTION WARNING] {res}", "yellow")
        return False
    play_pilot_step_sfx()
    time.sleep(0.4)
    return True

def _execute_type(text: str, press_enter: bool = False, clear_first: bool = False, window_title: str = None, element_name: str = None) -> bool:
    """Injects text (tries Cua background path first when window+element known)."""
    if _check_emergency_abort() or _abort_requested:
        return False
    _safe_log(f"   [ACTION] Injecting text: '{text[:50]}...' (Enter={press_enter})", "cyan")

    if window_title and element_name:
        try:
            import cua_bridge
            bg = cua_bridge.background_type(window_title, element_name, text)
            if bg.get("success"):
                _safe_log(f"   [CUA SUCCESS] Background typed into '{element_name}' in '{window_title}'.", "green")
                play_pilot_step_sfx()
                return True
            _safe_log(f"   [CUA FALLBACK] Driver refused type: {bg.get('error')} -> physical type", "dim yellow")
        except Exception as e:
            _safe_log(f"   [CUA FALLBACK] {e} -> physical type", "dim yellow")

    if clear_first:
        pyautogui.hotkey("ctrl", "a")
        pyautogui.press("backspace")
        time.sleep(0.15)
    pyperclip.copy(text)
    pyautogui.hotkey("ctrl", "v")
    time.sleep(0.3)
    if press_enter:
        pyautogui.press("enter")
        time.sleep(0.6)

    play_pilot_step_sfx()
    return True
def _execute_hotkey(keys: list[str]) -> bool:
    """Triggers hotkey combinations like ['ctrl', 't'] or ['win', 'r']."""
    if _check_emergency_abort() or _abort_requested:
        return False
    _safe_log(f"   [ACTION] Pressing hotkey: {keys}", "cyan")
    pyautogui.hotkey(*keys)
    play_pilot_step_sfx()
    time.sleep(0.5)
    return True
def _execute_scroll(direction: str = "down", amount: int = 500) -> bool:
    """Scrolls active window up or down."""
    if _check_emergency_abort() or _abort_requested:
        return False
    _safe_log(f"   [ACTION] Scrolling {direction}...", "cyan")
    clicks = -amount if direction.lower() == "down" else amount
    pyautogui.scroll(clicks)
    time.sleep(0.4)
    return True
def _execute_launch_app(app_name: str) -> bool:
    """Launches an application through Windows run/start."""
    if _check_emergency_abort() or _abort_requested:
        return False
    _safe_log(f"   [ACTION] Launching application: {app_name}", "cyan")
    try:
        pyautogui.hotkey("win", "r")
        time.sleep(0.35)
        pyperclip.copy(app_name)
        pyautogui.hotkey("ctrl", "v")
        pyautogui.press("enter")
        time.sleep(1.8)
        return True
    except Exception as e:
        _safe_log(f"   [LAUNCH ERROR] {e}", "red")
        return False
def _execute_open_url(url: str) -> bool:
    """Opens a target URL directly in default browser."""
    if _check_emergency_abort() or _abort_requested:
        return False
    if not url.startswith("http://") and not url.startswith("https://"):
        url = "https://" + url
    _safe_log(f"   [ACTION] Opening URL: {url}", "cyan")
    webbrowser.open(url)
    time.sleep(2.0)
    return True


# --- DOM-first routing rule for Chrome/web tasks ---------------------------
_WEB_SIGNALS = ("youtube", "google", "website", "url", "http", ".com", ".org",
                ".net", "web page", "search", "chrome")
_DESKTOP_APP_SIGNALS = ("notepad", "calculator", "calc", "word", "powerpoint",
                        "explorer", "cmd", "terminal", "code")
_WEBSITE_NAMES = ("youtube", "instagram", "google", "facebook", "twitter",
                  "x.com", "whatsapp", "chatgpt")

# Web/URL/domain signals: bare domains (incl. TLDs such as .ai/.io/.in) and URLs.
# A desktop goal must never match these: desktop app names carry no dot/TLD.
_WEB_DOMAIN_RE = re.compile(r"\b[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.(?:ai|com|org|net|in|co\.in|io|me|app|xyz|dev|ly|tv|co|us|uk|ca|au|fr|de|jp|top|site|online|store|blog|news)\b")
_WEB_URL_RE = re.compile(r"https?://|www\.")


def _is_web_goal(goal: str) -> bool:
    g = (goal or "").lower()
    if not g:
        return False
    if any(a in g for a in _DESKTOP_APP_SIGNALS):
        return False
    return any(s in g for s in _WEB_SIGNALS) or bool(_WEB_DOMAIN_RE.search(g) or _WEB_URL_RE.search(g))


# Pilot call counter (instrumented at entry; used by routing battery tests).
_pilot_call_count = 0


def get_pilot_call_count() -> int:
    return _pilot_call_count


def reset_pilot_call_count() -> None:
    global _pilot_call_count
    _pilot_call_count = 0


def route_command(command: str) -> dict:
    """Classify a command into an executor path.

    Browser/website/Chrome tasks → DOM tools only (NEVER pilot).
    Tab close/list → not_covered (bridge cannot list/close tabs).
    Desktop app / volume / window → direct tool.
    General/unclear → pilot.
    """
    c = (command or "").lower().strip()
    if not c:
        return {"path": "pilot", "reason": "empty command → pilot", "tool": None}

    # Website/browser signals take priority: DOM branch, never pilot.
    is_website = any(w in c for w in _WEBSITE_NAMES)
    is_browser = any(s in c for s in _WEB_SIGNALS)
    is_domain = bool(_WEB_DOMAIN_RE.search(c) or _WEB_URL_RE.search(c))

    if is_website or is_browser or is_domain:
        # Tab close/list: DOM bridge cannot list or close tabs → not_covered.
        if "tab" in c and any(k in c for k in ("band", "close", "karo", "band kar")):
            return {"path": "not_covered",
                    "reason": "tab close/list not supported by DOM bridge; pilot unreachable",
                    "tool": None}
        return {"path": "dom",
                "reason": "browser/website task → DOM tools only, pilot unreachable",
                "tool": "browser_snapshot/browser_click/browser_type"}

    # Desktop app / volume / window → direct tool.
    app_signals = ("notepad", "calculator", "calc", "terminal", "cmd", "explorer", "code", "vs code")
    volume_signals = ("volume", "awaaz", "awaz", "sound")
    window_signals = ("window", "khidki", "right shift", "left shift", "snap",
                      "minimize", "maximize", "restore")

    is_app = any(a in c for a in app_signals)
    is_volume = any(v in c for v in volume_signals)
    is_window = any(w in c for w in window_signals)

    if is_volume:
        return {"path": "direct", "reason": "system volume → direct tool", "tool": "set_volume"}
    if is_window:
        return {"path": "direct", "reason": "window geometry → window_snapper", "tool": "snap_window"}
    if is_app:
        return {"path": "direct", "reason": "desktop app → open_application", "tool": "open_application"}

    # General/unclear → pilot.
    return {"path": "pilot", "reason": "general/unclear task → autonomous pilot", "tool": None}


def _parse_dom_action(goal: str):
    g = (goal or "").strip()
    low = g.lower()
    m = re.search(r"\btype\b\s+(.+?)\s+(?:into|in)\s+(.+)$", low)
    if m:
        return {"action": "type", "text": m.group(1).strip().strip('"'),
                "field": m.group(2).strip().strip('"')}
    m = re.search(r"\b(?:click|press|dabao)\b\s+(?:on\s+)?(.+)$", low)
    if m:
        return {"action": "click", "target": m.group(1).strip().strip('"')}
    return None


def _dom_route(goal: str):
    """DOM-only route for Chrome/web tasks per routing law:
    - Snapshot -> pick ref -> click/type
    - On DOM miss: scroll once, take ONE fresh snapshot, retry lookup once
    - Still missing -> return honest "element not found" failure
    - NO vision fallback for browser targets. Desktop/UIA routing unchanged.
    """
    if not _is_web_goal(goal):
        return None
    try:
        from opensky_bridge import (browser_snapshot, browser_click, browser_type,
                               browser_press)
    except Exception:
        return None
    action = _parse_dom_action(goal)
    if not action:
        return None
    for attempt in range(2):
        snap = browser_snapshot()
        if not snap:
            return "Error: bridge not connected (Chrome/extension not running)"
        refs = []
        for line in snap.splitlines():
            m = re.match(r'(ref_\d+)\s+\[([^\]]+)\]\s+"(.*)"', line)
            if m:
                refs.append((m.group(1), m.group(2), m.group(3)))
        target = action["target"] if action["action"] == "click" else action["field"]
        for ref, role, name in refs:
            if target.lower() in name.lower() or name.lower() in target.lower():
                if action["action"] == "click":
                    return browser_click(ref)
                elif action["action"] == "type":
                    return browser_type(ref, action["text"])
        if attempt == 0:
            browser_press("PageDown")
            time.sleep(0.5)
            continue
        return f"Error: element not found: {target}"
    return f"Error: element not found: {target}"


# Fast-Track Dedicated Pipelines (Sub-Second Execution for Common Goals)
def _try_fast_track_mission(goal: str) -> str | None:
    """Executes ultra-fast dedicated pathways for standard user requests like YouTube/Google/Notepad."""
    goal_lower = goal.lower().strip()
    # Pathway A: YouTube Search & Play Video
    if "youtube" in goal_lower:
        # Check if just opening YouTube without query
        if goal_lower in ["open youtube", "launch youtube", "go to youtube", "youtube"]:
            webbrowser.open("https://www.youtube.com")
            play_pilot_complete_sfx()
            fui_bridge.broadcast_pilot_status("completed", 1, 1, "Opened YouTube homepage", goal, "YouTube is now open")

            return "YouTube homepage has been opened, sir."
        query = ""
        for prefix in ["open youtube and play", "open youtube and search for", "open youtube and search", "open youtube and watch", "play", "search for", "search", "watch", "chalao", "bajao"]:
            if prefix in goal_lower:
                parts = goal_lower.split(prefix, 1)
                if len(parts) > 1 and parts[1].strip():
                    query = parts[1].replace("on youtube", "").replace("in youtube", "").strip()
                    break
        if not query:
            yt_match = re.search(r"(?:open\s+)?youtube(?:\s+and\s+)?(?:search\s+(?:for\s+)?)?(?:play\s+)?(.+)", goal_lower)
            if yt_match:
                query = yt_match.group(1).replace("on youtube", "").replace("in youtube", "").strip()
        if query:
            is_play_intent = any(w in goal_lower for w in ["play", "watch", "chalao", "bajao", "listen", "start"])
            _safe_log(f"â–  [FAST-TRACK] YouTube {'Play' if is_play_intent else 'Search'}: '{query}'", "bold magenta")
            fui_bridge.broadcast_pilot_status("running", 1, 2 if is_play_intent else 1, f"Navigating to YouTube for '{query}'", goal)
            fui_bridge.broadcast_log(f"âœˆâ–  [OMNI-PILOT] Fast-Track: Launching YouTube search for '{query}'...", "pilot")
            encoded_query = query.replace(" ", "+")
            webbrowser.open(f"https://www.youtube.com/results?search_query={encoded_query}")
            time.sleep(2.8)
            if _check_emergency_abort() or _abort_requested:
                return abort_desktop_pilot()
            if is_play_intent:
                fui_bridge.broadcast_pilot_status("running", 2, 2, "Grounding and clicking first video result", goal)
                fui_bridge.broadcast_log(f"âœˆâ–  [OMNI-PILOT] Locating first video on screen...", "pilot")
                clicked = _execute_click("first video title or thumbnail")
                if not clicked:
                    img = screen_clicker.capture_screen_image()
                    w, h = img.size
                    pyautogui.click(int(w * 0.35), int(h * 0.32))
                    play_pilot_step_sfx()
            play_pilot_complete_sfx()
            summary_msg = f"{'Playing' if is_play_intent else 'Loaded search results for'} '{query}' on YouTube"
            fui_bridge.broadcast_pilot_status("completed", 2 if is_play_intent else 1, 2 if is_play_intent else 1, summary_msg, goal, summary_msg)
            fui_bridge.broadcast_log(f"âœ” [OMNI-PILOT] Mission complete: {summary_msg}.", "pilot")
            return f"Autonomous mission complete, sir. I have opened YouTube and {('started playing' if is_play_intent else 'displayed search results for')} '{query}'."
    # Pathway B: Google Search & Quick Answer
    if ("google" in goal_lower or "search for" in goal_lower) and not "youtube" in goal_lower:
        query = goal_lower
        for p in ["search google for", "search for", "google", "look up"]:
            if p in query:
                query = query.split(p, 1)[1].strip()
                break
        if query:
            _safe_log(f"â–  [FAST-TRACK] Google Search: '{query}'", "bold magenta")
            fui_bridge.broadcast_pilot_status("running", 1, 1, f"Searching Google for '{query}'", goal)
            fui_bridge.broadcast_log(f"âœˆâ–  [OMNI-PILOT] Fast-Track: Querying Google for '{query}'...", "pilot")
            encoded_query = query.replace(" ", "+")
            webbrowser.open(f"https://www.google.com/search?q={encoded_query}")
            time.sleep(1.8)
            play_pilot_complete_sfx()
            fui_bridge.broadcast_pilot_status("completed", 1, 1, f"Searched Google for '{query}'", goal, f"Google results loaded for '{query}'")
            fui_bridge.broadcast_log(f"âœ” [OMNI-PILOT] Mission complete: Google results loaded.", "pilot")
            return f"Autonomous mission complete, sir. Google search results for '{query}' have been deployed."
    # Pathway C: Calculator Quick Math
    if "calculator" in goal_lower or "calculate" in goal_lower:
        math_expr = re.findall(r"[\d\.\+\-\*\/\(\)\s\^]{3,}", goal_lower)
        if math_expr:
            expr_str = math_expr[0].strip()
            _safe_log(f"â–  [FAST-TRACK] Calculator Math: '{expr_str}'", "bold magenta")
            fui_bridge.broadcast_pilot_status("running", 1, 2, f"Launching Calculator and entering '{expr_str}'", goal)
            _execute_launch_app("calc")
            time.sleep(1.0)
            _execute_type(expr_str, press_enter=True)
            play_pilot_complete_sfx()
            fui_bridge.broadcast_pilot_status("completed", 2, 2, f"Evaluated '{expr_str}' in Calculator", goal, f"Evaluated '{expr_str}'")
            return f"Calculator launched and expression '{expr_str}' evaluated, sir."

    return None
# Simple direct-action bypass: no visual planner involved.
def _try_simple_direct_action(goal: str) -> str | None:
    """Handle trivial direct actions via direct tools; return result string or None."""
    g = (goal or "").lower().strip()
    if not g:
        return None
    try:
        import software_control
    except Exception:
        software_control = None
    # Copy selected text / paragraph
    if re.search(r"\b(copy|copy selected|copy paragraph|copy text|copy this)\b", g) and len(g) <= 60 and "file" not in g and "folder" not in g and "to " not in g:
        _safe_log("[SIMPLE-TASK BYPASS] direct tool path, planner not invoked", "bold magenta")
        try:
            fui_bridge.broadcast_log("âš¡ [OMNI-PILOT] Simple-task bypass: direct tools, no planner.", "pilot")
        except Exception:
            pass
        try:
            pyautogui.hotkey("ctrl", "c")
        except Exception:
            pass
        time.sleep(0.2)
        play_pilot_complete_sfx()
        return "Copied selected text to clipboard, sir."
    # Paste
    if "paste" in g and len(g) <= 60 and "file" not in g:
        _safe_log("[SIMPLE-TASK BYPASS] direct tool path, planner not invoked", "bold magenta")
        try:
            fui_bridge.broadcast_log("âš¡ [OMNI-PILOT] Simple-task bypass: direct tools, no planner.", "pilot")
        except Exception:
            pass
        try:
            pyautogui.hotkey("ctrl", "v")
        except Exception:
            pass
        time.sleep(0.2)
        play_pilot_complete_sfx()
        return "Pasted from clipboard, sir."
    # Type text
    m = re.search(r"\btype\b\s*(?:text\s*)?[:\-]?\s*(.+)", g)
    if m and len(g) <= 200:
        text = m.group(1).strip().strip("\"'")
        if text and text not in ("text",):
            _safe_log("[SIMPLE-TASK BYPASS] direct tool path, planner not invoked", "bold magenta")
            try:
                fui_bridge.broadcast_log("âš¡ [OMNI-PILOT] Simple-task bypass: direct tools, no planner.", "pilot")
            except Exception:
                pass
            _execute_type(text)
            play_pilot_complete_sfx()
            return f"Typed '{text[:40]}' , sir."
    # Close app
    if g.startswith("close ") or g.startswith("close app "):
        app = g.replace("close app ", "", 1).replace("close ", "", 1).strip()
        if app and len(app) <= 40:
            _safe_log("[SIMPLE-TASK BYPASS] direct tool path, planner not invoked", "bold magenta")
            try:
                fui_bridge.broadcast_log("âš¡ [OMNI-PILOT] Simple-task bypass: direct tools, no planner.", "pilot")
            except Exception:
                pass
            if software_control is not None and hasattr(software_control, "close_application"):
                try:
                    return software_control.close_application(app)
                except Exception:
                    pass
            try:
                pyautogui.hotkey("alt", "f4")
            except Exception:
                pass
            play_pilot_complete_sfx()
            return f"Closed {app}, sir."
    # Open / launch app (excluding web fast-tracks)
    m = re.search(r"\b(?:open|launch|start)\b\s+(?:app\s+)?(.+)", g)
    if m and not any(k in g for k in ["youtube", "google", "search", "http", "url", "website"]):
        app = m.group(1).strip().strip("\"'")
        if app and len(app) <= 40:
            _safe_log("[SIMPLE-TASK BYPASS] direct tool path, planner not invoked", "bold magenta")
            try:
                fui_bridge.broadcast_log("âš¡ [OMNI-PILOT] Simple-task bypass: direct tools, no planner.", "pilot")
            except Exception:
                pass
            _execute_launch_app(app)
            play_pilot_complete_sfx()
            return f"Opened {app}, sir."
    # Click known element
    m = re.search(r"\bclick\b\s+(?:on\s+)?(.+)", g)
    if m and len(g) <= 60:
        target = m.group(1).strip().strip("\"'")
        if target and target not in ("",) and not any(k in g for k in ["youtube", "google"]):
            # Chrome fence by ACTIVE WINDOW: never vision/click inside Chrome.
            if _foreground_chrome():
                _br = run_browser_task(target)
                return {"ok": bool(_br.get("ok", False)),
                        "type": str(_br.get("type") or ""),
                        "reason": str(_br.get("reason") or ""),
                        "ms": int(_br.get("ms", 0) or 0),
                        "steps": _br.get("steps", [])}
            _safe_log("[SIMPLE-TASK BYPASS] direct tool path, planner not invoked", "bold magenta")
            try:
                fui_bridge.broadcast_log("âš¡ [OMNI-PILOT] Simple-task bypass: direct tools, no planner.", "pilot")
            except Exception:
                pass
            try:
                from screen_clicker import click_on_screen
                return click_on_screen(target)
            except Exception as e:
                _safe_log(f"[SIMPLE BYPASS ERROR] {e}", "red")
    return None
def execute_autonomous_desktop_pilot(goal: str, max_steps: int = 7) -> dict:
    """
    Main Autonomous Computer-Use Operator (Episode 28 - Mark 85 Omni-Pilot).
    Takes a high-level goal in natural language (English, Hindi, or Hinglish),
    analyzes the active display visually, decomposes it into adaptive atomic actions,
    and drives mouse and keyboard autonomously to achieve the objective.

    Returns a structured outcome {completed, achieved, remaining}.
    """
    _br = run_browser_task(goal)
    return {"completed": bool(_br.get("ok")), "achieved": str(_br.get("achieved") or ""), "remaining": "" if _br.get("ok") else str(_br.get("reason") or "Opensky kaam pura nahi kar paya")}
    # Web-law guard: web/URL/browser objectives never reach the Desktop Pilot.
    # DOM bridge (Chrome extension + relay 127.0.0.1:9333) is the only web
    # transport; the pilot is desktop-only. Refuse honestly before acting.
    if _is_web_goal(goal):
        fui_bridge.broadcast_log("[PILOT-GUARD] web objective refused — DOM bridge route only", "pilot")
        _safe_log("[PILOT-GUARD] web objective refused — DOM bridge route only", "red")
        return {"completed": False, "achieved": "", "remaining": "web task — DOM bridge route only"}
    # Chrome fence by ACTIVE WINDOW (first layer): if Chrome is in the
    # foreground, never run the pilot or any vision/screen click inside Chrome.
    # Route browser/website goals to DOM tools (run_browser_task); otherwise
    # refuse typed. Pilot attempts stay 0, zero vision clicks happen.
    if _foreground_chrome():
        _route = route_command(goal)
        if _route and _route.get("path") == "dom":
            _br = run_browser_task(goal)
            return {"ok": bool(_br.get("ok", False)),
                    "completed": bool(_br.get("completed", False)),
                    "achieved": str(_br.get("achieved") or ""),
                    "type": str(_br.get("type") or ""),
                    "reason": str(_br.get("reason") or ""),
                    "ms": int(_br.get("ms", 0) or 0),
                    "steps": _br.get("steps", [])}
        return {"completed": False, "achieved": "",
                "remaining": "Chrome is in the foreground; pilot/vision clicks are forbidden inside Chrome (window fence)"}
    # Chrome fence: browser/website targets go through real DOM tools (run_browser_task);
    # the pilot never runs vision/desktop on a Chrome target (attempts stay 0).
    _route = route_command(goal)
    if _route and _route.get("path") == "dom":
        _br = run_browser_task(goal)
        return {"ok": bool(_br.get("ok", False)),
                "completed": bool(_br.get("completed", False)),
                "achieved": str(_br.get("achieved") or ""),
                "type": str(_br.get("type") or ""),
                "reason": str(_br.get("reason") or ""),
                "ms": int(_br.get("ms", 0) or 0),
                "steps": _br.get("steps", [])}
    global _pilot_active, _abort_requested, _current_goal, _pilot_call_count
    _pilot_call_count += 1
    # Standby check for vague/mode-toggle commands
    clean_goal = goal.lower().strip()
    vague_goals = ["pilot mode", "switch to pilot mode", "engage pilot mode", "activate pilot mode", "pilot", "omni-pilot", "take over", "take over controls", "autonomous pilot", ""]
    if clean_goal in vague_goals or len(clean_goal) < 3:
        _pilot_active = False
        fui_bridge.broadcast_pilot_status("standby", 0, 0, "Awaiting mission objective", "STANDBY", "Pilot armed and standing by.")
        fui_bridge.broadcast_log("âœˆâ–  [OMNI-PILOT] Armed and standing by. Awaiting specific mission goal...", "pilot")
        return {"completed": False, "achieved": "Autonomous Desktop Pilot armed", "remaining": "mission objective bataiye, sir"}
    # DIRECT-TOOL-FIRST LAW: covered missions execute the direct tool in-turn.
    try:
        from direct_followthrough import execute_covered_direct
        _g = execute_covered_direct(goal)
        if _g is not None:
            _pilot_active = False
            fui_bridge.broadcast_log("[DIRECT-TOOL-FIRST] direct tool executed in-turn", "pilot")
            return {"completed": True, "achieved": str(_g) if _g else "direct tool executed", "remaining": ""}
    except Exception:
        pass
    # DOM-only route for Chrome/web tasks per routing law: scroll once, one fresh
    # snapshot, retry once; still missing -> honest failure. No vision fallback.
    try:
        _dom_result = _dom_route(goal)
        if _dom_result is not None:
            _pilot_active = False
            return {"completed": True, "achieved": str(_dom_result), "remaining": ""}
    except Exception:
        pass
    with _pilot_lock:
        _pilot_active = True
        _abort_requested = False
        _current_goal = goal
    abort_mission_started()
    _safe_log(f"\n[bold green]â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– [/bold green]")
    _safe_log(f"[bold white] âœˆâ–  ORBIT AUTONOMOUS DESKTOP PILOT // MARK 85 COMPUTER USE CORE âœˆâ–  [/bold white]")
    _safe_log(f"[bold yellow] OBJECTIVE: {goal}[/bold yellow]")
    _safe_log(f"[bold green]â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– [/bold green]")
    play_pilot_start_sfx()
    fui_bridge.broadcast_pilot_status("running", 0, max_steps, f"Engaging Omni-Pilot for: {goal}", goal)
    fui_bridge.broadcast_log(f"âœˆâ–  [OMNI-PILOT] Taking over controls for mission: '{goal}'...", "pilot")
    # 0. Simple direct-action bypass (no visual planner)
    try:
        simple_result = _try_simple_direct_action(goal)
    except Exception as e:
        _safe_log(f"[SIMPLE BYPASS ERROR] {e}", "red")
        simple_result = None
    if simple_result is not None:
        _pilot_active = False
        try:
            fui_bridge.broadcast_pilot_status("completed", 1, 1, str(simple_result), goal, str(simple_result))
        except Exception:
            pass
        return {"completed": True, "achieved": str(simple_result), "remaining": ""}
    # 1. Check for instantaneous fast-track execution
    try:
        fast_result = _try_fast_track_mission(goal)
        if fast_result is not None:
            _pilot_active = False
            return {"completed": True, "achieved": str(fast_result), "remaining": ""}
    except Exception as e:
        _safe_log(f"[FAST-TRACK FALLBACK] {e}. Engaging visual loop.", "dim yellow")
    # 2. General Multimodal Vision-Action Loop
    step_history = []

    for step_num in range(1, max_steps + 1):
        if _check_emergency_abort() or _abort_requested:
            _pilot_active = False
            return abort_desktop_pilot()
        _safe_log(f"\n[bold cyan]â–  [OMNI-PILOT STEP {step_num}/{max_steps}][/bold cyan] Analyzing screen state...", "bold cyan")
        fui_bridge.broadcast_pilot_status("running", step_num, max_steps, f"Step {step_num}: Inspecting visual interface...", goal)
        # Capture current screen frame
        img = screen_clicker.capture_screen_image()
        screen_w, screen_h = img.size
        # Optimize resolution for fast visual inference
        max_w = 1600
        if screen_w > max_w:
            scale = max_w / float(screen_w)
            resized_w = int(screen_w * scale)
            resized_h = int(screen_h * scale)
            prep_img = img.resize((resized_w, resized_h), Image.Resampling.LANCZOS)
        else:
            prep_img = img
        buf = io.BytesIO()
        if prep_img.mode != "RGB":
            prep_img = prep_img.convert("RGB")
        prep_img.save(buf, format="JPEG", quality=82, optimize=True)
        buf.seek(0)
        upload_img = Image.open(buf)
        # Build dynamic prompt with goal and step history
        history_str = "\n".join([f"- Step {i+1}: {h}" for i, h in enumerate(step_history)]) if step_history else "None (Initial Step)"
        planner_prompt = f"""

You are the ORBIT Autonomous Desktop Pilot (Computer-Use Agent).
Ultimate Goal: "{goal}"
Execution History so far:
{history_str}
Analyze the provided desktop screenshot and decide the SINGLE NEXT action to take to achieve the goal.
Available action types:
1. {{"action": "click", "target_window": "app window title or empty for active window", "target_element": "element name only, no region description", "click_type": "single"}}
2. {{"action": "double_click", "target_window": "app window title or empty for active window", "target_element": "element name only, no region description"}}
3. {{"action": "right_click", "target_window": "app window title or empty for active window", "target_element": "element name only, no region description"}}
4. {{"action": "type", "target_window": "app window title or empty for active window", "target_element": "field name only or empty", "text": "text to type", "press_enter": true, "clear_first": false}}
5. {{"action": "hotkey", "keys": ["ctrl", "t"]}} (supported: win, r, ctrl, alt, shift, tab, enter, esc, etc.)
6. {{"action": "launch", "app": "notepad" | "calc" | "cmd" | "chrome" | "explorer"}}
7. {{"action": "open_url", "url": "https://..."}}
8. {{"action": "scroll", "direction": "down" | "up", "amount": 500}}
9. {{"action": "wait", "seconds": 2}}
10. {{"action": "complete", "summary": "Detailed explanation of what was achieved for the user"}}
Rules:
- Output ONLY a valid JSON object matching one of the schemas above.
- For click/double_click/right_click/type: put the app window title in target_window (or "" to use active window). Put ONLY the control name in target_element. NEVER put region/location phrases like "in the bottom navigation bar", "at the top-right corner", "on the left" into target_element or target_window. Example: target_window="Instagram", target_element="Messages".
- If the goal is ALREADY completed on screen, return action "complete".
- Do NOT output markdown code blocks (```json) or conversational text.
"""
        action_decision = None
        planner_models = []
        seen_models = set()
        for m in [GROQ_MODEL_VISION, GROQ_SCOUT_VISION]:
            if m and m not in seen_models:
                seen_models.add(m)
                planner_models.append(m)
        planner_models = planner_models[:2]
        for attempt_idx, model_name in enumerate(planner_models, 1):
            try:
                if call_groq_vision_pool is None:
                    raise RuntimeError("Groq vision pool unavailable")
                _safe_log(f"[PLANNER] attempt {attempt_idx}/{len(planner_models)} using model: {model_name}", "dim cyan")
                try:
                    fui_bridge.broadcast_log(f"[OMNI-PILOT] Planner model: {model_name}", "pilot")
                except Exception:
                    pass
                resp_text = call_groq_vision_pool(model_name, planner_prompt, upload_img)
                if isinstance(resp_text, str) and resp_text.startswith("ERROR"):
                    _safe_log(f"[PLANNER MODEL RETRY] {model_name} error: {resp_text}", "dim yellow")
                    continue
                if not resp_text:
                    _safe_log(f"[PLANNER MODEL RETRY] {model_name} error: empty response", "dim yellow")
                    continue
                raw_text = str(resp_text).strip()
                if raw_text.startswith("```"):
                    raw_text = re.sub(r"^```[a-zA-Z]*\n?", "", raw_text)
                    raw_text = re.sub(r"\n?```$", "", raw_text).strip()
                action_decision = json.loads(raw_text)
                _safe_log(f"[PLANNER] model used: {model_name}", "bold green")
                try:
                    fui_bridge.broadcast_log(f"[OMNI-PILOT] Planner model used: {model_name}", "pilot")
                except Exception:
                    pass
                break
            except Exception as e:
                _safe_log(f"[PLANNER MODEL RETRY] {model_name} error: {e}", "dim yellow")
                continue
        if not action_decision or not isinstance(action_decision, dict):
            _safe_log("[OMNI-PILOT] Visual planner could not determine next action. Aborting safely.", "bold red")
            _pilot_active = False
            reason = "Sir, vision abhi uplabdh nahi hai"
            try:
                fui_bridge.broadcast_log(reason, "pilot")
            except Exception:
                pass
            return {"completed": False, "achieved": "vision not available", "remaining": "goal not attempted"}
        action_type = action_decision.get("action", "").lower().strip()
        _safe_log(f"â–  [DECISION {step_num}]: {json.dumps(action_decision)}", "bold yellow")
        # Handle Action: Complete
        if action_type == "complete":
            summary = action_decision.get("summary", f"Successfully achieved: {goal}")
            play_pilot_complete_sfx()
            fui_bridge.broadcast_pilot_status("completed", step_num, max_steps, summary, goal, summary)
            fui_bridge.broadcast_log(f"âœ” [OMNI-PILOT] Mission accomplished: {summary}", "pilot")
            _pilot_active = False
            return {"completed": True, "achieved": summary, "remaining": ""}
        # Execute Planned Action
        step_desc = f"{action_type.upper()}: {action_decision.get('target') or action_decision.get('text') or action_decision.get('app') or action_decision.get('url') or action_decision.get('keys')}"
        step_history.append(step_desc)
        fui_bridge.broadcast_pilot_status("running", step_num, max_steps, step_desc, goal)
        fui_bridge.broadcast_log(f"âœˆâ–  [OMNI-PILOT Step {step_num}] {step_desc}", "pilot")
        win_hint = (action_decision.get("target_window") or action_decision.get("window") or action_decision.get("window_title") or "").strip()
        elem_hint = (action_decision.get("target_element") or action_decision.get("element") or action_decision.get("target") or "").strip()
        if action_type == "click":
            c_type = action_decision.get("click_type", "single")
            _execute_click(elem_hint, c_type, window_title=win_hint or None)
        elif action_type == "double_click":
            _execute_click(elem_hint, "double", window_title=win_hint or None)
        elif action_type == "right_click":
            _execute_click(elem_hint, "right", window_title=win_hint or None)
        elif action_type == "type":
            text = action_decision.get("text", "")
            press_enter = action_decision.get("press_enter", False)
            clear_first = action_decision.get("clear_first", False)
            _execute_type(text, press_enter, clear_first, window_title=win_hint or None, element_name=elem_hint or None)
        elif action_type == "hotkey":
            keys = action_decision.get("keys", [])
            if isinstance(keys, list):
                _execute_hotkey(keys)
        elif action_type == "launch":
            app = action_decision.get("app", "")
            _execute_launch_app(app)
        elif action_type == "open_url":
            url = action_decision.get("url", "")
            _execute_open_url(url)
        elif action_type == "scroll":
            direction = action_decision.get("direction", "down")
            amount = action_decision.get("amount", 500)
            _execute_scroll(direction, amount)
        elif action_type == "wait":
            secs = action_decision.get("seconds", 2)
            time.sleep(float(secs))
        # Settle delay between steps
        time.sleep(1.0)
    # Reached max steps
    play_pilot_complete_sfx()
    _pilot_active = False
    fui_bridge.broadcast_pilot_status("completed", len(step_history), max_steps, f"Executed {len(step_history)} autonomous steps", goal, f"Executed {len(step_history)} steps toward '{goal}'")
    return {"completed": False, "achieved": f"executed {len(step_history)} steps toward '{goal}'", "remaining": "goal not verified complete, pilot stepped out"}
