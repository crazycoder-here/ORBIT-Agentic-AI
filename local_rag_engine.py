import os
import re
import json
import ollama
from pydantic import BaseModel
# ==========================================
# STRICT JSON SCHEMA (PYDANTIC)
# ==========================================
class ExecutiveSummary(BaseModel):
    primary_thesis: str
    key_data_points: list[str]
    strategic_insights: list[str]
    future_outlook: str
# ==========================================
# MODEL SELECTION & VERIFICATION
# ==========================================
def get_available_model(preferred: str = "qwen2.5-coder:7b") -> str:
    """Finds an installed Ollama model, prioritizing the preferred tag."""
    try:
        models_data = ollama.list()
        installed_models = [m.model for m in models_data.models]
    except Exception as e:
        raise RuntimeError(f"Could not connect to Ollama runtime. Make sure Ollama is running. Error: {e}")
    if not installed_models:
        raise RuntimeError("No models found in Ollama. Pull a model first (e.g., `ollama pull qwen2.5-coder:7b`).")
    # Exact match check
    if preferred in installed_models:
        return preferred
    # Prefix match check (e.g., 'qwen2.5-coder:latest')
    for m in installed_models:
        if "qwen2.5-coder" in m or "qwen" in m:
            print(f"[LOCAL_RAG] Exact tag '{preferred}' not found. Using local match: '{m}'")
            return m
    # Fallback to the first available model
    print(f"[LOCAL_RAG] Warning: '{preferred}' not found. Defaulting to available model: '{installed_models[0]}'")
    return installed_models[0]
# ==========================================
# OFFLINE RAG PROCESSING
# ==========================================
def process_dossier_offline(dossier_path: str, model_name: str = None) -> dict:
    """
    Reads the raw text dossier and uses the local GPU (Ollama)
    to extract structured intelligence without cloud APIs.
    """
    if not os.path.exists(dossier_path):
        raise FileNotFoundError(f"[!] Dossier not found at {dossier_path}")

    with open(dossier_path, "r", encoding="utf-8") as f:
        raw_text = f.read()
    print(f"[LOCAL_RAG] Ingesting {len(raw_text)} characters of raw intelligence...")

    # Trim context to what the question needs (speed + quality).
    safe_text = raw_text[:4000]
    prompt = (
        "You are ORBIT, an elite intelligence analyst. "
        "Read the following raw research dossier and extract the core intelligence. "
        "Return ONLY valid JSON with keys: primary_thesis (str), key_data_points (list of str), "
        "strategic_insights (list of str), future_outlook (str).\n\n"
        f"RAW DOSSIER:\n{safe_text}"
    )

    # Fast path: configured Groq model (cloud) for synthesis.
    try:
        from team_agents import call_groq_pool, GROQ_MODEL_FAST
        groq_model = GROQ_MODEL_FAST
        raw = call_groq_pool(groq_model, prompt)
        if isinstance(raw, str) and not raw.startswith("ERROR"):
            cleaned = raw.strip()
            m = re.search(r"```(?:json)?\n(.*?)\n```", cleaned, re.S)
            if m:
                cleaned = m.group(1)
            obj = None
            try:
                obj = json.loads(cleaned.strip())
            except Exception:
                mm = re.search(r"\{.*\}", cleaned, re.S)
                if mm:
                    try:
                        obj = json.loads(mm.group(0))
                    except Exception:
                        obj = None
            if isinstance(obj, dict) and obj.get("primary_thesis"):
                print("[LOCAL_RAG] ✔ Synthesis complete via Groq.")
                return obj
    except Exception as e:
        print(f"[LOCAL_RAG] Groq path failed: {e}")

    # Fallback: local Ollama.
    print("[LOCAL_RAG] ■ Synthesizing intelligence on local GPU...")
    try:
        if not model_name:
            model_name = get_available_model("qwen2.5-coder:7b")
        response = ollama.chat(
            model=model_name,
            messages=[{'role': 'user', 'content': prompt}],
            format=ExecutiveSummary.model_json_schema(),
            options={"temperature": 0.0}
        )
        extracted_json = response['message']['content']
        intelligence_dict = json.loads(extracted_json)
        print("[LOCAL_RAG] ✔ Offline synthesis complete. Structured intelligence secured.")
        return intelligence_dict
    except Exception as e:
        print(f"[LOCAL_RAG] ■ Local Engine Error: {e}")
        return None
# ==========================================
# INTERACTIVE TERMINAL MENU
# ==========================================
if __name__ == "__main__":
    RESEARCH_DIR = os.path.join(os.path.expanduser("~"), "Desktop", "ORBIT_Research")

    if not os.path.exists(RESEARCH_DIR):
        print(f"\n[!] Research folder not found at {RESEARCH_DIR}")
        exit()
    dossiers = [f for f in os.listdir(RESEARCH_DIR) if f.endswith(".txt")]

    if not dossiers:
        print(f"\n[!] No .txt dossiers found in {RESEARCH_DIR}")
        exit()
    print("\n" + "="*50)
    print("■ AVAILABLE INTELLIGENCE DOSSIERS")
    print("="*50)

    for idx, filename in enumerate(dossiers):
        print(f"[{idx + 1}] {filename}")

    print("="*50)

    try:
        choice = input("\nEnter the number of the dossier to analyze: ").strip()
        choice_idx = int(choice) - 1

        if choice_idx < 0 or choice_idx >= len(dossiers):
            print("\n[!] Invalid selection. Aborting.")
            exit()

        selected_file = dossiers[choice_idx]
        target_path = os.path.join(RESEARCH_DIR, selected_file)

    except ValueError:
        print("\n[!] Please enter a valid number. Aborting.")
        exit()
    result = process_dossier_offline(target_path)

    if result:
        print("\n" + "="*50)
        print("■ EXTRACTED INTELLIGENCE (JSON PAYLOAD)")
        print("="*50)
        print(json.dumps(result, indent=2))
