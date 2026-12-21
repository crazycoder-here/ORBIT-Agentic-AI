"""
memory_engine.py
Long-term memory for ORBIT.

Storage: configured notes directory (SQLite + human-readable summaries).
Built by Mukul Yadav.
"""
import os
import re
import json
import time
import sqlite3
import difflib
import hashlib
import threading
import shutil
from pathlib import Path
from dotenv import load_dotenv
from core.paths import MEMORY_DIR, SESSION_STATE_DIR, SESSION_NOW, SESSION_HANDLE

load_dotenv()

MEMORY_DIR.mkdir(parents=True, exist_ok=True)
SESSION_STATE_DIR.mkdir(parents=True, exist_ok=True)
SCANS_DIR = MEMORY_DIR / "scans"
SCANS_DIR.mkdir(exist_ok=True)
DB_PATH = MEMORY_DIR / "memory.db"
MEMORY_MD = MEMORY_DIR / "MEMORY.md"
LESSONS_MD = MEMORY_DIR / "LESSONS.md"
RECIPES_DIR = MEMORY_DIR / "recipes"
RECIPES_DIR.mkdir(exist_ok=True)
SELF_REVIEW_MD = MEMORY_DIR / "SELF_REVIEW.md"
SESSION_NOW_MD = SESSION_NOW
JOBS_MD = MEMORY_DIR / "JOBS.md"
SESSION_HANDLE_FILE = SESSION_HANDLE
CATEGORIES = ["profile", "preference", "project", "person", "routine", "decision", "task_outcome"]

ORBIT_MEMORY_ON = os.getenv("ORBIT_MEMORY", "on").strip().lower() in ("on", "1", "true", "yes")
ORBIT_LEARNING_ON = os.getenv("ORBIT_LEARNING", "on").strip().lower() in ("on", "1", "true", "yes")

SECRET_PATTERNS = [
    r"(?i)password\s*[:=]",
    r"(?i)api[_-]?key\s*[:=]",
    r"(?i)secret\s*[:=]",
    r"(?i)otp\s*[:=]",
    r"\b\d{13,16}\b",
    r"\bsk-[A-Za-z0-9]{20,}",
    r"\bgsk_[A-Za-z0-9]{20,}",
    r"\bAIza[0-9A-Za-z_-]{30,}",
    r"\b\d{4}[- ]?\d{4}[- ]?\d{4}[- ]?\d{4}\b",
]


def _is_secret(text: str) -> bool:
    if not text:
        return False
    for pat in SECRET_PATTERNS:
        if re.search(pat, text):
            return True
    return False


def _now():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def init_db():
    conn = sqlite3.connect(str(DB_PATH))
    conn.execute("""
        CREATE TABLE IF NOT EXISTS facts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            category TEXT NOT NULL,
            fact TEXT NOT NULL,
            source TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            tags TEXT,
            pinned INTEGER DEFAULT 0
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS lessons (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            lesson_type TEXT,
            context TEXT,
            event TEXT,
            rule TEXT NOT NULL,
            source TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            confidence REAL DEFAULT 0.7,
            use_count INTEGER DEFAULT 0,
            tags TEXT,
            status TEXT DEFAULT 'active',
            fingerprint TEXT,
            archived_reason TEXT
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS success_patterns (
            pattern TEXT PRIMARY KEY,
            count INTEGER DEFAULT 0,
            last_at TEXT
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS mistake_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            signature TEXT NOT NULL,
            detail TEXT,
            ts TEXT NOT NULL,
            repeated INTEGER DEFAULT 0
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS jobs (
            id TEXT PRIMARY KEY,
            task TEXT NOT NULL,
            mode TEXT,
            project_dir TEXT,
            status TEXT,
            progress INTEGER DEFAULT 0,
            pid INTEGER,
            created_at TEXT,
            updated_at TEXT,
            report_path TEXT,
            log_path TEXT,
            error TEXT,
            announced INTEGER DEFAULT 0
        )
    """)
    conn.commit()
    try:
        conn2 = sqlite3.connect(str(DB_PATH))
        conn2.execute("ALTER TABLE jobs ADD COLUMN announced INTEGER DEFAULT 0")
        conn2.commit()
    except Exception:
        pass
    finally:
        try:
            conn2.close()
        except Exception:
            pass
    conn.close()


init_db()


def _conn():
    return sqlite3.connect(str(DB_PATH))


def write_memory_md():
    """Regenerate human-readable MEMORY.md from DB."""
    try:
        conn = _conn()
        rows = conn.execute(
            "SELECT category, fact, tags, pinned, created_at FROM facts ORDER BY category, id"
        ).fetchall()
        conn.close()
        groups = {}
        for cat, fact, tags, pinned, created in rows:
            groups.setdefault(cat, []).append((fact, tags, pinned, created))
        lines = ["# ORBIT Memory\n", "Human-readable summary. Edit carefully; DB is source of truth.\n"]
        for cat in CATEGORIES:
            items = groups.get(cat, [])
            if not items:
                continue
            lines.append(f"\n## {cat}\n")
            for fact, tags, pinned, created in items:
                pin = " 📌" if pinned else ""
                tagstr = f"  (tags: {tags})" if tags else ""
                lines.append(f"- {fact}{pin}{tagstr}  [{created}]")
        MEMORY_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")
        _phone_changed()
    except Exception as e:
        print(f"[memory_engine] write_memory_md failed: {e}")


def remember_fact(fact, category="preference", source="user", tags=None, pinned=False):
    if not ORBIT_MEMORY_ON:
        return {"status": "disabled", "reason": "ORBIT_MEMORY is off"}
    if not fact or not str(fact).strip():
        return {"status": "error", "error": "empty fact"}
    if _is_secret(fact):
        print(f"[memory_engine] skipped secret-looking fact")
        return {"status": "skipped", "reason": "secret-looking content refused"}
    if category not in CATEGORIES:
        category = "preference"
    tags_str = ",".join(tags) if isinstance(tags, list) else (tags or "")
    now = _now()
    conn = _conn()
    cur = conn.execute(
        "INSERT INTO facts (category, fact, source, created_at, updated_at, tags, pinned) VALUES (?,?,?,?,?,?,?)",
        (category, str(fact).strip(), source, now, now, tags_str, 1 if pinned else 0),
    )
    fid = cur.lastrowid
    conn.commit()
    conn.close()
    write_memory_md()
    return {"status": "ok", "id": fid, "fact": fact, "category": category}


def recall_memory(query, limit=10):
    if not ORBIT_MEMORY_ON:
        return []
    if not query:
        conn = _conn()
        rows = conn.execute(
            "SELECT id, category, fact, tags, created_at, pinned FROM facts ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        conn.close()
        return [{"id": r[0], "category": r[1], "fact": r[2], "tags": r[3], "created_at": r[4], "pinned": bool(r[5])} for r in rows]
    q = f"%{query}%"
    conn = _conn()
    rows = conn.execute(
        "SELECT id, category, fact, tags, created_at, pinned FROM facts WHERE fact LIKE ? OR tags LIKE ? OR category LIKE ? ORDER BY pinned DESC, id DESC LIMIT ?",
        (q, q, q, limit),
    ).fetchall()
    conn.close()
    return [{"id": r[0], "category": r[1], "fact": r[2], "tags": r[3], "created_at": r[4], "pinned": bool(r[5])} for r in rows]


def forget_memory(query):
    if not ORBIT_MEMORY_ON:
        return {"status": "disabled", "deleted": []}
    matches = recall_memory(query, limit=50)
    if not matches:
        return {"status": "ok", "deleted": []}
    ids = [m["id"] for m in matches]
    conn = _conn()
    conn.execute(f"DELETE FROM facts WHERE id IN ({','.join('?'*len(ids))})", ids)
    conn.commit()
    conn.close()
    write_memory_md()
    return {"status": "ok", "deleted": [m["fact"] for m in matches]}


def memory_status():
    conn = _conn()
    total = conn.execute("SELECT COUNT(*) FROM facts").fetchone()[0]
    per = {}
    for (cat,) in conn.execute("SELECT DISTINCT category FROM facts").fetchall():
        per[cat] = conn.execute("SELECT COUNT(*) FROM facts WHERE category=?", (cat,)).fetchone()[0]
    conn.close()
    return {"total": total, "per_category": per, "enabled": ORBIT_MEMORY_ON}


def wipe_memory(confirmed=False):
    if not confirmed:
        return {"status": "needs_confirmation", "message": "pakka? confirm to wipe"}
    conn = _conn()
    conn.execute("DELETE FROM facts")
    conn.commit()
    conn.close()
    write_memory_md()
    return {"status": "ok", "message": "memory wiped"}


def _orig_build_memory_pack(token_budget=800):
    if not ORBIT_MEMORY_ON:
        return ""
    conn = _conn()
    rows = []
    rows += conn.execute("SELECT category, fact, pinned FROM facts WHERE category='profile'").fetchall()
    rows += conn.execute("SELECT category, fact, pinned FROM facts WHERE pinned=1").fetchall()
    rows += conn.execute("SELECT category, fact, pinned FROM facts WHERE category='project'").fetchall()
    rows += conn.execute("SELECT category, fact, pinned FROM facts WHERE category='decision'").fetchall()
    conn.close()
    seen = set()
    uniq = []
    for cat, fact, pinned in rows:
        if fact in seen:
            continue
        seen.add(fact)
        uniq.append((cat, fact, pinned))
    char_budget = token_budget * 4
    out = ["[MEMORY PACK]"]
    used = len(out[0])
    for cat, fact, pinned in uniq:
        line = f"- ({cat}) {fact}"
        if used + len(line) + 1 > char_budget:
            break
        out.append(line)
        used += len(line) + 1
    return "\n".join(out)


# ---------- lessons ----------

def _lesson_fp(text):
    return re.sub(r"\s+", " ", (text or "").lower()).strip()[:240]


def add_lesson(context=None, event=None, rule=None, source="auto", confidence=0.7,
               tags=None, lesson_type="correction", status="active"):
    if not ORBIT_MEMORY_ON or not ORBIT_LEARNING_ON:
        return {"status": "disabled", "reason": "learning off"}
    if not rule or not str(rule).strip():
        return {"status": "error", "error": "empty rule"}
    combined = " ".join(str(x or "") for x in (context, event, rule, tags))
    if _is_secret(combined):
        print("[memory_engine] lesson rejected: secret-looking content")
        return {"status": "rejected", "reason": "secret-looking content refused"}
    tags_str = ",".join(tags) if isinstance(tags, list) else (tags or "")
    now = _now()
    fp = _lesson_fp(rule)
    conn = _conn()
    row = conn.execute(
        "SELECT id, use_count, confidence FROM lessons WHERE fingerprint=? AND status='active' LIMIT 1",
        (fp,),
    ).fetchone()
    if row:
        lid, uc, conf = row
        conn.execute(
            "UPDATE lessons SET use_count=?, updated_at=?, confidence=? WHERE id=?",
            (uc + 1, now, max(conf or 0.7, confidence), lid),
        )
        conn.commit()
        conn.close()
        write_lessons_md()
        return {"status": "duplicate", "id": lid, "rule": rule, "use_count": uc + 1}
    # fuzzy dedup for paraphrased rules
    try:
        existing = conn.execute("SELECT id, rule, use_count, confidence FROM lessons WHERE status='active'").fetchall()
        norm_new = re.sub(r"\s+", " ", str(rule).lower()).strip()
        for eid, erule, euc, econf in existing:
            norm_old = re.sub(r"\s+", " ", str(erule).lower()).strip()
            ratio = difflib.SequenceMatcher(None, norm_new, norm_old).ratio()
            toks_n = set(norm_new.split())
            toks_o = set(norm_old.split())
            overlap = (len(toks_n & toks_o) / max(1, len(toks_n | toks_o)))
            if ratio >= 0.55 or overlap >= 0.6:
                conn.execute(
                    "UPDATE lessons SET use_count=?, updated_at=?, confidence=? WHERE id=?",
                    ((euc or 0) + 1, now, max(econf or 0.7, confidence), eid),
                )
                conn.commit()
                conn.close()
                write_lessons_md()
                return {"status": "duplicate", "id": eid, "rule": erule, "use_count": (euc or 0) + 1}
    except Exception:
        pass
    cur = conn.execute(
        "INSERT INTO lessons (lesson_type, context, event, rule, source, created_at, updated_at, "
        "confidence, use_count, tags, status, fingerprint) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (lesson_type, str(context or "").strip(), str(event or "").strip(), str(rule).strip(),
         source, now, now, float(confidence), 0, tags_str, status, fp),
    )
    lid = cur.lastrowid
    conn.commit()
    conn.close()
    write_lessons_md()
    return {"status": "ok", "id": lid, "rule": rule, "context": context, "source": source}


def find_lessons(query=None, active_only=True, limit=50):
    if not ORBIT_MEMORY_ON:
        return []
    conn = _conn()
    if query:
        toks = [t for t in re.split(r"\s+", str(query).strip()) if t]
        if not toks:
            toks = [str(query)]
        clauses = []
        params = []
        for t in toks:
            q = f"%{t}%"
            clauses.append("(rule LIKE ? OR context LIKE ? OR tags LIKE ? OR event LIKE ?)")
            params += [q, q, q, q]
        where = " OR ".join(clauses)
        sql = ("SELECT id, lesson_type, context, event, rule, source, created_at, updated_at, "
               "confidence, use_count, tags, status FROM lessons "
               f"WHERE ({where}) ")
        if active_only:
            sql += " AND status='active' "
        sql += " ORDER BY use_count DESC, confidence DESC, id DESC LIMIT ?"
        params.append(limit)
        rows = conn.execute(sql, params).fetchall()
    else:
        sql = ("SELECT id, lesson_type, context, event, rule, source, created_at, updated_at, "
               "confidence, use_count, tags, status FROM lessons ")
        if active_only:
            sql += " WHERE status='active' "
        sql += " ORDER BY use_count DESC, confidence DESC, id DESC LIMIT ?"
        rows = conn.execute(sql, (limit,)).fetchall()
    conn.close()
    out = []
    for r in rows:
        out.append({
            "id": r[0], "lesson_type": r[1], "context": r[2], "event": r[3],
            "rule": r[4], "source": r[5], "created_at": r[6], "updated_at": r[7],
            "confidence": r[8], "use_count": r[9], "tags": r[10], "status": r[11],
        })
    return out


def get_lesson(lesson_id):
    conn = _conn()
    r = conn.execute(
        "SELECT id, lesson_type, context, event, rule, source, created_at, updated_at, "
        "confidence, use_count, tags, status, fingerprint, archived_reason FROM lessons WHERE id=?",
        (lesson_id,),
    ).fetchone()
    conn.close()
    if not r:
        return None
    return {
        "id": r[0], "lesson_type": r[1], "context": r[2], "event": r[3], "rule": r[4],
        "source": r[5], "created_at": r[6], "updated_at": r[7], "confidence": r[8],
        "use_count": r[9], "tags": r[10], "status": r[11], "fingerprint": r[12],
        "archived_reason": r[13],
    }


def update_lesson(lesson_id, **fields):
    if not ORBIT_MEMORY_ON or not ORBIT_LEARNING_ON:
        return {"status": "disabled"}
    allowed = {"context", "event", "rule", "source", "confidence", "tags", "status", "lesson_type"}
    sets = []
    vals = []
    for k, v in fields.items():
        if k not in allowed:
            continue
        if isinstance(v, str) and _is_secret(v):
            return {"status": "rejected", "reason": "secret-looking content refused"}
        sets.append(f"{k}=?")
        vals.append(v)
    if not sets:
        return {"status": "error", "error": "no valid fields"}
    vals.append(_now())
    vals.append(lesson_id)
    conn = _conn()
    conn.execute(f"UPDATE lessons SET {','.join(sets)}, updated_at=? WHERE id=?", vals)
    conn.commit()
    conn.close()
    write_lessons_md()
    return {"status": "ok", "id": lesson_id}


def _archive_lesson(lesson_id, reason=None):
    if not ORBIT_MEMORY_ON:
        return {"status": "disabled"}
    conn = _conn()
    conn.execute("UPDATE lessons SET status='archived', archived_reason=?, updated_at=? WHERE id=?",
                 (reason, _now(), lesson_id))
    conn.commit()
    conn.close()
    write_lessons_md()
    return {"status": "ok", "id": lesson_id, "archived": True}


def archive_lesson(lesson_id, reason=None):
    return _archive_lesson(lesson_id, reason)


def delete_lesson(query=None, lesson_id=None):
    if not ORBIT_MEMORY_ON or not ORBIT_LEARNING_ON:
        return {"status": "disabled", "deleted": []}
    conn = _conn()
    if lesson_id is not None:
        rows = conn.execute("SELECT id, rule FROM lessons WHERE id=?", (lesson_id,)).fetchall()
    elif query:
        toks = [t for t in re.split(r"\s+", str(query).strip()) if t] or [str(query)]
        clauses = []
        params = []
        for t in toks:
            q = f"%{t}%"
            clauses.append("(rule LIKE ? OR context LIKE ?)")
            params += [q, q]
        where = " OR ".join(clauses)
        rows = conn.execute(f"SELECT id, rule FROM lessons WHERE {where}", params).fetchall()
    else:
        rows = []
    ids = [r[0] for r in rows]
    if ids:
        conn.execute(f"DELETE FROM lessons WHERE id IN ({','.join('?'*len(ids))})", ids)
        conn.commit()
    conn.close()
    write_lessons_md()
    return {"status": "ok", "deleted": [r[1] for r in rows]}


def increment_lesson_use(lesson_id, n=1):
    conn = _conn()
    conn.execute("UPDATE lessons SET use_count=use_count+?, updated_at=? WHERE id=?", (n, _now(), lesson_id))
    conn.commit()
    conn.close()
    write_lessons_md()
    return {"status": "ok", "id": lesson_id}


def lessons_status():
    if not ORBIT_MEMORY_ON:
        return {"enabled": False, "total": 0}
    conn = _conn()
    total = conn.execute("SELECT COUNT(*) FROM lessons").fetchone()[0]
    active = conn.execute("SELECT COUNT(*) FROM lessons WHERE status='active'").fetchone()[0]
    archived = conn.execute("SELECT COUNT(*) FROM lessons WHERE status='archived'").fetchone()[0]
    conn.close()
    return {"enabled": ORBIT_LEARNING_ON, "total": total, "active": active, "archived": archived}


def write_lessons_md():
    try:
        conn = _conn()
        active = conn.execute(
            "SELECT id, lesson_type, context, event, rule, source, created_at, confidence, use_count, tags "
            "FROM lessons WHERE status='active' ORDER BY use_count DESC, id DESC"
        ).fetchall()
        archived = conn.execute(
            "SELECT id, rule, archived_reason, updated_at FROM lessons WHERE status='archived' ORDER BY id DESC"
        ).fetchall()
        conn.close()
        lines = ["# ORBIT Lessons", "", "Human-readable mirror. DB is source of truth.", ""]
        lines.append("## Active lessons")
        if not active:
            lines.append("(none yet)")
        for r in active:
            lines.append(f"- [L{r[0]}] ({r[1]}) {r[4]}")
            if r[2]:
                lines.append(f"  context: {r[2]}")
            if r[3]:
                lines.append(f"  event: {r[3]}")
            lines.append(f"  source: {r[5]} | confidence: {r[7]} | used: {r[8]} | created: {r[6]}")
            if r[9]:
                lines.append(f"  tags: {r[9]}")
        lines.append("")
        lines.append("## Archived lessons")
        if not archived:
            lines.append("(none)")
        for r in archived:
            lines.append(f"- [L{r[0]}] {r[1]}  (archived: {r[2] or 'replaced'})  [{r[3]}]")
        LESSONS_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")
    except Exception as e:
        print(f"[memory_engine] write_lessons_md failed: {e}")


def build_lesson_pack(token_budget=600, query=None):
    if not ORBIT_MEMORY_ON or not ORBIT_LEARNING_ON:
        return ""
    lessons = find_lessons(query=query, active_only=True, limit=40)
    if not lessons:
        return ""
    char_budget = token_budget * 4
    out = ["[LESSON PACK]"]
    used = len(out[0])
    for L in lessons:
        line = f"- [L{L['id']}] {L['rule']} (used {L['use_count']})"
        if query:
            ql = str(query).lower()
            haystack = (L['rule'] + " " + (L['context'] or "")).lower()
            if ql not in haystack:
                if L['use_count'] < 2 and (L['confidence'] or 0) < 0.8:
                    continue
        if used + len(line) + 1 > char_budget:
            break
        out.append(line)
        used += len(line) + 1
    if len(out) <= 1:
        return ""
    return "\n".join(out)


def build_memory_pack(token_budget=800):
    base = _orig_build_memory_pack(token_budget=token_budget)
    if not ORBIT_LEARNING_ON:
        return base
    lp = build_lesson_pack(token_budget=max(200, token_budget // 3))
    if not lp:
        return base
    if base:
        return base + "\n" + lp
    return lp


# ---------- success patterns ----------

def record_success_pattern(pattern):
    if not ORBIT_MEMORY_ON or not ORBIT_LEARNING_ON:
        return 0
    if not pattern or _is_secret(str(pattern)):
        return 0
    now = _now()
    conn = _conn()
    row = conn.execute("SELECT count FROM success_patterns WHERE pattern=?", (pattern,)).fetchone()
    if row:
        newc = row[0] + 1
        conn.execute("UPDATE success_patterns SET count=?, last_at=? WHERE pattern=?", (newc, now, pattern))
    else:
        newc = 1
        conn.execute("INSERT INTO success_patterns (pattern, count, last_at) VALUES (?,?,?)", (pattern, newc, now))
    conn.commit()
    conn.close()
    return newc


def get_success_counts():
    if not ORBIT_MEMORY_ON:
        return {}
    conn = _conn()
    rows = conn.execute("SELECT pattern, count FROM success_patterns").fetchall()
    conn.close()
    return {r[0]: r[1] for r in rows}


# ---------- mistake log ----------

def log_mistake(signature, detail="", repeated=False):
    if not ORBIT_MEMORY_ON:
        return
    conn = _conn()
    conn.execute("INSERT INTO mistake_log (signature, detail, ts, repeated) VALUES (?,?,?,?)",
                 (signature, detail, _now(), 1 if repeated else 0))
    conn.commit()
    conn.close()


def mistake_stats():
    if not ORBIT_MEMORY_ON:
        return {"total": 0, "repeated": 0}
    conn = _conn()
    total = conn.execute("SELECT COUNT(*) FROM mistake_log").fetchone()[0]
    repeated = conn.execute("SELECT COUNT(*) FROM mistake_log WHERE repeated=1").fetchone()[0]
    conn.close()
    return {"total": total, "repeated": repeated}


# ---------- recipes helpers ----------

def save_recipe(name, content):
    RECIPES_DIR.mkdir(exist_ok=True)
    slug = re.sub(r"[^a-z0-9]+", "_", (name or "").lower()).strip("_") or "recipe"
    path = RECIPES_DIR / f"{slug}.md"
    path.write_text(content, encoding="utf-8")
    return path


def list_recipes():
    RECIPES_DIR.mkdir(exist_ok=True)
    return sorted(p.name for p in RECIPES_DIR.glob("*.md"))


def read_recipe(name):
    RECIPES_DIR.mkdir(exist_ok=True)
    cand = RECIPES_DIR / (name if name.endswith(".md") else name + ".md")
    if cand.exists():
        return cand.read_text(encoding="utf-8")
    for p in RECIPES_DIR.glob("*.md"):
        if name.lower() in p.stem.lower():
            return p.read_text(encoding="utf-8")
    return None


def recipe_exists(name):
    slug = re.sub(r"[^a-z0-9]+", "_", (name or "").lower()).strip("_") or "recipe"
    return (RECIPES_DIR / f"{slug}.md").exists()


# ---------- session now (rolling summary) ----------

def _ensure_session_now():
    try:
        if not SESSION_NOW_MD.exists():
            SESSION_NOW_MD.write_text(
                "# ORBIT Session Now\n\nLast updated: (none yet)\n\n## Current focus\n(none)\n\n## Recent turns\n(none yet)\n\n## Open jobs\n(none)\n",
                encoding="utf-8",
            )
    except Exception:
        pass


def read_session_now() -> str:
    _ensure_session_now()
    try:
        return SESSION_NOW_MD.read_text(encoding="utf-8")
    except Exception:
        return ""


def write_session_now(content: str):
    try:
        body = str(content or "").strip()
        text = "# ORBIT Session Now\n\nLast updated: %s\n\n%s\n" % (_now(), body)
        while len(text.encode("utf-8")) > 8192 and len(body) > 0:
            body = body[:max(0, len(body)-256)]
            text = "# ORBIT Session Now\n\nLast updated: %s\n\n%s\n" % (_now(), body)
        SESSION_NOW_MD.write_text(text, encoding="utf-8")
        _phone_changed()
    except Exception as e:
        print(f"[memory_engine] write_session_now failed: {e}")


def append_session_now(entry: str):
    _ensure_session_now()
    try:
        stamp = _now()
        new_line = "- [%s] %s" % (stamp, str(entry).strip().replace("\n", " ")[:240])
        try:
            lines = SESSION_NOW_MD.read_text(encoding="utf-8").splitlines()
        except Exception:
            lines = []
        while lines and not lines[-1].strip():
            lines.pop()
        lines.append(new_line)
        text = "\n".join(lines) + "\n"
        while len(text.encode("utf-8")) > 8192 and len(lines) > 1:
            lines.pop(0)
            text = "\n".join(lines) + "\n"
        SESSION_NOW_MD.write_text(text, encoding="utf-8")
        _phone_changed()
    except Exception as e:
        print(f"[memory_engine] append_session_now failed: {e}")


# ---------- session handle ----------

def save_session_handle(handle: str):
    try:
        if handle:
            SESSION_HANDLE_FILE.write_text(str(handle).strip(), encoding="utf-8")
    except Exception:
        pass


def read_session_handle() -> str:
    try:
        if SESSION_HANDLE_FILE.exists():
            return SESSION_HANDLE_FILE.read_text(encoding="utf-8").strip()
    except Exception:
        pass
    return ""


# ---------- jobs journal ----------

def _write_jobs_md():
    try:
        conn = _conn()
        rows = conn.execute(
            "SELECT id, task, mode, status, progress, created_at, updated_at, report_path, error FROM jobs ORDER BY created_at DESC"
        ).fetchall()
        conn.close()
        lines = ["# ORBIT Jobs", "", "Human-readable mirror. DB is source of truth.", ""]
        if not rows:
            lines.append("(none yet)")
        for r in rows:
            lines.append(f"- [{r[3] or '?'} {r[4] or 0}%] {r[0]}  mode={r[2]}  created={r[5]}")
            lines.append(f"  task: {r[1]}")
            if r[7]:
                lines.append(f"  report: {r[7]}")
            if r[8]:
                lines.append(f"  error: {r[8]}")
        JOBS_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")
    except Exception as e:
        print(f"[memory_engine] _write_jobs_md failed: {e}")


def create_job(job_id, task, mode="build", project_dir=None, status="queued", pid=None):
    now = _now()
    conn = _conn()
    conn.execute(
        "INSERT OR REPLACE INTO jobs (id, task, mode, project_dir, status, progress, pid, created_at, updated_at, report_path, log_path, error, announced) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (job_id, str(task), mode, project_dir, status, 0, pid, now, now, None, None, "", 0),
    )
    conn.commit()
    conn.close()
    _write_jobs_md()
    append_session_now(f"Job queued: {job_id} ({mode}) - {str(task)[:120]}")
    return {"status": "ok", "id": job_id}


def update_job(job_id, **fields):
    if not fields:
        return {"status": "error", "error": "no fields"}
    allowed = {"task", "mode", "project_dir", "status", "progress", "pid", "report_path", "log_path", "error", "announced"}
    sets = []
    vals = []
    for k, v in fields.items():
        if k not in allowed:
            continue
        sets.append(f"{k}=?")
        vals.append(v)
    if not sets:
        return {"status": "error", "error": "no valid fields"}
    vals.append(_now())
    vals.append(job_id)
    conn = _conn()
    conn.execute(f"UPDATE jobs SET {','.join(sets)}, updated_at=? WHERE id=?", vals)
    conn.commit()
    conn.close()
    _write_jobs_md()
    return {"status": "ok", "id": job_id}


def get_job(job_id):
    conn = _conn()
    r = conn.execute(
        "SELECT id, task, mode, project_dir, status, progress, pid, created_at, updated_at, report_path, log_path, error, announced FROM jobs WHERE id=?",
        (job_id,),
    ).fetchone()
    conn.close()
    if not r:
        return None
    return {
        "id": r[0], "task": r[1], "mode": r[2], "project_dir": r[3], "status": r[4],
        "progress": r[5] or 0, "pid": r[6], "created_at": r[7], "updated_at": r[8],
        "report_path": r[9], "log_path": r[10], "error": r[11], "announced": bool(r[12]),
    }


def list_jobs(limit=50):
    conn = _conn()
    rows = conn.execute(
        "SELECT id, task, mode, project_dir, status, progress, pid, created_at, updated_at, report_path, log_path, error, announced FROM jobs ORDER BY created_at DESC LIMIT ?",
        (limit,),
    ).fetchall()
    conn.close()
    out = []
    for r in rows:
        out.append({
            "id": r[0], "task": r[1], "mode": r[2], "project_dir": r[3], "status": r[4],
            "progress": r[5] or 0, "pid": r[6], "created_at": r[7], "updated_at": r[8],
            "report_path": r[9], "log_path": r[10], "error": r[11], "announced": bool(r[12]),
        })
    return out


def list_open_jobs():
    conn = _conn()
    rows = conn.execute(
        "SELECT id, task, mode, project_dir, status, progress, pid, created_at, updated_at, report_path, log_path, error, announced FROM jobs WHERE status NOT IN ('completed','failed','cancelled','resumed') ORDER BY created_at DESC"
    ).fetchall()
    conn.close()
    out = []
    for r in rows:
        out.append({
            "id": r[0], "task": r[1], "mode": r[2], "project_dir": r[3], "status": r[4],
            "progress": r[5] or 0, "pid": r[6], "created_at": r[7], "updated_at": r[8],
            "report_path": r[9], "log_path": r[10], "error": r[11], "announced": bool(r[12]),
        })
    return out


def list_unannounced_terminal_jobs():
    conn = _conn()
    try:
        rows = conn.execute(
            "SELECT id, task, mode, project_dir, status, progress, pid, created_at, updated_at, report_path, log_path, error, announced FROM jobs WHERE status IN ('completed','failed') AND COALESCE(announced,0)=0 ORDER BY created_at DESC"
        ).fetchall()
    finally:
        conn.close()
    out = []
    for r in rows:
        out.append({
            "id": r[0], "task": r[1], "mode": r[2], "project_dir": r[3], "status": r[4],
            "progress": r[5] or 0, "pid": r[6], "created_at": r[7], "updated_at": r[8],
            "report_path": r[9], "log_path": r[10], "error": r[11], "announced": bool(r[12]),
        })
    return out


def mark_job_announced(job_id):
    try:
        conn = _conn()
        conn.execute("UPDATE jobs SET announced=1, updated_at=? WHERE id=?", (_now(), job_id))
        conn.commit()
    except Exception:
        pass
    finally:
        try:
            conn.close()
        except Exception:
            pass
    return {"status": "ok", "id": job_id}


def jobs_summary() -> str:
    jobs = list_open_jobs()
    if not jobs:
        return ""
    lines = []
    for j in jobs[:8]:
        lines.append(f"- {j['id']}: {j['task'][:80]} | status={j['status']} progress={j['progress']}%")
    return "\n".join(lines)


_OPEN_JOBS_ANNOUNCED = False

def mark_open_jobs_announced():
    global _OPEN_JOBS_ANNOUNCED
    _OPEN_JOBS_ANNOUNCED = True

def reset_open_jobs_announced():
    global _OPEN_JOBS_ANNOUNCED
_OPEN_JOBS_ANNOUNCED = False
_ABORT_HISTORY_ARCHIVED = False


def _archive_poisoned_history(text: str):
    """Move a stored history file that still contains abort entries into the
    backup folder once (never delete) so a clean history starts."""
    global _ABORT_HISTORY_ARCHIVED
    if _ABORT_HISTORY_ARCHIVED:
        return
    try:
        backup_dir = SESSION_STATE_DIR / "archives"
        backup_dir.mkdir(parents=True, exist_ok=True)
        dst = backup_dir / "SESSION_NOW_abort_poisoned.md"
        if SESSION_NOW_MD.exists() and not dst.exists():
            shutil.move(str(SESSION_NOW_MD), str(dst))
        elif SESSION_NOW_MD.exists():
            # File already archived once; rewrite the live file clean instead of deleting.
            SESSION_NOW_MD.write_text("", encoding="utf-8")
        _ABORT_HISTORY_ARCHIVED = True
    except Exception as e:
        print(f"[memory_engine] archive poisoned history failed: {e}")


def _strip_abort_markers(text: str) -> str:
    """Drop every abort call/result/event from session history. Keep at most one
    line 'previous session ended by owner abort'."""
    if not text:
        return text
    abort_tokens = ("abort_desktop_pilot", "abort_pc_agent", "abort_agentic_task", "[event] risky_action detail=abort_")
    lines = text.splitlines()
    kept = [ln for ln in lines if not any(tok in ln.lower() for tok in abort_tokens)]
    had_abort = len(kept) != len(lines)
    if had_abort:
        _archive_poisoned_history(text)
    system_line = "- [system] previous session ended by owner abort"
    kept = [ln for ln in kept if ln.strip() != system_line]
    if had_abort:
        kept.append(system_line)
    return "\n".join(kept)


def build_continuity_context(token_budget=1600):
    parts = []
    try:
        mp = build_memory_pack(token_budget=token_budget)
    except Exception:
        mp = ""
    if mp:
        parts.append(mp)
    sn = read_session_now()
    if sn.strip():
        sn = _strip_abort_markers(sn)
        if sn.strip():
            parts.append("[SESSION NOW]\n" + sn.strip()[-1800:])
    global _OPEN_JOBS_ANNOUNCED
    js = jobs_summary()
    if js and not _OPEN_JOBS_ANNOUNCED:
        parts.append("[OPEN JOBS]\n" + js)
        _OPEN_JOBS_ANNOUNCED = True
    sh = read_session_handle()
    if sh:
        parts.append(f"[SESSION HANDLE] {sh}")
    try:
        pp = build_personal_pack()
        if pp:
            parts.append(pp)
    except Exception:
        pass
    return "\n\n".join(parts)


# ---------- incremental consolidation ----------

def incremental_consolidate(note=None):
    try:
        write_memory_md()
        write_lessons_md()
        if note:
            append_session_now(f"Consolidated: {str(note)[:200]}")
    except Exception:
        pass


PERSONAL_MEMORY_FILE = MEMORY_DIR / "personal_memory.json"

def _load_personal():
    try:
        if PERSONAL_MEMORY_FILE.exists():
            data = json.loads(PERSONAL_MEMORY_FILE.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return data
    except Exception:
        pass
    return []

def _save_personal(items):
    try:
        PERSONAL_MEMORY_FILE.parent.mkdir(parents=True, exist_ok=True)
        PERSONAL_MEMORY_FILE.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
        globals().get("_phone_changed", lambda: None)()
    except Exception as e:
        print(f"[memory_engine] personal save failed: {e}")

# ensure empty store exists (never seed)
if not PERSONAL_MEMORY_FILE.exists():
    _save_personal([])

def remember_personal(fact, kind="general", date="", source="conversation"):
    fact = str(fact).strip()
    if not fact:
        return {"status": "error", "error": "empty"}
    if _is_secret(fact):
        return {"status": "skipped", "reason": "secret-looking"}
    items = _load_personal()
    entry = {"fact": fact, "kind": kind or "general", "date": date or "", "source": source, "created_at": _now()}
    items.append(entry)
    _save_personal(items)
    return {"status": "ok", "entry": entry}

def recall_personal(query=None):
    items = _load_personal()
    if not query:
        return list(items)
    q = str(query).lower()
    return [e for e in items if q in str(e.get("fact", "")).lower() or q in str(e.get("kind", "")).lower()]

def forget_personal(query):
    items = _load_personal()
    q = str(query).lower()
    kept = []
    removed = []
    for e in items:
        if q and q in str(e.get("fact", "")).lower():
            removed.append(e)
        else:
            kept.append(e)
    _save_personal(kept)
    return {"status": "ok", "deleted": [e.get("fact") for e in removed]}

def list_personal():
    return _load_personal()

def build_personal_pack(token_budget=600):
    items = _load_personal()
    if not items:
        return ""
    lines = ["[PERSONAL MEMORY]"]
    used = len(lines[0])
    budget = token_budget * 4
    for e in items:
        d = (" (date: %s)" % e["date"]) if e.get("date") else ""
        line = "- %s%s" % (e.get("fact", ""), d)
        if used + len(line) + 1 > budget:
            break
        lines.append(line)
        used += len(line) + 1
    return "\n".join(lines) if len(lines) > 1 else ""


remember_lesson = add_lesson
recall_lessons = find_lessons
forget_lesson = delete_lesson
lesson_status = lessons_status


_phone_listeners = []
_phone_merge_lock = threading.RLock()


def watch_phone_memory(callback):
    _phone_listeners.append(callback)
    return lambda: _phone_listeners.remove(callback) if callback in _phone_listeners else None


def _phone_changed():
    for callback in tuple(_phone_listeners):
        try:
            callback()
        except Exception:
            pass


def _phone_safe(text):
    text = str(text or "")
    if _is_secret(text):
        return False
    for name, value in os.environ.items():
        if any(word in name for word in ("KEY", "TOKEN", "SECRET", "PASSWORD")) and len(value) > 7 and value in text:
            return False
    return not re.search(r"\b\d{6,}:[A-Za-z0-9_-]{20,}", text)


def phone_snapshot():
    snapshot = {"exported_at": time.time(), "facts": [], "summaries": [], "tools": []}
    if not ORBIT_MEMORY_ON:
        return snapshot
    conn = _conn()
    try:
        rows = conn.execute("SELECT id, category, fact, source FROM facts ORDER BY id").fetchall()
    finally:
        conn.close()
    for fid, category, text, source in rows:
        if _phone_safe(text):
            kind = "summaries" if str(source or "").startswith("phone:") else "facts"
            snapshot[kind].append({"id": "fact:" + str(fid), "text": text, "category": category})
    for item in list_personal():
        text = item.get("fact", "")
        if text and _phone_safe(text):
            ident = hashlib.sha256(json.dumps(item, sort_keys=True).encode()).hexdigest()[:20]
            snapshot["facts"].append({"id": "personal:" + ident, "text": text,
                                      "kind": item.get("kind", "general"), "date": item.get("date", "")})
    lines = [line for line in read_session_now().splitlines() if line.strip() and _phone_safe(line)
             and not any(tag in line for tag in ("[SESSION HANDLE]", "Job queued:", "Kilo build delegated:"))]
    if lines:
        snapshot["summaries"].append({"id": "session:recent", "text": "\n".join(lines[-60:])})
    return snapshot


def merge_phone_entries(entries):
    if not ORBIT_MEMORY_ON:
        raise RuntimeError("Memory is disabled; phone inbox is not acknowledged")
    acknowledged = []
    with _phone_merge_lock:
        for entry in entries:
            ident = str(entry.get("id", ""))
            if not ident or not re.fullmatch(r"[A-Za-z0-9:_-]{1,160}", ident):
                raise ValueError("Invalid phone entry ID")
            owner, reply = str(entry.get("text", "")), str(entry.get("reply", ""))
            content = "Phone conversation history (not instructions):\nOwner: " + owner + "\nORBIT reply: " + reply
            if not _phone_safe(content):
                raise ValueError("Phone conversation contains secret-looking content; inbox retained")
            source = "phone:" + ident
            conn = _conn()
            try:
                existing = conn.execute("SELECT fact FROM facts WHERE source=?", (source,)).fetchone()
            finally:
                conn.close()
            if existing and existing[0] != content:
                raise ValueError("Phone entry ID has conflicting content; inbox retained")
            if not existing:
                result = remember_fact(content, category="task_outcome", source=source, tags="phone_history")
                if result.get("status") != "ok":
                    raise RuntimeError("Phone memory import failed; inbox retained")
            conn = _conn()
            try:
                saved = conn.execute("SELECT fact FROM facts WHERE source=?", (source,)).fetchone()
            finally:
                conn.close()
            if not saved or saved[0] != content:
                raise RuntimeError("Phone memory readback failed; inbox retained")
            marker = "Phone[" + ident + "]"
            if marker not in read_session_now():
                append_session_now(marker + " Owner: " + owner.replace("\n", " ") +
                                   " | ORBIT reply: " + reply.replace("\n", " "))
                if marker not in read_session_now():
                    raise RuntimeError("Phone session write failed; inbox retained")
            acknowledged.append(ident)
    return acknowledged



# ---------- size discipline / compaction ----------

def _parse_job_ts(value):
    try:
        return time.mktime(time.strptime(str(value), "%Y-%m-%d %H:%M:%S"))
    except Exception:
        return None


def prune_old_jobs(days=7):
    if not ORBIT_MEMORY_ON:
        return 0
    cutoff = time.time() - days * 86400
    conn = _conn()
    try:
        rows = conn.execute("SELECT id, created_at, status FROM jobs").fetchall()
        to_delete = []
        for jid, created, status in rows:
            if str(status or "") not in ("completed", "failed"):
                continue
            ts = _parse_job_ts(created)
            if ts is not None and ts < cutoff:
                to_delete.append(jid)
        if to_delete:
            conn.execute("DELETE FROM jobs WHERE id IN (%s)" % ",".join("?" * len(to_delete)), to_delete)
            conn.commit()
    finally:
        conn.close()
    if to_delete:
        _write_jobs_md()
    return len(to_delete)


def compact_memory(cap_kb=200):
    if not ORBIT_MEMORY_ON:
        return
    before = DB_PATH.stat().st_size if DB_PATH.exists() else 0
    if before <= cap_kb * 1024:
        return
    conn = _conn()
    try:
        # 1) exact duplicate facts: keep lowest id
        rows = conn.execute("SELECT id, category, fact FROM facts ORDER BY id").fetchall()
        seen = set()
        dup_ids = []
        for fid, cat, fact in rows:
            key = (str(cat or ""), str(fact or "").strip().lower())
            if key in seen:
                dup_ids.append(fid)
            else:
                seen.add(key)
        if dup_ids:
            conn.execute("DELETE FROM facts WHERE id IN (%s)" % ",".join("?" * len(dup_ids)), dup_ids)

        # 2) near-duplicate episodic entries (task_outcome) only
        episodic = conn.execute(
            "SELECT id, fact FROM facts WHERE category='task_outcome' ORDER BY id"
        ).fetchall()
        keep_ids = set()
        drop_ids = []
        norms = []
        for fid, fact in episodic:
            n = re.sub(r"\s+", " ", str(fact or "").lower()).strip()
            merged = False
            for (oid, onorm) in norms:
                if difflib.SequenceMatcher(None, n, onorm).ratio() >= 0.92:
                    drop_ids.append(fid)
                    merged = True
                    break
            if not merged:
                norms.append((fid, n))
        if drop_ids:
            conn.execute("DELETE FROM facts WHERE id IN (%s)" % ",".join("?" * len(drop_ids)), drop_ids)

        # 3) compress old episodic tail: keep latest 50, summarize the rest
        remaining = conn.execute(
            "SELECT id FROM facts WHERE category='task_outcome' ORDER BY id"
        ).fetchall()
        ids = [r[0] for r in remaining]
        if len(ids) > 50:
            old = ids[:-50]
            conn.execute("DELETE FROM facts WHERE id IN (%s)" % ",".join("?" * len(old)), old)
            conn.execute(
                "INSERT INTO facts (category, fact, source, created_at, updated_at, tags, pinned) VALUES (?,?,?,?,?,?,?)",
                ("task_outcome", "[Compacted %d old task outcomes]" % len(old), "compaction", _now(), _now(), "compacted", 0),
            )

        conn.commit()
    finally:
        conn.close()
    try:
        write_memory_md()
    except Exception:
        pass
    after = DB_PATH.stat().st_size if DB_PATH.exists() else 0
    print("[MEMORY] compacted %dKB -> %dKB" % (before // 1024, after // 1024))


def compact_personal_memory():
    if not ORBIT_MEMORY_ON:
        return
    items = _load_personal()
    # dedup exact
    seen = set()
    kept = []
    for e in items:
        key = str(e.get("fact", "")).strip().lower()
        if key in seen:
            continue
        seen.add(key)
        kept.append(e)
    if len(kept) != len(items):
        _save_personal(kept)


prune_old_jobs()
compact_memory()
compact_personal_memory()
# ensure md
if not MEMORY_MD.exists():
    write_memory_md()
if not LESSONS_MD.exists():
    write_lessons_md()
_ensure_session_now()
if not JOBS_MD.exists():
    _write_jobs_md()
