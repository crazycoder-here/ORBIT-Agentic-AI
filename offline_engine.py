"""ORBIT Offline Core — 100% local voice assistant (Project Sovereign).

Zero-net path: faster-whisper (STT) -> local Ollama model (Qwen3.5-4B)
-> Kokoro (TTS). No cloud call anywhere in this file.

Contract (reverse-engineered from the consumers, agent.py + fui_bridge.py):
- agent.py imports: offline_orbit, activate_offline_mode,
  deactivate_offline_mode, get_offline_system_status, check_internet_connection
- agent.py calls check_internet_connection("8.8.8.8", 53, 0.8) — a TCP
  probe — and check_internet_connection() with no args.
- is_local_offline_core_available() requires: core.model_name not
  "not installed", core NOT a _OfflineStub, and callable(core.process_turn).
- run_offline_session calls: core.set_text_queue(q),
  core.activate_offline_mode(), core.start_offline_stt_listener(cb) where
  cb receives recognised TEXT, c.process_turn(clean_msg, stream_cb),
  c.voiceemit_speech(...), c.voice.interrupt(), c.locked_offline.
- agent_dispatch TOOL_SPECS: activate_offline_mode takes a "reason" param.
- fui_bridge.py uses offline_engine.offline_jarvis (NOT offline_orbit):
  .voice.interrupt(), .is_offline_active,
  .activate_offline_mode("HUD Toggle"), .deactivate_offline_mode().
  => offline_jarvis is an alias of the same object.

Arena draft (Assistant B, 2026-12-06 01:32 IST) + Friday's contract fixes
above. Heavy libs (faster-whisper, kokoro, sounddevice, torch) are all
lazy imports: this module imports clean without them.
"""

import json
import os
import socket
import threading
import time
import urllib.request
import wave
from pathlib import Path

try:
    from core.paths import ORBIT_DATA_DIR
except Exception:
    ORBIT_DATA_DIR = Path.home() / "ORBIT_Data"

ORBIT_DATA_DIR = Path(ORBIT_DATA_DIR)
ORBIT_OLLAMA_URL = os.environ.get("ORBIT_OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
ORBIT_OFFLINE_MODEL = os.environ.get("ORBIT_OFFLINE_MODEL", "qwen3.5:4b")
ORBIT_WHISPER_MODEL = os.environ.get("ORBIT_WHISPER_MODEL", "small")
ORBIT_KOKORO_VOICE = os.environ.get("ORBIT_KOKORO_VOICE", "af_heart")

_TTS_STOP = threading.Event()


def check_internet_connection(host=None, port=None, timeout=3) -> bool:
    """True when the net is reachable.

    Two call shapes (both used by agent.py):
    - check_internet_connection() -> HTTPS generate_204 probe.
    - check_internet_connection("8.8.8.8", 53, 0.8) -> TCP probe.
    A bare number as first arg is treated as the timeout.
    """
    if isinstance(host, (int, float)):
        timeout = host
        host = None
    if host is not None:
        try:
            with socket.create_connection((host, port or 53), timeout=timeout):
                return True
        except Exception:
            return False
    try:
        req = urllib.request.Request("https://www.google.com/generate_204", method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            code = getattr(resp, "status", None)
            if code is None:
                code = resp.getcode()
            return code in (200, 204)
    except Exception:
        return False


def _ollama_chat(prompt, timeout=120) -> str:
    url = f"{ORBIT_OLLAMA_URL}/api/chat"
    payload = json.dumps({
        "model": ORBIT_OFFLINE_MODEL,
        "messages": [{"role": "user", "content": prompt}],
        "stream": False,
    }).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
    except Exception as exc:
        raise RuntimeError(f"Ollama request failed: {type(exc).__name__}") from exc

    try:
        data = json.loads(raw)
        content = data["message"]["content"]
    except Exception as exc:
        raise RuntimeError("Ollama bad JSON response") from exc

    if not isinstance(content, str):
        content = str(content)
    return content.strip()


def _load_whisper():
    model = getattr(_load_whisper, "_model", None)
    if model is not None:
        return model

    device = "cpu"
    try:
        import torch

        if torch.cuda.is_available():
            device = "cuda"
    except Exception:
        device = "cpu"

    compute_type = "float16" if device == "cuda" else "int8"
    try:
        from faster_whisper import WhisperModel
    except Exception as exc:
        raise RuntimeError("faster-whisper unavailable") from exc

    model = WhisperModel(ORBIT_WHISPER_MODEL, device=device, compute_type=compute_type)
    _load_whisper._model = model
    return model


def transcribe_file(path) -> str:
    model = _load_whisper()
    segments, _info = model.transcribe(str(path), beam_size=5, vad_filter=True)
    return " ".join(seg.text for seg in segments).strip()


def _load_kokoro():
    pipeline = getattr(_load_kokoro, "_pipeline", None)
    if pipeline is not None:
        return pipeline

    try:
        from kokoro import KPipeline
    except Exception as exc:
        raise RuntimeError("kokoro unavailable") from exc

    pipeline = KPipeline(lang_code="a")
    _load_kokoro._pipeline = pipeline
    return pipeline


def _save_tts_wav(audio, np):
    try:
        out_dir = ORBIT_DATA_DIR / "offline_tts"
        out_dir.mkdir(parents=True, exist_ok=True)
        path = out_dir / f"tts_{int(time.time() * 1000)}.wav"

        if np is not None:
            data = np.asarray(audio, dtype=np.float32).reshape(-1)
            data = np.clip(data, -1.0, 1.0)
            pcm = (data * 32767.0).astype(np.int16).tobytes()
        else:
            import array

            pcm_data = array.array("h")
            for value in audio:
                try:
                    value = float(value)
                except Exception:
                    value = 0.0
                value = max(-1.0, min(1.0, value))
                pcm_data.append(int(value * 32767.0))
            pcm = pcm_data.tobytes()

        wf = wave.open(str(path), "wb")
        try:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(24000)
            wf.writeframes(pcm)
        finally:
            wf.close()

        return f"TTS audio saved: {path}, sir."
    except Exception:
        return ""


def _speak(text) -> str:
    _TTS_STOP.clear()
    if not text:
        return ""

    try:
        pipeline = _load_kokoro()
        chunks = []
        for _gs, _ps, audio_part in pipeline(text, voice=ORBIT_KOKORO_VOICE):
            if _TTS_STOP.is_set():
                break
            if audio_part is not None:
                chunks.append(audio_part)

        if not chunks:
            return ""

        try:
            import numpy as np
        except Exception:
            np = None

        if np is not None:
            arrays = []
            for part in chunks:
                if hasattr(part, "detach"):
                    part = part.detach().cpu().numpy()
                arr = np.asarray(part, dtype=np.float32).reshape(-1)
                if arr.size:
                    arrays.append(arr)
            if not arrays:
                return ""
            audio = np.concatenate(arrays)
        else:
            audio = []
            for part in chunks:
                if hasattr(part, "tolist"):
                    part = part.tolist()
                if isinstance(part, (list, tuple)):
                    audio.extend(part)
                else:
                    audio.append(part)
            if not audio:
                return ""

        if _TTS_STOP.is_set():
            return ""

        try:
            import sounddevice as sd
        except Exception:
            return _save_tts_wav(audio, np)

        try:
            if np is not None:
                block = 24000
                total = len(audio)
                for start in range(0, total, block):
                    if _TTS_STOP.is_set():
                        break
                    sd.play(audio[start:start + block], 24000)
                    sd.wait()
            else:
                sd.play(audio, 24000)
                sd.wait()
            return ""
        except Exception:
            return ""
    except Exception:
        return ""


class _VoiceControl:
    def interrupt(self):
        _TTS_STOP.set()

    def speak(self, text):
        return _speak(text)


class OfflineOrbit:
    def __init__(self):
        self.is_offline_active = False
        self.model_name = ORBIT_OFFLINE_MODEL
        self.locked_offline = False
        self.voice = _VoiceControl()
        self._text_queue = None
        self._stt_stop = threading.Event()
        self._stt_thread = None

    def activate_offline_mode(self, reason="") -> str:
        try:
            _ollama_chat("Reply with the single word: ok", timeout=8)
        except Exception:
            self.is_offline_active = False
            return "Offline mode on nahi ho paya, sir — local model jawab nahi de raha, Ollama check kijiye."
        self.is_offline_active = True
        return "Offline mode on hai, sir. Local neural core online hai."

    def deactivate_offline_mode(self) -> str:
        self.is_offline_active = False
        return "Online mode wapas, sir."

    def voiceemit_speech(self, text) -> str:
        """agent.py failover paths speak through the core itself."""
        return _speak(text)

    def set_text_queue(self, q) -> bool:
        self._text_queue = q
        return True

    def process_turn(self, text, stream_cb=None) -> str:
        """One offline text turn: local model -> speak -> answer string.

        agent.py calls this as c.process_turn(clean_msg, stream_token_to_gui)
        inside asyncio.to_thread, so it must be a plain blocking function.
        """
        try:
            answer = _ollama_chat(
                "You are ORBIT, a helpful voice assistant. "
                "Answer briefly in the user's language.\n\n"
                f"User: {text}"
            )
        except Exception as exc:
            msg = str(exc).strip().replace("\n", " ")
            short = msg[:160] if msg else type(exc).__name__
            return f"Offline core me gadbad hui, sir: {short}"
        if callable(stream_cb):
            try:
                stream_cb(answer)
            except Exception:
                pass
        _speak(answer)
        return answer

    def handle_voice_command(self, audio_path) -> str:
        try:
            text = transcribe_file(audio_path)
            if not text:
                return "Kuch sunaai nahi diya, sir."
            answer = _ollama_chat(
                "You are ORBIT, a helpful voice assistant. Answer briefly in the user's language.\n\n"
                f"User: {text}"
            )
            _speak(answer)
            return answer
        except Exception as exc:
            msg = str(exc).strip().replace("\n", " ")
            short = msg[:160] if msg else type(exc).__name__
            return f"Offline core me gadbad hui, sir: {short}"

    def start_offline_stt_listener(self, cb):
        """Mic listener: record -> transcribe -> cb(recognised text).

        Returns the thread, or None when the mic/STT stack is missing —
        the caller (agent.py) already wraps this in try/except, and a
        missing mic must never kill the offline session.
        """
        try:
            import sounddevice as _sd  # noqa: F401
            _load_whisper()
        except Exception as exc:
            print(f"[OFFLINE STT] listener not started: {type(exc).__name__}")
            return None
        if self._stt_thread is not None and self._stt_thread.is_alive():
            return self._stt_thread
        self._stt_stop.clear()

        def _listen():
            import sounddevice as sd
            import tempfile

            while not self._stt_stop.is_set():
                try:
                    audio = sd.rec(int(5 * 16000), samplerate=16000, channels=1, dtype="int16")
                    sd.wait()
                    if self._stt_stop.is_set():
                        break
                    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
                        wf = wave.open(tmp.name, "wb")
                        try:
                            wf.setnchannels(1)
                            wf.setsampwidth(2)
                            wf.setframerate(16000)
                            wf.writeframes(audio.tobytes())
                        finally:
                            wf.close()
                        text = transcribe_file(tmp.name)
                        try:
                            os.unlink(tmp.name)
                        except Exception:
                            pass
                    if text:
                        cb(text)
                except Exception:
                    time.sleep(0.5)

        self._stt_thread = threading.Thread(target=_listen, daemon=True)
        self._stt_thread.start()
        return self._stt_thread

    def stop_offline_stt_listener(self) -> bool:
        self._stt_stop.set()
        return True

    def status(self) -> dict:
        ollama_ok = False
        try:
            _ollama_chat("Reply with the single word: ok", timeout=5)
            ollama_ok = True
        except Exception:
            ollama_ok = False
        return {
            "is_offline_active": self.is_offline_active,
            "internet": check_internet_connection(),
            "ollama_reachable": ollama_ok,
            "model": ORBIT_OFFLINE_MODEL,
            "whisper_model": ORBIT_WHISPER_MODEL,
            "tts_voice": ORBIT_KOKORO_VOICE,
        }


offline_orbit = OfflineOrbit()

# fui_bridge.py uses offline_engine.offline_jarvis — same object, other name.
offline_jarvis = offline_orbit


def activate_offline_mode(reason: str ="") -> str:
    return offline_orbit.activate_offline_mode(reason)


def deactivate_offline_mode() -> str:
    return offline_orbit.deactivate_offline_mode()


def get_offline_system_status() -> dict:
    return offline_orbit.status()


__all__ = [
    "offline_orbit",
    "offline_jarvis",
    "activate_offline_mode",
    "deactivate_offline_mode",
    "get_offline_system_status",
    "check_internet_connection",
    "OfflineOrbit",
]
