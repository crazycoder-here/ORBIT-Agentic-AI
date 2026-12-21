# Groq Migration — Phase 1 Report

## What was changed
- `team_agents.py`: all workers (SCOUT/Researcher, SCRIBE/Writer, FORGE/Coder) now use the Groq rotating key pool instead of Google/Gemini. Google is no longer used for text/coding. Shared pool reads GROQ_API_KEY..GROQ_API_KEY_4. Key rotation on 429/auth failure, then next model in chain, then Ollama/queue fallbacks.
- `screen_vision.py`: standalone screen/vision analysis moved to Groq vision model (meta-llama/llama-4-scout-17b-16e-instruct) with Groq fallback; no Gemini calls remain.
- `sentry_vision.py`: optical/camera vision calls moved to Groq vision model; no Gemini calls remain.
- `.env`: added GROQ_MODEL_RESEARCHER, GROQ_MODEL_WRITER, GROQ_MODEL_CODER, GROQ_MODEL_VISION and empty GROQ_API_KEY_2/3/4 lines.

## Provider map as implemented
- 👑 ORBIT Boss (Live voice): Gemini Live — GOOGLE_API_KEY — UNCHANGED.
- 🔍 Researcher: Groq llama-3.3-70b-versatile -> Groq llama-3.1-8b-instant -> Local Ollama.
- ✍️ Writer: Groq (GROQ_MODEL_WRITER) -> Groq llama-3.1-8b-instant -> Queue.
- 💻 Coder: Groq qwen/qwen3-32b -> Groq llama-3.3-70b-versatile -> Local Ollama.
- 👁️ Standalone screen/vision: Groq meta-llama/llama-4-scout-17b-16e-instruct -> Groq llama-3.3-70b-versatile -> Queue.

## Key lines added to .env
- GROQ_MODEL_RESEARCHER, GROQ_MODEL_WRITER, GROQ_MODEL_CODER, GROQ_MODEL_VISION
- GROQ_API_KEY_2=, GROQ_API_KEY_3=, GROQ_API_KEY_4=

## py_compile
- team_agents.py, screen_vision.py, sentry_vision.py compile OK.

LIVE TESTS PENDING — waiting for user to add remaining Groq keys.
STOP. No live API calls performed in Phase 1.
