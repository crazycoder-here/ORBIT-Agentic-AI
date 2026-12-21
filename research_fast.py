"""
research_fast.py
Fast research helper for ORBIT.

Chain: L1 in-memory/local cache (10 min TTL) -> L2 Tavily search_fast ->
L3 autonomous_web_research (Playwright swarm) fallback -> honest failure.

Synthesis goes through the existing Groq researcher path. Source URLs always
carried in the answer.

Built by Mukul Yadav.
"""
import asyncio
import hashlib
import json
import os
import re
import time
from pathlib import Path

import requests
from dotenv import load_dotenv
from core.paths import RESEARCH_CACHE_DIR, RESEARCH_LOG_PATH

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")
print(f"[ORBIT] TAVILY_API_KEY: {'present' if (os.getenv('TAVILY_API_KEY') or '').strip() else 'missing'}")
CACHE_DIR = RESEARCH_CACHE_DIR
CACHE_DIR.mkdir(parents=True, exist_ok=True)
RESEARCH_LOG = RESEARCH_LOG_PATH
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
PAGE_TIMEOUT = 5
TOKEN_BUDGET = 6000
MIN_TEXT = 500
CACHE_TTL = 600
DEEP_TRIGGERS = ("deep research", "deep dive", "thorough research", "full research")

_MEM_CACHE = {}


def _log(step):
    ts = time.strftime("%Y-%m-%d %H:%M:%S")
    try:
        RESEARCH_LOG.parent.mkdir(parents=True, exist_ok=True)
        with open(RESEARCH_LOG, "a", encoding="utf-8") as f:
            f.write(f"\n### {ts}\n- {step}\n")
    except Exception as e:
        print(f"[research_fast] log failed: {e}")


def _norm(q):
    return " ".join((q or "").strip().lower().split())


def _key_hash():
    return hashlib.sha256((os.getenv("TAVILY_API_KEY") or "").encode("utf-8")).hexdigest()[:8]


def _cache_key(query, search_depth, max_results, include_answer, include_raw_content):
    return f"{_norm(query)}|{search_depth}|{max_results}|{bool(include_answer)}|{bool(include_raw_content)}|{_key_hash()}"


def _cache_path(ckey):
    return CACHE_DIR / (hashlib.sha256(ckey.encode("utf-8")).hexdigest()[:20] + ".json")


def _cache_get(ckey):
    now = time.time()
    entry = _MEM_CACHE.get(ckey)
    if entry is not None:
        ts, data = entry
        if now - ts < CACHE_TTL:
            return data
        _MEM_CACHE.pop(ckey, None)
    p = _cache_path(ckey)
    if p.exists():
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("answer") and now - float(data.get("timestamp", 0)) < CACHE_TTL:
                _MEM_CACHE[ckey] = (float(data.get("timestamp", now)), data)
                return data
            try:
                p.unlink()
            except Exception:
                pass
        except Exception:
            return None
    return None


def _cache_set(ckey, payload):
    now = time.time()
    payload["timestamp"] = now
    _MEM_CACHE[ckey] = (now, payload)
    try:
        _cache_path(ckey).parent.mkdir(parents=True, exist_ok=True)
        _cache_path(ckey).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception as e:
        print(f"[research_fast] cache write failed: {e}")


def ensure_searxng():
    return True


def _tavily_search(query, search_depth, max_results, include_answer, include_raw_content, api_key):
    payload = {
        "api_key": api_key,
        "query": query,
        "search_depth": search_depth,
        "max_results": max_results,
        "include_answer": include_answer,
        "include_raw_content": include_raw_content,
    }
    r = requests.post("https://api.tavily.com/search", json=payload, timeout=20)
    r.raise_for_status()
    data = r.json()
    out = []
    for item in (data.get("results") or [])[:max_results]:
        url = (item.get("url") or "").strip()
        if not url:
            continue
        out.append({
            "title": (item.get("title") or "").strip(),
            "url": url,
            "snippet": (item.get("content") or item.get("snippet") or "").strip(),
            "raw_content": (item.get("raw_content") or "").strip() if include_raw_content else "",
        })
    return out, data.get("answer")


def _clean_html(html):
    text = re.sub(r"<(script|style|nav|footer|header|aside|form|svg|noscript|iframe|button)\b.*?</\1>", " ", html, flags=re.S | re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    low = text.lower()
    if len(text) < 120:
        return ""
    if "cookie" in low and len(text) < 400 and "accept" in low:
        return ""
    return text


def _fetch_page(url):
    try:
        r = requests.get(url, headers={"User-Agent": UA}, timeout=PAGE_TIMEOUT)
        if r.status_code >= 400:
            return ""
        ctype = (r.headers.get("content-type") or "").lower()
        if "html" not in ctype and "text" not in ctype:
            return ""
        return _clean_html(r.text)
    except Exception:
        return ""


def _build_context(results):
    texts = []
    used = set()
    # Prefer raw content for the top 3 results when available.
    for i, r in enumerate(results[:3]):
        rc = (r.get("raw_content") or "").strip()
        if rc:
            texts.append((r, rc))
            used.add(r["url"])
    # Fetch the first result page if nothing usable yet.
    if not texts and results:
        text = _fetch_page(results[0]["url"])
        if text:
            texts.append((results[0], text))
            used.add(results[0]["url"])
    # Fill remaining slots with snippets.
    for r in results:
        if r["url"] in used:
            continue
        if len(texts) >= 5:
            break
        if r.get("snippet"):
            texts.append((r, r["snippet"]))
            used.add(r["url"])
    if not texts:
        return "", []
    context_parts = []
    used_urls = []
    total = 0
    for r, text in texts:
        chunk = text[:1500]
        part = f"\n\n[SOURCE] {r.get('title','')}\nURL: {r['url']}\n{chunk}"
        if total + len(part) > TOKEN_BUDGET:
            break
        context_parts.append(part)
        used_urls.append(r["url"])
        total += len(part)
    return "".join(context_parts), used_urls


def _synthesize(query, context, urls):
    try:
        from llm_router import generate_with_best_model
        from team_agents import call_groq_pool
    except Exception:
        return None, "llm_router unavailable"
    prompt = (
        "You are ORBIT's Researcher. Answer the user's question using ONLY the provided source text. "
        "Be concise and accurate. Do not invent facts. End with a 'SOURCES:' section listing the URLs used.\n\n"
        f"QUESTION: {query}\n\nSOURCE TEXT:\n{context}\n\n"
        f"Available URLs:\n" + "\n".join(f"- {u}" for u in urls)
    )
    text = ""
    try:
        import os as _os
        fast_model = _os.getenv("GROQ_MODEL_FAST", "openai/gpt-oss-20b")
        r = call_groq_pool(fast_model, prompt, max_tokens=768)
        if isinstance(r, str) and r.strip() and not r.startswith("ERROR"):
            text = r.strip()
    except Exception:
        text = ""
    if not text:
        try:
            res = generate_with_best_model(prompt, system_prompt="You are ORBIT's Researcher. Never fabricate sources.")
        except Exception as e:
            return None, str(e)
        if not isinstance(res, dict) or not res.get("ok"):
            return None, (res.get("error") if isinstance(res, dict) else "model failed")
        text = (res.get("text") or "").strip()
    if not text:
        return None, "empty model answer"
    if "SOURCES:" not in text.upper():
        text += "\n\nSOURCES:\n" + "\n".join(f"- {u}" for u in urls)
    else:
        for u in urls:
            if u not in text:
                text += f"\n- {u}"
    return text, None


def _deep_fallback(query, reason):
    _log(f"fallback trigger -> L3 autonomous_web_research (reason: {reason})")
    started = time.time()
    try:
        from web_crawler import run_autonomous_swarm
    except Exception as e:
        _log(f"L3 unavailable: {e}")
        return None, f"deep research unavailable: {e}"
    try:
        summary = asyncio.run(run_autonomous_swarm(query, max_tabs=4))
    except Exception as e:
        _log(f"L3 swarm failed: {e}")
        return None, f"deep research failed: {e}"
    dossier_dir = Path.home() / "Desktop" / "ORBIT_Research"
    text = ""
    urls = []
    try:
        if dossier_dir.exists():
            files = sorted(dossier_dir.glob("*_Dossier_*.txt"), key=lambda p: p.stat().st_mtime, reverse=True)
            if files:
                text = files[0].read_text(encoding="utf-8", errors="ignore")
                urls = re.findall(r"URL:\s*(https?://\S+)", text)
    except Exception as e:
        _log(f"dossier read failed: {e}")
    context = text[:TOKEN_BUDGET] if text else summary
    answer, err = _synthesize(query, context, urls or [])
    elapsed = time.time() - started
    if err:
        _log(f"L3 synthesis failed: {err} (elapsed {elapsed:.1f}s)")
        if text:
            return (text[:1500] + "\n\n" + "\n".join(f"- {u}" for u in urls), None)
        return None, err
    _log(f"L3 deep research ok (elapsed {elapsed:.1f}s, sources={len(urls)})")
    return answer, None


def search_fast(query: str, deep: bool = False, search_depth: str = "", max_results: int = 5,
               include_answer: bool = False, include_raw_content: bool = False) -> str:
    """Primary fast web search lane (cache -> Tavily -> swarm fallback). Returns an answer with source URLs."""
    query = (query or "").strip()
    if not query:
        return "No research query provided."

    total_start = time.perf_counter()
    force_deep = bool(deep) or any(t in query.lower() for t in DEEP_TRIGGERS)
    if force_deep:
        if not search_depth:
            search_depth = "advanced"
        include_raw_content = True
    if not search_depth:
        search_depth = "basic"
    try:
        max_results = int(max_results)
    except (TypeError, ValueError):
        max_results = 5
    max_results = max(1, min(max_results, 10))
    include_answer = bool(include_answer)
    if isinstance(include_raw_content, str):
        include_raw_content = include_raw_content.strip().lower() not in ("", "false", "0", "no")
    else:
        include_raw_content = bool(include_raw_content)

    ckey = _cache_key(query, search_depth, max_results, include_answer, include_raw_content)

    cache_start = time.perf_counter()
    cached = _cache_get(ckey)
    cache_ms = (time.perf_counter() - cache_start) * 1000.0
    if cached:
        total_ms = (time.perf_counter() - total_start) * 1000.0
        print(f"[search_fast] LANE=CACHE query={query!r} cache={cache_ms:.1f}ms search=0.0ms fetch=0.0ms synthesis=0.0ms total={total_ms:.1f}ms")
        _log(f"cache hit (query={query!r}, elapsed={total_ms:.2f}s, sources={len(cached.get('sources', []))})")
        return cached["answer"]

    api_key = (os.getenv("TAVILY_API_KEY") or "").strip()

    search_start = time.perf_counter()
    results = []
    tavily_error = None
    if not api_key:
        tavily_error = "missing TAVILY_API_KEY"
    else:
        try:
            results, _ = _tavily_search(query, search_depth, max_results, include_answer, include_raw_content, api_key)
        except Exception as e:
            tavily_error = str(e)
    search_ms = (time.perf_counter() - search_start) * 1000.0

    if tavily_error or not results:
        reason = tavily_error or "no search results"
        fb_start = time.perf_counter()
        answer, err = _deep_fallback(query, reason)
        fb_ms = (time.perf_counter() - fb_start) * 1000.0
        elapsed = (time.perf_counter() - total_start) * 1000.0
        if answer:
            print(f"[search_fast] LANE=SWARM reason={reason} query={query!r} cache={cache_ms:.1f}ms search={search_ms:.1f}ms fetch=0.0ms synthesis={fb_ms:.1f}ms total={elapsed:.1f}ms")
            _cache_set(ckey, {"query": query, "answer": answer, "sources": re.findall(r"https?://\S+", answer), "elapsed": elapsed / 1000.0})
            return answer
        msg = f"Research failed: Tavily ({reason}); swarm ({err}). No fabricated answer provided."
        print(f"[search_fast] LANE=SWARM reason={reason} query={query!r} cache={cache_ms:.1f}ms search={search_ms:.1f}ms fetch=0.0ms synthesis={fb_ms:.1f}ms total={elapsed:.1f}ms (all failed)")
        _log(f"all paths failed (elapsed={elapsed/1000.0:.2f}s): {msg}")
        return msg

    fetch_start = time.perf_counter()
    context, urls = _build_context(results)
    fetch_ms = (time.perf_counter() - fetch_start) * 1000.0
    if not context or len(context) < MIN_TEXT:
        reason = "insufficient extracted text"
        fb_start = time.perf_counter()
        answer, err = _deep_fallback(query, reason)
        fb_ms = (time.perf_counter() - fb_start) * 1000.0
        elapsed = (time.perf_counter() - total_start) * 1000.0
        if answer:
            print(f"[search_fast] LANE=SWARM reason={reason} query={query!r} cache={cache_ms:.1f}ms search={search_ms:.1f}ms fetch={fetch_ms:.1f}ms synthesis={fb_ms:.1f}ms total={elapsed:.1f}ms")
            _cache_set(ckey, {"query": query, "answer": answer, "sources": re.findall(r"https?://\S+", answer), "elapsed": elapsed / 1000.0})
            return answer
        msg = f"Research failed: Tavily ({reason}); swarm ({err}). No fabricated answer provided."
        print(f"[search_fast] LANE=SWARM reason={reason} query={query!r} cache={cache_ms:.1f}ms search={search_ms:.1f}ms fetch={fetch_ms:.1f}ms synthesis={fb_ms:.1f}ms total={elapsed:.1f}ms (all failed)")
        return msg

    synth_start = time.perf_counter()
    answer, err = _synthesize(query, context, urls)
    synth_ms = (time.perf_counter() - synth_start) * 1000.0
    if err:
        reason = err
        fb_start = time.perf_counter()
        answer, err = _deep_fallback(query, reason)
        fb_ms = (time.perf_counter() - fb_start) * 1000.0
        elapsed = (time.perf_counter() - total_start) * 1000.0
        if answer:
            print(f"[search_fast] LANE=SWARM reason={reason} query={query!r} cache={cache_ms:.1f}ms search={search_ms:.1f}ms fetch={fetch_ms:.1f}ms synthesis={fb_ms:.1f}ms total={elapsed:.1f}ms")
            _cache_set(ckey, {"query": query, "answer": answer, "sources": re.findall(r"https?://\S+", answer), "elapsed": elapsed / 1000.0})
            return answer
        msg = f"Research failed: Tavily ({reason}); swarm ({err}). No fabricated answer provided."
        print(f"[search_fast] LANE=SWARM reason={reason} query={query!r} cache={cache_ms:.1f}ms search={search_ms:.1f}ms fetch={fetch_ms:.1f}ms synthesis={fb_ms:.1f}ms total={elapsed:.1f}ms (all failed)")
        return msg

    elapsed = (time.perf_counter() - total_start) * 1000.0
    print(f"[search_fast] LANE=TAVILY query={query!r} cache={cache_ms:.1f}ms search={search_ms:.1f}ms fetch={fetch_ms:.1f}ms synthesis={synth_ms:.1f}ms total={elapsed:.1f}ms")
    _log(f"tavily path ok (query={query!r}, elapsed={elapsed/1000.0:.2f}s, sources={len(urls)})")
    _cache_set(ckey, {"query": query, "answer": answer, "sources": urls, "elapsed": elapsed / 1000.0})
    return answer


# Aliases for compatibility/import variations.
fast_research = search_fast
research_fast = search_fast


if __name__ == "__main__":
    import sys as _sys
    q = " ".join(_sys.argv[1:]) or "What is quantum computing?"
    print(search_fast(q))
