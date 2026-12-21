# ORBIT

**Multimodal, always-on voice AI core** - the complete build of the Pulse of AI
episode series (Episodes 1-33) consolidated into one runnable project.

> ORBIT listens through the microphone, reasons with Gemini Live, and speaks
> back with a very deep, slow, commanding announcer voice. It is called
> **ORBIT** - never JARVIS.
>
> ORBIT was created and built by **Mukul Yadav**. Ask it who made it, in any
> language, and it answers out loud - in your language. It never opens a page
> for that question.

---

## Quick start

1. Open `START_ORBIT.bat`.
   It creates a `.venv`, installs every dependency, and launches
   `python agent.py`.
2. The first launch copies `.env.template` to `.env` if it does not exist.
3. Paste your keys into `.env`:

   ```ini
   GOOGLE_API_KEY=your_google_key_here
   GROQ_API_KEY=your_groq_key_here
   ORBIT_VOICE=Fenrir
   ```

4. Run `START_ORBIT.bat` again.

**Get a Google key:** https://aistudio.google.com/apikey
**Get a Groq key (optional):** https://console.groq.com/keys

---

## How the voice works (and why there is no separate TTS)

```
microphone -> PyAudio 16 kHz PCM -> Gemini Live websocket -> speaker
```

The microphone stream is captured with PyAudio and streamed **straight** into
the Gemini Live websocket. The audio Gemini returns is played back as-is.
There is deliberately **no** speech-to-text and **no** text-to-speech stage in
between, which is what keeps the round trip short.

> **Note on the audio backend.** The dependency is **PyAudioWPatch**, which
> ships ready-made Windows wheels and bundles PortAudio 19.7.0 - no C++ build
> tools and no PortAudio SDK needed. It publishes its binding under the module
> name `pyaudiowpatch`, so a small shim (`pyaudio.py`, next to `agent.py`)
> republishes it under the classic `pyaudio` name. `import pyaudio` therefore
> works unchanged and no code in `agent.py` was touched for this.

The voice itself is a Gemini Live *prebuilt voice* named in `.env`:

```ini
ORBIT_VOICE=Fenrir
```

`Fenrir` is the deep, slow, Bigg-Boss-style announcer. Other deep voices you
can try: `Charon`, `Orus`, `Aoede`.

The behaviour is reinforced by the system instruction inside `agent.py`:
very deep and resonant, slow, deliberate, authoritative, always "sir".

---

## Controls

| Action | How |
|---|---|
| Talk to ORBIT | Just speak. Hands-free VAD opens and closes the turn automatically. |
| Interrupt ORBIT mid-sentence | Say it loudly, hold **Right Ctrl**, or click **[■ INTERRUPT]** in the FUI. |
| While media is playing | ORBIT switches to push-to-talk. Hold **Right Ctrl** to speak. |
| Type instead of talking | Type into the **ORBIT NEURAL CONSOLE** window, or type in the terminal. |
| Emergency stop for the PC agent | **ESC** |
| Close ORBIT | **Ctrl+C** in the terminal |

---

## The panels

* **ORBIT NEURAL CONSOLE** - semi-transparent tkinter HUD (640x520) with the
  live transcript, streaming tokens, tool log and a text input bar. Click
  `[—] COMPACT` to shrink it to a single floating input line.
* **FUI** - the holographic HTTP interface on `http://127.0.0.1:7777`
  (audio energy, voice state, tool telemetry, pilot status, offline state).

---

## Capability map

| Area | Module(s) |
|---|---|
| Voice core, HUD, FUI, tool router | `agent.py` |
| Hardware control (CPU/GPU/RAM/disk/battery/volume/brightness) | `hardware_control.py` |
| Software control (processes, RAM purge, keyboard, mouse, window focus) | `software_control.py` |
| Vision (screen analysis, UI grounding, YouTube ad skip) | `screen_vision.py` |
| Autonomous app + tool compiler | `code_generator.py`, `skill_synthesizer.py` |
| App automation / ghost typing | `app_automator.py` |
| Presentations | `ppt_engine.py` |
| Research dossiers (PDF) | `pdf_engine.py`, `web_crawler.py`, `local_rag_engine.py` |
| Screen clicking / computer use | `screen_clicker.py` |
| Physical world security (Sentry) | `sentry_vision.py` |
| Autonomous desktop pilot | `desktop_pilot.py` |
| System HUD (Plotly) | `orbital_hud.py` |
| Ambient ghost radar | `ghost_operator.py` |
| 3D globe (CesiumJS) | `globe_hud.py`, `globe_viewer.py` |
| 3D blueprints | `schematic_hud.py`, `schematic_viewer.py`, `schematic_generator.py` |
| Neural web / EDITH | `edith_hud.py`, `edith_viewer.py` |
| Autonomous PC agent (writes and verifies real code) | `pc_agent.py` |
| AR overlay (B.A.R.F.) | `barf_hud.py` |
| Air-gesture control (MediaPipe) | `kinetic_engine.py` |
| Offline sovereign core (local Ollama) | `offline_engine.py` |
| Multi-model routing / DeepSeek R1 | `llm_router.py` |
| Key management | `Setup.py` |
| FUI telemetry bridge | `fui_bridge.py` |

---

## Project layout

```
ORBIT/
  agent.py               <- start here (python agent.py)
  START_ORBIT.bat        <- one click launcher
  requirements.txt
  .env / .env.template
  BUILD_LOG.md           <- what was done, episode by episode
  BUILD_REPORT.md        <- fixes, caveats, manual steps
  generated_tools/       <- tools ORBIT writes for itself
  workspace/             <- sandbox for the autonomous PC agent
```

---

## Troubleshooting

| Symptom | Fix |
|---|---|
| `ModuleNotFoundError` on start | Run `START_ORBIT.bat`; it installs everything. |
| Defender deletes `pyautogui` / `keyboard` | Add a Defender folder exclusion for this folder. |
| Microphone silent | Check the Windows input device, then look for the `[MIC CALIBRATION]` line in the console. |
| ORBIT exits immediately at boot | The creator's remote status check returned "not free". Set `ORBIT_SKIP_ACCESS_CHECK=1` in `.env`. |
| Live session fails to connect | Check `ORBIT_MODEL` in `.env`; try another live model name. |
| No internet | ORBIT automatically engages the offline sovereign core (needs Ollama running locally). |
