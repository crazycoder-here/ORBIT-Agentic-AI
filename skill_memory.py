r"""skill_memory.py - ORBIT learning layer: reusable skills from real agentic work.

Data lives OUTSIDE ORBIT at C:\Users\mukul\ORBIT_Data\skills\ (one .md per skill
+ skills_index.json). Mechanism lives in ORBIT; learned data never written inside ORBIT.
"""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

SKILLS_DIR = Path(r"C:\Users\mukul\ORBIT_Data\skills")
INDEX_PATH = SKILLS_DIR / "skills_index.json"

_SECRET_PATTERNS = [
    re.compile(r"\b\d{4,8}\b"),  # otp/pin-like numeric runs
    re.compile(r"(?i)\b(password|passwd|pwd|otp|pin|secret|token|api[_-]?key|bearer|sessionid|auth)\b\s*[:=]?\s*\S+"),
    re.compile(r"(?i)\b(otp|pin|password|passwd)\b"),
]
_SECRET_KEYS = {"password", "passwd", "pwd", "otp", "pin", "secret", "token", "api_key", "apikey", "bearer", "authorization", "sessionid"}


def _ensure_dir():
    SKILLS_DIR.mkdir(parents=True, exist_ok=True)


def _load_index():
    _ensure_dir()
    if INDEX_PATH.exists():
        try:
            data = json.loads(INDEX_PATH.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("skills"), list):
                return data
        except Exception:
            pass
    return {"version": 1, "skills": []}


def _save_index(idx):
    _ensure_dir()
    tmp = INDEX_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(idx, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, INDEX_PATH)


def _slug(text):
    s = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return s[:60] or "skill"


def _tokenize(text):
    stop = {"the", "a", "an", "to", "for", "and", "or", "in", "on", "of", "with", "me", "sir",
            "karo", "kar", "do", "se", "ko", "ka", "ki", "ke", "hai", "ho", "tha", "task", "goal"}
    words = re.findall(r"[a-z0-9]+", (text or "").lower())
    return [w for w in words if len(w) > 1 and w not in stop]


def _kw_overlap(a, b):
    sa, sb = set(_tokenize(a)), set(_tokenize(b))
    if not sa or not sb:
        return 0.0
    inter = len(sa & sb)
    return inter / max(1, min(len(sa), len(sb)))


def find_matching_skill(goal):
    idx = _load_index()
    best, best_score = None, 0.0
    for item in idx.get("skills", []):
        hay = " ".join([item.get("name", ""), item.get("trigger", ""), " ".join(item.get("keywords", []))])
        score = _kw_overlap(goal, hay)
        if score > best_score:
            best_score, best = score, item
    if best and best_score >= 0.45:
        path = SKILLS_DIR / best.get("file", "")
        if path.exists():
            try:
                content = path.read_text(encoding="utf-8")
            except Exception:
                content = ""
            return {"skill": best, "score": best_score, "content": content, "path": str(path)}
    return None


def parse_skill_md(text):
    name = ""
    trigger = ""
    steps = []
    pitfalls = []
    last_verified = ""
    section = ""
    for raw in (text or "").splitlines():
        line = raw.rstrip()
        stripped = line.strip()
        if stripped.startswith("# "):
            name = stripped[2:].strip()
            continue
        low = stripped.lower()
        if low.startswith("## kab use karein"):
            section = "trigger"; continue
        if low.startswith("## steps"):
            section = "steps"; continue
        if low.startswith("## pitfalls"):
            section = "pitfalls"; continue
        if low.startswith("## last_verified") or low.startswith("last_verified"):
            section = "lv"
            m = re.search(r"(\d{4}-\d{2}-\d{2})", stripped)
            if m:
                last_verified = m.group(1)
            continue
        if not stripped or stripped.startswith("---"):
            continue
        if section == "trigger" and not trigger:
            trigger = stripped.lstrip("- ").strip()
        elif section == "steps":
            m = re.match(r"^\d+[.)]\s+(.*)", stripped)
            if m:
                steps.append(m.group(1).strip())
            elif stripped.startswith("- "):
                steps.append(stripped[2:].strip())
        elif section == "pitfalls":
            m = re.match(r"^\d+[.)]\s+(.*)", stripped)
            item = m.group(1).strip() if m else stripped.lstrip("- ").strip()
            if item:
                pitfalls.append(item)
        elif section == "lv":
            m = re.search(r"(\d{4}-\d{2}-\d{2})", stripped)
            if m:
                last_verified = m.group(1)
    return {"name": name, "trigger": trigger, "steps": steps, "pitfalls": pitfalls, "last_verified": last_verified}


def _redact(text):
    if text is None:
        return ""
    s = str(text)
    # remove obvious key=value secrets
    s = re.sub(r"(?i)\b(password|passwd|pwd|otp|pin|secret|token|api[_-]?key|bearer|authorization|sessionid)\b\s*[:=]\s*[^\s,;]+", r"\1: [REDACTED]", s)
    # long numeric sequences that look like otp/pin/account numbers in sensitive context
    s = re.sub(r"(?i)\b(otp|pin|passcode|verification code)\b[^\d]{0:20}\d{4,8}\b", lambda m: re.sub(r"\d{4,8}", "[REDACTED]", m.group(0)), s)
    # standalone 4-8 digit token when labeled nearby was handled; avoid over-redacting normal counts by only redacting if secret keyword in same chunk
    return s.strip()


def _has_secret_value(text):
    s = str(text or "")
    if re.search(r"(?i)\b(password|passwd|pwd|api[_-]?key|bearer|authorization|sessionid|secret|token)\b\s*[:=]\s*\S+", s):
        return True
    if re.search(r"(?i)\b(otp|pin|passcode|verification code)\b[^\d]{0:20}\d{4,8}\b", s):
        return True
    return False


def _sanitize_step(step):
    s = str(step or "").strip()
    if _has_secret_value(s):
        # genericize
        if re.search(r"(?i)otp|verification code", s):
            return "owner se OTP lo aur verify karo"
        if re.search(r"(?i)pin|passcode", s):
            return "owner se PIN/passcode lo"
        if re.search(r"(?i)password|passwd|pwd", s):
            return "owner se credential lo (value store mat karo)"
        return "owner se required secret lo (value store mat karo)"
    return _redact(s)


def _sanitize_pitfall(text):
    s = str(text or "").strip()
    if _has_secret_value(s):
        return "secret value ko skill me save mat karo; owner se runtime me lo"
    return _redact(s)


def _render_skill(name, trigger, steps, pitfalls, last_verified):
    lines = [f"# {name}", "", "## kab use karein", trigger.strip() or name, "", "## steps"]
    for i, st in enumerate(steps, 1):
        lines.append(f"{i}. {st}")
    if not steps:
        lines.append("1. Goal ko verify karke complete karo")
    lines += ["", "## pitfalls"]
    for p in pitfalls:
        lines.append(f"- {p}")
    if not pitfalls:
        lines.append("- Koi specific pitfall abhi record nahi hua")
    lines += ["", f"## last_verified: {last_verified}", ""]
    return "\n".join(lines)


def _infer_name(goal):
    g = re.sub(r"\s+", " ", (goal or "").strip())
    g = re.sub(r"^(sir\s*,?\s*)", "", g, flags=re.I)
    words = [w for w in re.findall(r"[A-Za-z0-9]+", g) if len(w) > 1][:6]
    name = " ".join(words).strip() or "Agentic Task Skill"
    return name[:80]


def _extract_steps_from_history(history, plan):
    steps = []
    seen = set()
    for h in history:
        # h like "tool -> observation"
        tool = (h.split("->", 1)[0] or "").strip()
        obs = (h.split("->", 1)[1] or "").strip() if "->" in h else ""
        if not tool or tool == "finish":
            continue
        if obs.startswith("ERROR"):
            continue
        line = _history_step(tool, obs)
        line = _sanitize_step(line)
        key = line.lower()
        if line and key not in seen:
            seen.add(key)
            steps.append(line)
    if not steps:
        for p in plan[:6]:
            s = _sanitize_step(p)
            if s and s.lower() not in seen:
                seen.add(s.lower()); steps.append(s)
    return steps[:8]


def _history_step(tool, obs):
    t = (tool or "").strip()
    o = (obs or "").strip().replace("\n", " ")
    o_short = o[:120]
    if t == "write_file":
        m = re.search(r"OK:\s*(.+?)\s+likhi gayi", o)
        if m:
            return f"`{m.group(1).strip()}` file workspace me likho aur size verify karo"
        return "workspace me required file likho aur verify karo"
    if t == "read_file":
        return "file read karke expected content verify karo"
    if t == "list_files":
        return "workspace files list karke required file confirm karo"
    if t == "rename_file":
        m = re.search(r"renamed to\s+(.+?)\s*\(verified\)", o, re.I)
        if m:
            return f"file rename karke `{m.group(1).strip()}` verify karo"
        return "file rename/move karke verify karo"
    if t == "run_command":
        return "required command workspace me chalao aur exit/output verify karo"
    if t == "undo_last_change":
        return "galat change ho to last guarded change undo karo"
    if t == "team_task":
        return "zarurat ho to subtask team ko delegate karo aur result verify karo"
    return f"{t} tool use karke result verify karo"


def _extract_pitfalls(history, result_text, had_retry):
    pits = []
    seen = set()
    for h in history:
        if "->" not in h:
            continue
        tool, obs = h.split("->", 1)
        obs = obs.strip()
        if not obs.startswith("ERROR") and "STUCK" not in obs and "CHECKLIST" not in obs:
            continue
        p = _sanitize_pitfall(f"{tool.strip()} me issue aaya: {obs[:140]}")
        k = p.lower()
        if k not in seen:
            seen.add(k); pits.append(p)
    if had_retry and not pits:
        pits.append("pehla attempt/fail aaya tha; observation padhkar alternate route lo")
    rt = str(result_text or "")
    if "ata" in rt.lower() or "fail" in rt.lower():
        # don't duplicate generic fail; only if useful
        pass
    return pits[:5]


def _should_learn(goal, plan, history, had_retry):
    # one-step simple tasks never create skills
    successful_tools = []
    for h in history:
        if "->" not in h:
            continue
        tool, obs = h.split("->", 1)
        if tool.strip() == "finish":
            continue
        if not obs.strip().startswith("ERROR"):
            successful_tools.append(tool.strip())
    step_count = max(len(plan), len(successful_tools), len([h for h in history if "->" in h]))
    if step_count < 3 and not had_retry:
        return False, "one-step/simple"
    # plausibly repeatable: has tool/workspace action pattern
    repeatable = bool(successful_tools) or bool(plan)
    if not repeatable:
        return False, "not-repeatable"
    return True, "ok"


def learn_from_agentic(goal, plan, history, ok, result_text):
    _ensure_dir()
    had_retry = any(("ERROR" in h) or ("STUCK" in h) or ("CHECKLIST" in h) or ("NOTE: is step par 2 koshish fail" in h) for h in history)
    should, reason = _should_learn(goal, plan, history, had_retry)
    if not should:
        return {"learned": False, "reason": reason}

    idx = _load_index()
    match = find_matching_skill(goal)
    now = time.strftime("%Y-%m-%d")
    steps = _extract_steps_from_history(history, plan)
    pitfalls = _extract_pitfalls(history, result_text, had_retry)
    if not ok and not pitfalls:
        pitfalls = ["task fail hua; is route ko blindly repeat mat karo, observation se alternate try karo"]

    if match:
        item = match["skill"]
        old = parse_skill_md(match.get("content", ""))
        merged_steps = []
        seen = set()
        for s in old.get("steps", []) + steps:
            ss = _sanitize_step(s)
            k = ss.lower()
            if ss and k not in seen:
                seen.add(k); merged_steps.append(ss)
        merged_pits = []
        seenp = set()
        for p in old.get("pitfalls", []) + pitfalls:
            pp = _sanitize_pitfall(p)
            k = pp.lower()
            if pp and k not in seenp:
                seenp.add(k); merged_pits.append(pp)
        name = old.get("name") or item.get("name") or _infer_name(goal)
        trigger = old.get("trigger") or item.get("trigger") or goal[:120]
        content = _render_skill(name, trigger, merged_steps[:10], merged_pits[:8], now)
        path = SKILLS_DIR / item.get("file")
        path.write_text(content, encoding="utf-8")
        item["name"] = name
        item["trigger"] = trigger
        item["keywords"] = sorted(set(_tokenize(goal) + item.get("keywords", [])))[:20]
        item["last_verified"] = now
        item["updated_at"] = now
        _save_index(idx)
        return {"learned": True, "action": "updated", "path": str(path), "name": name, "steps": merged_steps[:10], "pitfalls": merged_pits[:8], "trigger": trigger}

    name = _infer_name(goal)
    trigger = re.sub(r"\s+", " ", (goal or "")).strip()[:140] or name
    slug = _slug(name)
    fname = f"{slug}.md"
    # avoid accidental collision with different skill
    base = slug
    n = 2
    existing = {s.get("file") for s in idx.get("skills", [])}
    while fname in existing and (SKILLS_DIR / fname).exists():
        fname = f"{base}-{n}.md"; n += 1
    content = _render_skill(name, trigger, steps[:10], pitfalls[:8], now)
    path = SKILLS_DIR / fname
    path.write_text(content, encoding="utf-8")
    idx.setdefault("skills", []).append({
        "id": slug,
        "name": name,
        "file": fname,
        "trigger": trigger,
        "keywords": sorted(set(_tokenize(goal)))[:20],
        "created_at": now,
        "updated_at": now,
        "last_verified": now,
    })
    _save_index(idx)
    return {"learned": True, "action": "created", "path": str(path), "name": name, "steps": steps[:10], "pitfalls": pitfalls[:8], "trigger": trigger}


def format_learning_report(completion_line, learn_result):
    """Locked format: completion line + 'skill bana li hai' + workflow in 2-3 lines only."""
    completion = re.sub(r"\s+", " ", (completion_line or "").strip()).strip()
    if not completion:
        completion = "Kaam pura ho gaya."
    if not learn_result or not learn_result.get("learned"):
        return completion
    steps = learn_result.get("steps") or []
    # 2-3 lines workflow only
    workflow = []
    for s in steps[:3]:
        s = re.sub(r"\s+", " ", str(s)).strip()
        if s:
            workflow.append(f"- {s}")
    if not workflow:
        workflow = ["- Goal steps follow karke result verify karo"]
    # keep to 2-3 lines
    workflow = workflow[:3]
    if len(workflow) < 2 and len(steps) > 1:
        workflow = [f"- {re.sub(r'\s+', ' ', str(s)).strip()}" for s in steps[:2]]
    return completion + "\nskill bana li hai\n" + "\n".join(workflow)
