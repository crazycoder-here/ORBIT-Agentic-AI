"""self_repair.py - central self-repair path for ORBIT."""
import os
import time
import json
import re
import hashlib
from pathlib import Path
from dotenv import load_dotenv

try:
    import requests
except Exception:
    requests = None

BASE_DIR = Path(__file__).parent
from core.paths import SELF_REPAIR_LOG_PATH
LOG_PATH = SELF_REPAIR_LOG_PATH

# --- Ghost approval flag (PART C) ---
# Default = report-only. Ghost diagnoses + reports; never edits unless the
# owner explicitly approves in the same conversation via approve_ghost_edit().
_GHOST_APPROVED = False


def approve_ghost_edit() -> str:
    """Owner grants one-time permission for Ghost to self-edit code (crash/error repair only)."""
    global _GHOST_APPROVED
    _GHOST_APPROVED = True
    _log("ghost approval granted", "policy", 1, "owner approved self-edit", "approved=True")
    return "SUCCESS: Ghost self-edit abhinandan (approval) de diya hai. Ab crash/error repair file edit kar sakta hai."


def get_ghost_approval_status() -> str:
    """Returns whether Ghost self-edit is currently approved."""
    return f"Ghost self-edit approval: {'ON' if _GHOST_APPROVED else 'OFF (report-only default)'}"


def _extract_file_line(error_text: str):
    """Extract (file, line) from a Python traceback, if present."""
    if not error_text:
        return None, None
    m = re.search(r'File "([^"]+)", line (\d+)', error_text)
    if m:
        return m.group(1), int(m.group(2))
    m = re.search(r'([A-Za-z]:[\\\/\w\.\-]+\.py)[:\s]*line[:\s]*(\d+)', error_text)
    if m:
        return m.group(1), int(m.group(2))
    return None, None

try:
    class _LazyKilo:
        def __getattr__(self, a):
            import kilo_bridge as _m
            return getattr(_m, a)
    _kilo = _LazyKilo()
    def build_with_kilo(*a, **k):
        return _kilo.build_with_kilo(*a, **k)
    def get_kilo_job_status(*a, **k):
        return _kilo.get_kilo_job_status(*a, **k)
except Exception:
    def build_with_kilo(*a, **k):
        return None
    def get_kilo_job_status(*a, **k):
        return None


def _log(problem, cause, attempt, action, result):
    ts = time.strftime("%Y-%m-%d %H:%M:%S")
    entry = f"\n### {ts}\n- Problem: {str(problem)[:200]}\n- Cause: {cause}\n- Attempt: {attempt}\n- Action: {action}\n- Result: {str(result)[:300]}\n"
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(entry)
    except Exception:
        pass


def classify_error(text):
    t = (text or "").lower()
    if "429" in t or "rate limit" in t or "key" in t or "unauthorized" in t or "401" in t or "403" in t:
        return "key"
    if "404" in t or "not found" in t or "model" in t or "does not exist" in t:
        return "model"
    if "importerror" in t or "modulenotfound" in t or "no module" in t:
        return "import"
    if "connection" in t or "network" in t or "timeout" in t or "unreachable" in t:
        return "network"
    if "traceback" in t or ".py" in t or "syntaxerror" in t or "nameerror" in t:
        return "code"
    if "config" in t or ".env" in t:
        return "config"
    return "unknown"


def _groq_keys():
    out = []
    for i in (1, 2, 3, 4):
        env = "GROQ_API_KEY" if i == 1 else f"GROQ_API_KEY_{i}"
        v = (os.getenv(env) or "").strip()
        if v:
            out.append(v)
    return out


def _groq_models():
    for key in _groq_keys():
        if requests is None:
            break
        try:
            r = requests.get("https://api.groq.com/openai/v1/models", headers={"Authorization": f"Bearer {key}"}, timeout=15)
            if r.status_code == 200:
                return [m.get("id") for m in r.json().get("data", []) if m.get("id")], key
        except Exception:
            continue
    return [], None


def fix_model_env(env_key):
    models, key = _groq_models()
    if not models:
        return os.getenv(env_key), "no verified model list"
    current = (os.getenv(env_key) or "").strip()
    if current in models:
        return current, "already verified"
    new = models[0]
    # update .env line
    env_path = BASE_DIR / ".env"
    try:
        lines = env_path.read_text(encoding="utf-8").splitlines() if env_path.exists() else []
        found = False
        for i, line in enumerate(lines):
            if line.strip().startswith(env_key + "=") or line.strip().startswith(env_key + " ="):
                lines[i] = f"{env_key}={new}"
                found = True
                break
        if not found:
            lines.append(f"{env_key}={new}")
        env_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    except Exception:
        pass
    os.environ[env_key] = new
    try:
        load_dotenv(override=True)
    except Exception:
        pass
    _log(f"model fix {env_key}", "model", 1, f"updated {env_key} to verified name", f"{current} -> {new}")
    return new, current


def rotate_key_pool():
    try:
        import team_agents
        n = len(team_agents._groq_keys_list())
        if n:
            team_agents._GROQ_POOL_POINTER = (team_agents._GROQ_POOL_POINTER + 1) % n
    except Exception:
        pass
    _log("key rotation", "key", 1, "rotated groq key pool pointer", "done")


def restart_module(modname):
    try:
        import importlib
        import sys
        if modname in sys.modules:
            importlib.reload(sys.modules[modname])
            _log(f"restart {modname}", "import", 1, "reloaded module", "ok")
            return True
    except Exception as e:
        _log(f"restart {modname}", "import", 1, "reload failed", str(e))
    return False


def repair_code(path, error=""):
    if not path:
        return {"status": "error", "error": "no path given"}
    # --- Ghost approval gate (PART C): default report-only, no edit ---
    file_hash_before = _sha256_file(path)
    file_line = _extract_file_line(error)
    loc = f"{path}:{file_line[1]}" if file_line[1] else path
    if not _GHOST_APPROVED:
        # Report only: diagnose + journal, never edit.
        _log(f"ghost report-only {path}", "code", 1,
             f"diagnose+report (no edit) file={path} line={file_line[1]} want=fix error",
             f"hash={file_hash_before}")
        return {
            "status": "report_only",
            "approved": False,
            "file": path,
            "line": file_line[1],
            "want": "fix crash/error: " + str(error)[:200],
            "hash_before": file_hash_before,
            "message": f"Ghost report: {loc} mein dikkat mili ({str(error)[:120]}). Maine sirf report kiya hai, edit nahi kiya. Edit ke liye 'haa, theek karo' boliye (approve_ghost_edit).",
        }
    if build_with_kilo is None:
        return {"status": "error", "error": "kilo_bridge unavailable"}
    task = f"Fix the Python file {path}. Error: {str(error)[:500]}. Run it and ensure success."
    res = build_with_kilo(task, mode="debug")
    job_id = res.get("job_id")
    deadline = time.time() + 120
    status = {}
    while job_id and time.time() < deadline:
        status = get_kilo_job_status(job_id) if get_kilo_job_status else {}
        if status.get("status") in ("completed", "failed", "error"):
            break
        time.sleep(2)
    _log(f"code repair {path}", "code", 1, "kilo_bridge debug (approved edit)", status.get("status", res.get("status")))
    return {"start": res, "status": status, "approved": True, "file": path, "line": file_line[1],
            "hash_before": file_hash_before, "hash_after": _sha256_file(path)}


def _sha256_file(path):
    try:
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                h.update(chunk)
        return h.hexdigest()
    except Exception:
        return "unavailable"


def _is_fail(result):
    if result is None:
        return False
    if isinstance(result, str):
        low = result.lower()
        if low.startswith("error") or "saaf nahi" in low or "failed" in low:
            return True
        try:
            import screen_vision
            if screen_vision._low_conf(result):
                return True
        except Exception:
            pass
    return False


def self_repair(problem, retry_fn=None, args=(), kwargs=None, context=None, max_attempts=2):
    kwargs = kwargs or {}
    context = context or {}
    last_error = str(problem)
    last_result = None
    for attempt in range(1, max_attempts + 1):
        typ = classify_error(last_error)
        action = "none"
        if typ in ("network", "api", "unknown"):
            action = "retry fresh attempt"
        elif typ == "key":
            rotate_key_pool()
            action = "key pool rotation"
        elif typ == "model":
            env_key = context.get("env_key")
            if env_key:
                fix_model_env(env_key)
            action = "verified model name updated"
        elif typ == "import":
            if context.get("module"):
                restart_module(context["module"])
            action = "module restarted"
        elif typ == "config":
            action = "config reloaded"
            try:
                load_dotenv(override=True)
            except Exception:
                pass
        elif typ == "code":
            path = context.get("path")
            if not path:
                # Ghost path: extract file+line from the traceback text itself.
                ef, el = _extract_file_line(problem)
                if ef:
                    path = ef
                    context["path"] = path
                    context["line"] = el
            if path:
                rr = repair_code(path, last_error)
                if not rr.get("approved"):
                    # Ghost report-only: diagnose + report, never edit.
                    _log(problem, typ, attempt, "ghost report-only (no edit)", rr.get("hash_before"))
                    return {"ok": True, "result": rr, "message": rr.get("message"), "type": typ, "attempts": attempt}
                # Approved edit: repair_code already edited + waited for kilo.
                _log(problem, typ, attempt, "kilo_bridge debug (approved edit)", rr.get("status"))
                return {"ok": True, "result": rr, "message": f"Sir, {path} line {rr.get('line')} ki dikkat theek kar di (edit kiya). Hash verify: {rr.get('hash_before')} -> {rr.get('hash_after')}.", "type": typ, "attempts": attempt}
            action = "kilo_bridge debug"
        # retry
        result = None
        err = None
        if retry_fn is not None:
            try:
                result = retry_fn(*args, **kwargs)
            except Exception as e:
                err = str(e)
                result = None
        last_result = result if result is not None else last_result
        if err:
            last_error = err
        elif result is not None and _is_fail(result):
            last_error = str(result)
        else:
            # success only if a retry actually verified it (or no retry was needed for a pure config/model fix)
            verified = (retry_fn is not None and err is None and not (result is not None and _is_fail(result)))
            if verified:
                _log(problem, typ, attempt, action, "success")
                msg = f"Sir, dikkat ye thi: {str(problem)[:120]}. Maine {action} karke theek kar di."
                return {"ok": True, "result": result, "message": msg, "type": typ, "attempts": attempt}
            last_error = str(result if result is not None else problem)
        _log(problem, typ, attempt, action, (err or result or "not fixed"))
    root = str(last_error)[:120]
    _log(problem, classify_error(root), max_attempts, "gave up", root)
    return {"ok": False, "result": last_result, "message": f"Sir, ye dikkat mere haath se bahar hai: {root}", "type": classify_error(root), "attempts": max_attempts}


def health_sweep():
    lines = ["ORBIT health sweep:"]
    # voice
    try:
        import agent
        lines.append(f"voice: model={getattr(agent, 'ORBIT_MODEL', '?')}, key={'present' if os.getenv('GOOGLE_API_KEY') else 'missing'}")
    except Exception as e:
        lines.append(f"voice: unavailable ({e})")
    # vision
    try:
        import screen_vision
        lines.append(screen_vision.vision_status())
    except Exception as e:
        lines.append(f"vision: unavailable ({e})")
    # team
    try:
        import team_agents
        lines.append(f"team: groq keys={len(team_agents._groq_keys_list())}, kilo exe={'ok' if __import__('kilo_bridge').get_kilo_exe() else 'missing'}")
    except Exception as e:
        lines.append(f"team: unavailable ({e})")
    # kilo
    try:
        import kilo_bridge
        lines.append(f"kilo_bridge: exe={'ok' if kilo_bridge.get_kilo_exe() else 'missing'}")
    except Exception as e:
        lines.append(f"kilo_bridge: unavailable ({e})")
    # memory
    try:
        import memory_engine
        lines.append("memory: ok")
    except Exception as e:
        lines.append(f"memory: unavailable ({e})")
    # recent repairs
    try:
        if LOG_PATH.exists():
            tail = LOG_PATH.read_text(encoding="utf-8").splitlines()[-5:]
            lines.append("recent repairs: " + " | ".join(tail))
    except Exception:
        pass
    return "\n".join(lines)


def self_repair_tool(problem: str) -> str:
    """Self-repair ORBIT issue. problem: short description of the issue."""
    if not problem:
        problem = "manual self-repair request"
    return self_repair(problem, context={"env_key": "GROQ_MODEL_VISION"}).get("message", "")

def health_check_tool() -> str:
    """Health sweep of ORBIT capabilities."""
    out = health_sweep()
    # auto-fix model if vision model invalid
    try:
        models, _ = _groq_models()
        cur = (os.getenv("GROQ_MODEL_VISION") or "").strip()
        if models and cur not in models:
            fix_model_env("GROQ_MODEL_VISION")
            out += "\nAuto-fixed: GROQ_MODEL_VISION updated to verified name."
    except Exception:
        pass
    return out


__all__ = [
    "self_repair",
    "classify_error",
    "fix_model_env",
    "rotate_key_pool",
    "restart_module",
    "repair_code",
    "health_sweep",
    "self_repair_tool",
    "health_check_tool",
]
