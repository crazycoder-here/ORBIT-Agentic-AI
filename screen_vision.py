"""
screen_vision.py
Local zero-latency vision engine for ORBIT with fallback chain.
"""
import os
import re
import time
import base64
import io
from dotenv import load_dotenv
load_dotenv()

try:
    from PIL import ImageGrab, Image
except Exception:
    ImageGrab = None
    Image = None

try:
    import pyautogui
    pyautogui.FAILSAFE = False
except Exception:
    pyautogui = None

try:
    from team_agents import call_groq_vision_pool, call_groq_pool, _log_build_step
except Exception:
    call_groq_vision_pool = None
    call_groq_pool = None
    def _log_build_step(step):
        print(f"[screen_vision] {step}")

try:
    import requests
except Exception:
    requests = None

try:
    import self_repair
except Exception:
    self_repair = None

_VISION_LEVELS = ("L0_RETAK", "L1_PRIMARY", "L2_SCOUT", "L3_MISTRAL", "L4_TEXT", "L5_SACHAI")
_VISION_HEALTH = {lvl: {"status": "ok", "until": 0.0, "error": "", "time": 0.0} for lvl in _VISION_LEVELS}
_VISION_REST = 300
_LAST_LEVEL = None
_LAST_REASON = None

_LOW_CONF = ("can't see", "cannot see", "unable to see", "dik nahi", "nahi dikh",
             "i can't", "i cannot", "i don't see", "blank", "empty image")


def _grab():
    if ImageGrab is None:
        return None
    try:
        return ImageGrab.grab()
    except Exception:
        return None


def _retake():
    img = _grab()
    if img is None or Image is None:
        return img
    try:
        max_side = 768
        w, h = img.size
        if max(w, h) > max_side:
            scale = max_side / max(w, h)
            img = img.resize((int(w * scale), int(h * scale)), Image.LANCZOS)
    except Exception:
        pass
    return img


def _is_resting(level):
    h = _VISION_HEALTH[level]
    if h["status"] == "resting" and time.time() >= h["until"]:
        h["status"] = "ok"
        h["error"] = ""
        return False
    return h["status"] == "resting"


def _mark(level, status, error="", elapsed=0.0):
    global _LAST_REASON
    h = _VISION_HEALTH[level]
    h["status"] = status
    h["error"] = (error or "")[:120]
    h["time"] = elapsed
    if status == "fail":
        h["status"] = "resting"
        h["until"] = time.time() + _VISION_REST
        _LAST_REASON = (error or "")[:120] or _LAST_REASON


def _low_conf(text):
    if not text:
        return True
    t = text.strip().lower()
    if len(t) < 8:
        return True
    return any(p in t for p in _LOW_CONF)


def _scout_model():
    for env in ("GROQ_MODEL_VISION_SCOUT", "GROQ_MODEL_VISION_FALLBACK", "GROQ_MODEL_SCOUT"):
        v = (os.getenv(env) or "").strip()
        if v:
            return v
    return "qwen/qwen3.8-27b"


def _text_model():
    for env in ("GROQ_MODEL_FAST", "GROQ_MODEL_WRITER", "GROQ_MODEL_RESEARCHER"):
        v = (os.getenv(env) or "").strip()
        if v:
            return v
    return "llama-3.3-70b-versatile"


def _mistral_key():
    return (os.getenv("MISTRAL_API_KEY") or "").strip()


def _mistral_model():
    for env in ("MISTRAL_MODEL_VISION", "MISTRAL_MODEL"):
        v = (os.getenv(env) or "").strip()
        if v:
            return v
    return ""


def _img_b64(image):
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


def _mistral_vision(prompt, image, timeout):
    key = _mistral_key()
    model = _mistral_model()
    if not key or not model or requests is None or image is None:
        return None
    try:
        resp = requests.post(
            "https://api.mistral.ai/v1/chat/completions",
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            json={
                "model": model,
                "messages": [{
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{_img_b64(image)}"}},
                    ],
                }],
                "temperature": 0.1,
                "max_tokens": 1024,
            },
            timeout=timeout,
        )
        resp.raise_for_status()
        data = resp.json()
        return (data["choices"][0]["message"]["content"] or "").strip()
    except Exception as e:
        return f"ERROR: Mistral vision failed: {e}"


def _uia_elements(max_items=120, max_depth=4):
    out = []
    try:
        import comtypes.client
        ui_mod = comtypes.client.GetModule("UIAutomationCore.dll")
        auto = comtypes.client.CreateObject(ui_mod.CUIAutomation._reg_clsid_, interface=ui_mod.IUIAutomation)
        root = auto.GetRootElement()
    except Exception:
        return ""
    def walk(el, depth=0):
        if depth > max_depth or len(out) >= max_items:
            return
        try:
            name = (el.CurrentName or "").strip()
            rect = el.CurrentBoundingRectangle
            ctype = el.CurrentControlType
        except Exception:
            return
        if name:
            out.append(f"{name} (type={ctype}, x={rect.left}, y={rect.top}, w={rect.right-rect.left}, h={rect.bottom-rect.top})")
        try:
            walker = auto.ControlViewWalker
            child = walker.GetFirstChildElement(el)
        except Exception:
            child = None
        while child is not None and len(out) < max_items:
            walk(child, depth + 1)
            try:
                child = walker.GetNextSiblingElement(child)
            except Exception:
                break
    try:
        walk(root)
    except Exception:
        pass
    return "\n".join(out)


def _uia_find(name):
    if not name:
        return None
    target = name.strip().lower()
    try:
        import comtypes.client
        ui_mod = comtypes.client.GetModule("UIAutomationCore.dll")
        auto = comtypes.client.CreateObject(ui_mod.CUIAutomation._reg_clsid_, interface=ui_mod.IUIAutomation)
        root = auto.GetRootElement()
    except Exception:
        return None
    result = {"pt": None}
    def walk(el, depth=0):
        if result["pt"] is not None or depth > 6:
            return
        try:
            nm = (el.CurrentName or "").strip()
            rect = el.CurrentBoundingRectangle
        except Exception:
            return
        if nm and target in nm.lower():
            cx = (rect.left + rect.right) // 2
            cy = (rect.top + rect.bottom) // 2
            result["pt"] = (cx, cy)
            return
        try:
            walker = auto.ControlViewWalker
            child = walker.GetFirstChildElement(el)
        except Exception:
            child = None
        while child is not None and result["pt"] is None:
            walk(child, depth + 1)
            try:
                child = walker.GetNextSiblingElement(child)
            except Exception:
                break
    try:
        walk(root)
    except Exception:
        pass
    return result["pt"]


def _ocr_text(image):
    if image is None:
        return ""
    try:
        import pytesseract
        return (pytesseract.image_to_string(image) or "").strip()
    except Exception:
        return ""


def _screen_text(image, screen=True):
    parts = []
    if screen:
        uia = _uia_elements()
        if uia.strip():
            parts.append("UI Automation tree:\n" + uia)
    ocr = _ocr_text(image)
    if ocr.strip():
        parts.append("OCR:\n" + ocr)
    return "\n\n".join(parts)


def _run_vision(prompt, image=None, retake=False, grounding=False):
    global _LAST_LEVEL
    start = time.monotonic()
    budget = 15.0
    if retake or image is None:
        img = _retake()
    else:
        img = image
    if img is None:
        _mark("L0_RETAK", "fail", "screen capture unavailable")
        return "Screen capture is unavailable, sir.", "L0_RETAK"

    try:
        _ctx = _screen_text(img, screen=True)
    except Exception:
        _ctx = ""
    if _ctx and _ctx.strip():
        prompt = prompt + "\n\nSCREEN TEXT (UIA+OCR evidence; read verbatim, do not invent beyond it):\n" + _ctx.strip()[:4000]

    # L1 PRIMARY
    level = "L1_PRIMARY"
    if not _is_resting(level) and time.monotonic() - start < budget:
        model = (os.getenv("GROQ_MODEL_VISION") or "").strip() or "qwen/qwen3.8-27b"
        remaining = max(2.0, budget - (time.monotonic() - start))
        t0 = time.monotonic()
        raw = None
        if call_groq_vision_pool is not None:
            raw = call_groq_vision_pool(model, prompt, img, timeout=min(5.0, remaining))
        if isinstance(raw, str) and ("model_not_found" in raw.lower() or "does not exist" in raw.lower() or "404" in raw):
            if self_repair is not None:
                try:
                    new, _ = self_repair.fix_model_env("GROQ_MODEL_VISION")
                    model = new
                    if call_groq_vision_pool is not None:
                        raw = call_groq_vision_pool(model, prompt, img, timeout=min(5.0, remaining))
                except Exception:
                    pass
        elapsed = time.monotonic() - t0
        if isinstance(raw, str) and not raw.startswith("ERROR") and not _low_conf(raw):
            _mark(level, "ok", elapsed=elapsed)
            _LAST_LEVEL = level
            _log_build_step(f"[VISION] {level} ok model={model} time={elapsed:.1f}s")
            return raw.strip(), level
        _mark(level, "fail", (raw if isinstance(raw, str) else "no response"), elapsed=elapsed)
        _log_build_step(f"[VISION] {level} fail: {str(raw)[:80]}")
        ni = _retake()
        if ni is not None:
            img = ni

    # L2 SCOUT
    level = "L2_SCOUT"
    if not _is_resting(level) and time.monotonic() - start < budget:
        model = _scout_model()
        remaining = max(2.0, budget - (time.monotonic() - start))
        t0 = time.monotonic()
        raw = None
        if call_groq_vision_pool is not None:
            raw = call_groq_vision_pool(model, prompt, img, timeout=min(5.0, remaining))
        elapsed = time.monotonic() - t0
        if isinstance(raw, str) and not raw.startswith("ERROR") and not _low_conf(raw):
            _mark(level, "ok", elapsed=elapsed)
            _LAST_LEVEL = level
            _log_build_step(f"[VISION] {level} ok model={model} time={elapsed:.1f}s")
            return raw.strip(), level
        _mark(level, "fail", (raw if isinstance(raw, str) else "no response"), elapsed=elapsed)
        _log_build_step(f"[VISION] {level} fail: {str(raw)[:80]}")
        ni = _retake()
        if ni is not None:
            img = ni

    # L3 MISTRAL
    level = "L3_MISTRAL"
    if _mistral_key() and _mistral_model() and not _is_resting(level) and time.monotonic() - start < budget:
        model = _mistral_model()
        remaining = max(2.0, budget - (time.monotonic() - start))
        t0 = time.monotonic()
        raw = _mistral_vision(prompt, img, timeout=min(5.0, remaining))
        elapsed = time.monotonic() - t0
        if isinstance(raw, str) and not raw.startswith("ERROR") and raw and not _low_conf(raw):
            _mark(level, "ok", elapsed=elapsed)
            _LAST_LEVEL = level
            _log_build_step(f"[VISION] {level} ok model={model} time={elapsed:.1f}s")
            return raw.strip(), level
        if raw is not None:
            _mark(level, "fail", (raw if isinstance(raw, str) else "no response"), elapsed=elapsed)
            _log_build_step(f"[VISION] {level} fail: {str(raw)[:80]}")
    else:
        # skip silently if not configured
        pass

    # L4 TEXT FALLBACK
    level = "L4_TEXT"
    if not _is_resting(level) and time.monotonic() - start < budget:
        txt = _screen_text(img, screen=retake)
        if txt.strip():
            model = _text_model()
            full = prompt + "\n\nSCREEN TEXT (UIA+OCR):\n" + txt[:8000]
            remaining = max(2.0, budget - (time.monotonic() - start))
            t0 = time.monotonic()
            raw = None
            if call_groq_pool is not None:
                raw = call_groq_pool(model, full, timeout=min(5.0, remaining))
            elapsed = time.monotonic() - t0
            if isinstance(raw, str) and not raw.startswith("ERROR") and raw.strip():
                _mark(level, "ok", elapsed=elapsed)
                _LAST_LEVEL = level
                _log_build_step(f"[VISION] {level} ok model={model} time={elapsed:.1f}s")
                return f"[Text fallback] {raw.strip()}", level
            if raw is not None:
                _mark(level, "fail", (raw if isinstance(raw, str) else "no response"), elapsed=elapsed)
                _log_build_step(f"[VISION] {level} fail: {str(raw)[:80]}")

    # L5 SACHAI
    reason = _LAST_REASON or "vision and text fallback unavailable"
    _LAST_LEVEL = "L5_SACHAI"
    _log_build_step(f"[VISION] L5_SACHAI: {reason}")
    return f"Sir, screen abhi saaf nahi padh pa raha hu, {reason}.", "L5_SACHAI"


def _vision_text(image, prompt, retake=False, grounding=False):
    text, _level = _run_vision(prompt, image=image, retake=retake, grounding=grounding)
    return text


async def analyze_screen(prompt: str = "Analyze what is visible on my screen.") -> str:
    full_prompt = (
        "You are ORBIT, a screen QA vision analyst. Answer the user's question using ONLY what is visible "
        "in the screenshot plus the provided screen text (UIA/OCR). Combine the image and the screen text; "
        "never guess or invent unseen details, and if something is unreadable say clearly that you could not read it. "
        "If the screen shows an error and the user asks why, your answer MUST contain three parts: "
        "(1) the exact error name/text as shown on screen (verbatim), "
        "(2) the likely reason in your own words, "
        "(3) the first concrete step to fix it. "
        f"User request: {prompt}"
    )
    try:
        answer = _vision_text(None, full_prompt, retake=True)
        if self_repair is not None and isinstance(answer, str) and ("saaf nahi" in answer.lower() or answer.lower().startswith("error") or "groq call failed" in answer.lower() or "client error" in answer.lower()):
            sr = self_repair.self_repair(answer, retry_fn=_vision_text, args=(None, full_prompt), kwargs={"retake": True}, context={"env_key": "GROQ_MODEL_VISION"}, max_attempts=1)
            if sr.get("ok") and sr.get("result"):
                answer = sr["result"]
        return answer or "I could not extract any visual information, sir."
    except Exception as exc:
        if self_repair is not None:
            try:
                sr = self_repair.self_repair(str(exc), retry_fn=_vision_text, args=(None, full_prompt), kwargs={"retake": True}, context={"env_key": "GROQ_MODEL_VISION"}, max_attempts=1)
                if sr.get("ok") and sr.get("result"):
                    return sr["result"]
            except Exception:
                pass
        return f"Sir, ye dikkat mere haath se bahar hai: {exc}"


_COORD_RE = re.compile(r"x\s*[:=]\s*(-?\d+)[^\d-]+y\s*[:=]\s*(-?\d+)", re.IGNORECASE)


async def find_ui_element(element_name: str) -> str:
    if not element_name:
        return "Please tell me which element to locate, sir."

    pt = _uia_find(element_name)
    if pt is not None:
        x, y = pt
        _log_build_step(f"[VISION] UIA located '{element_name}' at x={x}, y={y}")
        return f"Located '{element_name}' at x={x}, y={y}, sir."

    try:
        raw = _vision_text(
            None,
            "You are ORBIT, a GUI grounding engine. Locate the UI element described as "
            f"'{element_name}' in this screenshot. Reply with ONLY the pixel centre "
            "coordinates in the exact form 'x=1234, y=567'. If it is not visible reply "
            "'NOT FOUND'.",
            retake=True,
        )
    except Exception as exc:
        return f"Visual grounding failed, sir: {exc}"

    if "not found" in raw.lower():
        return f"I could not locate '{element_name}' on screen, sir."

    match = _COORD_RE.search(raw)
    if not match:
        return f"Grounding returned an unreadable position for '{element_name}', sir: {raw}"

    x, y = int(match.group(1)), int(match.group(2))
    return f"Located '{element_name}' at x={x}, y={y}, sir."


async def skip_youtube_ad() -> str:
    if pyautogui is None:
        return "Screen automation is unavailable, sir."

    try:
        raw = _vision_text(
            None,
            "You are ORBIT, an ad-skipping vision engine. If this browser window is "
            "showing a YouTube advertisement with a visible 'Skip Ad' / 'Skip ads' / "
            "'Skip' button, reply with ONLY 'SKIP x=1234, y=567' using the pixel centre "
            "of that button. If there is no ad or no skip button, reply 'NO AD'.",
            retake=True,
        )
    except Exception as exc:
        return f"Ad detection failed, sir: {exc}"

    if "no ad" in raw.lower():
        return "No skippable advertisement is on screen, sir."

    match = _COORD_RE.search(raw)
    if not match:
        return "No skippable advertisement was detected, sir."

    x, y = int(match.group(1)), int(match.group(2))
    try:
        pyautogui.click(x, y)
        time.sleep(0.4)
    except Exception as exc:
        return f"Ad skip click failed, sir: {exc}"

    return f"Advertisement skipped, sir. Clicked the skip control at x={x}, y={y}."


from pathlib import Path
from datetime import datetime


def _extract_pdf_text(path):
    for modname in ("pypdf", "PyPDF2", "pdfplumber", "fitz"):
        try:
            if modname == "pypdf":
                import pypdf
                reader = pypdf.PdfReader(str(path))
                return "\n".join((pg.extract_text() or "") for pg in reader.pages)
            if modname == "PyPDF2":
                import PyPDF2
                reader = PyPDF2.PdfReader(str(path))
                return "\n".join((pg.extract_text() or "") for pg in reader.pages)
            if modname == "pdfplumber":
                import pdfplumber
                with pdfplumber.open(str(path)) as pdf:
                    return "\n".join((pg.extract_text() or "") for pg in pdf.pages)
            if modname == "fitz":
                import fitz
                doc = fitz.open(str(path))
                return "\n".join(pg.get_text() for pg in doc)
        except Exception:
            continue
    return ""


def scan_document(source="screen"):
    image = None
    extracted = ""
    if source == "screen":
        image = _grab()
    else:
        p = Path(source)
        if not p.exists():
            return f"File not found: {source}"
        if p.suffix.lower() == ".pdf":
            extracted = _extract_pdf_text(p)
            if not extracted.strip():
                return "PDF text extraction unavailable (no PDF library). Provide an image or install pypdf."
        elif p.suffix.lower() in (".png", ".jpg", ".jpeg", ".bmp", ".webp", ".tif", ".tiff"):
            try:
                from PIL import Image as _I
                image = _I.open(p)
            except Exception as e:
                return f"Cannot open image: {e}"
        else:
            try:
                from PIL import Image as _I
                image = _I.open(p)
            except Exception:
                return f"Unsupported file type: {source}"

    if image is not None and not extracted.strip():
        extracted = _vision_text(image, "Extract all readable text from this document/image. Return plain text only.", retake=False)

    if not extracted or not str(extracted).strip():
        return "No text could be extracted, sir."

    try:
        from team_agents import call_groq_pool as _cgp, GROQ_MODEL_WRITER
        summary = _cgp(GROQ_MODEL_WRITER, f"Summarize this document in 2-3 sentences and list key fields (names, dates, amounts, headings).\n\nTEXT:\n{extracted[:6000]}")
        if isinstance(summary, str) and summary.startswith("ERROR"):
            summary = extracted[:300]
    except Exception:
        summary = extracted[:300]

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    try:
        from memory_engine import SCANS_DIR, remember_fact
        scan_path = SCANS_DIR / f"scan_{ts}.txt"
        scan_path.write_text(f"{extracted}\n\n--- SUMMARY ---\n{summary}\n", encoding="utf-8")
        try:
            remember_fact(f"Scanned document {source}: {str(summary)[:200]}", category="task_outcome", source="scan_document", tags="scan")
        except Exception:
            pass
        saved = str(scan_path)
    except Exception:
        saved = "(not saved)"

    return f"Extracted text:\n{extracted}\n\nSummary:\n{summary}\n\nSaved: {saved}"


def identify_hardware(source="system"):
    if source == "system":
        try:
            import telemetry
            import platform
            r = telemetry.latest()
            lines = [
                f"OS: {platform.system()} {platform.release()}",
                f"CPU: {platform.processor()}",
                f"RAM: {r.get('ram_total_gb')} GB",
                f"GPU temp/load: {r.get('gpu_temp')} / {r.get('gpu_load')}",
                "Disks: " + ", ".join(f"{d['mount']} {d['total_gb']}GB" for d in r.get("disks", [])),
            ]
            return "System inventory:\n" + "\n".join(lines)
        except Exception as e:
            return f"System inventory unavailable: {e}"

    image = None
    if source == "screen":
        image = _grab()
    else:
        p = Path(source)
        if not p.exists():
            return f"File not found: {source}"
        try:
            from PIL import Image as _I
            image = _I.open(p)
        except Exception as e:
            return f"Cannot open image: {e}"
    if image is None:
        return "Image unavailable, sir."
    raw = _vision_text(image, "Identify the hardware/component in this image. Name the part, likely model/specs, and compatibility notes.", retake=False)
    return raw or "No identification, sir."


def vision_status():
    lines = ["Vision fallback chain:"]
    for lvl in _VISION_LEVELS:
        h = _VISION_HEALTH[lvl]
        status = h["status"]
        if status == "resting":
            rem = int(h["until"] - time.time())
            status = f"resting ({rem}s)"
        line = f"{lvl}: {status}"
        if h.get("error"):
            line += f" - {h['error']}"
        if h.get("time"):
            line += f" ({h['time']:.1f}s)"
        lines.append(line)
    lines.append(f"Last used: {_LAST_LEVEL or 'none'}")
    return "\n".join(lines)


def get_vision_health():
    return {k: dict(v) for k, v in _VISION_HEALTH.items()}


def reset_vision_health():
    global _LAST_LEVEL, _LAST_REASON
    for lvl in _VISION_LEVELS:
        _VISION_HEALTH[lvl] = {"status": "ok", "until": 0.0, "error": "", "time": 0.0}
    _LAST_LEVEL = None
    _LAST_REASON = None


# aliases
get_vision_chain_status = vision_status
vision_health = vision_status
vision_chain_status = vision_status
screen_analysis_status = vision_status
get_vision_status = vision_status


VISION_HEALTH = _VISION_HEALTH
VISION_HEALTH_REGISTRY = _VISION_HEALTH

__all__ = [
    "analyze_screen",
    "find_ui_element",
    "skip_youtube_ad",
    "scan_document",
    "identify_hardware",
    "vision_status",
    "get_vision_health",
    "reset_vision_health",
]
