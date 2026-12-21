"""
llm_router.py
Multi-model cloud reasoning router for ORBIT.

* generate_with_best_model(prompt, system_prompt=None) - cheap/fast cloud call
* query_deepseek_reasoning(query)                    - DeepSeek R1 reasoning

All text calls go through the shared Groq provider layer (team_agents). Google is
voice-only. Keys and model names come from .env.

Built by Mukul Yadav.
"""
import os

from dotenv import load_dotenv

load_dotenv()

# --- Shared provider layer (team_agents) ---
try:
    from team_agents import (
        GROQ_ENDPOINT,
        OLLAMA_BASE_URL,
        LOCAL_MODEL,
        call_groq_pool,
        call_ollama_local,
        _groq_keys_list,
        _log_build_step,
        GROQ_MODEL_CODER,
        GROQ_FALLBACK_BIG,
        GROQ_MODEL_FAST,
        GROQ_MODEL_RESEARCHER,
        GROQ_MODEL_WRITER,
    )
except Exception:
    GROQ_ENDPOINT = "https://api.groq.com/openai/v1/chat/completions"
    OLLAMA_BASE_URL = "http://localhost:11434"
    LOCAL_MODEL = os.getenv("LOCAL_MODEL", "qwen2.5-coder:7b")

    def call_groq_pool(model, prompt, timeout=60, max_tokens=4096):
        return "ERROR: team_agents unavailable."

    def call_ollama_local(model_name, prompt):
        return "ERROR: Ollama not reachable."

    def _groq_keys_list():
        out = []
        for i in (1, 2, 3, 4):
            env = "GROQ_API_KEY" if i == 1 else f"GROQ_API_KEY_{i}"
            v = (os.getenv(env) or "").strip()
            if v:
                out.append((i, v))
        return out

    def _log_build_step(step):
        print(f"[LLM_ROUTER] {step}")

    GROQ_MODEL_CODER = os.getenv("GROQ_MODEL_CODER", "openai/gpt-oss-120b")
    GROQ_FALLBACK_BIG = "openai/gpt-oss-120b"
    GROQ_MODEL_FAST = os.getenv("GROQ_MODEL_FAST", "openai/gpt-oss-20b")
    GROQ_MODEL_RESEARCHER = os.getenv("GROQ_MODEL_RESEARCHER", "openai/gpt-oss-120b")
    GROQ_MODEL_WRITER = os.getenv("GROQ_MODEL_WRITER", "qwen/qwen3.8-27b")

# --- Mistral (optional) ---
MISTRAL_API_KEY = (os.getenv("MISTRAL_API_KEY") or "").strip()
MISTRAL_MODEL = (os.getenv("MISTRAL_MODEL") or "mistral-small-latest").strip()
MISTRAL_ENDPOINT = "https://api.mistral.ai/v1/chat/completions"

# --- Groq model chain from .env ---
_GROQ_MODELS_CACHE = None


def _groq_model_chain():
    models = []
    for env_name in ("GROQ_MODEL_CODER", "GROQ_MODEL_FAST", "GROQ_FALLBACK_BIG",
                     "GROQ_FALLBACK_FAST", "GROQ_MODEL_RESEARCHER", "GROQ_MODEL_WRITER"):
        v = (os.getenv(env_name) or "").strip()
        if v and v not in models:
            models.append(v)
    for c in (GROQ_MODEL_CODER, GROQ_FALLBACK_BIG, GROQ_MODEL_FAST):
        if c and c not in models:
            models.append(c)
    return models


def _groq_available_models():
    global _GROQ_MODELS_CACHE
    if _GROQ_MODELS_CACHE is not None:
        return _GROQ_MODELS_CACHE
    keys = _groq_keys_list()
    key = keys[0][1] if keys else (os.getenv("GROQ_API_KEY") or "").strip()
    if not key:
        _GROQ_MODELS_CACHE = []
        return []
    try:
        resp = requests.get(
            "https://api.groq.com/openai/v1/models",
            headers={"Authorization": f"Bearer {key}"},
            timeout=10,
        )
        resp.raise_for_status()
        data = resp.json()
        ids = [m.get("id") for m in data.get("data", []) if m.get("id")]
        _GROQ_MODELS_CACHE = ids
        return ids
    except Exception:
        _GROQ_MODELS_CACHE = []
        return []


def _resolve_groq_model():
    chain = _groq_model_chain()
    available = set(_groq_available_models())
    if not available:
        return chain[0] if chain else None
    for m in chain:
        if m in available:
            return m
    return (list(available)[0] if available else (chain[0] if chain else None))


# Startup validation (cached).
try:
    _groq_available_models()
except Exception:
    pass


def _is_error_result(r):
    return isinstance(r, str) and r.startswith("ERROR")


def generate_with_best_model(prompt: str, system_prompt: str = None) -> dict:
    """Route a prompt to the best available cloud model. Always returns a dict."""
    if not prompt:
        return {"ok": False, "error": "empty prompt", "text": ""}

    messages = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})
    messages.append({"role": "user", "content": prompt})

    full_prompt = prompt if not system_prompt else f"{system_prompt}\n\n{prompt}"

    # --- Groq chain ---
    chain = _groq_model_chain()
    resolved = _resolve_groq_model()
    ordered = []
    if resolved and resolved not in ordered:
        ordered.append(resolved)
    for m in chain:
        if m not in ordered:
            ordered.append(m)

    available = set(_groq_available_models())
    for model in ordered:
        if available and model not in available:
            print(f"[LLM_ROUTER] model {model} not in account list; skipping.")
            continue
        print(f"[LLM_ROUTER] model={model}")
        try:
            r = call_groq_pool(model, full_prompt)
            if not _is_error_result(r) and isinstance(r, str) and r.strip():
                _log_build_step(f"LLM_ROUTER used Groq model {model}.")
                return {"ok": True, "text": r.strip(), "model": model}
        except Exception as exc:
            print(f"[LLM_ROUTER] Groq call failed ({exc}).")
            continue

    # --- Mistral (if key present) ---
    if MISTRAL_API_KEY:
        try:
            print(f"[LLM_ROUTER] model={MISTRAL_MODEL}")
            resp = requests.post(
                MISTRAL_ENDPOINT,
                headers={
                    "Authorization": f"Bearer {MISTRAL_API_KEY}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": MISTRAL_MODEL,
                    "messages": messages,
                    "temperature": 0.3,
                    "max_tokens": 2048,
                },
                timeout=45,
            )
            resp.raise_for_status()
            data = resp.json()
            text = (data["choices"][0]["message"]["content"] or "").strip()
            if text:
                _log_build_step(f"LLM_ROUTER used Mistral model {MISTRAL_MODEL}.")
                return {"ok": True, "text": text, "model": MISTRAL_MODEL}
        except Exception as exc:
            print(f"[LLM_ROUTER] Mistral call failed: {exc}")

    # --- Local Ollama ---
    try:
        print(f"[LLM_ROUTER] model={LOCAL_MODEL}")
        r = call_ollama_local(LOCAL_MODEL, full_prompt)
        if not _is_error_result(r) and isinstance(r, str) and r.strip():
            _log_build_step(f"LLM_ROUTER used Ollama model {LOCAL_MODEL}.")
            return {"ok": True, "text": r.strip(), "model": LOCAL_MODEL}
    except Exception as exc:
        print(f"[LLM_ROUTER] Ollama call failed: {exc}")

    print("[LLM_ROUTER] No cloud reasoning model is reachable right now, sir.")
    _log_build_step("LLM_ROUTER give-up: no reachable model.")
    return {"ok": False, "error": "no reachable model", "text": ""}


def query_deepseek_reasoning(query: str) -> str:
    """Ask DeepSeek R1 for a deep reasoning answer."""
    if not query:
        return ""
    models = [os.getenv("GROQ_DEEPSEEK_MODEL", "deepseek-r1-distill-llama-70b")] + _groq_model_chain()
    # dedup
    seen = set()
    ordered = []
    for m in models:
        if m and m not in seen:
            seen.add(m)
            ordered.append(m)

    available = set(_groq_available_models())
    for model in ordered:
        if available and model not in available:
            continue
        print(f"[LLM_ROUTER] model={model}")
        try:
            r = call_groq_pool(model, query)
            if not _is_error_result(r) and isinstance(r, str) and r.strip():
                _log_build_step(f"LLM_ROUTER deepseek used Groq model {model}.")
                return r.strip()
        except Exception as exc:
            print(f"[LLM_ROUTER] Groq call failed ({exc}).")
            continue

    try:
        print(f"[LLM_ROUTER] model={LOCAL_MODEL}")
        r = call_ollama_local(LOCAL_MODEL, query)
        if not _is_error_result(r) and isinstance(r, str) and r.strip():
            return r.strip()
    except Exception:
        pass

    return "DeepSeek reasoning failed, sir: no reachable model."


__all__ = ["generate_with_best_model", "query_deepseek_reasoning"]
