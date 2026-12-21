"""Edit safety for ORBIT's file work: protected zones, ask-or-allow, one-file checkpoints, change log, undo.
Every file-editing tool must go through safe_write / safe_delete - that is what makes silent autonomy safe.
Owner-only stops (UPI PIN, login OTP, CAPTCHA) are NOT handled here; they stay in ORBIT's own laws."""
import difflib, json, os, shutil, time, uuid
from datetime import datetime, timedelta
from pathlib import Path

DATA = Path(os.environ.get("ORBIT_DATA", r"C:\Users\mukul\ORBIT_Data"))
HOME = os.environ.get("ORBIT_HOME", r"C:\Users\mukul\OneDrive\Documents\Desktop\orbit\ORBIT")
PROTECTED = [HOME, r"C:\Windows", r"C:\Program Files", r"C:\Program Files (x86)"]
PROTECTED_NAMES = {".env", "start_orbit.bat"}
MAX_BACKUP = 20 * 1024 * 1024  # disk is tight: bigger files are not copied
KEEP_DAYS = 2                  # today + previous 2 days, same as session data
CP, LOG, APPR = DATA / "checkpoints", DATA / "changes.jsonl", DATA / "approvals.json"


def _norm(p):
    return os.path.normcase(os.path.realpath(p))


def is_protected(path):
    p = _norm(path)
    if os.path.basename(p).lower() in PROTECTED_NAMES:
        return True
    for root in map(_norm, PROTECTED):
        try:
            if os.path.commonpath([p, root]) == root:
                return True
        except ValueError:
            pass  # different drive
    return False


# ---------- approvals: a category Mukul said yes to is never asked again ----------

def _approved():
    try:
        return json.loads(APPR.read_text("utf-8"))
    except (OSError, ValueError):
        return []


def is_approved(category):
    return category in _approved()


def approve(category):
    a = _approved()
    if category not in a:
        APPR.parent.mkdir(parents=True, exist_ok=True)
        APPR.write_text(json.dumps(a + [category]), "utf-8")


def decide(kind, path=None, confidence=1.0, category=None):
    """-> ('allow' | 'ask', reason). Protected zones always ask, no memory for those."""
    if path and is_protected(path):
        return "ask", "protected zone"
    if kind == "new_feature" and not is_approved(category or "new_feature"):
        return "ask", "kuch naya banane wala hai"
    if kind == "delete" and path and os.path.isdir(path):
        return "ask", "poora folder delete ho raha hai"
    if confidence < 0.6:
        return "ask", "ORBIT ko pakka nahi hai"
    return "allow", ""


# ---------- change log ----------

def _entries():
    try:
        lines = LOG.read_text("utf-8").splitlines()
    except OSError:
        return []
    out = []
    for ln in lines:
        try:
            out.append(json.loads(ln))
        except ValueError:
            pass
    return out


def _log(e):
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(e, ensure_ascii=False) + "\n")


def _entry(cid):
    return next((e for e in _entries() if e["id"] == cid and "path" in e and "undo_of" not in e), None)


def checkpoint(path, why="", allow_big=False):
    """Copy the one file about to change. Returns change id, or None if too big (and not allow_big)."""
    p = Path(path)
    existed = p.is_file()
    big = existed and p.stat().st_size > MAX_BACKUP
    if big and not allow_big:
        return None
    cid, backup = uuid.uuid4().hex[:8], ""
    if existed and not big:
        d = CP / datetime.now().strftime("%Y-%m-%d")
        d.mkdir(parents=True, exist_ok=True)
        backup = str(d / f"{cid}_{p.name}")
        shutil.copy2(p, backup)
    _log({"id": cid, "ts": time.time(), "path": str(p), "backup": backup, "existed": existed, "why": why})
    return cid


def _read(p):
    try:
        with open(p, encoding="utf-8", newline="") as f:
            return f.read()
    except (OSError, UnicodeDecodeError):
        return None


def diff(cid):
    e = _entry(cid)
    if not e:
        return ""
    old = _read(e["backup"]) if e["backup"] else ""
    new = _read(e["path"]) if os.path.exists(e["path"]) else ""
    if old is None or new is None:
        return "(binary ya padhi nahi ja sakti)"
    # Windows CRLF vs safe_write LF is not a content edit: compare logical lines.
    old = old.replace('\r\n', '\n').replace('\r', '\n')
    new = new.replace('\r\n', '\n').replace('\r', '\n')
    return "".join(difflib.unified_diff(old.splitlines(True), new.splitlines(True), "before", "after"))[:20000]


def summary(cid):
    lines = diff(cid).splitlines()
    add = sum(1 for l in lines if l.startswith("+") and not l.startswith("+++"))
    rem = sum(1 for l in lines if l.startswith("-") and not l.startswith("---"))
    return f"+{add} -{rem} lines"


# ---------- the two entry points for tools ----------

def safe_write(path, text, why="", confidence=1.0, approved=False):
    """-> {'status': 'done', 'change_id', 'summary'} or {'status': 'ask', 'reason'}.
    On 'ask' nothing is written; after Mukul approves, call again with approved=True."""
    if not approved:
        verdict, reason = decide("edit", path, confidence)
        if verdict == "ask":
            return {"status": "ask", "reason": reason}
    cid = checkpoint(path, why, allow_big=approved)
    if cid is None:
        return {"status": "ask", "reason": "badi file hai, backup nahi ban sakta"}
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".orbit_tmp")
    with open(tmp, "w", encoding="utf-8", newline="") as f:  # newline="" keeps the file's own line endings
        f.write(text)
    os.replace(tmp, p)
    return {"status": "done", "change_id": cid, "summary": summary(cid)}


def safe_delete(path, why="", approved=False):
    if not approved:
        verdict, reason = decide("delete", path)
        if verdict == "ask":
            return {"status": "ask", "reason": reason}
    cid = checkpoint(path, why, allow_big=approved)
    if cid is None:
        return {"status": "ask", "reason": "badi file hai, backup nahi ban sakta"}
    if os.path.isdir(path):
        shutil.rmtree(path)
    else:
        os.remove(path)
    return {"status": "done", "change_id": cid}


def undo(cid):
    e = _entry(cid)
    if not e:
        return {"status": "error", "reason": "change nahi mila (2 din baad purane delete ho jaate hain)"}
    if any(x.get("undo_of") == cid for x in _entries()):
        return {"status": "error", "reason": "ye pehle hi undo ho chuka hai"}
    if e["existed"]:
        if not e["backup"] or not os.path.exists(e["backup"]):
            return {"status": "error", "reason": "is change ka backup nahi hai"}
        Path(e["path"]).parent.mkdir(parents=True, exist_ok=True)  # folder gone ho jaye to undo phir bhi chalna chahiye
        shutil.copy2(e["backup"], e["path"])
    elif os.path.exists(e["path"]):
        os.remove(e["path"])  # file was created by ORBIT, undo = remove it
    _log({"id": uuid.uuid4().hex[:8], "ts": time.time(), "path": e["path"], "undo_of": cid})
    return {"status": "done"}


def changes():
    """Newest first, for the Changes panel."""
    ents = _entries()
    undone = {e["undo_of"] for e in ents if "undo_of" in e}
    rows = [{"id": e["id"], "ts": e["ts"], "path": e["path"], "why": e.get("why", ""), "undone": e["id"] in undone}
            for e in ents if "undo_of" not in e]
    return sorted(rows, key=lambda r: r["ts"], reverse=True)


def prune():
    """Run at startup: drop checkpoints and log lines older than today + previous KEEP_DAYS days."""
    cutoff = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=KEEP_DAYS)
    if CP.exists():
        for d in CP.iterdir():
            try:
                if datetime.strptime(d.name, "%Y-%m-%d") < cutoff:
                    shutil.rmtree(d)
            except ValueError:
                pass
    keep = [e for e in _entries() if e.get("ts", 0) >= cutoff.timestamp()]
    if LOG.exists():
        LOG.write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in keep), "utf-8")
