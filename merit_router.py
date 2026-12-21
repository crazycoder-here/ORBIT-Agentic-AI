"""merit_router.py - Merit ladder v3 router for ORBIT.
Har job ki ordered provider list ek jagah (saaf naam). Router kram se try karta hai;
har switch par console + job journal me [ROUTER] line likhti hai.
Personal-data jobs HAMESHA Groq par (hard-pin, Mistral kabhi nahi).
"""
import os
import time
from dotenv import load_dotenv
import requests
from core.paths import ROUTER_JOURNAL_PATH

load_dotenv()

from mistral_bridge import chat as mistral_chat, codestral_complete, BridgeResult, RATE, FALLBACK, DEAD, OK

GROQ_API_KEY = (os.getenv("GROQ_API_KEY") or "").strip()
GROQ_API_KEY_2 = (os.getenv("GROQ_API_KEY_2") or "").strip()
CEREBRAS_API_KEY = (os.getenv("CEREBRAS_API_KEY") or "").strip()
MISTRAL_API_KEY = (os.getenv("MISTRAL_API_KEY") or "").strip()
CODESTRAL_API_KEY = (os.getenv("CODESTRAL_API_KEY") or "").strip()

GROQ_BASE = "https://api.groq.com/openai/v1/chat/completions"

# --- Job journal path ---
JOURNAL_PATH = ROUTER_JOURNAL_PATH


def _journal_append(line: str):
    try:
        JOURNAL_PATH.parent.mkdir(parents=True, exist_ok=True)
        with open(JOURNAL_PATH, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


def _log_router(job: str, provider: str, model: str, reason: str):
    line = f"[ROUTER] job={job} provider={provider} model={model} reason={reason}"
    print(line, flush=True)
    _journal_append(line)


# --- Personal-data guard: these jobs ALWAYS go to Groq, never Mistral ---
PERSONAL_JOB_TYPES = [
    "remember_personal_fact",
    "forget_personal_fact",
    "list_personal_memory",
    "recall_personal",
    "personal_memory",
    "personal_data",
]

# --- Merit ladder v3: job -> ordered list of (provider, model) ---
# Providers: mistral, groq, codestral, cerebras, gemini_live
# Mistral model IDs are PROVISIONAL until verified against GET /v1/models (key pending).
MERIT_LADDER = {
    "planning": [
        ("mistral", "mistral-large-4"),
        ("groq", "openai/gpt-oss-120b"),
        ("cerebras", "gpt-oss-120b"),
    ],
    "researcher": [
        ("mistral", "mistral-small-4"),
        ("groq", "openai/gpt-oss-120b"),
        ("groq", "qwen/qwen3.8-27b"),
    ],
    "writer": [
        ("mistral", "mistral-small-4"),
        ("groq", "qwen/qwen3.8-27b"),
        ("groq", "openai/gpt-oss-120b"),
    ],
    "coder_chat": [
        ("mistral", "mistral-large-4"),
        ("mistral", "mistral-small-4"),
        ("groq", "openai/gpt-oss-120b"),
    ],
    "coder_fim": [
        ("codestral", "codestral-latest"),
    ],
    "fast": [
        ("cerebras", "gpt-oss-120b"),
        ("groq", "openai/gpt-oss-20b"),
        ("mistral", "mistral-small-4"),
    ],
    "vision": [
        ("groq", "qwen/qwen3.8-27b"),
    ],
    "voice": [
        ("gemini_live", "gemini-3.1-flash-live-preview"),
    ],
}


_FALLBACK_LOGGED = False
def _effective_ladder():
    """Return the effective ladder: drop providers whose API key is absent
    (mistral, codestral, cerebras, groq). If a job's ladder becomes empty,
    fall back to any present provider (Groq gpt-oss-120b first) and log it
    once at startup so no job is left provider-less."""
    global _FALLBACK_LOGGED
    ladder = {}
    for job, entries in MERIT_LADDER.items():
        filtered = []
        for provider, model in entries:
            if provider == "mistral" and not MISTRAL_API_KEY:
                continue
            if provider == "codestral" and not CODESTRAL_API_KEY:
                continue
            if provider == "cerebras" and not CEREBRAS_API_KEY:
                continue
            if provider == "groq" and not (GROQ_API_KEY or GROQ_API_KEY_2):
                continue
            filtered.append((provider, model))
        if not filtered and (GROQ_API_KEY or GROQ_API_KEY_2):
            filtered = [("groq", "openai/gpt-oss-120b")]
            if not _FALLBACK_LOGGED:
                _FALLBACK_LOGGED = True
                print(f"[ROUTER] fallback: job={job} ladder empty -> groq:openai/gpt-oss-120b")
        ladder[job] = filtered
    return ladder


# --- Groq caller (BridgeResult shaped, keys 1+2 rotation) ---
def _call_groq(model, prompt, system_prompt=None, stream=False, timeout=60):
    keys = [(1, GROQ_API_KEY), (2, GROQ_API_KEY_2)]
    keys = [(n, k) for n, k in keys if k]
    if not keys:
        return BridgeResult(False, "", "groq", model, 0, DEAD, "no Groq key configured")
    last = None
    for key_num, key in keys:
        t0 = time.perf_counter()
        headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})
        payload = {"model": model, "messages": messages, "stream": stream,
                   "temperature": 0.3, "max_tokens": 4096}
        try:
            r = requests.post(GROQ_BASE, headers=headers, json=payload, timeout=timeout)
        except requests.exceptions.Timeout as exc:
            last = BridgeResult(False, "", "groq", model, int((time.perf_counter() - t0) * 1000),
                                FALLBACK, f"key#{key_num} timeout: {exc}")
            continue
        except requests.exceptions.RequestException as exc:
            last = BridgeResult(False, "", "groq", model, int((time.perf_counter() - t0) * 1000),
                                FALLBACK, f"key#{key_num} network: {exc}")
            continue
        ms = int((time.perf_counter() - t0) * 1000)
        if r.status_code == 429:
            last = BridgeResult(False, "", "groq", model, ms, RATE,
                                f"key#{key_num} 429 {r.text[:200]}")
            continue
        if r.status_code in (401, 403):
            return BridgeResult(False, "", "groq", model, ms, DEAD,
                                f"key#{key_num} {r.status_code} {r.text[:200]}")
        if r.status_code >= 400:
            last = BridgeResult(False, "", "groq", model, ms, FALLBACK,
                                f"key#{key_num} {r.status_code} {r.text[:200]}")
            continue
        try:
            data = r.json()
            text = (data.get("choices", [{}])[0].get("message", {}).get("content") or "").strip()
        except Exception as exc:
            last = BridgeResult(False, "", "groq", model, ms, FALLBACK, f"key#{key_num} parse: {exc}")
            continue
        return BridgeResult(True, text, "groq", model, ms)
    return last or BridgeResult(False, "", "groq", model, 0, FALLBACK, "all groq keys failed")


# --- Cerebras caller ---
def _call_cerebras(model, prompt, system_prompt=None, stream=False, timeout=60):
    if not CEREBRAS_API_KEY:
        return BridgeResult(False, "", "cerebras", model, 0, DEAD, "no Cerebras API key")
    t0 = time.perf_counter()
    headers = {"Authorization": f"Bearer {CEREBRAS_API_KEY}", "Content-Type": "application/json"}
    messages = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})
    messages.append({"role": "user", "content": prompt})
    payload = {"model": model, "messages": messages, "stream": stream,
               "temperature": 0.3, "max_tokens": 4096}
    try:
        r = requests.post("https://api.cerebras.ai/v1/chat/completions", headers=headers,
                          json=payload, timeout=timeout)
    except requests.exceptions.Timeout as exc:
        return BridgeResult(False, "", "cerebras", model, int((time.perf_counter() - t0) * 1000),
                            FALLBACK, f"timeout: {exc}")
    except requests.exceptions.RequestException as exc:
        return BridgeResult(False, "", "cerebras", model, int((time.perf_counter() - t0) * 1000),
                            FALLBACK, f"network: {exc}")
    ms = int((time.perf_counter() - t0) * 1000)
    if r.status_code == 429:
        return BridgeResult(False, "", "cerebras", model, ms, RATE, f"429 {r.text[:200]}")
    if r.status_code in (401, 403):
        return BridgeResult(False, "", "cerebras", model, ms, DEAD, f"{r.status_code} {r.text[:200]}")
    if r.status_code >= 400:
        return BridgeResult(False, "", "cerebras", model, ms, FALLBACK, f"{r.status_code} {r.text[:200]}")
    try:
        data = r.json()
        text = (data.get("choices", [{}])[0].get("message", {}).get("content") or "").strip()
    except Exception as exc:
        return BridgeResult(False, "", "cerebras", model, ms, FALLBACK, f"parse: {exc}")
    return BridgeResult(True, text, "cerebras", model, ms)


# --- Router entry point ---
def route(job_type, prompt, system_prompt=None, stream=False):
    """Route a job through the merit ladder. Returns BridgeResult."""
    # Personal-data guard: ALWAYS Groq, never Mistral
    if job_type in PERSONAL_JOB_TYPES:
        groq_model = _primary_groq_model(job_type)
        _log_router(job_type, "groq", groq_model, "personal_guard")
        return _call_groq(groq_model, prompt, system_prompt, stream)

    ladder = _effective_ladder().get(job_type, [])
    if not ladder:
        res = BridgeResult(False, "", "none", "", 0, FALLBACK, f"no ladder for job {job_type}")
        _log_router(job_type, "none", "", "no_ladder")
        return res

    last_result = None
    for idx, (provider, model) in enumerate(ladder):
        reason = "primary" if idx == 0 else (last_result.code if last_result else "fallback")
        if provider == "mistral":
            msgs = []
            if system_prompt:
                msgs.append({"role": "system", "content": system_prompt})
            msgs.append({"role": "user", "content": prompt})
            result = mistral_chat(model, msgs, stream=stream)
        elif provider == "codestral":
            result = codestral_complete(model, prompt, system=system_prompt)
        elif provider == "groq":
            result = _call_groq(model, prompt, system_prompt, stream)
        elif provider == "cerebras":
            result = _call_cerebras(model, prompt, system_prompt, stream)
        elif provider == "gemini_live":
            result = BridgeResult(False, "", "gemini_live", model, 0, DEAD,
                                  "voice path handled by Gemini Live, not router")
        else:
            result = BridgeResult(False, "", provider, model, 0, FALLBACK,
                                  f"unknown provider {provider}")

        _log_router(job_type, provider, model, reason)

        if result.ok:
            return result
        if result.code == DEAD:
            return result
        last_result = result

    return last_result or BridgeResult(False, "", "none", "", 0, FALLBACK, "all providers failed")


def _primary_groq_model(job_type):
    """First groq model in the ladder for a job (used by personal guard)."""
    ladder = _effective_ladder().get(job_type, [])
    for provider, model in ladder:
        if provider == "groq":
            return model
    return os.getenv("GROQ_MODEL_FAST", "openai/gpt-oss-20b")


def ladder_summary():
    """Return a human-readable ladder summary for boot printing."""
    eff = _effective_ladder()
    lines = []
    for job in ("planning", "researcher", "writer", "coder_chat", "coder_fim", "fast", "vision", "voice"):
        entries = eff.get(job, [])
        desc = " -> ".join(f"{p}:{m}" for p, m in entries) or "(empty)"
        lines.append(f"  {job}: {desc}")
    return "\n".join(lines)


def plan_first(job_desc: str, job_type: str = "planning") -> str:
    """Planning-first gate: run a planning job first, log the plan, return plan text.
    Chhote one-step tasks should not call this; only team/agentic multi-step entries."""
    prompt = (
        "You are a planning engine. Break the following job into 3-8 concrete, "
        "ordered execution steps. Return ONLY the numbered step list, one step per "
        "line, no intro, no outro, no markdown fences.\n\nJob: "
        + job_desc
    )
    result = route("planning", prompt)
    plan_text = result.text.strip() if result.ok else ""
    steps = [s.strip() for s in plan_text.splitlines() if s.strip()]
    n = len(steps)
    if n < 3:
        n = 3
    if n > 8:
        n = 8
    _log_router(job_type, "planner", result.provider or "none", "plan")
    _journal_append(
        f"[PLAN] job={job_type} plan={n} steps provider={result.provider or 'none'} "
        f"model={result.model or 'none'}"
    )
    print(f"[ROUTER] plan={n} steps job={job_type}", flush=True)
    return plan_text


__all__ = [
    "route",
    "plan_first",
    "PERSONAL_JOB_TYPES",
    "MERIT_LADDER",
    "ladder_summary",
    "BridgeResult",
    "RATE",
    "FALLBACK",
    "DEAD",
    "OK",
]
