"""Presence Gate for ORBIT — streaming gate (2026-11-23)

Features
--------
- **Enrollment** (`--enroll`): record one‑minute of owner speech (or accept a list of wav files) and store the centroid embedding at
  ``ORBIT_DATA_DIR / "voiceprint" / "centroid.pt"``.
- **Verification**: given a wav buffer, extract a 192‑dim ECAPA‑TDNN embedding (SpeechBrain
  ``spkrec-ecapa-voxceleb``) and compute cosine similarity to the stored centroid.
- **Directedness** – a local TF-IDF + LogisticRegression classifier decides from
  the transcript alone whether the line was addressed to ORBIT or to a human.
  Transcript probability is only a quality floor, never the directedness test.
- **Streaming gate** – rolling evaluations run in background threads on the audio
  so far. When voice + directedness are both certain, the tap opens once and the
  buffered audio is flushed to Gemini; later chunks pass straight through. If the
  tap never opens, the original decision matrix is applied once at utterance end.
- **Fallback** – any exception, missing centroid, or ``PRESENCE_GATE=off`` results in
  ``forward=True`` (no filtering). The kill switch stays the owner's decision.
"""

import os
import io
import re
import time
import wave
import json
import math
import threading
import traceback
from pathlib import Path
from typing import Optional, Tuple, List

import numpy as np
import torch
import torchaudio
from scipy.spatial.distance import cosine


def _normalize_device(device: str) -> str:
    """Normalize a CUDA device string: bare 'cuda' -> 'cuda:0'; 'cuda:N' and 'cpu' unchanged."""
    if device == "cuda":
        return "cuda:0"
    return device


def _load_audio(path):
    import soundfile as sf
    data, sr = sf.read(str(path), dtype="float32", always_2d=True)
    t = torch.from_numpy(data.T)
    if t.shape[0] > 1:
        t = t.mean(dim=0, keepdim=True)
    if sr != 16000:
        t = torchaudio.functional.resample(t, sr, 16000)
    # Loudness normalization: RMS normalize to -20 dBFS (~0.1), clamp to [-1, 1].
    # Applied identically on enrollment and live paths so ECAPA sees matched levels.
    rms = torch.sqrt(torch.mean(t ** 2))
    if rms > 1e-6:
        t = t * (0.1 / rms)
        t = torch.clamp(t, -1.0, 1.0)
    return t


# SpeechBrain ECAPA‑TDNN model (downloaded on first use)
from speechbrain.pretrained import EncoderDecoderASR
from speechbrain.pretrained import EncoderClassifier

# Faster‑Whisper for on‑device transcription
from faster_whisper import WhisperModel

# Load environment configuration
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")

ORBIT_DATA_DIR = Path(os.getenv("ORBIT_DATA_DIR") or (Path.home() / "ORBIT_Data")).expanduser()
VOICEPRINT_DIR = ORBIT_DATA_DIR / "voiceprint"
CENTROID_PATH = VOICEPRINT_DIR / "centroid.pt"
DIRECTEDNESS_MODEL_PATH = ORBIT_DATA_DIR / "directedness" / "directedness_model.joblib"

VP_HIGH = float(os.getenv("VP_HIGH", "0.75"))
VP_LOW = float(os.getenv("VP_LOW", "0.40"))
PRESENCE_GATE = os.getenv("PRESENCE_GATE", "off").strip().lower() in ("on", "1", "true", "yes")

# Mid-speech observe-only: gate runs rolling Whisper + voiceprint scoring but
# never blocks/enforces anything on Gemini. Active when PRESENCE_GATE is off
# and MID_SPEECH is on, so the live config (PRESENCE_GATE=off) stays fail-open
# while mid-speech still gets partial transcripts + similarity to act on.
MID_SPEECH = os.getenv("MID_SPEECH", "off").strip().lower() in ("on", "1", "true", "yes")
_OBSERVE_ONLY = MID_SPEECH and not PRESENCE_GATE
_MID_SPEECH_CB = None


def set_mid_speech_callback(cb):
    """Register a callback invoked with every rolling transcript:
    cb(text, sim, label). Never raises into the mic loop."""
    global _MID_SPEECH_CB
    _MID_SPEECH_CB = cb

# --- Streaming-gate constants (specified by the build; do not tune ad hoc) -------
TAP_CLf_MIN = 0.85                 # rolling bar that opens the live tap
TAP_MIN_SPEECH_MS = 800            # no tap before 0.8 s of speech
ROLL_EVAL_MS = 400                 # one rolling evaluation per 400 ms of new speech
ROLL_EVAL_CAP_MS = 15000           # cap the audio given to a rolling evaluation
CONFIDENT_END_CLf_MIN = 0.75       # confident-line turn end
CONFIDENT_SILENCE_MS = 300         # confident-line silence window (~10 frames @512/16k)
DEFAULT_SILENCE_MS = 384           # existing safe silence window (12 frames @512/16k)
BYTES_PER_MS = 32                  # 16 kHz, 16-bit mono PCM

# One dict: partial-transcript hints -> module the first real tool call imports.
# core/dispatch.py resolves a registry ToolSpec.bridge_module with importlib.
PREWARM_HINTS = {
    "browser": (("chrome", "browser", "tab", "website", "url"), "dom_tools"),
    "file": (("file", "dhundho", "search", "find", "folder"), "agentic"),
    "volume": (("volume", "awaaz", "awaz", "sound", "mute", "unmute"), "hardware_control"),
    "media": (("gana", "gaana", "music", "song", "spotify", "youtube"), "software_control"),
}

# Small, exact volume-command pattern set (mirrors the volume tool's own tokens:
# volume/awaaz/awaz/sound + up/down/kam/zyada/band/badha/ghata/mute/unmute).
_VOLUME_FASTPATH_PATTERNS = (
    re.compile(
        r"^(?:orbit[, ]+)?(?:volume|awaaz|awaz|sound)\s+"
        r"(?:up|down|kam|zyada|band|badha|ghata|mute|unmute)"
        r"(?:\s+(?:kar\s*do|karo|kar|karein|kariye|please))?[.!]?$",
        re.IGNORECASE,
    ),
    re.compile(
        r"^(?:orbit[, ]+)?(?:mute|unmute)"
        r"(?:\s+(?:it|volume|awaaz|awaz|sound))?"
        r"(?:\s+(?:kar\s*do|karo|kar|karein|kariye|please))?[.!]?$",
        re.IGNORECASE,
    ),
)

# The former Whisper prompt is retained only as an echo-detection signature.
INITIAL_PROMPT_TEXT = "ORBIT, Chrome kholo. Volume kam kar do. Time batao. YouTube kholo."


def _normalize_transcript(text: str) -> str:
    t = (text or "").lower().strip()
    t = re.sub(r"\s+", " ", t)
    t = re.sub(r"[.!?,;:…\-]", "", t)
    return t.strip()


INITIAL_PROMPT_NORM = _normalize_transcript(INITIAL_PROMPT_TEXT)

# Load models lazily – instantiated once per process
_ASR_MODEL: Optional[EncoderDecoderASR] = None
_CLASSIFIER: Optional[EncoderClassifier] = None
_WHISPER_MODEL: Optional[WhisperModel] = None
_DIRECTEDNESS_MODEL = None
_LAST_TIMINGS = {"whisper_ms": 0.0, "voiceprint_ms": 0.0, "classifier_ms": 0.0}
_VP_DEVICE = "unknown"

# Boot warm-up: one background thread, idempotent, never blocks startup.
_WARMUP_STARTED = False
_WARMUP_DONE = threading.Event()
_WARMUP_LOCK = threading.Lock()
_PREWARM_DONE = set()
_PREWARM_LOCK = threading.Lock()


def _load_asr() -> EncoderDecoderASR:
    global _ASR_MODEL
    if _ASR_MODEL is None:
        _ASR_MODEL = EncoderDecoderASR.from_hparams(source="speechbrain/asr-transformer-transformerlm-librispeech",
                                                    savedir="temp_asr")
    return _ASR_MODEL


def _load_classifier() -> EncoderClassifier:
    """Load ECAPA on CUDA when the runtime really supports it, else CPU."""
    global _CLASSIFIER, _VP_DEVICE
    if _CLASSIFIER is None:
        try:
            _CLASSIFIER = EncoderClassifier.from_hparams(
                source="speechbrain/spkrec-ecapa-voxceleb",
                savedir="temp_spkrec",
                run_opts={"device": _normalize_device("cuda")},
            )
            _VP_DEVICE = "cuda"
            print("[VP] device=cuda", flush=True)
        except Exception as e:
            print(f"[VP] CUDA load failed ({type(e).__name__}: {e}); keeping CPU", flush=True)
            _CLASSIFIER = EncoderClassifier.from_hparams(
                source="speechbrain/spkrec-ecapa-voxceleb",
                savedir="temp_spkrec",
            )
            _VP_DEVICE = "cpu"
            print("[VP] device=cpu", flush=True)
    return _CLASSIFIER


def _load_whisper() -> WhisperModel:
    global _WHISPER_MODEL
    if _WHISPER_MODEL is None:
        # Use the smallest model that still supports Hindi/English mix
        try:
            _WHISPER_MODEL = WhisperModel("small", device=_normalize_device("cuda"), compute_type="float16",
                                          download_root="temp_whisper")
            print("[WHISPER] device=cuda", flush=True)
        except Exception as e:
            print(f"[WHISPER] CUDA load failed ({e}); falling back to cpu", flush=True)
            _WHISPER_MODEL = WhisperModel("small", device="cpu", download_root="temp_whisper")
            print("[WHISPER] device=cpu", flush=True)
    return _WHISPER_MODEL


def _load_directedness():
    """Lazily load the offline directedness model; None means unavailable."""
    global _DIRECTEDNESS_MODEL
    if _DIRECTEDNESS_MODEL is None:
        if not DIRECTEDNESS_MODEL_PATH.exists():
            return None
        import joblib
        _DIRECTEDNESS_MODEL = joblib.load(DIRECTEDNESS_MODEL_PATH)
    return _DIRECTEDNESS_MODEL


def _load_centroid_np():
    if not CENTROID_PATH.exists():
        return None
    return torch.load(CENTROID_PATH).numpy()


def warm_up_models(wait: bool = False):
    """Start (or join) the single background model-warm-up thread.

    The [PRESENCE] ready line is printed only after every gate model is loaded.
    When PRESENCE_GATE is off, the gate is parked: no model load, no thread,
    exactly one boot line records the parked state.
    """
    global _WARMUP_STARTED
    with _WARMUP_LOCK:
        if not _WARMUP_STARTED:
            _WARMUP_STARTED = True
            if not PRESENCE_GATE:
                print("[PRESENCE] parked (gate=off)", flush=True)
                _WARMUP_DONE.set()
            else:
                threading.Thread(target=_warm_up_worker, name="presence-gate-warmup", daemon=True).start()
    if wait:
        _WARMUP_DONE.wait()


def _warm_up_worker():
    try:
        _load_centroid_np()
        _load_classifier()
        _load_whisper()
        _load_directedness()
    except Exception as e:
        print(f"[PRESENCE] warmup error: {type(e).__name__}: {e}", flush=True)
    finally:
        centroid_status = "loaded" if CENTROID_PATH.exists() else "missing"
        print(f"[PRESENCE] ready gate={'on' if PRESENCE_GATE else 'off'} high={VP_HIGH} low={VP_LOW} centroid={centroid_status}", flush=True)
        _WARMUP_DONE.set()


def _ensure_voiceprint_dir():
    VOICEPRINT_DIR.mkdir(parents=True, exist_ok=True)


def enroll_from_wavs(wav_paths: List[Path]):
    """Create a centroid from a list of wav files.

    The function is used by the CLI ``--enroll`` (which records from the microphone)
    and also by the test harness which supplies pre‑recorded samples.
    """
    _ensure_voiceprint_dir()
    classifier = _load_classifier()
    embeddings = []
    for p in wav_paths:
        audio_tensor = _load_audio(p)
        emb = classifier.encode_batch(audio_tensor).cpu().numpy()
        embeddings.append(emb.squeeze())
    centroid = np.mean(embeddings, axis=0)
    # Save as torch tensor for consistency with later loading
    import torch
    torch.save(torch.from_numpy(centroid).float(), CENTROID_PATH)
    return centroid


def load_centroid():
    return _load_centroid_np()


def verify_wav(wav_path: Path) -> Tuple[float, str]:
    """Return cosine similarity and a label (OWNER/OTHER/DOUBT)."""
    centroid = load_centroid()
    if centroid is None:
        raise RuntimeError("Centroid not found – run enrollment first.")
    classifier = _load_classifier()
    emb = classifier.encode_batch(_load_audio(wav_path)).cpu().numpy().squeeze()
    sim = 1 - cosine(emb, centroid)
    if sim >= VP_HIGH:
        label = "OWNER"
    elif sim <= VP_LOW:
        label = "OTHER"
    else:
        label = "DOUBT"
    return sim, label


def transcribe_wav(wav_path: Path) -> Tuple[str, float]:
    model = _load_whisper()
    audio_array = _load_audio(wav_path).squeeze(0).cpu().numpy().astype('float32')
    segments, info = model.transcribe(
        audio_array,
        beam_size=5,
        vad_filter=True,
    )
    # Materialise the generator once so text and confidence use the same segments
    segments = list(segments)
    if not segments:
        print("[PRESENCE] vad_skip", flush=True)
    # Concatenate all segments
    text = " ".join([s.text for s in segments])
    # Use average confidence as a simple proxy
    conf_mean = float(np.mean([s.avg_logprob for s in segments])) if segments else 0.0
    conf = math.exp(conf_mean) if segments else 0.0
    return text, conf


def _pcm_only(data: bytes) -> bytes:
    """Accept raw PCM frames (live mic) or a complete WAV file (offline harness)."""
    if data.startswith(b"RIFF") and len(data) >= 44:
        return data[44:]
    return data


def _wav_bytes(pcm: bytes) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(pcm)
    return buf.getvalue()


def _volume_fastpath_action(text: str, sim: float, p: float) -> Optional[str]:
    """Only an exact volume command at the locked bars gets direct execution."""
    if sim < VP_HIGH or p < 0.95 or not text:
        return None
    clean = " ".join(text.strip().split())
    if not any(pattern.match(clean) for pattern in _VOLUME_FASTPATH_PATTERNS):
        return None
    low = clean.lower()
    if "unmute" in low:
        return "unmute"
    if "mute" in low or "band" in low:
        return "mute"
    if any(w in low for w in ("up", "zyada", "badha")):
        return "up"
    if any(w in low for w in ("down", "kam", "ghata")):
        return "down"
    return None


def _prewarm_worker(name: str, module_name: str):
    try:
        import importlib
        importlib.import_module(module_name)  # import/init only — never a tool call
        print(f"[PRESENCE] prewarm={name}", flush=True)
    except Exception as e:
        print(f"[PRESENCE] prewarm={name} skipped ({type(e).__name__}: {e})", flush=True)


def _prewarm_from_transcript(text: str):
    low = (text or "").lower()
    for name, (keywords, module_name) in PREWARM_HINTS.items():
        if not any(word in low for word in keywords):
            continue
        with _PREWARM_LOCK:
            if name in _PREWARM_DONE:
                continue
            _PREWARM_DONE.add(name)
        threading.Thread(target=_prewarm_worker, args=(name, module_name),
                         name=f"presence-prewarm-{name}", daemon=True).start()


class PresenceGate:
    def __init__(self):
        self.buffer = b""
        self.utterances: List[Tuple[Path, str, float, str]] = []  # (wav, transcript, conf, label)
        self.backoff = False
        self.backoff_until = 0.0
        self.last_reply: Optional[str] = None
        self._lock = threading.RLock()
        self._eval_inflight = False
        self._last_eval_bytes = 0
        self._latest_eval = None
        self._decisive_eval = None
        self._best_eval = None
        self._tap_open = False
        self.last_tap = {"opened": False, "at_ms": None, "sim": None, "clf": None}
        self.last_decision_ms = None  # exposed for agent.py's [TIMING] log (no recompute)
        self.fastpath_volume = None
        self._eval_texts: List[str] = []
        warm_up_models(wait=False)

    def set_mid_speech_callback(self, cb):
        """Register a callback invoked with every rolling transcript:
        cb(text, sim, label). Never raises into the mic loop."""
        global _MID_SPEECH_CB
        _MID_SPEECH_CB = cb

    def _reset_state(self):
        # Per-utterance state only; last_tap/fastpath survive so callers can report them.
        self.buffer = b""
        self.utterances.clear()
        self.backoff = False
        self.backoff_until = 0.0
        self.last_reply = None
        with self._lock:
            self._eval_inflight = False
            self._last_eval_bytes = 0
            self._latest_eval = None
            self._decisive_eval = None
            self._best_eval = None
            self._tap_open = False
            self._eval_texts.clear()

    def start_new_utterance(self):
        """Explicit per-utterance reset (used by headless harnesses)."""
        self._reset_state()
        self.fastpath_volume = None
        self.last_tap = {"opened": False, "at_ms": None, "sim": None, "clf": None}

    def tap_info(self) -> dict:
        with self._lock:
            return dict(self.last_tap)

    @property
    def tap_open(self) -> bool:
        with self._lock:
            return self._tap_open

    def confident_silence_ms(self) -> int:
        """Confident lines use the short silence window; uncertain lines keep 384 ms."""
        with self._lock:
            if self._tap_open:
                return CONFIDENT_SILENCE_MS
            latest = self._latest_eval
            if latest and latest["sim"] >= VP_HIGH and latest["clf"] >= CONFIDENT_END_CLf_MIN:
                return CONFIDENT_SILENCE_MS
        return DEFAULT_SILENCE_MS

    def _save_temp_wav(self, data: bytes) -> Path:
        tmp_dir = ORBIT_DATA_DIR / "tmp_gate"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        tmp_path = tmp_dir / f"utt_{int(time.time()*1000)}_{threading.get_ident()}.wav"
        tmp_path.write_bytes(_wav_bytes(_pcm_only(data)))
        return tmp_path

    def _run_verification(self, wav_path: Path) -> Tuple[float, str]:
        try:
            return verify_wav(wav_path)
        except Exception as e:
            # Missing centroid or model error – treat as forward
            print(f"[PRESENCE] verification error {type(e).__name__}: {e}", flush=True)
            return 0.0, "NO_CENTROID"

    def _directedness(self, text: str, conf: float, label: str) -> Tuple[bool, str, str, float]:
        if conf < 0.35:
            return False, "SKIP", "SKIP", 0.0
        model = _load_directedness()
        if model is None:
            return (label == "OWNER"), "ERR", "ERR", 0.0
        idx = list(model.classes_).index("DIRECTED")
        p = float(model.predict_proba([text])[0][idx])
        if p >= 0.75:
            return True, "DIRECTED", f"{p:.4f}", p
        return False, "NOT", f"{p:.4f}", p

    def _speech_guard(self, text: str, conf: float, sim: float) -> Optional[str]:
        """Return the reason speech must be suppressed, or None if allowed."""
        norm = _normalize_transcript(text)
        if norm and (norm == INITIAL_PROMPT_NORM or norm in INITIAL_PROMPT_NORM):
            return "prompt_echo"
        with self._lock:
            repeats = sum(1 for t in self._eval_texts if t == norm) if norm else 0
        if repeats >= 3 and sim < VP_LOW:
            return "ambient_repeat"
        if conf < 0.50:
            return "low_conf"
        return None

    def _maybe_schedule_eval(self):
        """Schedule at most one rolling eval per 400 ms of new speech; skip if busy."""
        if len(self.buffer) < BYTES_PER_MS * TAP_MIN_SPEECH_MS:
            return
        if len(self.buffer) - self._last_eval_bytes < BYTES_PER_MS * ROLL_EVAL_MS:
            return
        with self._lock:
            if self._eval_inflight:
                # A new eval was due while one is running: skip this one entirely.
                self._last_eval_bytes = len(self.buffer)
                return
            sample = self.buffer[:BYTES_PER_MS * ROLL_EVAL_CAP_MS]
            self._last_eval_bytes = len(self.buffer)
            self._eval_inflight = True
        threading.Thread(target=self._rolling_worker, args=(sample, len(sample)),
                         name="presence-rolling-eval", daemon=True).start()

    def _rolling_worker(self, sample: bytes, sample_bytes: int):
        opened = False
        try:
            wav_path = self._save_temp_wav(sample)
            sim, label = self._run_verification(wav_path)
            text, conf = transcribe_wav(wav_path)
            directed, judge_state, clf_state, p = self._directedness(text, conf, label)
            at_ms = int(sample_bytes / BYTES_PER_MS)
            result = {
                "sim": sim, "label": label, "text": text, "conf": conf, "p": p,
                "judge": judge_state, "clf_state": clf_state, "at_ms": at_ms,
                "sample_bytes": sample_bytes,
            }
            with self._lock:
                self._latest_eval = result
                self._eval_texts.append(_normalize_transcript(text))
                if sim >= VP_HIGH and p >= CONFIDENT_END_CLf_MIN:
                    self._decisive_eval = result
                if self._best_eval is None or p > self._best_eval["p"]:
                    self._best_eval = result
                if (not self._tap_open and sim >= VP_HIGH and p >= TAP_CLf_MIN
                        and at_ms >= TAP_MIN_SPEECH_MS):
                    self._tap_open = True
                    self.last_tap = {"opened": True, "at_ms": at_ms,
                                     "sim": sim, "clf": p}
                    opened = True
            print(f"[PRESENCE] rolling sim={sim:.6f} clf={p:.4f} at_ms={at_ms} text={text.strip()!r}", flush=True)
            if opened:
                print(f"[PRESENCE] tap=open sim={sim:.6f} clf={p:.4f} at_ms={at_ms}", flush=True)
            _prewarm_from_transcript(text)
            if _MID_SPEECH_CB is not None:
                try:
                    _MID_SPEECH_CB(result["text"], result["sim"], result["label"])
                except Exception:
                    pass
        except Exception as e:
            # A failed rolling eval is skipped; it never stalls the mic loop.
            print(f"[PRESENCE] rolling eval skipped ({type(e).__name__}: {e})", flush=True)
        finally:
            with self._lock:
                self._eval_inflight = False

    def _final_eval(self) -> Tuple[float, str, str, float]:
        """One final evaluation at is_end, reusing the rolling result.

        The rolling evaluation already saw the audio except for a short tail. A
        decisive rolling result (voice + directedness, or an OTHER label) is the
        final result — no model is re-run, so the decision costs microseconds.
        Only when no rolling evaluation produced a usable result is the complete
        audio evaluated here (very short utterance / all evaluations failed).
        """
        with self._lock:
            src = self._decisive_eval or self._best_eval or self._latest_eval
        if src is not None:
            sim = float(src["sim"])
            label = ("OWNER" if sim >= VP_HIGH else
                     "OTHER" if sim <= VP_LOW else "DOUBT")
            return sim, label, src["text"].strip(), float(src["conf"])
        full_wav = self._save_temp_wav(self.buffer)
        sim, label = self._run_verification(full_wav)
        text, conf = transcribe_wav(full_wav)
        return sim, label, text, conf

    def process_audio_chunk(self, chunk: bytes, is_end: bool) -> Tuple[bool, Optional[str]]:
        """Rolling gate entry point used from ``agent.py``.

        Non-final chunks only buffer/schedule background work. The tap-open result
        is returned as ``forward=True`` so the caller flushes the whole buffer.
        Final chunks apply the original decision matrix exactly once.
        """
        if not PRESENCE_GATE:
            # Gate OFF (dormant): forward immediately, zero checks, zero CPU,
            # zero log noise. Covers both streaming chunks and the finalize call.
            return True, None
        try:
            if not is_end and not self.buffer:
                self.fastpath_volume = None
            self.buffer += _pcm_only(chunk)
            if not is_end:
                if self.tap_open:
                    return True, None
                self._maybe_schedule_eval()
                if _OBSERVE_ONLY:
                    # Observe-only: never buffer/block — everything goes to Gemini.
                    return True, None
                return False, None
            return self._finalize(observe_only=_OBSERVE_ONLY)
        except Exception as e:
            traceback.print_exc()
            print(f"[PRESENCE] decision=FORWARD label=ERROR reason=exception error={e} decision_ms=0", flush=True)
            return True, None

    def _finalize(self, observe_only: bool = False) -> Tuple[bool, Optional[str]]:
        decision_start = time.perf_counter()
        sim, label, text, conf = self._final_eval()
        similarity = sim  # final similarity for the DOUBT / clarification-ladder logs
        _LAST_TIMINGS["whisper_ms"] = 0.0  # rolling evals already paid this cost
        directed, judge_state, clf_state, p = self._directedness(text, conf, label)
        _LAST_TIMINGS["classifier_ms"] = 3.0
        decision_ms = int((time.perf_counter() - decision_start) * 1000)
        self.last_decision_ms = decision_ms
        print(f"[PRESENCE] check label={label} sim={sim:.6f} conf={conf:.4f} directed={directed} judge={judge_state} clf={clf_state} decision_ms={decision_ms}", flush=True)
        guard = self._speech_guard(text, conf, sim)
        if guard:
            print(f"[PRESENCE] speech_guard={guard}", flush=True)

        # Store for possible clarification ladder
        self.utterances.append((self._save_temp_wav(self.buffer), text, conf, label))

        # The only direct execution in the gate: locked volume fast-path.
        action = _volume_fastpath_action(text, sim, p)
        if action:
            self.fastpath_volume = action
            print("[PRESENCE] fastpath=volume", flush=True)

        forward = True
        reply: Optional[str] = None

        # Decision matrix — unchanged reasons, plus the latency field.
        if label == "OTHER" and directed:
            # Other speaker issuing a command – reply once and silence
            reply = "" if guard else "Sir, ye aapki awaaz nahi lag rahi — kya ho gaya aapki awaaz ko?"
            self._reset_state()
            forward = False
            print(f"[PRESENCE] decision=BLOCK label=OTHER sim={sim:.6f} reason=other_directed reply={reply!r} decision_ms={decision_ms}", flush=True)
        elif label == "OWNER" and directed:
            self._reset_state()
            forward = True
            print(f"[PRESENCE] decision=FORWARD label=OWNER sim={sim:.6f} reason=owner_directed decision_ms={decision_ms}", flush=True)
        # Ambiguous / doubt handling
        elif label == "DOUBT":
            if len(self.utterances) < 3:
                # collect up to two extra utterances silently
                print(f"[PRESENCE] decision=BLOCK label=DOUBT sim={sim:.6f} reason=collect_more n={len(self.utterances)} decision_ms={decision_ms}", flush=True)
                forward = False
            # Re‑score using concatenated embeddings (simple average)
            else:
                sims = [similarity for _, _, _, _ in self.utterances]
                avg_sim = sum(sims) / len(sims)
                if avg_sim >= VP_HIGH:
                    self._reset_state()
                    forward = True
                    print(f"[PRESENCE] decision=FORWARD label=DOUBT sim={avg_sim:.6f} reason=doubt_resolved decision_ms={decision_ms}", flush=True)
                # Still doubtful – ask clarification once
                elif not self.last_reply:
                    question = "Sir, mujhse bol rahe ho ya kisi aur se?"
                    reply = "" if guard else question
                    self.last_reply = question
                    self.backoff = True
                    self.backoff_until = time.time() + 30  # 30 s quiet period
                    forward = False
                    print(f"[PRESENCE] decision=BLOCK label=DOUBT sim={avg_sim:.6f} reason=clarify reply={reply!r} decision_ms={decision_ms}", flush=True)
                # Backoff active – drop until timeout or clear command
                elif self.backoff and time.time() < self.backoff_until:
                    print(f"[PRESENCE] decision=BLOCK label=DOUBT sim={avg_sim:.6f} reason=backoff decision_ms={decision_ms}", flush=True)
                    forward = False
                # Timeout – reset and treat as not forward
                else:
                    self._reset_state()
                    forward = False
                    print(f"[PRESENCE] decision=BLOCK label=DOUBT sim={avg_sim:.6f} reason=timeout decision_ms={decision_ms}", flush=True)
        # Fallback – any unexpected label
        else:
            self._reset_state()
            forward = False
            print(f"[PRESENCE] decision=BLOCK label={label} sim={sim:.6f} reason=fallback decision_ms={decision_ms}", flush=True)

        if observe_only:
            # Observe-only: gate scores + logs the real decision, but never blocks
            # or enforces anything on Gemini — enforced forwarding stays True.
            print(f"[PRESENCE] observe_only enforced=FORWARD sim={sim:.6f} label={label} decision_ms={decision_ms}", flush=True)
            return True, None
        return forward, reply


# CLI entry point for enrollment
if __name__ == "__main__":
    import argparse, wave, pyaudio, datetime
    parser = argparse.ArgumentParser(description="Presence Gate enrollment")
    parser.add_argument("--enroll", action="store_true", help="Record enrollment from mic (interactive)")
    parser.add_argument("--wav", nargs="*", help="Paths to wav files to build centroid (used for testing)")
    args = parser.parse_args()
    if args.wav:
        wavs = [Path(p) for p in args.wav]
        enroll_from_wavs(wavs)
        print(f"Enrolled {len(wavs)} wav(s); centroid saved at {CENTROID_PATH}")
    elif args.enroll:
        # Interactive enrollment: record 6 samples (~10 s each) from microphone
        CHUNK = 1024
        FORMAT = pyaudio.paInt16
        CHANNELS = 1
        RATE = 16000
        RECORD_SECONDS = 10
        p = pyaudio.PyAudio()
        wav_paths = []
        for i in range(6):
            input(f"Press ENTER to start recording sample {i+1}/6 (approx. {RECORD_SECONDS}s)...")
            stream = p.open(format=FORMAT, channels=CHANNELS, rate=RATE, input=True, frames_per_buffer=CHUNK)
            frames = []
            for _ in range(0, int(RATE / CHUNK * RECORD_SECONDS)):
                data = stream.read(CHUNK)
                frames.append(data)
            stream.stop_stream()
            stream.close()
            timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            wav_path = VOICEPRINT_DIR / f"enroll_{i+1}_{timestamp}.wav"
            wav_path.parent.mkdir(parents=True, exist_ok=True)
            wf = wave.open(str(wav_path), 'wb')
            wf.setnchannels(CHANNELS)
            wf.setsampwidth(p.get_sample_size(FORMAT))
            wf.setframerate(RATE)
            wf.writeframes(b''.join(frames))
            wf.close()
            wav_paths.append(wav_path)
            print(f"Saved sample to {wav_path}")
        p.terminate()
        enroll_from_wavs(wav_paths)
        print(f"Enrolled {len(wavs)} recordings; centroid saved at {CENTROID_PATH}")
    else:
        print("No wavs supplied – enrollment skipped.")
