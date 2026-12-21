"""OpenRouter brain: model list (free/paid), streaming chat with stop, key status, free-limit counter.
Stdlib only. Key comes from the OPENROUTER_API_KEY env var (ORBIT's .env) - never hardcode it."""
import json, os, time, urllib.request, urllib.error
from datetime import datetime, timezone
from pathlib import Path

DATA = Path(os.environ.get("ORBIT_DATA", r"C:\Users\mukul\ORBIT_Data"))
BASE = "https://openrouter.ai/api/v1"
FREE_DAILY = int(os.environ.get("ORBIT_FREE_DAILY", "50"))  # 1000 once the account bought $10 credits
FREE_RPM = 20
_USAGE = DATA / "free_usage.json"


def _open(path, body=None, timeout=120):
    key = os.environ.get("OPENROUTER_API_KEY", "")
    if not key:
        raise RuntimeError("OPENROUTER_API_KEY missing")
    req = urllib.request.Request(
        BASE + path,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Authorization": "Bearer " + key, "Content-Type": "application/json", "X-Title": "ORBIT"},
    )
    return urllib.request.urlopen(req, timeout=timeout)


def _http_msg(e):
    try:
        return json.loads(e.read())["error"]["message"]
    except Exception:
        return str(e.reason)


def _f(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


# ---------- models ----------

def classify_model(m):
    """One /models entry -> what the picker needs. Price "0" = free, "-1" = router (price unknown)."""
    p = m.get("pricing") or {}
    pin, pout = _f(p.get("prompt")), _f(p.get("completion"))
    router = pin == -1 or pout == -1
    free = not router and pin == 0 and pout == 0
    return {
        "id": m["id"],
        "name": m.get("name", m["id"]),
        "free": free,
        "router": router,
        "tools": "tools" in (m.get("supported_parameters") or []),
        "ctx": m.get("context_length"),
        "in_per_m": None if router or pin is None else round(pin * 1e6, 4),
        "out_per_m": None if router or pout is None else round(pout * 1e6, 4),
        "may_train": free,  # free tiers may train on prompts: keep sensitive work on paid models
    }


def list_models(force=False):
    f = DATA / "cache" / "models.json"
    if not force and f.exists() and time.time() - f.stat().st_mtime < 6 * 3600:
        return json.loads(f.read_text("utf-8"))
    with _open("/models", timeout=30) as r:
        models = [classify_model(m) for m in json.load(r)["data"]]
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(models), "utf-8")
    return models


# ---------- free-limit counter (OpenRouter has no API for "free requests left") ----------

def _usage():
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    try:
        u = json.loads(_USAGE.read_text("utf-8"))
    except (OSError, ValueError):
        u = {}
    if u.get("day") != day:
        u = {"day": day, "n": 0, "recent": []}
    u["recent"] = [t for t in u["recent"] if time.time() - t < 60]
    return u


def _save_usage(u):
    _USAGE.parent.mkdir(parents=True, exist_ok=True)
    _USAGE.write_text(json.dumps(u), "utf-8")


def free_status():
    u = _usage()
    return {"used_today": u["n"], "left_today": max(0, FREE_DAILY - u["n"]),
            "left_this_minute": max(0, FREE_RPM - len(u["recent"]))}


def can_use(model_id):
    if not model_id.endswith(":free"):
        return True, ""
    s = free_status()
    if s["left_today"] == 0:
        return False, "Aaj ki free limit khatam hai - paid model chuno ya kal try karo"
    if s["left_this_minute"] == 0:
        return False, "Free models 1 minute mein 20 requests tak - thoda ruko"
    return True, ""


def _count_free(exhausted=False):
    u = _usage()
    u["n"] = FREE_DAILY if exhausted else u["n"] + 1
    if not exhausted:
        u["recent"].append(time.time())
    _save_usage(u)


# ---------- streaming ----------

def parse_stream(lines, stop=None):
    """OpenRouter SSE lines -> events: text / tool_calls / done / error / stopped."""
    calls, usage, finish = {}, None, None
    for raw in lines:
        if stop is not None and stop.is_set():
            yield {"type": "stopped"}
            return
        line = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else raw
        line = line.strip()
        if not line.startswith("data:"):
            continue  # blank lines and ': OPENROUTER PROCESSING' keep-alive comments
        payload = line[5:].strip()
        if payload == "[DONE]":
            break
        try:
            obj = json.loads(payload)
        except ValueError:
            continue
        if "error" in obj:  # mid-stream errors arrive as normal data events
            e = obj["error"]
            yield {"type": "error", "message": e.get("message", str(e)) if isinstance(e, dict) else str(e)}
            return
        usage = obj.get("usage") or usage
        for ch in obj.get("choices") or []:
            d = ch.get("delta") or {}
            if d.get("content"):
                yield {"type": "text", "delta": d["content"]}
            for tc in d.get("tool_calls") or []:
                c = calls.setdefault(tc.get("index", 0), {"id": "", "name": "", "args": ""})
                c["id"] = tc.get("id") or c["id"]
                fn = tc.get("function") or {}
                if fn.get("name") and not c["name"]:
                    c["name"] = fn["name"]
                c["args"] += fn.get("arguments") or ""
            finish = ch.get("finish_reason") or finish
    if calls:
        out = []
        for i in sorted(calls):
            c = calls[i]
            try:
                args = json.loads(c["args"] or "{}")
            except ValueError:
                args = None  # model sent broken JSON; caller decides (retry / report)
            out.append({"id": c["id"], "name": c["name"], "args": args, "raw_args": c["args"]})
        yield {"type": "tool_calls", "calls": out}
    yield {"type": "done", "usage": usage, "finish": finish}


def stream_chat(model, messages, tools=None, stop=None, **opts):
    """Generator of events (see parse_stream). stop = threading.Event; set it to cancel.
    Closing the connection also stops generation on providers that support cancel."""
    ok, why = can_use(model)
    if not ok:
        yield {"type": "error", "message": why}
        return
    if model.endswith(":free"):
        _count_free()
    body = {"model": model, "messages": messages, "stream": True, **opts}
    if tools:
        body["tools"] = tools
    try:
        resp = _open("/chat/completions", body)
    except urllib.error.HTTPError as e:
        msg = _http_msg(e)
        if e.code == 429 and "day" in msg.lower() and model.endswith(":free"):
            _count_free(exhausted=True)
        yield {"type": "error", "code": e.code, "message": msg}
        return
    except Exception as e:
        yield {"type": "error", "message": str(e)}
        return
    try:
        yield from parse_stream(resp, stop)
    except OSError as e:
        yield {"type": "error", "message": "connection toota: " + str(e)}
    finally:
        resp.close()


# ---------- connection status (same shape the Connections page uses for every row) ----------

def key_status():
    t = time.time()
    try:
        with _open("/key", timeout=15) as r:
            data = json.load(r).get("data", {})
        ms = int((time.time() - t) * 1000)
        return {"state": "green" if ms < 3000 else "amber", "detail": f"{ms} ms", "data": data, "checked": time.time()}
    except urllib.error.HTTPError as e:
        return {"state": "red", "detail": f"HTTP {e.code}: {_http_msg(e)}", "checked": time.time()}
    except Exception as e:
        return {"state": "red", "detail": str(e), "checked": time.time()}
