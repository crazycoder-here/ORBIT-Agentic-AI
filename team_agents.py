"""
team_agents.py
Team of Agents feature for ORBIT (v2 upgraded).
Named members: SCOUT (research), SCRIBE (writing), FORGE (coding), KILO (heavy builder bridge).
ORBIT (Boss/Manager) is the only user-facing member; the team is invisible machinery.

Built by Mukul Yadav.
"""
import os
import asyncio
import time
import re
import py_compile
import base64
import io
import requests
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

from merit_router import plan_first as _plan_first
from core.paths import BUILD_LOG_PATH, GENERATED_TOOLS_DIR, PROJECTS_DIR, TEAM_REPORTS_DIR

# --- Configuration ---
try:
    from skill_synthesizer import gen_tools_dir as _gen_tools_dir
    GENERATED_TOOLS_DIR = Path(_gen_tools_dir())
except Exception:
    GENERATED_TOOLS_DIR = Path(GENERATED_TOOLS_DIR)
    GENERATED_TOOLS_DIR.mkdir(parents=True, exist_ok=True)
GENERATED_TOOLS_DIR.mkdir(parents=True, exist_ok=True)

PROJECTS_DIR.mkdir(parents=True, exist_ok=True)
TRASH_DIR = PROJECTS_DIR / "_trash"
TRASH_DIR.mkdir(parents=True, exist_ok=True)

GROQ_ENDPOINT = "https://api.groq.com/openai/v1/chat/completions"
_GROQ_SESSION = None


def _get_session():
    global _GROQ_SESSION
    if _GROQ_SESSION is None:
        _GROQ_SESSION = requests.Session()
    return _GROQ_SESSION


def _log_build_step(step: str):
    """Append a step to BUILD_LOG.md."""
    timestamp = time.strftime("%Y-%m-%d %H:%M:%S")
    entry = f"\n### {timestamp}\n- {step}\n"
    try:
        with open(BUILD_LOG_PATH, "a", encoding="utf-8") as f:
            f.write(entry)
    except Exception as e:
        print(f"[team_agents] Failed to write to BUILD_LOG: {e}")


# --- Model & Provider IDs (from .env) ---
GROQ_MODEL_RESEARCHER = os.getenv("GROQ_MODEL_RESEARCHER", "llama-3.3-70b-versatile")
GROQ_MODEL_WRITER = os.getenv("GROQ_MODEL_WRITER", "qwen/qwen3.8-27b")
GROQ_MODEL_CODER = os.getenv("GROQ_MODEL_CODER", "qwen/qwen3-32b")
GROQ_MODEL_VISION = os.getenv("GROQ_MODEL_VISION", "qwen/qwen3.8-27b")
GROQ_MODEL_FAST = os.getenv("GROQ_MODEL_FAST", "llama-3.1-8b-instant")

# Fallback model IDs (exact IDs from provider map)
GROQ_FALLBACK_FAST = "openai/gpt-oss-20b"
GROQ_FALLBACK_BIG = "openai/gpt-oss-120b"

OLLAMA_BASE_URL = "http://localhost:11434"
LOCAL_MODEL = os.getenv("LOCAL_MODEL", "qwen2.5-coder:7b")

# Environment key names (user fills these)
GROQ_API_KEY = os.getenv("GROQ_API_KEY")
GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY")


# --- Groq key pool (rotating, shared) ---
_GROQ_POOL_POINTER = 0
_GROQ_RESTING = {}  # key number -> expiry timestamp
_LAST_GROQ_KEY_NUM = None
_LAST_GROQ_MODEL = None


def _groq_keys_list():
    out = []
    for i in (1, 2, 3, 4):
        env = "GROQ_API_KEY" if i == 1 else f"GROQ_API_KEY_{i}"
        v = (os.getenv(env) or "").strip()
        if v:
            out.append((i, v))
    return out


def _groq_pool_request(model, payload, timeout=60):
    """Shared rotating pool request. Returns (response, error_str)."""
    global _GROQ_POOL_POINTER, _LAST_GROQ_KEY_NUM, _LAST_GROQ_MODEL
    keys = _groq_keys_list()
    if not keys:
        return None, "ERROR: No Groq API key provided."
    n = len(keys)
    backoffs = (2, 5, 10)
    last_err = "ERROR_RATE_LIMIT: Groq pool exhausted."
    for round_idx in range(len(backoffs) + 1):
        current_backoff = backoffs[round_idx] if round_idx < len(backoffs) else 0
        start = _GROQ_POOL_POINTER % n
        tried = 0
        round_had_429 = False
        while tried < n:
            idx = (start + tried) % n
            num, key = keys[idx]
            now = time.time()
            if num in _GROQ_RESTING and _GROQ_RESTING[num] > now:
                tried += 1
                continue
            try:
                resp = _get_session().post(
                    GROQ_ENDPOINT,
                    headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                    json=payload,
                    timeout=timeout,
                )
                if resp.status_code in (401, 403):
                    _GROQ_RESTING[num] = now + 60
                    _log_build_step(f"Groq key #{num} returned {resp.status_code}; rotating to next key (model {model}).")
                    tried += 1
                    _GROQ_POOL_POINTER = (idx + 1) % n
                    last_err = f"ERROR_RATE_LIMIT: Groq API rate limit hit ({resp.status_code})."
                    continue
                if resp.status_code == 429:
                    round_had_429 = True
                    _GROQ_RESTING[num] = now + (current_backoff or 5)
                    _log_build_step(f"Groq key #{num} returned 429; rotating to next key (model {model}).")
                    tried += 1
                    _GROQ_POOL_POINTER = (idx + 1) % n
                    last_err = "ERROR_RATE_LIMIT: Groq API rate limit hit (429)."
                    continue
                resp.raise_for_status()
                _GROQ_POOL_POINTER = (idx + 1) % n
                _LAST_GROQ_KEY_NUM = num
                _LAST_GROQ_MODEL = model
                return resp, None
            except Exception as e:
                last_err = f"ERROR: Groq call failed: {str(e)}"
                tried += 1
                continue
        if not round_had_429:
            break
        if round_idx < len(backoffs):
            delay = backoffs[round_idx]
            msg = f"[GROQ] 429 on pool; backing off {delay}s before retry (round {round_idx + 1})."
            print(msg)
            try:
                _log_build_step(msg)
            except Exception:
                pass
            time.sleep(delay)
        else:
            break
    return None, last_err


def call_groq_pool(model, prompt, timeout=60, max_tokens=4096):
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.3,
        "max_tokens": max_tokens,
        "stream": False,
    }
    resp, err = _groq_pool_request(model, payload, timeout)
    if resp is None:
        return err or "ERROR_RATE_LIMIT: Groq pool exhausted."
    try:
        data = resp.json()
        return data["choices"][0]["message"]["content"].strip()
    except Exception as e:
        return f"ERROR: Groq call failed: {str(e)}"


def _image_to_b64(image):
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


def call_groq_vision_pool(model, prompt, image, timeout=60):
    b64 = _image_to_b64(image)
    messages = [{
        "role": "user",
        "content": [
            {"type": "text", "text": prompt},
            {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}},
        ],
    }]
    payload = {
        "model": model,
        "messages": messages,
        "temperature": 0.1,
        "max_tokens": 1024,
        "stream": False,
    }
    resp, err = _groq_pool_request(model, payload, timeout)
    if resp is None:
        return err or "ERROR_RATE_LIMIT: Groq pool exhausted."
    try:
        data = resp.json()
        return data["choices"][0]["message"]["content"].strip()
    except Exception as e:
        return f"ERROR: Groq vision call failed: {str(e)}"


def get_last_groq_key_num():
    return _LAST_GROQ_KEY_NUM


def get_last_groq_model():
    return _LAST_GROQ_MODEL


# --- Provider Function Wrappers ---

def call_groq(key: str, model: str, prompt: str, tools=None) -> str:
    """Call Groq via its OpenAI-compatible API (single key)."""
    if not key:
        return "ERROR: No Groq API key provided."
    try:
        response = requests.post(
            GROQ_ENDPOINT,
            headers={
                "Authorization": f"Bearer {key}",
                "Content-Type": "application/json",
            },
            json={
                "model": model,
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0.3,
                "max_tokens": 4096,
                "stream": False,
            },
            timeout=60,
        )
        if response.status_code == 429:
            return "ERROR_RATE_LIMIT: Groq API rate limit hit (429)."
        response.raise_for_status()
        data = response.json()
        return data["choices"][0]["message"]["content"].strip()
    except Exception as e:
        if hasattr(e, "response") and hasattr(e.response, "status_code") and e.response.status_code == 429:
            return "ERROR_RATE_LIMIT: Groq API rate limit hit (429)."
        return f"ERROR: Groq call failed: {str(e)}"


def call_ollama_local(model_name: str, prompt: str) -> str:
    """Talk to a local Ollama instance via its REST API (/api/chat)."""
    try:
        response = requests.post(
            f"{OLLAMA_BASE_URL}/api/chat",
            json={
                "model": model_name,
                "messages": [{"role": "user", "content": prompt}],
                "stream": False,
            },
            timeout=60,
        )
        response.raise_for_status()
        data = response.json()
        return data.get("message", {}).get("content", "").strip()
    except requests.exceptions.ConnectionError:
        return f"ERROR: Ollama not reachable at {OLLAMA_BASE_URL} (is it running?)"
    except Exception as e:
        return f"ERROR: Local Ollama call failed: {str(e)}"


# --- Member System Prompts ---
SCOUT_ROLE = (
    "You are ORBIT's SCOUT (research specialist). Search the web, cross-check facts, "
    "and return short bullet findings with source names. Never invent facts; "
    "if unsure, say so."
)
SCRIBE_ROLE = (
    "You are ORBIT's SCRIBE (writing specialist). Turn the given material into clear, "
    "well-structured text in the user's language style (Hinglish-friendly when the "
    "input is Hinglish). No filler."
)
FORGE_ROLE = (
    "You are ORBIT's FORGE (coding specialist). Write clean, working code only in the "
    "requested language, save it to the given path, and report honestly whether "
    "it compiled. No explanations unless asked."
)


# --- Member Skill Registry ---
MEMBER_REGISTRY = {
    "SCOUT": {
        "name": "SCOUT",
        "role": "research",
        "does": "web research, facts, comparisons",
        "provider": "groq",
        "env_key": "GROQ_API_KEY",
        "model": GROQ_MODEL_RESEARCHER,
        "fallback_provider": "groq",
        "fallback_env_key": "GROQ_API_KEY",
        "fallback_model": GROQ_FALLBACK_FAST,
        "fallback2_provider": "ollama_local",
        "fallback2_env_key": "LOCAL_MODEL",
        "fallback2_model": LOCAL_MODEL,
        "tools": [],
    },
    "SCRIBE": {
        "name": "SCRIBE",
        "role": "writing",
        "does": "summaries, plans, letters, reports",
        "provider": "groq",
        "env_key": "GROQ_API_KEY",
        "model": GROQ_MODEL_WRITER,
        "fallback_provider": "groq",
        "fallback_env_key": "GROQ_API_KEY",
        "fallback_model": GROQ_FALLBACK_FAST,
        "fallback2_provider": None,
        "fallback2_env_key": None,
        "fallback2_model": None,
        "tools": [],
    },
    "FORGE": {
        "name": "FORGE",
        "role": "coding",
        "does": "functions, scripts, single files; compile-checks its own output",
        "provider": "groq",
        "env_key": "GROQ_API_KEY",
        "model": GROQ_MODEL_CODER,
        "fallback_provider": "groq",
        "fallback_env_key": "GROQ_API_KEY",
        "fallback_model": GROQ_FALLBACK_BIG,
        "fallback2_provider": "ollama_local",
        "fallback2_env_key": "LOCAL_MODEL",
        "fallback2_model": LOCAL_MODEL,
        "tools": [],
        "local_model": LOCAL_MODEL,
    },
    "KILO": {
        "name": "KILO",
        "role": "heavy_build",
        "does": "full projects, websites, debugging existing files",
        "provider": "kilo_cli",
        "env_key": None,
        "fallback_provider": None,
        "fallback_env_key": None,
        "model": None,
        "tools": ["kilo_cli"],
    },
}

# Key assignment map (names only, never values)
KEY_ASSIGNMENT = {
    "GROQ_API_KEY": "Shared rotating pool for all Groq workers",
    "GROQ_API_KEY_2": "Shared rotating pool for all Groq workers",
    "GROQ_API_KEY_3": "Shared rotating pool for all Groq workers",
    "GROQ_API_KEY_4": "Shared rotating pool for all Groq workers",
    "GOOGLE_API_KEY": "ORBIT manager (Live voice) only",
}


def health_check(member: str) -> bool:
    """Check if a team member is alive before assigning work. No check, no assignment."""
    cfg = MEMBER_REGISTRY.get(member)
    if not cfg:
        _log_build_step(f"Health check failed: unknown member {member}")
        return False
    if member == "KILO":
        try:
            from kilo_bridge import get_kilo_exe
            if get_kilo_exe():
                return True
        except Exception:
            pass
        try:
            import shutil
            if shutil.which("kilo"):
                return True
        except Exception:
            pass
        _log_build_step(f"Health check: KILO CLI not present")
        return False
    if cfg["provider"] == "groq":
        if _groq_keys_list():
            _log_build_step(f"Health check: {member} Groq pool present (skipping live call to avoid quota burn)")
            return True
        _log_build_step(f"Health check: {member} Groq pool missing")
        return False
    if cfg["provider"] == "ollama_local":
        ok, _ = _test_ollama_connection()
        return ok
    key = globals().get(cfg["env_key"]) if cfg.get("env_key") else None
    return bool(key)


# --- Offline Task Queue ---
TASK_QUEUE = []


def _queue_task(member: str, task_desc: str, prompt: str, config: dict, goal: str):
    entry = {
        "member": member,
        "task_desc": task_desc,
        "prompt": prompt,
        "config": config,
        "goal": goal,
        "queued_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    TASK_QUEUE.append(entry)
    _log_build_step(f"QUEUE: {member} offline; task queued: {task_desc[:50]}...")
    return entry


# --- Worker Execution Functions ---

def _strip_code_fences(code_str: str) -> str:
    cleaned = code_str
    m = re.search(r'```(?:python)?\n(.*?)\n```', cleaned, re.S)
    if m:
        return m.group(1)
    if cleaned.strip().startswith("```"):
        cleaned = re.sub(r'^```[^\n]*\n', '', cleaned, flags=re.S)
        cleaned = re.sub(r'\n```$', '', cleaned, flags=re.S)
    return cleaned


def _try_compile_and_save(code_str: str, code_path: Path) -> dict:
    try:
        code_path.parent.mkdir(parents=True, exist_ok=True)
        cleaned = _strip_code_fences(code_str)
        with open(code_path, "w", encoding="utf-8") as f:
            f.write(cleaned)
        py_compile.compile(code_path, doraise=True)
        return {"status": "ok", "result": cleaned, "path": str(code_path)}
    except Exception as e:
        return {"status": "error", "error": f"Failed to save/compile: {e}"}


def _repair_code(model: str, broken_code: str, error: str, code_path: Path) -> dict:
    repair_prompt = (
        "Fix this Python code so it compiles. Only return the corrected code.\n\n"
        f"{broken_code}\n\nError: {error}"
    )
    r2 = call_groq_pool(model, repair_prompt)
    if isinstance(r2, str) and r2.startswith("ERROR"):
        return {"status": "error", "error": f"Repair attempt failed: {r2}"}
    return _try_compile_and_save(r2, code_path)


def _groq_chain_call(models, prompt):
    """Try each model in chain via pool; 30s wait + one retry on exhaustion."""
    last_error = None
    for model in models:
        r = call_groq_pool(model, prompt)
        if not (isinstance(r, str) and r.startswith("ERROR")):
            return r, model, get_last_groq_key_num()
        if "RATE_LIMIT" in r or "exhausted" in r or "429" in r:
            time.sleep(30)
            r2 = call_groq_pool(model, prompt)
            if not (isinstance(r2, str) and r2.startswith("ERROR")):
                return r2, model, get_last_groq_key_num()
            r = r2
        last_error = r
        _log_build_step(f"Groq model {model} failed: {str(r)[:80]}; moving to next model.")
        time.sleep(3)
    return None, None, None, last_error


async def _run_scout(worker_id: int, task_desc: str, prompt: str, config: dict) -> dict:
    """SCOUT worker: research via Groq pool; fallback Ollama."""
    _log_build_step(f"SCOUT worker (ID: {worker_id}) starting: {task_desc[:50]}...")

    try:
        from pdf_engine import fetch_live_context
        web_context = fetch_live_context(task_desc)
    except Exception as e:
        web_context = f"(web fetch failed: {e})"
        _log_build_step(f"SCOUT worker (ID: {worker_id}) web fetch failed: {str(e)[:80]}")

    scout_prompt = (
        f"{SCOUT_ROLE}\n\nTask: {task_desc}\n\n"
        f"Fetched web context (read and synthesize; do not invent facts):\n{web_context}\n\n"
        "Return short bullet findings with source names. If unsure, say so."
    )

    primary_model = config.get("model") or GROQ_MODEL_RESEARCHER
    models = [primary_model, GROQ_FALLBACK_FAST]

    result, used_model, used_key = _groq_chain_call(models, scout_prompt)[:3]
    # _groq_chain_call returns 4 values on failure path; handle
    if result is None:
        # unpack last_error
        pass

    # Re-call cleanly to get last_error if needed
    # We'll restructure: call returns (result, model, key) or (None, None, None) and we track error separately
    # The above slicing may drop error; redo properly:
    out = _groq_chain_call(models, scout_prompt)
    if len(out) == 4:
        result, used_model, used_key, last_error = out
    else:
        result, used_model, used_key = out
        last_error = None

    if result is not None and not (isinstance(result, str) and result.startswith("ERROR")):
        _log_build_step(f"SCOUT worker (ID: {worker_id}) succeeded via Groq model {used_model} key #{used_key}.")
        return {"status": "ok", "result": result, "role": "SCOUT", "worker_id": worker_id,
                "model": used_model, "key_number": used_key}

    # Fallback 2: Ollama
    time.sleep(3)
    r = call_ollama_local(LOCAL_MODEL, scout_prompt)
    if not (isinstance(r, str) and r.startswith("ERROR")):
        _log_build_step(f"SCOUT worker (ID: {worker_id}) succeeded via Ollama.")
        return {"status": "ok", "result": r, "role": "SCOUT", "worker_id": worker_id,
                "model": LOCAL_MODEL, "key_number": None}
    _log_build_step(f"SCOUT worker (ID: {worker_id}) failed: {str(last_error or r)[:80]}")
    return {"status": "error", "error": last_error or r, "role": "SCOUT", "worker_id": worker_id}


# Fix _groq_chain_call return signature
def _groq_chain_call(models, prompt):
    last_error = None
    for model in models:
        r = call_groq_pool(model, prompt)
        if not (isinstance(r, str) and r.startswith("ERROR")):
            return r, model, get_last_groq_key_num(), None
        if "RATE_LIMIT" in r or "exhausted" in r or "429" in r:
            time.sleep(30)
            r2 = call_groq_pool(model, prompt)
            if not (isinstance(r2, str) and r2.startswith("ERROR")):
                return r2, model, get_last_groq_key_num(), None
            r = r2
        last_error = r
        _log_build_step(f"Groq model {model} failed: {str(r)[:80]}; moving to next model.")
        time.sleep(3)
    return None, None, None, last_error


async def _run_scribe(worker_id: int, task_desc: str, prompt: str, config: dict) -> dict:
    """SCRIBE worker: writing via Groq pool; fallback Groq fast; then queue."""
    _log_build_step(f"SCRIBE worker (ID: {worker_id}) starting: {task_desc[:50]}...")

    primary_model = config.get("model") or GROQ_MODEL_WRITER
    models = [primary_model, GROQ_FALLBACK_FAST]

    result, used_model, used_key, last_error = _groq_chain_call(models, prompt)
    if result is not None and not (isinstance(result, str) and result.startswith("ERROR")):
        _log_build_step(f"SCRIBE worker (ID: {worker_id}) succeeded via Groq model {used_model} key #{used_key}.")
        return {"status": "ok", "result": result, "role": "SCRIBE", "worker_id": worker_id,
                "model": used_model, "key_number": used_key}

    # Queue
    _queue_task("SCRIBE", task_desc, prompt, config, task_desc)
    _log_build_step(f"SCRIBE worker (ID: {worker_id}) queued task (Groq pool exhausted).")
    return {"status": "queued", "error": last_error, "role": "SCRIBE", "worker_id": worker_id}


async def _run_forge(worker_id: int, task_desc: str, prompt: str, config: dict) -> dict:
    """FORGE worker: coding via Groq pool; fallback Groq big; then Ollama. Fence-strip + one repair."""
    _log_build_step(f"FORGE worker (ID: {worker_id}) starting: {task_desc[:50]}...")

    primary_model = config.get("model") or GROQ_MODEL_CODER
    models = [primary_model, GROQ_FALLBACK_BIG]

    safe_task_id = re.sub(r"[^a-zA-Z0-9_-]", "_", task_desc[:30])
    task_dir = GENERATED_TOOLS_DIR / f"team_{safe_task_id}"
    task_dir.mkdir(exist_ok=True)
    code_path = task_dir / "main.py"

    result, used_model, used_key, last_error = _groq_chain_call(models, prompt)
    if result is not None and not (isinstance(result, str) and result.startswith("ERROR")):
        res = _try_compile_and_save(result, code_path)
        if res.get("status") == "error":
            res2 = _repair_code(used_model or primary_model, result, res.get("error"), code_path)
            if res2.get("status") == "ok":
                _log_build_step(f"FORGE worker (ID: {worker_id}) repaired and compiled code at {code_path}")
                return {"status": "ok", "result": res2.get("result"), "role": "FORGE", "worker_id": worker_id,
                        "path": str(code_path), "model": used_model, "key_number": used_key}
            return res2
        _log_build_step(f"FORGE worker (ID: {worker_id}) wrote and compiled code at {code_path}")
        return {"status": "ok", "result": res.get("result"), "role": "FORGE", "worker_id": worker_id,
                "path": str(code_path), "model": used_model, "key_number": used_key}

    # Fallback: Ollama
    time.sleep(3)
    r = call_ollama_local(config.get("local_model", LOCAL_MODEL), prompt)
    if not (isinstance(r, str) and r.startswith("ERROR")):
        res = _try_compile_and_save(r, code_path)
        if res.get("status") == "error":
            # repair via Groq pool (best effort)
            res2 = _repair_code(primary_model, r, res.get("error"), code_path)
            if res2.get("status") == "ok":
                _log_build_step(f"FORGE worker (ID: {worker_id}) fallback repaired and compiled code at {code_path}")
                return {"status": "ok", "result": res2.get("result"), "role": "FORGE", "worker_id": worker_id,
                        "path": str(code_path), "model": "ollama", "key_number": None}
            return res2
        _log_build_step(f"FORGE worker (ID: {worker_id}) fallback wrote and compiled code at {code_path}")
        return {"status": "ok", "result": res.get("result"), "role": "FORGE", "worker_id": worker_id,
                "path": str(code_path), "model": "ollama", "key_number": None}

    _log_build_step(f"FORGE worker (ID: {worker_id}) failed: {str(last_error or r)[:80]}")
    return {"status": "error", "error": last_error, "role": "FORGE", "worker_id": worker_id}


# --- KILO Bridge ---

def run_with_kilo(task: str, mode: str = "build") -> dict:
    try:
        from kilo_bridge import build_with_kilo
    except Exception:
        return {"status": "error", "error": "KILO bridge module not available"}
    return build_with_kilo(task, mode)


# --- Local Ollama Helper ---

def _test_ollama_connection():
    try:
        response = requests.get(f"{OLLAMA_BASE_URL}/api/tags", timeout=5)
        if response.status_code == 200:
            data = response.json()
            models = [m.get("name") for m in data.get("models", [])]
            return True, models
        return False, []
    except Exception:
        return False, []


# --- Main Team Runner ---

async def run_team_task(goal: str, subtasks: list | None = None) -> dict:
    try:
        from datetime import datetime as _dt
        _log_build_step("DELEGATION ts=%s goal=%s" % (_dt.now().isoformat(), str(goal)[:120]))
    except Exception:
        pass
    _log_build_step(f"run_team_task invoked with goal: {goal[:50]}...")
    # Planning-first gate: bada kaam pehle plan karega
    try:
        _plan_first(str(goal), job_type="team_task")
    except Exception as _pf_e:
        _log_build_step(f"Planning gate skipped: {_pf_e}")
    if subtasks is None:
        subtasks = [
            {"member": "SCOUT", "role": "research", "description": f"Research: {goal}"},
            {"member": "SCRIBE", "role": "writing", "description": f"Write: {goal}"},
            {"member": "FORGE", "role": "coding", "description": f"Code: {goal}"},
        ]

    worker_tasks = []
    for task in subtasks:
        member = task["member"]
        role = task["role"]
        task_desc = task["description"]
        cfg = MEMBER_REGISTRY.get(member)
        if not cfg:
            _log_build_step(f"Unknown member {member}; skipping")
            continue
        if not health_check(member):
            _queue_task(member, task_desc, task_desc, cfg, goal)
            continue

        if member == "SCOUT":
            prompt = f"{SCOUT_ROLE}\n\nTask: {task_desc}"
            worker_coro = _run_scout(len(worker_tasks), task_desc, prompt, cfg)
        elif member == "SCRIBE":
            prompt = f"{SCRIBE_ROLE}\n\nTask: {task_desc}"
            worker_coro = _run_scribe(len(worker_tasks), task_desc, prompt, cfg)
        elif member == "FORGE":
            prompt = f"{FORGE_ROLE}\n\nTask: {task_desc}"
            worker_coro = _run_forge(len(worker_tasks), task_desc, prompt, cfg)
        elif member == "KILO":
            worker_coro = asyncio.get_event_loop().run_in_executor(
                None, lambda: run_with_kilo(task_desc, "build")
            )
        else:
            continue

        worker_tasks.append((member, worker_coro))

    if not worker_tasks and not TASK_QUEUE:
        return {
            "summary": "Sir, sabhi team members abhi offline hain. Kaam queue mein hai, online hote hi shuru kar dunga.",
            "results": [],
            "success_count": 0,
            "total_count": 0,
        }

    worker_coros = [coro for _, coro in worker_tasks]
    worker_results_raw = await asyncio.gather(
        *[asyncio.wait_for(coro, timeout=60) for coro in worker_coros],
        return_exceptions=True,
    )

    worker_results = []
    for (member, _), raw_result in zip(worker_tasks, worker_results_raw):
        if isinstance(raw_result, Exception):
            if isinstance(raw_result, asyncio.TimeoutError):
                _log_build_step(f"Worker {member} timed out after 60 seconds")
                worker_results.append({"status": "error", "error": "Timeout after 60 seconds", "role": member})
            else:
                _log_build_step(f"Worker {member} failed with exception: {str(raw_result)}")
                worker_results.append({"status": "error", "error": f"Exception: {str(raw_result)}", "role": member})
        else:
            worker_results.append(raw_result)

    summary_lines = []
    success_count = sum(1 for r in worker_results if r.get("status") == "ok")

    if success_count == 0:
        summary_lines.append("Unfortunately, all team workers failed to complete their tasks, sir.")
    else:
        for result in worker_results:
            if result.get("status") == "ok":
                role = result["role"]
                preview = str(result.get("result", "")).strip().replace("\n", " ")[:180]
                if role == "SCOUT":
                    summary_lines.append("Sir, SCOUT ne research complete kar diya hai: %s." % preview)
                elif role == "FORGE":
                    path = result.get("path", "unknown location")
                    summary_lines.append("Sir, FORGE ka code ban gaya hai: %s." % path)
                elif role == "SCRIBE":
                    summary_lines.append("Sir, SCRIBE ne kaam taiyaar kar diya hai: %s." % preview)
                elif role == "KILO":
                    summary_lines.append("Sir, KILO ne heavy build pura kar diya hai.")
        summary_lines.append("Team task completed, sir.")

    combined_summary = " ".join(summary_lines)

    if worker_results:
        safe_task_id = re.sub(r"[^a-zA-Z0-9_-]", "_", goal[:30])
        report_dir = TEAM_REPORTS_DIR / f"team_{safe_task_id}"
        report_dir.mkdir(parents=True, exist_ok=True)
        with open(report_dir / "TEAM_REPORT.md", "w", encoding="utf-8") as f:
            f.write(f"# Team of Agents Report\n\n")
            f.write(f"## Goal\n{goal}\n\n")
            f.write(f"## Summary\n{combined_summary}\n\n")
            f.write(f"## Worker Results\n\n")
            for result in worker_results:
                f.write(f"### {result['role']} Worker\n")
                f.write(f"- Status: {result.get('status')}\n")
                if result.get("status") == "ok":
                    f.write(f"- Result preview: {str(result.get('result', ''))[:200]}...\n")
                    if result.get("model"):
                        f.write(f"- Model: {result.get('model')}\n")
                    if result.get("key_number") is not None:
                        f.write(f"- Key number: {result.get('key_number')}\n")
                else:
                    f.write(f"- Error: {result.get('error', 'Unknown error')}\n")
                f.write(f"- Worker ID: {result.get('worker_id', 'unknown')}\n\n")

        _log_build_step(f"Full team report saved to {report_dir / 'TEAM_REPORT.md'}")

    _log_build_step(f"run_team_task completed: {success_count}/{len(worker_results)} workers succeeded")

    return {
        "summary": combined_summary,
        "results": worker_results,
        "success_count": success_count,
        "total_count": len(worker_results),
    }


def prewarm_clients():
    try:
        call_groq_pool(GROQ_MODEL_FAST, "ping", timeout=10, max_tokens=4)
    except Exception:
        pass
    return True


__all__ = [
    "run_team_task",
    "MEMBER_REGISTRY",
    "health_check",
    "GOOGLE_MODEL",
    "GROQ_MODEL_RESEARCHER",
    "GROQ_MODEL_WRITER",
    "GROQ_MODEL_CODER",
    "GROQ_MODEL_VISION",
    "GROQ_MODEL_FAST",
    "OLLAMA_BASE_URL",
    "LOCAL_MODEL",
    "KEY_ASSIGNMENT",
    "call_groq",
    "call_groq_pool",
    "call_groq_vision_pool",
    "call_ollama_local",
    "get_last_groq_key_num",
    "get_last_groq_model",
    "prewarm_clients",
]
