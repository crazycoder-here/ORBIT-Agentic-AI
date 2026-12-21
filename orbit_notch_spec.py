"""Notch UI as data. The agent never writes UI code: it only picks widgets from a fixed list (a small JSON).
Code stays fixed, layouts live in ORBIT_Data/notch_layouts.json, so nothing in the ORBIT folder changes."""
import json, os, re, time
from pathlib import Path

DATA = Path(os.environ.get("ORBIT_DATA", r"C:\Users\mukul\ORBIT_Data"))
CACHE = DATA / "notch_layouts.json"
MAX_WIDGETS = 6
# widget name -> props it may carry. The notch code draws each one; unknown names are dropped.
WIDGETS = {
    "stop": [], "pause": [], "takeover": [], "undo": [], "changes": [], "feed": [], "mini_chat": [],
    "media": [], "volume": [], "task_list": [],
    "status_line": ["text"], "text": ["text"], "approve_card": ["text"],
    "progress": ["value"], "timer": ["seconds"],
}
_BASE = {
    "idle": [{"w": "status_line", "text": "ORBIT ready"}],
    "working": [{"w": "status_line"}, {"w": "progress"}, {"w": "pause"}, {"w": "feed"}, {"w": "mini_chat"}],
    "approval": [{"w": "approve_card"}],
}


def default(kind):
    return {"mode": kind, "widgets": [{"w": "stop"}] + json.loads(json.dumps(_BASE.get(kind, _BASE["idle"])))}


def validate(layout):
    """-> (clean_layout, problems). Unknown widgets/props dropped, duplicates dropped, 'stop' always first.
    (The notch must also draw Stop by itself no matter what the layout says - this is the second guard.)"""
    if not isinstance(layout, dict) or not isinstance(layout.get("widgets"), list):
        return default("idle"), ["widgets list missing"]
    problems, out = [], []
    for it in layout["widgets"]:
        name = it.get("w") if isinstance(it, dict) else None
        if name not in WIDGETS:
            problems.append(f"unknown widget {name!r}")
            continue
        if name == "stop" or any(o["w"] == name for o in out):
            continue
        clean = {"w": name}
        for k in WIDGETS[name]:
            v = it.get(k)
            if isinstance(v, str):
                clean[k] = v[:80]
            elif isinstance(v, (int, float)) and not isinstance(v, bool):
                clean[k] = v
        out.append(clean)
    if len(out) > MAX_WIDGETS - 1:
        problems.append("too many widgets, extra ones dropped")
    mode = re.sub(r"[^a-z0-9_ -]", "", str(layout.get("mode", "custom")).lower())[:30] or "custom"
    return {"mode": mode, "widgets": [{"w": "stop"}] + out[:MAX_WIDGETS - 1]}, problems


# ---------- cache / pins / rejections ----------

def _load():
    try:
        d = json.loads(CACHE.read_text("utf-8"))
    except (OSError, ValueError):
        d = {}
    return {"layouts": d.get("layouts", {}), "pinned": d.get("pinned", {}), "rejected": d.get("rejected", [])}


def _save(d):
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    CACHE.write_text(json.dumps(d, ensure_ascii=False), "utf-8")


def cache_put(key, layout):
    d = _load()
    d["layouts"][key] = layout
    while len(d["layouts"]) > 200:
        d["layouts"].pop(next(iter(d["layouts"])))  # oldest first
    _save(d)


def pin(key, layout):
    d = _load()
    d["pinned"][key] = layout
    _save(d)


def unpin(key):
    d = _load()
    d["pinned"].pop(key, None)
    _save(d)


def reject(key):
    """Mukul said Nahi: never propose a layout for this app again."""
    d = _load()
    d["layouts"].pop(key, None)
    if key not in d["rejected"]:
        d["rejected"].append(key)
    _save(d)


# ---------- LLM proposals ----------

def layout_prompt(ctx):
    """Only the app name goes out - never window titles (they can hold private text)."""
    app = {"app": ctx.get("exe") or ctx.get("key", "")}
    return ("You design a tiny notch UI for the app below. Reply with JSON only, no text around it: "
            '{"mode": "<short name>", "widgets": [{"w": "<name>", ...props}]}. '
            f"Allowed widgets and their props: {json.dumps(WIDGETS)}. "
            f"Use at most {MAX_WIDGETS - 1} widgets and skip 'stop' (it is always added). Context: {json.dumps(app)}")


def parse_llm(text):
    m = re.search(r"\{.*\}", text or "", re.S)
    try:
        return json.loads(m.group(0)) if m else None
    except ValueError:
        return None


def resolve(ctx, llm=None):
    """ctx = {'key': 'chrome.exe', 'kind': 'app'|'working'|'approval'|'idle', 'exe': ...}
    -> (layout, why, status). status 'proposal' = new LLM-made layout waiting for Mukul's OK
    (on Haan: cache_put(key, layout); on Nahi: reject(key)). llm = function(prompt) -> text, called only for unseen apps."""
    from orbit_guard import is_approved
    d, key = _load(), ctx.get("key", "")
    if key in d["pinned"]:
        return d["pinned"][key], "pinned", "applied"
    if ctx.get("kind") in _BASE:
        return default(ctx["kind"]), ctx["kind"], "applied"
    if key in d["layouts"]:
        return d["layouts"][key], "cached for this app", "applied"
    if llm is None or key in d["rejected"] or not key:
        return default("idle"), "no layout for this app", "applied"
    try:
        raw = parse_llm(llm(layout_prompt(ctx)))
    except Exception:
        raw = None
    if not isinstance(raw, dict):
        return default("idle"), "llm layout invalid, using idle", "applied"
    layout, problems = validate(raw)
    why = "new layout for " + key + (" (fixed: " + "; ".join(problems) + ")" if problems else "")
    if is_approved("notch_mode"):
        cache_put(key, layout)
        return layout, why, "applied"
    return layout, why, "proposal"


class Debounce:
    """Call ok(key) on every poll tick. True only when the layout key changed and enough time passed
    (a skipped change is simply retried on the next tick). urgent=True (approval cards) skips the wait."""

    def __init__(self, gap=3.0):
        self.gap, self.last, self.key = gap, 0.0, None

    def ok(self, key, urgent=False):
        now = time.monotonic()
        if key == self.key or (not urgent and now - self.last < self.gap):
            return False
        self.key, self.last = key, now
        return True
