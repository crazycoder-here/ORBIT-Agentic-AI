"""mid_speech.py - ORBIT mid-speech execution.

Bolte-bolte kaam: rolling transcript me command pura dikhte hi reversible
action usi pal fire ho jata hai; result line turn-end par bolne ke liye
wiring ko wapas milti hai. Sirf reversible kaam: open, search, volume, close.

Wiring: har partial transcript par feed(text, owner, score) bulao,
turn khatm hone par reset(). Actions `act` dict ke callbacks se chalte hain:
  act["open"](kind, value, display)   kind: "url" | "app"
  act["search"](query)
  act["volume"]("up" | "down")
  act["close"](value, display)
"""
import unicodedata

MIN_SCORE = 0.85

# naam -> (kind, value, display)
TARGETS = {
    "youtube": ("url", "https://www.youtube.com", "YouTube"),
    "यूट्यूब": ("url", "https://www.youtube.com", "YouTube"),
    "chrome": ("app", "chrome", "Chrome"),
    "क्रोम": ("app", "chrome", "Chrome"),
    "google": ("url", "https://www.google.com", "Google"),
    "गूगल": ("url", "https://www.google.com", "Google"),
    "spotify": ("app", "spotify", "Spotify"),
    "whatsapp": ("app", "whatsapp", "WhatsApp"),
    "व्हाट्सएप": ("app", "whatsapp", "WhatsApp"),
    "vs code": ("app", "code", "VS Code"),
    "calculator": ("app", "calc", "Calculator"),
    "कैलकुलेटर": ("app", "calc", "Calculator"),
    "notepad": ("app", "notepad", "Notepad"),
}
OPEN = {"kholo", "khol", "open", "chalao", "खोलो", "खोल", "चलाओ"}
CLOSE = {"band", "close", "बंद"}
NEG = {"mat", "nahi", "मत", "नहीं"}
VOL_UP = {"badha", "badhao", "up", "zyada", "बढ़ा", "बढ़ाओ"}
VOL_DOWN = {"kam", "down", "ghata", "कम", "घटा"}
VOL = {"volume", "awaaz", "आवाज़", "वॉल्यूम"}
SEARCH = {"search", "सर्च"}
FILLER = {"ye", "yeh", "is", "ko", "par", "mein", "kar", "karo", "do",
          "ये", "इस", "को", "कर", "करो", "दो", "में", "पर"}


def _tokens(text):
    # Sirf akshar/ank/nishan (matra) rakho — Devanagari ki matrayein \w me
    # nahi aati, isliye category se chhanta hai, regex se nahi.
    out = []
    for ch in text.lower():
        if ch.isspace() or unicodedata.category(ch)[0] in "LNM":
            out.append(ch)
        else:
            out.append(" ")
    return "".join(out).split()


def _find(tokens, words):
    """words wale kisi token ka pehla index, warna -1."""
    for i, tok in enumerate(tokens):
        if tok in words:
            return i
    return -1


def _target(tokens):
    """(kind, value, display) ya None. 2-shabd naam pehle check hota hai."""
    for n in (2, 1):
        for i in range(len(tokens) - n + 1):
            name = " ".join(tokens[i:i + n])
            if name in TARGETS:
                return TARGETS[name]
    return None


def _neg_before(tokens, upto):
    return any(tok in NEG for tok in tokens[:upto])


class MidSpeech:
    def __init__(self, act, min_score=MIN_SCORE):
        self.act = act
        self.min_score = min_score
        self.fired = set()

    def reset(self):
        self.fired.clear()

    def feed(self, text, owner=True, score=1.0):
        """Partial transcript par bulao. Fire ho to
        {"action": ..., "report": ...}, warna None."""
        if not owner or score < self.min_score:
            return None
        tk = _tokens(text)
        if not tk:
            return None
        for fn in (self._volume, self._open_close, self._search):
            hit = fn(tk)
            if hit:
                return hit
        return None

    def _fire(self, key, fn, report):
        if key in self.fired:
            return None
        self.fired.add(key)
        fn()
        return {"action": key[0], "report": report}

    def _volume(self, tk):
        if _find(tk, VOL) < 0:
            return None
        up, dn = _find(tk, VOL_UP), _find(tk, VOL_DOWN)
        if up < 0 and dn < 0:
            return None
        d = "up" if (up >= 0 and (dn < 0 or up < dn)) else "down"
        if _neg_before(tk, up if d == "up" else dn):
            return None
        rep = "Volume badha diya sir" if d == "up" else "Volume kam kar diya sir"
        return self._fire(("volume", d), lambda: self.act["volume"](d), rep)

    def _open_close(self, tk):
        tg = _target(tk)
        if not tg:
            return None
        kind, value, disp = tg
        oi, ci = _find(tk, OPEN), _find(tk, CLOSE)
        if oi >= 0 and (ci < 0 or oi < ci):
            if _neg_before(tk, oi):
                return None
            return self._fire(("open", value),
                              lambda: self.act["open"](kind, value, disp),
                              f"{disp} khol diya sir")
        if ci >= 0:
            if _neg_before(tk, ci):
                return None
            return self._fire(("close", value),
                              lambda: self.act["close"](value, disp),
                              f"{disp} band kar diya sir")
        return None

    def _search(self, tk):
        si = _find(tk, SEARCH)
        if si < 0 or _neg_before(tk, si):
            return None
        before = [w for w in tk[:si] if w not in FILLER]
        after = [w for w in tk[si + 1:] if w not in FILLER]
        q = " ".join(before) if before else " ".join(after)
        if len(q) < 2:
            return None
        return self._fire(("search", q), lambda: self.act["search"](q),
                          f"{q} search kar diya sir")


if __name__ == "__main__":
    calls = []
    act = {
        "open": lambda k, v, d: calls.append(("open", v)),
        "search": lambda q: calls.append(("search", q)),
        "volume": lambda d: calls.append(("volume", d)),
        "close": lambda v, d: calls.append(("close", v)),
    }
    ok = []

    def check(name, cond):
        ok.append(cond)
        print(("PASS " if cond else "FAIL ") + name)

    ms = MidSpeech(act)
    r = None
    for p in ("you", "youtube", "youtube kho", "youtube kholo"):
        r = ms.feed(p, owner=True, score=0.9) or r
    check("youtube open fires once, mid-speech",
          calls == [("open", "https://www.youtube.com")]
          and r is not None and "YouTube" in r["report"])

    calls.clear(); ms.reset()
    ms.feed("यूट्यूब खोलो", owner=True, score=0.9)
    check("devanagari open fires",
          calls == [("open", "https://www.youtube.com")])

    calls.clear(); ms.reset()
    check("negation blocks fire",
          ms.feed("youtube mat kholo", owner=True, score=0.9) is None
          and not calls)

    calls.clear(); ms.reset()
    ms.feed("volume kam kar do", owner=True, score=0.9)
    ms.feed("volume kam kar do", owner=True, score=0.9)
    check("volume down fires once", calls == [("volume", "down")])

    calls.clear(); ms.reset()
    ms.feed("best phone search karo", owner=True, score=0.9)
    check("search query captured", calls == [("search", "best phone")])

    calls.clear(); ms.reset()
    check("other voice blocked",
          ms.feed("youtube kholo", owner=False, score=0.9) is None and not calls)
    check("low score blocked",
          ms.feed("youtube kholo", owner=True, score=0.5) is None and not calls)

    ms.reset()
    ms.feed("youtube kholo", owner=True, score=0.9)
    check("reset ke baad dobara fire",
          calls == [("open", "https://www.youtube.com")])

    print("ALL PASS" if all(ok) else "SOME FAILED")
