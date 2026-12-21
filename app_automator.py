"""app_automator.py — Opens a desktop app and types a document into it.

Rebuild v2: the original "document" was canned boilerplate — the same
fixed text with the topic name pasted in, padded by repeating one
paragraph until the word count matched. v2 generates REAL content on the
topic via model_router ("writer"); if generation fails, nothing is typed
(an honest log line instead of a fake document). The typing machinery
(focus-locked, word-by-word clipboard paste) is unchanged. GUI libraries
are imported lazily so the module loads anywhere.
"""

import subprocess
import threading
import time

APP_TARGETS = {
    "notepad": {"cmd": "notepad.exe", "title": "Notepad"},
    "word": {"cmd": "start winword", "title": "Word"},
    "powerpoint": {"cmd": "start powerpnt", "title": "PowerPoint"},
    "calc": {"cmd": "calc.exe", "title": "Calculator"},
}

_MODE_STRUCTURE = {
    "essay": "a title line, an introduction, 2-3 body paragraphs and a short conclusion",
    "report": "a title line, an executive summary, 3 headed sections with real content, and a closing line",
    "letter": "a salutation, 2-3 body paragraphs and a polite sign-off (no fake names or addresses)",
    "notes": "a title line and tight bullet points",
}


def generate_stunning_document(topic, word_count=150, mode="essay") -> str:
    """Real model-written document on the topic; "" when generation fails."""
    clean_topic = (topic or "").strip() or "a topic of your choice"
    if mode not in _MODE_STRUCTURE:
        mode = "essay"
    prompt = (
        f"Write a {mode} on the topic: {clean_topic}. Structure: {_MODE_STRUCTURE[mode]}. "
        f"Length: about {word_count} words (within 20 percent). Plain text only — no markdown, "
        "no asterisks, no hash headings. Write real, specific content about the topic; "
        "no generic filler, no repeated sentences."
    )
    try:
        import model_router
        result = model_router.route("writer", prompt)
    except Exception:
        return ""
    if not result or not result.ok:
        return ""
    return (result.text or "").strip()


def ensure_target_focused(target_title) -> bool:
    """Verifies and forces the target window into the foreground."""
    try:
        import pygetwindow as gw
        windows = [w for w in gw.getAllWindows() if target_title.lower() in (w.title or "").lower()]
        if not windows:
            return False
        win = windows[0]
        if getattr(win, "isMinimized", False):
            win.restore()
        win.activate()
        time.sleep(0.15)
        return True
    except Exception:
        return False


def fast_ghost_type(text, target_title, word_delay=0.012, line_delay=0.04):
    """Types into the target application with focus safety locks."""
    import pyautogui
    import pyperclip
    for line in text.split("\n"):
        if not ensure_target_focused(target_title):
            print(f"[AUTOMATOR] Target window '{target_title}' lost focus. Halting injection to protect active window.")
            return
        if not line.strip():
            pyautogui.press("enter")
            continue
        if "===" in line or "---" in line:
            pyperclip.copy(line)
            pyautogui.hotkey("ctrl", "v")
            pyautogui.press("enter")
            time.sleep(0.03)
            continue
        words = line.split()
        for i, word in enumerate(words):
            pyperclip.copy(word + (" " if i < len(words) - 1 else ""))
            pyautogui.hotkey("ctrl", "v")
            time.sleep(word_delay)
        pyautogui.press("enter")
        time.sleep(line_delay)


def _compose_worker(target_key, topic, word_count, mode):
    """Background worker: spawn the app, focus it, generate, type."""
    app_meta = APP_TARGETS[target_key]
    try:
        subprocess.Popen(app_meta["cmd"], shell=True)
        time.sleep(1.2)
    except Exception:
        subprocess.Popen(APP_TARGETS["notepad"]["cmd"], shell=True)
        time.sleep(1.2)
    if not ensure_target_focused(app_meta["title"]):
        print(f"[AUTOMATOR] Unable to acquire focus on {app_meta['title']}.")
        return
    document = generate_stunning_document(topic, word_count=int(word_count), mode=mode)
    if not document:
        print("[AUTOMATOR] Document generation failed; nothing was typed.")
        return
    fast_ghost_type(document, target_title=app_meta["title"], word_delay=0.012, line_delay=0.03)


def open_and_compose(app_name, topic, word_count=150, mode="essay") -> str:
    """Dispatches the composition task to a background worker; returns at once."""
    raw_app = (app_name or "").strip().lower() or "notepad"
    target_key = "notepad"
    for key in APP_TARGETS:
        if key in raw_app:
            target_key = key
            break
    app_meta = APP_TARGETS[target_key]
    threading.Thread(target=_compose_worker, args=(target_key, topic, word_count, mode), daemon=True).start()
    return f"Dispatching background automation: Opening {app_meta['title']} and composing {word_count} words on '{topic}' rightnow, sir."


__all__ = ["open_and_compose", "generate_stunning_document", "ensure_target_focused", "fast_ghost_type", "APP_TARGETS"]
