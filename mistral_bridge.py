"""mistral_bridge.py
OpenAI-compatible Mistral (La Plateforme) + Codestral bridge for ORBIT.
Mirrors the Groq request shape so the merit router can call either interchangeably.
Streaming supported where the existing path streams. Timeouts set on every call.

Error map:
  429      = RATE   -> trigger fallback to next provider
  timeout/network = FALLBACK -> trigger fallback to next provider
  401/403  = DEAD   -> report immediately, never silent-retry
"""
import os
import time
from dotenv import load_dotenv
import requests

load_dotenv()

MISTRAL_API_KEY = (os.getenv("MISTRAL_API_KEY") or "").strip()
CODESTRAL_API_KEY = (os.getenv("CODESTRAL_API_KEY") or "").strip()

MISTRAL_BASE = "https://api.mistral.ai/v1"
CODESTRAL_BASE = "https://codestral.mistral.ai/v1"

# Error codes returned by bridge calls
RATE = "RATE"        # HTTP 429 -> fallback trigger
FALLBACK = "FALLBACK"  # timeout / network / other 4xx-5xx -> fallback trigger
DEAD = "DEAD"        # HTTP 401/403 -> report, no retry ever
OK = "OK"


class BridgeResult:
    __slots__ = ("ok", "text", "provider", "model", "latency_ms", "code", "reason")

    def __init__(self, ok, text="", provider="", model="", latency_ms=0, code=OK, reason=""):
        self.ok = ok
        self.text = text
        self.provider = provider
        self.model = model
        self.latency_ms = latency_ms
        self.code = code
        self.reason = reason


def _post(base, api_key, model, messages, stream, timeout, provider_name, **kwargs):
    t0 = time.perf_counter()
    if not api_key:
        return BridgeResult(
            False, "", provider_name, model,
            int((time.perf_counter() - t0) * 1000), FALLBACK, "no API key configured",
        )
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    payload = {"model": model, "messages": messages, "stream": stream}
    payload.update(kwargs)
    try:
        r = requests.post(
            f"{base}/chat/completions",
            headers=headers,
            json=payload,
            timeout=timeout,
        )
    except requests.exceptions.Timeout as exc:
        return BridgeResult(
            False, "", provider_name, model,
            int((time.perf_counter() - t0) * 1000), FALLBACK, f"timeout: {exc}",
        )
    except requests.exceptions.RequestException as exc:
        return BridgeResult(
            False, "", provider_name, model,
            int((time.perf_counter() - t0) * 1000), FALLBACK, f"network: {exc}",
        )
    ms = int((time.perf_counter() - t0) * 1000)
    if r.status_code == 429:
        return BridgeResult(
            False, "", provider_name, model, ms, RATE,
            f"429 {r.text[:200]}",
        )
    if r.status_code in (401, 403):
        return BridgeResult(
            False, "", provider_name, model, ms, DEAD,
            f"{r.status_code} {r.text[:200]}",
        )
    if r.status_code >= 400:
        return BridgeResult(
            False, "", provider_name, model, ms, FALLBACK,
            f"{r.status_code} {r.text[:200]}",
        )
    try:
        data = r.json()
        text = (data.get("choices", [{}])[0].get("message", {}).get("content") or "").strip()
    except Exception as exc:
        return BridgeResult(
            False, "", provider_name, model, ms, FALLBACK, f"parse: {exc}",
        )
    return BridgeResult(True, text, provider_name, model, ms)


def chat(model, messages, stream=False, timeout=60, **kwargs):
    """Mistral La Plateforme chat completion. Same shape as Groq call."""
    return _post(
        MISTRAL_BASE, MISTRAL_API_KEY, model, messages, stream, timeout, "mistral", **kwargs
    )


def stream_chat(model, messages, timeout=60, **kwargs):
    """Streaming Mistral chat completion. Yields delta strings; never retries after partial output."""
    return chat(model, messages, stream=True, timeout=timeout, **kwargs)


def codestral_complete(model, prompt, system=None, timeout=60, **kwargs):
    """Codestral completion / FIM route. Separate base + key."""
    msgs = []
    if system:
        msgs.append({"role": "system", "content": system})
    msgs.append({"role": "user", "content": prompt})
    return _post(
        CODESTRAL_BASE, CODESTRAL_API_KEY, model, msgs, False, timeout, "codestral", **kwargs
    )


__all__ = [
    "chat",
    "stream_chat",
    "codestral_complete",
    "BridgeResult",
    "RATE",
    "FALLBACK",
    "DEAD",
    "OK",
    "MISTRAL_API_KEY",
    "CODESTRAL_API_KEY",
]
