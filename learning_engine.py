"""
learning_engine.py
ORBIT self-learning: lessons + recipes + self-review + controls.

Built by Mukul Yadav.
"""
import os
import json
import time
import re
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

from memory_engine import (
    MEMORY_DIR, LESSONS_MD, RECIPES_DIR, SELF_REVIEW_MD,
    ORBIT_MEMORY_ON, ORBIT_LEARNING_ON, _is_secret, _now,
    add_lesson, find_lessons, get_lesson, delete_lesson, archive_lesson,
    update_lesson, increment_lesson_use, lessons_status,
    build_lesson_pack as _me_build_lesson_pack, write_lessons_md, save_recipe, list_recipes,
    read_recipe, recipe_exists, record_success_pattern, get_success_counts,
    log_mistake, mistake_stats,
)

ORBIT_LEARNING = ORBIT_LEARNING_ON

STATE_PATH = MEMORY_DIR / "learning_state.json"


def _load_state():
    if STATE_PATH.exists():
        try:
            return json.loads(STATE_PATH.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {
        "candidates": [],
        "standing_counts": {},
        "mistake_counts": {},
        "repeat_mistake_count": 0,
        "last_review": None,
        "session_success": {},
    }


def _save_state(st):
    try:
        STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
        STATE_PATH.write_text(json.dumps(st, indent=2, ensure_ascii=False), encoding="utf-8")
    except Exception as e:
        print(f"[learning_engine] save state failed: {e}")


def _disabled():
    return not ORBIT_LEARNING or not ORBIT_MEMORY_ON


def _slug(text):
    return re.sub(r"[^a-z0-9]+", "_", (text or "").lower()).strip("_") or "lesson"


def _extract_rule(text):
    t = (text or "").strip()
    # strip leading correction markers
    for marker in ("nahi, ", "no, ", "not ", "galat, "):
        if t.lower().startswith(marker):
            t = t[len(marker):].strip()
    return t


def capture_candidate(context=None, event=None, rule=None, source="auto",
                      confidence=0.7, lesson_type="correction", tags=None):
    if _disabled():
        return {"status": "disabled", "reason": "learning off"}
    if not rule and event:
        rule = event
    if not rule:
        return {"status": "error", "error": "empty rule"}
    combined = " ".join(str(x or "") for x in (context, event, rule, tags))
    if _is_secret(combined):
        log_reject("secret-looking lesson candidate rejected")
        return {"status": "rejected", "reason": "secret-looking content refused"}
    st = _load_state()
    # dedup candidate by rule fingerprint
    fp = re.sub(r"\s+", " ", str(rule).lower()).strip()[:240]
    for c in st["candidates"]:
        if re.sub(r"\s+", " ", str(c.get("rule", "")).lower()).strip()[:240] == fp:
            c["count"] = c.get("count", 1) + 1
            _save_state(st)
            return {"status": "duplicate_candidate", "rule": rule}
    st["candidates"].append({
        "context": context, "event": event, "rule": rule, "source": source,
        "confidence": confidence, "lesson_type": lesson_type, "tags": tags,
        "created_at": _now(), "count": 1,
    })
    _save_state(st)
    # auto-consolidate so lesson appears immediately (L1)
    consolidate_candidates()
    return {"status": "ok", "rule": rule}


def log_reject(msg):
    try:
        p = MEMORY_DIR / "learning_rejections.log"
        with open(p, "a", encoding="utf-8") as f:
            f.write(f"{_now()} - {msg}\n")
    except Exception:
        pass


def _clean_with_groq(cands):
    try:
        from team_agents import call_groq_pool, GROQ_MODEL_WRITER
    except Exception:
        return None
    import json as _j
    prompt = (
        "Consolidate these lesson candidates into clean, distinct lessons. "
        "Merge duplicates, remove secrets, keep rule text concise and actionable. "
        "Return ONLY a JSON array of objects with keys: lesson_type, context, event, rule, source, confidence (0-1), tags. "
        "If a candidate is secret-like, omit it.\n\nCANDIDATES:\n" +
        _j.dumps(cands, ensure_ascii=False)[:6000]
    )
    r = call_groq_pool(GROQ_MODEL_WRITER, prompt)
    if isinstance(r, str) and r.startswith("ERROR"):
        return None
    m = re.search(r"\[.*\]", r, re.S)
    if not m:
        return None
    try:
        data = _j.loads(m.group(0))
    except Exception:
        return None
    if not isinstance(data, list):
        return None
    out = []
    for item in data:
        if not isinstance(item, dict):
            continue
        rule = item.get("rule")
        if not rule:
            continue
        combined = " ".join(str(item.get(k, "")) for k in ("context", "event", "rule", "tags"))
        if _is_secret(combined):
            log_reject("groq consolidation returned secret-like lesson; rejected")
            continue
        out.append({
            "lesson_type": item.get("lesson_type", "correction"),
            "context": item.get("context"),
            "event": item.get("event"),
            "rule": rule,
            "source": item.get("source", "consolidation"),
            "confidence": float(item.get("confidence", 0.7) or 0.7),
            "tags": item.get("tags"),
        })
    return out


def consolidate_candidates(candidates=None):
    if _disabled():
        return {"status": "disabled", "processed": 0}
    st = _load_state()
    if candidates is None:
        candidates = st.get("candidates", [])
    if not candidates:
        return {"status": "ok", "processed": 0}
    cleaned = _clean_with_groq(candidates)
    if cleaned is None:
        # fallback: use raw candidates
        cleaned = []
        for c in candidates:
            combined = " ".join(str(c.get(k, "")) for k in ("context", "event", "rule", "tags"))
            if _is_secret(combined):
                log_reject("secret-looking candidate rejected during consolidation")
                continue
            cleaned.append({
                "lesson_type": c.get("lesson_type", "correction"),
                "context": c.get("context"),
                "event": c.get("event"),
                "rule": c.get("rule"),
                "source": c.get("source", "auto"),
                "confidence": c.get("confidence", 0.7),
                "tags": c.get("tags"),
            })
    processed = 0
    results = []
    for item in cleaned:
        # archive existing conflicting? If rule contains "replace old" not needed.
        res = add_lesson(
            context=item.get("context"), event=item.get("event"),
            rule=item.get("rule"), source=item.get("source", "consolidation"),
            confidence=item.get("confidence", 0.7), tags=item.get("tags"),
            lesson_type=item.get("lesson_type", "correction"),
        )
        results.append(res)
        processed += 1
    # clear candidates
    st["candidates"] = []
    _save_state(st)
    return {"status": "ok", "processed": processed, "results": results}


consolidate = consolidate_candidates
consolidate_session = consolidate_candidates


def capture_lesson(text=None, context=None, event=None, rule=None, source="user",
                   confidence=0.8, lesson_type="correction", tags=None):
    if _disabled():
        return {"status": "disabled"}
    if text and not rule and not event:
        rule = text
        event = text
    if not rule:
        rule = event or text
    if not event:
        event = rule
    return capture_candidate(context=context, event=event, rule=rule, source=source,
                            confidence=confidence, lesson_type=lesson_type, tags=tags)


def capture_from_correction(text, context=None):
    rule = _extract_rule(text)
    return capture_lesson(context=context or "user correction", event=text, rule=rule,
                          source="user_correction", lesson_type="correction",
                          confidence=0.9, tags="correction")


def capture_from_failure(task, error, fix):
    sig = f"{task}::{str(error)[:120]}"
    record_mistake(sig, detail=str(error)[:300])
    return capture_lesson(context=task, event=f"failure: {error}", rule=fix,
                          source="task_failure", lesson_type="failure",
                          confidence=0.8, tags="failure")


def capture_standing_instruction(text):
    st = _load_state()
    st.setdefault("standing_counts", {})
    st["standing_counts"][text] = st["standing_counts"].get(text, 0) + 1
    _save_state(st)
    if st["standing_counts"][text] >= 2:
        return capture_lesson(context="standing instruction",
                             event=f"user repeated {st['standing_counts'][text]} times",
                             rule=text, source="standing", lesson_type="standing",
                             confidence=0.85, tags="standing")
    return {"status": "counted", "count": st["standing_counts"][text]}


def capture_success_pattern(task, pattern):
    return capture_lesson(context=task, event="success pattern", rule=pattern,
                          source="task_success", lesson_type="success",
                          confidence=0.75, tags="success")


def record_mistake(signature, detail=""):
    st = _load_state()
    st.setdefault("mistake_counts", {})
    st["mistake_counts"][signature] = st["mistake_counts"].get(signature, 0) + 1
    repeated = st["mistake_counts"][signature] > 1
    if repeated:
        st["repeat_mistake_count"] = st.get("repeat_mistake_count", 0) + 1
    _save_state(st)
    log_mistake(signature, detail=detail, repeated=repeated)
    return {"status": "ok", "signature": signature, "count": st["mistake_counts"][signature],
            "repeated": repeated}


def record_success(task_pattern, steps=None):
    if _disabled():
        return {"status": "disabled"}
    if _is_secret(str(task_pattern)):
        return {"status": "rejected", "reason": "secret-looking content refused"}
    count = record_success_pattern(task_pattern)
    created = False
    recipe_name = None
    if count >= 3 and not recipe_exists(task_pattern):
        recipe_name = _create_recipe(task_pattern, steps)
        created = True
    return {"status": "ok", "pattern": task_pattern, "count": count,
            "recipe_created": created, "recipe": recipe_name}


record_success_pattern_alias = record_success_pattern


def _create_recipe(pattern, steps=None):
    name = pattern
    slug = _slug(pattern)
    # try groq for nicer recipe
    content = None
    try:
        from team_agents import call_groq_pool, GROQ_MODEL_WRITER
        prompt = (
            "Write a short recipe markdown for this successful task pattern. "
            "Include: title, When to use, Steps (numbered), Pitfalls. "
            "Keep it concise.\n\nPATTERN: " + str(pattern) +
            ("\nSTEPS HINT: " + str(steps) if steps else "")
        )
        r = call_groq_pool(GROQ_MODEL_WRITER, prompt)
        if not (isinstance(r, str) and r.startswith("ERROR")):
            content = r
    except Exception:
        content = None
    if not content:
        content = (
            f"# Recipe: {pattern}\n\n"
            f"## When to use\n{pattern}\n\n"
            f"## Steps\n1. Follow the successful pattern: {pattern}\n"
            f"2. Verify result before finishing.\n\n"
            f"## Pitfalls\n- Do not deviate from the proven pattern.\n"
        )
    path = save_recipe(name, content)
    return path.name


create_recipe = _create_recipe
maybe_create_recipe = record_success


def build_lesson_pack(token_budget=600, query=None):
    if _disabled():
        return ""
    return _me_build_lesson_pack(token_budget=token_budget, query=query)


def check_lessons(task_description):
    if _disabled():
        return ""
    pack = build_lesson_pack(token_budget=400, query=task_description)
    if not pack:
        return ""
    return "Related lessons found, sir:\n" + pack


related_lessons = check_lessons
apply_lessons = check_lessons
lesson_pack = build_lesson_pack


def handle_voice_command(text):
    t = (text or "").strip()
    low = t.lower()
    if _disabled():
        return None
    # learn this
    for marker in ("ye seekho:", "ye seekho :", "learn this:", "learn:"):
        if marker in low:
            idx = low.find(marker) + len(marker)
            payload = t[idx:].strip()
            if payload:
                res = learn_this(payload)
                return f"Seekh liya, sir. Lesson stored: {payload}"
    # forget
    for marker in ("ye bhool jao", "forget lesson", "bhool jao"):
        if marker in low:
            payload = t
            res = forget_lesson(payload, confirmed=False)
            return ("Pakka delete karna hai? Confirm karein (ORBIT, haan bhool jao)."
                    if res.get("status") == "needs_confirmation" else str(res))
    if "haan bhool jao" in low or "confirm forget" in low:
        # extract? fallback: delete by whole text
        res = forget_lesson(t, confirmed=True)
        return f"Bhool gaya, sir. Deleted: {res.get('deleted')}"
    # review / stop learning
    if "seekh band karo" in low or "review karo" in low or "consolidate" in low:
        r = consolidate_session()
        sr = self_review()
        return f"Consolidation done ({r.get('processed', 0)}). Self-review written, sir."
    # what learned
    if "kya seekha" in low or "what have you learned" in low or "what did you learn" in low:
        return what_learned()
    return None


def learn_this(text):
    if _disabled():
        return {"status": "disabled"}
    if _is_secret(str(text)):
        log_reject("secret-looking learn_this rejected")
        return {"status": "rejected", "reason": "secret-looking content refused"}
    return capture_lesson(rule=text, event=text, source="user_voice",
                          lesson_type="correction", confidence=0.9, tags="voice")


def forget_lesson(query, confirmed=False):
    if _disabled():
        return {"status": "disabled"}
    if not confirmed:
        matches = find_lessons(query=query, active_only=True, limit=50)
        return {"status": "needs_confirmation", "matches": [m["rule"] for m in matches]}
    res = delete_lesson(query=query)
    return res


def what_learned():
    if _disabled():
        return "Learning is off, sir."
    lessons = find_lessons(active_only=True, limit=100)
    recipes = list_recipes()
    lines = [f"Maine {len(lessons)} lessons aur {len(recipes)} recipes seekhe hain, sir."]
    # most used
    if lessons:
        top = max(lessons, key=lambda x: x.get("use_count", 0))
        lines.append(f"Sabse zyada kaam aayi: {top['rule']} (used {top['use_count']})")
    sr = SELF_REVIEW_MD
    if sr.exists():
        lines.append(f"Detail: {sr}")
    return "\n".join(lines)


learned_summary = what_learned


def self_review(days=7):
    if _disabled():
        return {"status": "disabled"}
    now = _now()
    lessons = find_lessons(active_only=False, limit=200)
    st = _load_state()
    last = st.get("last_review")
    new_lessons = lessons
    if last:
        new_lessons = [L for L in lessons if str(L.get("created_at", "")) >= str(last)]
    # most used
    most_used = None
    if lessons:
        most_used = max(lessons, key=lambda x: x.get("use_count", 0))
    recipes = list_recipes()
    ms = mistake_stats()
    repeat = st.get("repeat_mistake_count", 0)
    content = (
        "# ORBIT Self-Review\n\n"
        f"Generated: {now}\n"
        f"Period days: {days}\n\n"
        f"## Counts\n"
        f"- Total lessons: {len(lessons)}\n"
        f"- New lessons since last review: {len(new_lessons)}\n"
        f"- Archived lessons: {len([L for L in lessons if L.get('status')=='archived'])}\n"
        f"- Recipes: {len(recipes)}\n"
        f"- Mistakes logged: {ms.get('total', 0)}\n"
        f"- Repeat mistakes: {repeat}\n\n"
        f"## Most used lesson\n"
        f"{most_used['rule'] if most_used else '(none)'} (used {most_used['use_count'] if most_used else 0})\n\n"
        f"## Recipes\n" + ("\n".join(f"- {r}" for r in recipes) if recipes else "(none)") + "\n"
    )
    SELF_REVIEW_MD.write_text(content, encoding="utf-8")
    st["last_review"] = now
    _save_state(st)
    return {"status": "ok", "path": str(SELF_REVIEW_MD), "repeat_mistakes": repeat,
            "new_lessons": len(new_lessons)}


run_self_review = self_review
review_learning = self_review


# aliases for compatibility
capture = capture_lesson
capture_lesson = capture_lesson if False else capture_lesson
# ensure name capture_lesson exists (defined above as capture_lesson? we named capture_lesson yes)

# expose memory-level helpers already imported

# final ensure files
try:
    write_lessons_md()
except Exception:
    pass
RECIPES_DIR.mkdir(exist_ok=True)
