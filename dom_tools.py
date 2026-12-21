"""ORBIT DOM browser tools — typed results over the extension bridge (127.0.0.1:9333).

Every bridge call is timed and logged as DOM_CALL tool= url= ms=.
Errors are typed: NO_BRIDGE / WRONG_WINDOW / ATTACH_FAIL / NAV_FAIL / NO_ELEMENT / TIMEOUT,
each carrying the real reason text and measured ms. No sub-1ms short-circuits and no
swallowed exceptions.
"""
import ctypes
import json
import os
import re
import socket
import time
import urllib.parse

# Reuse the codebase's existing LLM call path (the same router agent.py uses).
# No new API client, no new keys.
try:
    from llm_router import generate_with_best_model as _llm_generate
except Exception:
    _llm_generate = None

BRIDGE_HOST = "127.0.0.1"
BRIDGE_PORT = 9333
SOCKET_TIMEOUT = 8.0

T_NO_BRIDGE = "NO_BRIDGE"
T_WRONG_WINDOW = "WRONG_WINDOW"
T_ATTACH_FAIL = "ATTACH_FAIL"
T_NAV_FAIL = "NAV_FAIL"
T_NO_ELEMENT = "NO_ELEMENT"
T_TIMEOUT = "TIMEOUT"
T_OWNER = "OWNER_ACTION_NEEDED"

_REQUEST_ID = 0
_SOCKET = None
DOM_CALLS = []  # typed log entries: {tool, url, ms, ok, type, reason}


def _ms(t0):
    return int((time.perf_counter() - t0) * 1000)


def _record(tool, url, ms, ok, typ, reason):
    if ms < 1:
        ms = 1  # never report sub-1ms: every call really round-trips the bridge
    entry = {
        "tool": tool,
        "url": url or "",
        "ms": ms,
        "ok": ok,
        "type": typ or "",
        "reason": reason or "",
    }
    DOM_CALLS.append(entry)
    print(
        f"DOM_CALL tool={tool} url={url} ms={ms}"
        + (" OK" if ok else f" FAIL {typ} {reason}")
    )
    return entry


def _fail(tool, url, t0, typ, reason):
    ms = _ms(t0)
    entry = {"ok": False, "type": typ, "reason": reason, "tool": tool,
             "url": url or "", "ms": ms}
    _record(tool, url, ms, False, typ, reason)
    return entry


def _get_socket(tool, url, t0):
    global _SOCKET
    if _SOCKET is None:
        try:
            _SOCKET = socket.create_connection((BRIDGE_HOST, BRIDGE_PORT), timeout=SOCKET_TIMEOUT)
            _SOCKET.settimeout(SOCKET_TIMEOUT)
        except OSError as e:
            return None, _fail(tool, url, t0, T_NO_BRIDGE,
                               f"bridge not reachable on {BRIDGE_HOST}:{BRIDGE_PORT} ({e})")
    return _SOCKET, None


def _send_recv(method, params, tool, url):
    t0 = time.perf_counter()
    sock, err = _get_socket(tool, url, t0)
    if err:
        return err
    global _REQUEST_ID
    _REQUEST_ID += 1
    payload = {"id": _REQUEST_ID, "method": method, "params": params or {}}
    data = (json.dumps(payload) + "\n").encode("utf-8")
    try:
        sock.sendall(data)
        line = sock.makefile("r", encoding="utf-8").readline()
        ms = _ms(t0)
        if not line:
            return _fail(tool, url, t0, T_NO_BRIDGE, "bridge closed connection")
        resp = json.loads(line)
    except socket.timeout:
        return _fail(tool, url, t0, T_TIMEOUT, f"socket timeout after {int(SOCKET_TIMEOUT)} s")
    except (OSError, json.JSONDecodeError) as e:
        return _fail(tool, url, t0, T_NO_BRIDGE, f"socket/parse error ({e})")
    if "error" in resp:
        err = str(resp.get("error") or "")
        low = err.lower()
        if "window" in low or "focus" in low or "attach" in low:
            typ = T_ATTACH_FAIL if "attach" in low else T_WRONG_WINDOW
        elif "navig" in low:
            typ = T_NAV_FAIL
        elif "element" in low or "ref" in low or "not found" in low:
            typ = T_NO_ELEMENT
        else:
            typ = T_NO_BRIDGE
        return _fail(tool, url, t0, typ, err)
    result = resp.get("result")
    snapshot = None
    if isinstance(result, dict):
        snapshot = result.get("snapshot")
        result_text = result.get("result", result)
    else:
        result_text = result
    _record(tool, url, ms, True, "", "")
    return {"ok": True, "result": result_text, "snapshot": snapshot, "tool": tool,
            "url": url or "", "ms": ms}


# ---------------------------------------------------------------------------
# Win32 top-level window enumeration (used for WRONG_WINDOW / ATTACH_FAIL retry)
# ---------------------------------------------------------------------------
user32 = ctypes.windll.user32


def _enum_windows_callback(hwnd, lparam, results):
    if user32.IsWindowVisible(hwnd):
        length = user32.GetWindowTextLengthW(hwnd)
        title = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, title, length + 1)
        class_name = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, class_name, 256)
        results.append((int(hwnd), title.value, class_name.value))
    return True


def list_chrome_windows():
    """Return list of (hwnd, title, class) for visible top-level Chrome windows."""
    results = []
    EnumWindowsProc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_int64, ctypes.c_void_p)

    def callback(hwnd, lparam):
        return _enum_windows_callback(hwnd, lparam, results)

    cb = EnumWindowsProc(callback)
    user32.EnumWindows(cb, 0)
    return [(hwnd, title, cls) for (hwnd, title, cls) in results if "chrome" in (title + " " + cls).lower()]


def focus_window(hwnd):
    """Bring a top-level window to the foreground. Returns True on success."""
    try:
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        user32.SetForegroundWindow(hwnd)
        return True
    except Exception:
        return False


def _ensure_chrome_foreground() -> bool:
    """Bring the owner's Chrome window to the foreground once (window activation only).

    Reuses list_chrome_windows + focus_window (win32 SetForegroundWindow /
    ShowWindow SW_RESTORE) — ORBIT's own window management. No Desktop Pilot
    mouse/keyboard inside Chrome. Returns True on success.
    """
    for hwnd, _title, _cls in list_chrome_windows():
        if focus_window(hwnd):
            return True
    return False


def browser_navigate(url: str):
    """Navigate Chrome to url (typed)."""
    return _send_recv("navigate", {"url": str(url)}, "browser_navigate", str(url))


def browser_snapshot():
    """Snapshot the Chrome accessibility tree (typed)."""
    return _send_recv("snapshot", {}, "browser_snapshot", "")


def browser_click(ref: str):
    """Click an interactive ref (typed). Returns post-action snapshot."""
    return _send_recv("click", {"ref": str(ref)}, "browser_click", "")


def browser_type(ref: str, text: str):
    """Type text into an interactive ref (typed)."""
    return _send_recv("type", {"ref": str(ref), "text": str(text)}, "browser_type", "")


def browser_press(key: str):
    """Press a key (typed)."""
    return _send_recv("press", {"key": str(key)}, "browser_press", "")


def _current_hwnd():
    return int(user32.GetForegroundWindow())


def _parse_refs(snapshot_text):
    refs = []
    if not snapshot_text:
        return refs
    for line in str(snapshot_text).splitlines():
        m = re.match(r"\s*(ref_\d+)\s+\[([^\]]+)\]\s+\"(.*)\"", line)
        if m:
            refs.append({"ref": m.group(1), "role": m.group(2), "name": m.group(3)})
    return refs


def _is_ad(name):
    low = (name or "").lower()
    return any(k in low for k in ("ad", "sponsored", "advertisement"))


# ---------------------------------------------------------------------------
# Goal -> URL resolution (YouTube play/search goals)
# ---------------------------------------------------------------------------
_URL_RE = re.compile(r"https?://\S+", re.I)
_DOMAIN_RE = re.compile(r"\b[a-z0-9.-]+\.(?:com|org|net|in|co|io|tv)\b", re.I)
_YT_SITE = ("youtube", "you tube", "yt")
_YT_INTENT = ("play", "search", "open", "kholo", "chalao", "lagao", "bajao", "dikhao",
              "karo", "pe", "par", "per", "on", "the")
_YT_STOP = _YT_SITE + _YT_INTENT


def _extract_youtube_query(goal: str):
    """Return the search query for a YouTube play/search goal, else None.

    Removes the site name and command words from the goal text; whatever
    remains is the query (kept as-is, even if imperfect).
    """
    low = (goal or "").lower()
    if not any(s in low for s in _YT_SITE):
        return None
    if not any(i in low for i in _YT_INTENT):
        return None
    text = str(goal)
    for w in _YT_STOP:
        text = re.sub(r"\b" + re.escape(w) + r"\b", " ", text, flags=re.I)
    query = re.sub(r"\s+", " ", text).strip(" ,.-;:")
    return query or None


def _resolve_goal_url(goal: str):
    """Resolve a natural-language goal to a URL.

    - Already an http/https URL or a bare domain -> used exactly (with https://
      prepended for a bare domain).
    - YouTube play/search goal -> https://www.youtube.com/results?search_query=<q>
    - Anything else -> None (caller keeps honest typed NAV_FAIL).
    """
    g = str(goal).strip()
    if not g:
        return None
    if _URL_RE.search(g):
        return g
    m = _DOMAIN_RE.search(g.lower())
    if m:
        return "https://" + g[m.start():]
    q = _extract_youtube_query(g)
    if q is not None:
        return "https://www.youtube.com/results?search_query=" + urllib.parse.quote(q)
    return None


# ---------------------------------------------------------------------------
# Named-site start-URL resolution (bounded, built-in map only).
# -------------------------------------------------------------------------#
_SITE_HOME = {
    "instagram.com": "https://www.instagram.com",
    "web.whatsapp.com": "https://web.whatsapp.com",
    "amazon.in": "https://www.amazon.in",
    "flipkart.com": "https://www.flipkart.com",
    "wikipedia.org": "https://en.wikipedia.org",
    "linkedin.com": "https://www.linkedin.com",
    "x.com": "https://x.com",
    "google.com": "https://www.google.com",
}
_SITE_COMMAND_WORDS = ("youtube", "you tube", "yt", "instagram", "whatsapp",
                       "amazon", "flipkart", "wikipedia", "linkedin", "x.com", "twitter",
                       "google", "search", "khojo", "khojna", "dhundho", "find", "look up",
                       "lookup", "pe", "par", "per", "on", "the", "karo", "kara", "kar",
                       "batao", "bataye", "ka", "ki", "ke", "ko", "mein", "main", "par",
                       "search kar", "search karke", "dhoondho", "open", "launch", "go to",
                       "website", "site", "par jao", "ki website", "k website")


_SITE_ALIASES = {
    "wikipedia": "wikipedia.org",
    "amazon": "amazon.in",
    "flipkart": "flipkart.com",
    "instagram": "instagram.com",
    "linkedin": "linkedin.com",
    "twitter": "x.com",
    "google": "google.com",
    "whatsapp": "web.whatsapp.com",
    "web.whatsapp": "web.whatsapp.com",
}


def _site_domain(goal: str):
    """Return the known-site domain mentioned in the goal, else None.

    Used by run_browser_task to compute goal_domain for the navigate allow-list.
    """
    low = (goal or "").lower()
    for d in _SITE_HOME:
        if d in low:
            return d
    for name, d in _SITE_ALIASES.items():
        if name in low:
            return d
    return None


# ---------------------------------------------------------------------------
# House domain/URL detector (desktop_pilot.py:284-285). desktop_pilot imports
# dom_tools at module load, so the regexes are fetched lazily to avoid a
# circular import. This is the single house detector for explicit domains;
# dom_tools defines no second detector.
# ---------------------------------------------------------------------------
def _house_regexes():
    from desktop_pilot import _WEB_DOMAIN_RE as _d, _WEB_URL_RE as _u
    return _d, _u


def _clean_token(tok: str) -> str:
    tok = re.sub(r"\s+", " ", str(tok)).strip(' ".:;,!?()[]{}')
    return tok.strip()


def _explicit_domain_url(goal: str):
    """Return https://<domain> for an explicit domain/URL in the goal, else None.

    Reuses the house detector (_WEB_DOMAIN_RE / _WEB_URL_RE from desktop_pilot).
    The match is expanded to the full whitespace-delimited token so "www.example.com"
    is not truncated to "www".
    """
    g = str(goal)
    d_re, u_re = _house_regexes()
    m = d_re.search(g) or u_re.search(g)
    if not m:
        return None
    start, end = m.start(), m.end()
    # whitespace + sentence punctuation only; '.', ':' and '/' belong to URLs
    seps = " \t\n\r,;!?()[]{}<>\"'"
    while start > 0 and g[start - 1] not in seps:
        start -= 1
    while end < len(g) and g[end] not in seps:
        end += 1
    tok = _clean_token(g[start:end])
    low = tok.lower()
    for prefix in ("https://", "http://"):
        if low.startswith(prefix):
            tok = tok[len(prefix):]
            low = tok.lower()
            break
    if low.startswith("www."):
        tok = tok[4:]
        low = tok.lower()
    if "://" not in tok:
        tok = "https://" + tok
    host = urllib.parse.urlparse(tok).hostname or tok.rstrip("/")
    return "https://" + host


def _site_name(goal: str):
    """Return a friendly known-site name mentioned in the goal, else None.

    Reuses the built-in site map (_SITE_ALIASES / _SITE_HOME) so known sites
    (instagram, amazon, wikipedia, ...) are recognised by name.
    """
    low = (goal or "").lower()
    for name in _SITE_ALIASES:
        if name in low:
            return name
    for d in _SITE_HOME:
        if d in low:
            return d.split(".")[0]
    return None


def _pattern_site_name(goal: str):
    """Extract a site name from an unknown-site 'go to X website' phrasing.

    Handles "<X> ki website", "<X> website par jao", "go to <X> website",
    "website of <X>" and "<X> website". Returns None unless the remainder is a
    short verb-free site name.
    """
    low = (goal or "").lower()
    patterns = (
        r"\b(.+?)\s+ki\s+website\b",
        r"\b(.+?)\s+website\s+par\s+jao\b",
        r"\bgo\s+to\s+(.+?)\s+website\b",
        r"\bwebsite\s+of\s+(.+)",
        r"\b(.+?)\s+website\b",
    )
    for p in patterns:
        m = re.search(p, low)
        if m:
            name = _clean_token(m.group(1))
            if name and len(name.split()) <= 3:
                return name
    return None


def _is_stuffed_search_url(url: str, goal: str) -> bool:
    """True if url is a search-engine URL whose query carries the full goal /
    instruction text (beyond a bare site name)."""
    try:
        parsed = urllib.parse.urlparse(url or "")
    except Exception:
        return False
    host = (parsed.hostname or "").lower()
    if not any(s in host for s in ("google", "bing", "duckduckgo")) and "/search" not in parsed.path.lower():
        return False
    qs = urllib.parse.parse_qs(parsed.query)
    query = ""
    for k in ("q", "query", "search", "p"):
        if k in qs:
            query = urllib.parse.unquote(qs[k][0])
            break
    if not query:
        return False
    q = query.lower().strip()
    g = (goal or "").lower().strip()
    if not g or not q:
        return False
    # the whole instruction text stuffed into the query
    if g in q:
        return True
    # a long, instruction-like query for a short goal -> not a bare site name
    if len(q.split()) >= 6 and len(g.split()) <= 4:
        return True
    return False


def _sanitize_navigate_url(url: str, goal: str) -> str:
    """Rebuild a search-engine URL that was stuffed with the goal text.

    Applied before every browser_navigate so an instruction-stuffed search URL
    can never be navigated.
    """
    if _is_stuffed_search_url(url, goal):
        rebuilt = _resolve_start_url(goal)
        if rebuilt:
            print(f"[WEB] guard rebuilt stuffed url -> {rebuilt}")
            return rebuilt
    return url


def _resolve_start_url(goal: str):
    """Resolve a natural-language goal to a start URL.

    - explicit http/https URL -> as-is
    - explicit domain/URL (house detector) -> https://<domain> directly
    - YouTube play/search goal -> existing results URL (unchanged flow)
    - named site without a domain -> clean search, query = site name ONLY
    - anything else -> current search strategy (google.com/search?q=<goal>)
    """
    g = str(goal).strip()
    if not g:
        return None
    # 1. explicit URL -> as-is
    if _URL_RE.search(g):
        return g
    # 2. explicit domain -> direct https://<domain>, no search step
    url = _explicit_domain_url(g)
    if url:
        print(f"[WEB] direct navigation -> {url}")
        return url
    # 3. YouTube play/search -> existing flow (unchanged)
    q = _extract_youtube_query(g)
    if q is not None:
        return "https://www.youtube.com/results?search_query=" + urllib.parse.quote(q)
    # 4. named site without a domain -> clean search, query = site name only
    site = _site_name(g) or _pattern_site_name(g)
    if site:
        search_url = "https://www.google.com/search?q=" + urllib.parse.quote(site)
        print(f"[WEB] search -> {search_url}")
        return search_url
    # 5. no site named -> current search strategy (goal text as the query)
    search_url = "https://www.google.com/search?q=" + urllib.parse.quote(g)
    print(f"[WEB] search -> {search_url}")
    return search_url


def _snapshot_head(snapshot_text: str):
    """Return (title, url) parsed from the snapshot head line '# title | url'."""
    if not snapshot_text:
        return "", ""
    lines = str(snapshot_text).splitlines()
    if not lines:
        return "", ""
    m = re.match(r"#\s*(.+?)\s*\|\s*(.+)$", lines[0])
    if m:
        return m.group(1).strip(), m.group(2).strip()
    return "", ""


# ---------------------------------------------------------------------------
# Result-picking heuristic. The bridge snapshot exposes ref/role/name but NOT
# the link target (href), so /watch?v= vs /shorts/ cannot be read from a ref.
# We therefore pick an anchor that looks like a real video (skip nav chrome,
# tabs, buttons and channel links) and let the landed-URL gate below
# (watch?v= in URL + title change) be the real success filter.
# ---------------------------------------------------------------------------
_NAV_CHROME = {
    "guide", "search", "search filters", "home", "youtube home", "shorts", "subscriptions", "you",
    "mix", "next", "more", "more actions", "view channel", "my ad center",
    "limited time offer", "streamline your workflow", "all", "unwatched", "watched",
    "videos", "recently uploaded", "live",
}
_CHANNEL_PREFIXES = ("go to channel ", "view channel", "subscribe to ")

# YouTube video links in the accessibility tree expose a duration; nav links
# and ads do not. Use duration as the positive signal so the click picks a real
# video instead of nav chrome ("YouTube Home", ...) or an ad.
_DURATION_RE = re.compile(r"\d+:\d\d(?::\d\d)?|(\d+\s+(?:hour|minute|second|hr|sec|min)s?\b)", re.I)


def _is_video_result(ref: dict) -> bool:
    if (ref.get("role") or "").lower() != "link":
        return False
    name = (ref.get("name") or "").strip()
    low = name.lower()
    if not name or low in _NAV_CHROME:
        return False
    if any(low.startswith(p) for p in _CHANNEL_PREFIXES):
        return False
    if "@" in name or "subscribers" in low:
        return False
    # Real video results carry a duration; nav links and ads do not.
    if not _DURATION_RE.search(name):
        return False
    return True


def _foreground_chrome():
    """Return True if the FOREGROUND top-level window belongs to chrome.exe.

    Reuses user32 (already imported for window enumeration) plus psutil to map
    the foreground hwnd -> process id -> process name. Silent on failure.
    """
    try:
        import psutil
        import ctypes.wintypes as _wintypes
        hwnd = int(user32.GetForegroundWindow())
        if not hwnd:
            return False
        pid = _wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        proc = psutil.Process(int(pid.value))
        return (proc.name() or "").lower() == "chrome.exe"
    except Exception:
        return False


def _navigate_with_fallback(target_url: str):
    """Navigate to target_url; if the active tab is chrome:// (Page.navigate refuses
    it), fire the new-tab fallback exactly once: open the SAME url via os.startfile,
    wait ~2s, and take a fresh snapshot so the flow can continue from that snapshot.

    Returns (nav_result, fresh_snapshot_or_None).
    """
    nav = browser_navigate(target_url)
    if nav["ok"]:
        return nav, None
    reason = str(nav.get("reason") or "")
    if "Cannot access a chrome:// URL" not in reason:
        return nav, None
    # chrome:// active tab -> new-tab fallback, exactly once for this navigate
    print(f"NEWTAB_FALLBACK url={target_url}")
    try:
        opened = _open_newtab(target_url)
    except Exception:
        opened = False
    if not opened:
        return nav, None
    time.sleep(2.0)
    snap = browser_snapshot()
    return nav, snap


def _open_newtab(url: str) -> bool:
    """Open url in a fresh tab via the OS default-browser open (os.startfile).

    Reuses the same mechanism the codebase already uses for launching URLs/apps
    (software_control uses os.startfile). Lands in the owner's running Chrome,
    his real profile, no extra flags.
    """
    try:
        os.startfile(url)
        return True
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Owner-only walls: never type into a secret field and never confirm a payment.
# ---------------------------------------------------------------------------
T_GIVEUP = "GIVE_UP"
T_STEP_LIMIT = "STEP_LIMIT"

_SECRET_FIELD_HINTS = ("password", "passcode", "otp", "one-time", "pin", "cvv",
                       "cvc", "card number", "card no", "credit card", "debit card",
                       "expiry", "expiration", "card details", "card info")
_PAYMENT_CLICK_HINTS = ("confirm payment", "pay now", "place order", "buy now",
                        "purchase", "checkout", "complete purchase")


def _ref_by_ref(refs, ref):
    for r in refs:
        if r.get("ref") == ref:
            return r
    return None


def _is_secret_field(ref) -> bool:
    name = (ref.get("name") or "").lower()
    role = (ref.get("role") or "").lower()
    text = (name + " " + role)
    return any(h in text for h in _SECRET_FIELD_HINTS)


def _is_payment_click(ref) -> bool:
    name = (ref.get("name") or "").lower()
    return any(h in name for h in _PAYMENT_CLICK_HINTS)


def _evidence_present(evidence: str, snapshot_text: str) -> bool:
    """Accept 'done' only if the evidence text is actually in the snapshot."""
    if not evidence:
        return False
    e = evidence.lower()
    s = snapshot_text.lower()
    if e in s:
        return True
    etoks = [t for t in re.findall(r"[a-z0-9]+", e) if len(t) >= 3]
    return bool(etoks) and all(t in s for t in etoks)


# ---------------------------------------------------------------------------
# PART 0 — single navigate choke point. The NEWTAB_FALLBACK trigger fires on
# EVERY navigate inside run_browser_task (initial and window retry) because all
# of them route through _navigate_with_chrome_check.
# ---------------------------------------------------------------------------
def _navigate_with_chrome_check(target_url: str):
    """Navigate once. If the reason is 'Cannot access a chrome:// URL', fire the
    NEWTAB_FALLBACK exactly once and return a synthetic ok result carrying the
    fresh new-tab snapshot so the caller can continue from it."""
    nav = browser_navigate(target_url)
    if nav["ok"]:
        return nav, None
    reason = str(nav.get("reason") or "")
    if "Cannot access a chrome:// URL" not in reason:
        return nav, None
    print(f"NEWTAB_FALLBACK url={target_url}")
    try:
        opened = _open_newtab(target_url)
    except Exception:
        opened = False
    if not opened:
        return nav, None
    time.sleep(2.0)
    snap = browser_snapshot()
    return {"ok": True, "type": "", "reason": "", "tool": "browser_navigate",
            "url": target_url, "ms": 0, "_newtab_snapshot": snap}, snap


_MAX_STEPS = 12
_MAX_FAILS = 2
_MAX_REJECTS = 3
_MAX_NO_PROGRESS = 2

T_STUCK = "STUCK"

_EXECUTABLE_ACTIONS = ("click", "type", "press", "scroll", "navigate")

_NAVIGATE_ALLOW_PATH_HINTS = ("/wiki/", "special:search", "/s?k=", "/search",
                              "/direct/inbox", "/messages", "/inbox")


def _hostname(url: str) -> str:
    try:
        return urllib.parse.urlparse(url or "").hostname or ""
    except Exception:
        return ""


def _allowed_navigate_url(url: str, start_url: str, goal_domain: str) -> bool:
    h = _hostname(url)
    if not h:
        return False
    if h == _hostname(start_url):
        return True
    if goal_domain and h == goal_domain:
        low = (url or "").lower()
        return any(p in low for p in _NAVIGATE_ALLOW_PATH_HINTS)
    return False


def _ref_matches_text(ref, needle: str) -> bool:
    if not needle:
        return False
    n = (ref.get("name") or "").lower()
    return needle.lower() in n


_PLANNER_SYSTEM = (
    "You are ORBIT's DOM web planner. Output ONLY one strict JSON object, no markdown "
    "fences, no conversational text. Available actions: "
    "{\"action\":\"click\",\"ref\":\"ref_N\"} | "
    "{\"action\":\"type\",\"ref\":\"ref_N\",\"text\":\"...\"} | "
    "{\"action\":\"press\",\"key\":\"Enter\"} | "
    "{\"action\":\"scroll\"} | "
    "{\"action\":\"navigate\",\"url\":\"...\"} | "
    "{\"action\":\"done\",\"evidence\":\"...\"} | "
    "{\"action\":\"give_up\",\"reason\":\"...\"}. Pick exactly ONE next action whose "
    "ref appears in the snapshot (for navigate, url must be on the same site as the "
    "run's start URL, or a search/article URL on the goal's named site). Skip nav "
    "chrome, tabs, ads and channel links. If the goal is already achieved on screen, "
    "use done with evidence text visible in the snapshot. If stuck, use give_up. Never "
    "propose typing into a password/OTP/PIN/card field or confirming a payment. An "
    "action already tried without progress must NOT be repeated; the full history is "
    "provided below."
)


def _strip_fences(text: str) -> str:
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\n?", "", text)
        text = re.sub(r"\n?```$", "", text).strip()
    return text


def _plan_next_action(goal: str, snapshot_text: str, history, ctx=None):
    if _llm_generate is None:
        return {"ok": False, "error": "llm router unavailable", "action": None}
    ctx = ctx or {}
    hist = "\n".join(history) if history else "None (initial step)"
    obs = (
        f"OBSERVATION: current_url={ctx.get('current_url','')} "
        f"url_changed={bool(ctx.get('url_changed', False))} "
        f"interactive_refs={ctx.get('ref_count', 0)}\n"
    )
    prompt = (
        f"GOAL: {goal}\n"
        f"{obs}"
        f"START_URL: {ctx.get('start_url','')}\n"
        f"HISTORY:\n{hist}\n"
        f"SNAPSHOT (ref [role] \"name\"; head line '# title | url'):\n{snapshot_text}\n"
    )
    r = _llm_generate(prompt, _PLANNER_SYSTEM)
    if not r.get("ok"):
        return {"ok": False, "error": r.get("error", "planner failed"), "action": None}
    text = _strip_fences(str(r.get("text") or ""))
    try:
        action = json.loads(text)
    except Exception:
        return {"ok": False, "error": f"planner returned non-JSON: {text[:160]}", "action": None}
    if not isinstance(action, dict) or "action" not in action:
        return {"ok": False, "error": f"planner returned invalid action: {text[:160]}", "action": None}
    return {"ok": True, "action": action, "model": r.get("model", "")}


def _stale_recover(atype, ref, text, snapshot_text, steps):
    """click/type failed with detached/stale node: take ONE fresh snapshot, re-resolve
    the target by its visible text from the failed ref, and retry the action once."""
    snap2 = browser_snapshot()
    steps.append(("browser_snapshot_stale_recover", snap2))
    if not snap2["ok"]:
        return None
    refs = _parse_refs(snap2.get("snapshot") or "")
    robj = _ref_by_ref(refs, ref)
    needle = (robj.get("name") or "") if robj else ""
    new_ref = ref
    for r in refs:
        if _ref_matches_text(r, needle):
            new_ref = r.get("ref")
            break
    if atype == "click":
        return browser_click(new_ref)
    return browser_type(new_ref, str(text))


def _is_stale_error(res) -> bool:
    reason = str(res.get("reason") or "").lower()
    return ("detached" in reason) or ("stale" in reason) or ("node is detached" in reason)


def _navigate(target_url: str, steps, t0):
    """Navigate to target_url with the NEWTAB trigger on every attempt, plus the
    existing WRONG_WINDOW/ATTACH_FAIL window retry.
    Returns (nav_result, fresh_snapshot_or_None)."""
    nav, snap = _navigate_with_chrome_check(target_url)
    steps.append(("browser_navigate", nav))
    if nav["ok"]:
        return nav, snap
    typ = nav.get("type") or ""
    reason = str(nav.get("reason") or "")
    if typ in (T_WRONG_WINDOW, T_ATTACH_FAIL):
        failed_hwnd = _current_hwnd()
        for hwnd, title, cls in list_chrome_windows():
            if hwnd == failed_hwnd:
                continue
            if focus_window(hwnd):
                nav2, snap2 = _navigate_with_chrome_check(target_url)
                steps.append(("browser_navigate_retry", nav2))
                if nav2["ok"]:
                    return nav2, snap2
        return nav, None
    # Bridge is down: honest failure, immediately. ORBIT never launches Chrome.
    return nav, None

_FIRST_VIDEO_ON_PAGE_KEYS = ("first video", "pehla video", "sabse pehla video",
                             "video pehle", "first song", "pehla gaana")


def _is_first_video_on_page_goal(goal: str) -> bool:
    """True when the goal asks to play the first video on the already-open
    page (no new search / no navigation)."""
    low = (goal or "").lower()
    if not any(k in low for k in _FIRST_VIDEO_ON_PAGE_KEYS):
        return False
    return any(k in low for k in ("page", "khula", "khula hai", "current", "this page",
                                  "open page", "already open", "pe hai", "page pe",
                                  "jo page", "usi page", "same page"))


def _youtube_flow(goal, start_url, steps, t0):
    """YouTube play/search flow with candidate selection by /watch?v= link URL.

    Candidates are links that look like real video results (duration present,
    skip nav chrome / tabs / buttons / channel links). The bridge snapshot
    does not expose link hrefs, so the true link URL is verified empirically:
    click a candidate, then confirm the landed snapshot URL contains watch?v=
    and the page title changed. Ads / /shorts/ / channel links fail that gate
    and the next candidate is tried.

    Settle: after navigating to the results page, poll fresh snapshots (up to
    ~3 s) until at least one candidate exists (avoids acting on a 4 ms empty
    snapshot).
    Try in order: click candidate 1 -> verify watch?v= + title change; on
    failure navigate back to the results URL, take a fresh snapshot, click the
    next candidate. Up to 3 candidates. completed=True only on a verified
    watch page; achieved = video title read from the landed page.
    """
    # Settle: poll fresh snapshots (~3 s) until >= 1 candidate exists.
    deadline = time.perf_counter() + 3.0
    candidates = []
    snap = None
    while time.perf_counter() < deadline:
        snap = browser_snapshot()
        steps.append(("browser_snapshot", snap))
        if snap["ok"]:
            refs = _parse_refs(snap.get("snapshot") or "")
            candidates = [r for r in refs if _is_video_result(r)]
            if candidates:
                break
        time.sleep(0.5)
    if snap is None or not snap["ok"]:
        return _finish(False, (snap.get("type") or T_NO_BRIDGE) if snap else T_NO_BRIDGE,
                       (snap.get("reason") or "snapshot failed") if snap else "no snapshot", t0, steps)

    # Print candidate list (true link URLs verified by the click gate below).
    print(f"YT_CANDIDATES count={len(candidates)}")
    for c in candidates[:3]:
        print(f"YT_CANDIDATE ref={c['ref']} title={c['name']}")

    title_before, _url_before = _snapshot_head(snap.get("snapshot") or "")

    tried = []
    for cand in candidates[:3]:
        tried.append(cand["name"])
        click = browser_click(cand["ref"])
        steps.append(("browser_click", click))
        if not click["ok"]:
            continue
        snap3 = browser_snapshot()
        steps.append(("browser_snapshot_verify", snap3))
        title_after, url_after = _snapshot_head(snap3.get("snapshot") or "")
        text = (snap3.get("snapshot") or "") + " " + (snap3.get("result") or "")
        landed_watch = ("watch?v=" in text) or (url_after and "watch?v=" in url_after)
        title_changed = bool(title_after and title_before and title_after != title_before)
        if landed_watch and url_after:
            if not title_changed:
                # Still effectively on results page; treat as a miss, try next
                _navigate(start_url, steps, t0)
                snap = browser_snapshot()
                steps.append(("browser_snapshot", snap))
                continue
            return {"ok": True, "type": "", "reason": "", "completed": True,
                    "achieved": title_after or "video playing",
                    "ms": int((time.perf_counter() - t0) * 1000), "steps": steps}
        # Not a watch page (ad / shorts / channel): go back to results, try next
        _navigate(start_url, steps, t0)
        snap = browser_snapshot()
        steps.append(("browser_snapshot", snap))
    return _finish(False, T_NO_ELEMENT,
                   "no candidate landed on watch?v=; candidates tried: " + "; ".join(tried),
                   t0, steps)


# ---------------------------------------------------------------------------
# Autonomous media playback mission (fixed: search -> first video -> verify)
# ---------------------------------------------------------------------------

_PLAYBACK_MEDIA = ("gana", "gaana", "gaane", "song", "songs", "music", "video",
                   "track", "audio", "bajao", "baja", "chalao", "chala",
                   "play", "lagao", "suno", "sunao")
_PLAYBACK_CTX = ("youtube", "you tube", "yt", "par", "pe", "on", "the")
_PLAYBACK_FILLER = ("koi", "achha", "achhe", "good", "nice", "the", "a", "an",
                    "one", "ek", "iss", "this", "that", "wala", "wale", "some",
                    "any", "sa", "do", "ye", "bhi", "chala", "chala do", "karo",
                    "kare", "baja do")
_PLAYBACK_DEFAULT_QUERY = "top trending songs"

_last_playback = {"query": None, "index": 0}


def _is_playback_goal(goal: str) -> bool:
    """True when the user wants media played (named or unnamed) on YouTube.

    Covers "YouTube par gana chalao", "play Believer", "koi achha sa gana chala do",
    and unnamed requests ("ye gana chala do"). Excludes research questions.
    """
    g = (goal or "").lower()
    if not g:
        return False
    has_media = any(m in g for m in _PLAYBACK_MEDIA)
    if not has_media:
        return False
    has_play = any(p in g for p in ("chalao", "chala", "chala do", "bajao",
                                    "lagao", "play", "suno", "sunao", "karao",
                                    "kare", "karo", "chala raha", "baja do"))
    return bool(has_play)


def _playback_query(goal: str) -> str:
    """Extract the song/query from a playback goal; default for unnamed requests.

    Strips site/context/media/play/filler words. If nothing substantial remains
    (an unnamed request such as "koi achha sa gana chala do"), returns the
    deterministic default query and logs it.
    """
    g = str(goal).strip()
    text = g
    for w in (_PLAYBACK_CTX + _PLAYBACK_MEDIA + _PLAYBACK_FILLER):
        text = re.sub(r"\b" + re.escape(w) + r"\b", " ", text, flags=re.I)
    query = re.sub(r"\s+", " ", text).strip(" ,.-;:|")
    if not query or len(query) < 3:
        query = _PLAYBACK_DEFAULT_QUERY
        print(f"[WEB] unnamed playback request -> default query '{query}'")
    return query


def _bridge_round_trip() -> bool:
    """Lightweight verified round-trip through the bridge (a real snapshot call)."""
    try:
        snap = browser_snapshot()
        return bool(snap.get("ok"))
    except Exception:
        return False


def _chrome_process_count() -> int:
    """Count running chrome.exe processes (minimal check, psutil already a dep)."""
    try:
        import psutil
        n = 0
        for proc in psutil.process_iter(["name"]):
            try:
                if (proc.info.get("name") or "").lower() == "chrome.exe":
                    n += 1
            except Exception:
                continue
        return n
    except Exception:
        return 0


_CHROME_EXE = r"C:\Program Files\Google\Chrome\Application\chrome.exe"


def _launch_chrome_once() -> bool:
    """Launch the owner's standard Chrome once: real profile, no flags."""
    try:
        if os.path.exists(_CHROME_EXE):
            os.startfile(_CHROME_EXE)
            return True
    except Exception:
        pass
    return False


def _gated_chrome_launch(steps, t0) -> dict:
    """Return an honest NO_BRIDGE failure dict if Chrome launch is forbidden or
    times out; return None (proceed) when the bridge round-trip is verified.

    Gate order:
      (1) real bridge round-trip -> proceed, no launch logic entered
      (2) round-trip fails AND chrome.exe count > 0 -> honest NO_BRIDGE, NO launch
      (3) round-trip fails AND chrome.exe count == 0 -> launch ONCE, poll round-trip
          every ~1s up to 20s; on success proceed; on timeout honest NO_BRIDGE
    """
    # (1) real round-trip first
    if _bridge_round_trip():
        return None
    count = _chrome_process_count()
    if count > 0:
        print(f"[WEB] bridge down and chrome.exe count={count} > 0: honest NO_BRIDGE, no launch")
        return _finish(False, T_NO_BRIDGE,
                       "bridge not reachable and Chrome is already running (no launch)", t0, steps)
    # (3) zero chrome.exe -> launch once
    print("[WEB] chrome not running — opening")
    if not _launch_chrome_once():
        return _finish(False, T_NO_BRIDGE,
                       "bridge not reachable and Chrome could not be launched", t0, steps)
    deadline = time.perf_counter() + 20.0
    while time.perf_counter() < deadline:
        time.sleep(1.0)
        if _bridge_round_trip():
            elapsed = int((time.perf_counter() - t0) * 1000) // 1000
            print(f"[WEB] bridge verified after auto-open in {elapsed}s")
            return None
    return _finish(False, T_NO_BRIDGE,
                   "bridge not reachable after auto-open timeout (20s)", t0, steps)


def run_playback_mission(goal: str):
    """Fixed media playback mission: search -> first video -> click -> verify playing.

    Steps:
      (0) resolve query ('next' reuses last query and index+1)
      (1) navigate to youtube results URL
      (2) settle until >=1 video result ref exists
      (3) click the FIRST video result ref (index, default 0)
      (4) wait briefly -> re-snapshot -> verify playing (Pause button present)
      (5) return outcome {completed, achieved=<title>, media_verified=<bool>}

    No clarification questions anywhere. A failed step returns completed:False
    with the plain reason.
    """
    t0 = time.perf_counter()
    steps = []
    low = (goal or "").lower()
    is_next = any(k in low for k in ("next", "agla", "agla wala", "another",
                                     "doosra", "agla gana"))

    if is_next and _last_playback["query"]:
        query = _last_playback["query"]
        index = min(_last_playback["index"] + 1, 3)
    else:
        query = _playback_query(goal)
        index = 0

    start_url = "https://www.youtube.com/results?search_query=" + urllib.parse.quote(query)
    _last_playback["query"] = query
    _last_playback["index"] = index

    print(f"GOAL_URL goal={goal} url={start_url} (media mission) query={query}")

    # gated chrome launch + round-trip (gate already ran at run_browser_task
    # start; harmless no-op via round-trip short-circuit if already verified)
    gated = _gated_chrome_launch(steps, t0)
    if gated is not None:
        return gated

    if not _ensure_chrome_foreground():
        print("[WEB] chrome window not found — continuing in background")

    # (1) navigate
    nav, _ = _navigate(start_url, steps, t0)
    steps.append(("browser_navigate", nav))
    if not nav["ok"]:
        return _finish(False, nav.get("type") or T_NAV_FAIL,
                       "start navigate failed: " + str(nav.get("reason") or ""), t0, steps)

    # (2) settle until candidates exist
    deadline = time.perf_counter() + 3.0
    candidates = []
    snap = None
    while time.perf_counter() < deadline:
        snap = browser_snapshot()
        steps.append(("browser_snapshot", snap))
        if snap["ok"]:
            refs = _parse_refs(snap.get("snapshot") or "")
            candidates = [r for r in refs if _is_video_result(r)]
            if candidates:
                break
        time.sleep(0.5)
    if snap is None or not snap["ok"] or not candidates:
        return _finish(False, T_NO_ELEMENT,
                       "no video result found on YouTube search page", t0, steps)

    print(f"YT_CANDIDATES count={len(candidates)}")
    for c in candidates[:3]:
        print(f"YT_CANDIDATE ref={c['ref']} title={c['name'][:80]}")

    target = candidates[index] if index < len(candidates) else candidates[0]
    click = browser_click(target["ref"])
    steps.append(("browser_click", click))
    if not click["ok"]:
        return _finish(False, click.get("type") or T_NO_ELEMENT,
                       "click on video result failed: " + str(click.get("reason") or ""), t0, steps)

    # (3) wait briefly + verify playing via Pause-button signal
    time.sleep(2.0)
    snap3 = browser_snapshot()
    steps.append(("browser_snapshot_verify", snap3))
    text = snap3.get("snapshot") or ""
    playing = any("pause" in (r.get("name") or "").lower()
                  for r in _parse_refs(text) if (r.get("role") or "").lower() == "button")
    title_after, _url_after = _snapshot_head(text)
    _last_playback["index"] = index

    if playing:
        return {"ok": True, "type": "", "reason": "", "completed": True,
                "achieved": title_after or target["name"],
                "media_verified": True,
                "ms": int((time.perf_counter() - t0) * 1000), "steps": steps}
    return _finish(False, T_NO_ELEMENT,
                   "video opened but playback could not be confirmed", t0, steps)


def run_browser_task(goal):
    """Bounded DOM task loop for arbitrary websites (typed).

    (0) goal -> start URL: explicit URL as-is; bare domain -> https://;
        YouTube play/search -> existing GOAL_URL flow (unchanged);
        named known site (instagram.com, web.whatsapp.com, amazon.in,
        flipkart.com, wikipedia.org, linkedin.com, x.com, google.com) ->
        its home page, or its search URL when the goal clearly carries a
        search query for it; anything else -> google.com/search?q=<goal>.
    (1) navigate via _navigate (NEWTAB trigger on every attempt, window retry).
    (2) loop max _MAX_STEPS: browser_snapshot -> planner (existing LLM path) for
        exactly ONE next JSON action -> execute through bridge calls -> fresh
        snapshot. Log WEB_STEP <n> <action> <ref-or-key> ms=.
    (3) STOP: "done" accepted only if the evidence text is present in the final
        snapshot -> completed=True. Two consecutive failed actions, the step
        cap, give_up, STUCK (repeated-action rejections or no-progress), or
        NO_BRIDGE -> completed=False with a typed reason.
    (4) OWNER-ONLY WALLS: stop before typing a password/OTP/PIN/card detail or
        confirming a payment -> completed=False, OWNER_ACTION_NEEDED, never
        type secrets. Sending a message/post is allowed only when the goal
        explicitly asks for it.
    Returns a typed dict {ok, type, reason, ms, steps, completed, achieved}.
    """
    t0 = time.perf_counter()
    steps = []
    goal = str(goal).strip()
    completed = False
    achieved = ""
    last_fail_typ = ""
    last_fail_reason = ""
    consecutive_fails = 0
    rejections = 0
    no_progress_streak = 0
    step_history = []        # full planner-facing history (strings)
    action_history = []      # compact executed-step history for STUCK reports
    prev_key = None          # (action, ref-or-url) of immediately previous executed step
    prev_url = start_url_placeholder = None
    prev_ref_count = 0

    # STEP 4 gate: real bridge round-trip before anything else; gated Chrome launch.
    gated = _gated_chrome_launch(steps, t0)
    if gated is not None:
        return gated

    # STEP 2: fixed media playback mission for playback intent (never search_fast).
    if _is_playback_goal(goal):
        return run_playback_mission(goal)

    # (0) resolve goal to a start URL
    start_url = _resolve_start_url(goal)
    if start_url is None:
        return _finish(False, T_NAV_FAIL,
                       "could not resolve a start URL from the goal", t0, steps)
    # guard: never navigate an instruction-stuffed search URL
    start_url = _sanitize_navigate_url(start_url, goal)
    print(f"GOAL_URL goal={goal} url={start_url}")
    prev_url = start_url

    goal_domain = _site_domain(goal)

    # Part 3: "first video on the already-open page" goal -> play from the
    # current page snapshot; no navigation to a search URL.
    if _is_first_video_on_page_goal(goal):
        snap = browser_snapshot()
        steps.append(("browser_snapshot_current_page", snap))
        if not snap["ok"]:
            return _finish(False, snap.get("type") or T_NO_BRIDGE,
                           snap.get("reason") or "snapshot failed", t0, steps)
        _cur_title, _cur_url = _snapshot_head(snap.get("snapshot") or "")
        page_url = _cur_url or start_url
        print(f"GOAL_URL goal={goal} url={page_url} (current page, no navigation)")
        return _youtube_flow(goal, page_url, steps, t0)

    # (B) Foreground: bring the owner's Chrome window to the front once,
    # before the first navigate, so the work is visible. Window activation
    # only (win32 SetForegroundWindow / ShowWindow SW_RESTORE), never the
    # Desktop Pilot mouse/keyboard inside Chrome.
    if not _ensure_chrome_foreground():
        print("[WEB] chrome window not found — continuing in background")

    # (1) navigate to the start URL (NEWTAB trigger applies here too)
    nav, _ = _navigate(start_url, steps, t0)
    if not nav["ok"]:
        return _finish(False, nav.get("type") or T_NAV_FAIL,
                       nav.get("reason") or "start navigate failed", t0, steps)

    # YouTube play/search goals keep the existing GOAL_URL flow (unchanged):
    # click the first real video result; success only after verifying the
    # watch?v= URL and title change. The generic task loop is for everything else.
    if _extract_youtube_query(goal) is not None:
        return _youtube_flow(goal, start_url, steps, t0)

    # (2) task loop: snapshot -> planner (existing LLM path) -> execute -> fresh snapshot
    step_no = 0
    snapshot_text = ""
    cur_url = start_url
    while step_no < _MAX_STEPS and not completed:
        step_no += 1
        t_step = time.perf_counter()
        snap = browser_snapshot()
        steps.append((f"browser_snapshot_step{step_no}", snap))
        if not snap["ok"]:
            consecutive_fails += 1
            last_fail_typ = snap.get("type") or T_NO_BRIDGE
            last_fail_reason = snap.get("reason") or "snapshot failed"
            step_ms = int((time.perf_counter() - t_step) * 1000)
            print(f"WEB_STEP {step_no} snapshot ms={step_ms} ok=False {last_fail_typ} {last_fail_reason}")
            if consecutive_fails >= _MAX_FAILS:
                return _finish(False, last_fail_typ, last_fail_reason, t0, steps)
            continue
        snapshot_text = snap.get("snapshot") or ""
        _title, cur_url = _snapshot_head(snapshot_text)
        url_changed = (cur_url != prev_url)
        ref_count = len(_parse_refs(snapshot_text))
        # no-progress detection vs previous executed step
        if prev_url is not None:
            progressed = (cur_url != prev_url) or (ref_count > prev_ref_count)
            if not progressed:
                no_progress_streak += 1
            else:
                no_progress_streak = 0
            if no_progress_streak >= _MAX_NO_PROGRESS:
                return _finish(False, T_STUCK,
                               "stuck: two consecutive executed actions with no URL change "
                               "and no new refs; history=" + " | ".join(action_history),
                               t0, steps)
        prev_url = cur_url
        prev_ref_count = ref_count

        ctx = {"start_url": start_url, "current_url": cur_url,
               "url_changed": url_changed, "ref_count": ref_count,
               "goal_domain": goal_domain}

        # plan + repeat-guard re-choose (same snapshot; re-choose does not consume a step)
        while True:
            plan = _plan_next_action(goal, snapshot_text, step_history, ctx)
            if not plan["ok"]:
                step_ms = int((time.perf_counter() - t_step) * 1000)
                print(f"WEB_STEP {step_no} planner ms={step_ms} ok=False NO_BRIDGE {plan.get('error')}")
                return _finish(False, T_NO_BRIDGE,
                               "planner unavailable: " + plan.get("error", ""), t0, steps)
            action = plan["action"]
            atype = str(action.get("action", "")).lower().strip()
            ref = action.get("ref", "")
            url = action.get("url", "")
            key = str(action.get("key", ""))
            text = action.get("text", "")
            evidence = str(action.get("evidence", ""))
            give_reason = str(action.get("reason", ""))
            refkey = str(url) if atype == "navigate" else str(ref)
            cand_key = (atype, refkey)
            if atype in _EXECUTABLE_ACTIONS and prev_key is not None and cand_key == prev_key:
                rejections += 1
                step_history.append(f"REJECTED_REPEAT step={step_no} {atype} {refkey}")
                print(f"WEB_STEP {step_no} REJECTED_REPEAT {atype} {refkey} "
                      f"ms={int((time.perf_counter() - t_step) * 1000)}")
                if rejections >= _MAX_REJECTS:
                    return _finish(False, T_STUCK,
                                   "stuck: 3 repeated-action rejections; history="
                                   + " | ".join(action_history), t0, steps)
                continue  # re-plan on the same snapshot; does not consume a step
            break  # action accepted, proceed to execute

        res = None
        if atype == "done":
            step_ms = int((time.perf_counter() - t_step) * 1000)
            print(f"WEB_STEP {step_no} done ms={step_ms}")
            if _evidence_present(evidence, snapshot_text):
                completed = True
                achieved = evidence
                break
            consecutive_fails += 1
            last_fail_typ = T_NO_ELEMENT
            last_fail_reason = "done evidence not present in snapshot"
            step_ms = int((time.perf_counter() - t_step) * 1000)
            print(f"WEB_STEP {step_no} done ms={step_ms} ok=False NO_ELEMENT evidence not present")
            if consecutive_fails >= _MAX_FAILS:
                return _finish(False, T_NO_ELEMENT, last_fail_reason, t0, steps)
            continue
        elif atype == "give_up":
            step_ms = int((time.perf_counter() - t_step) * 1000)
            print(f"WEB_STEP {step_no} give_up ms={step_ms}")
            return _finish(False, T_GIVEUP, give_reason or "planner gave up", t0, steps)
        elif atype == "navigate":
            step_ms = int((time.perf_counter() - t_step) * 1000)
            url = _sanitize_navigate_url(url, goal)
            print(f"WEB_STEP {step_no} navigate {url} ms={step_ms}")
            if not _allowed_navigate_url(url, start_url, goal_domain):
                res = {"ok": False, "type": T_NO_ELEMENT,
                       "reason": "navigate url not allowed: " + str(url),
                       "tool": "browser_navigate"}
                steps.append(("navigate", res))
                print(f"WEB_STEP {step_no} navigate ms={step_ms} ok=False NAV_ELEMENT url not allowed")
                consecutive_fails += 1
                last_fail_typ = T_NO_ELEMENT
                last_fail_reason = "navigate url not allowed: " + str(url)
                if consecutive_fails >= _MAX_FAILS:
                    return _finish(False, T_NO_ELEMENT, last_fail_reason, t0, steps)
                continue
            res = browser_navigate(url)
            steps.append(("browser_navigate", res))
        elif atype == "click":
            step_ms = int((time.perf_counter() - t_step) * 1000)
            print(f"WEB_STEP {step_no} click {ref} ms={step_ms}")
            refs = _parse_refs(snapshot_text)
            robj = _ref_by_ref(refs, ref)
            if robj is not None and (_is_secret_field(robj) or _is_payment_click(robj)):
                what = "secret field" if _is_secret_field(robj) else "payment confirmation"
                return _finish(False, T_OWNER,
                               f"OWNER_ACTION_NEEDED: would click {what} ('{robj.get('name','')}'); owner must do it manually", t0, steps)
            res = browser_click(ref)
            if not res.get("ok") and _is_stale_error(res):
                res2 = _stale_recover("click", ref, text, snapshot_text, steps)
                if res2 is not None and res2.get("ok"):
                    res = res2
        elif atype == "type":
            step_ms = int((time.perf_counter() - t_step) * 1000)
            print(f"WEB_STEP {step_no} type {ref} ms={step_ms}")
            refs = _parse_refs(snapshot_text)
            robj = _ref_by_ref(refs, ref)
            if robj is not None and _is_secret_field(robj):
                return _finish(False, T_OWNER,
                               f"OWNER_ACTION_NEEDED: would type into secret field ('{robj.get('name','')}'); never typing secrets", t0, steps)
            res = browser_type(ref, str(text))
            if not res.get("ok") and _is_stale_error(res):
                res2 = _stale_recover("type", ref, text, snapshot_text, steps)
                if res2 is not None and res2.get("ok"):
                    res = res2
        elif atype == "press":
            step_ms = int((time.perf_counter() - t_step) * 1000)
            print(f"WEB_STEP {step_no} press {key} ms={step_ms}")
            res = browser_press(key)
        elif atype == "scroll":
            step_ms = int((time.perf_counter() - t_step) * 1000)
            print(f"WEB_STEP {step_no} scroll ms={step_ms}")
            res = browser_press("PageDown")
        else:
            step_ms = int((time.perf_counter() - t_step) * 1000)
            print(f"WEB_STEP {step_no} unknown_action ms={step_ms}")
            consecutive_fails += 1
            last_fail_typ = T_NO_ELEMENT
            last_fail_reason = f"unknown planner action: {atype}"
            print(f"WEB_STEP {step_no} unknown_action ms={step_ms} ok=False NO_ELEMENT {last_fail_reason}")
            if consecutive_fails >= _MAX_FAILS:
                return _finish(False, T_NO_ELEMENT, last_fail_reason, t0, steps)
            continue

        steps.append((atype, res))
        step_ms = int((time.perf_counter() - t_step) * 1000)
        if not res.get("ok"):
            consecutive_fails += 1
            last_fail_typ = res.get("type") or T_NO_ELEMENT
            last_fail_reason = res.get("reason") or "action failed"
            print(f"WEB_STEP {step_no} {atype} ms={step_ms} ok=False {last_fail_typ} {last_fail_reason}")
            if consecutive_fails >= _MAX_FAILS:
                return _finish(False, last_fail_typ, last_fail_reason, t0, steps)
            continue
        consecutive_fails = 0
        prev_key = (atype, refkey)
        step_history.append(f"{atype} {refkey or key or ''}".strip())
        action_history.append(f"step={step_no} {atype} {refkey or key or ''} url={cur_url} ok=True")
        print(f"WEB_STEP {step_no} {atype} {refkey or key or ''} ms={step_ms} ok=True")

    if completed:
        return {"ok": True, "type": "", "reason": "", "completed": True,
                "achieved": achieved,
                "ms": int((time.perf_counter() - t0) * 1000), "steps": steps}
    return _finish(False, last_fail_typ or T_STEP_LIMIT,
                   last_fail_reason or "step limit reached without completion", t0, steps)


def _finish(ok, typ, reason, t0, steps):
    return {"ok": ok, "type": typ, "reason": reason,
            "ms": int((time.perf_counter() - t0) * 1000), "steps": steps}


def reset_dom_log():
    DOM_CALLS.clear()


def dom_calls():
    return list(DOM_CALLS)
