"""
schematic_generator.py
Universal 3D generative blueprint CAD system for ORBIT.

Whenever the built-in schematic library does not know an object, Gemini turns
the request into a structured blueprint definition; a deterministic procedural
fallback keeps the HUD alive when the cloud is unavailable.

Built by Mukul Yadav.
"""
import json
import os
import re

from dotenv import load_dotenv

load_dotenv()

GENERATOR_MODEL = os.getenv("GROQ_MODEL_CODER", "openai/gpt-oss-120b")

_PALETTE = (
    ("#00e5ff", "#0051ff", "#ff6d00"),
    ("#76ff03", "#00e5ff", "#ffd600"),
    ("#ff1744", "#ff6d00", "#ffffff"),
    ("#e040fb", "#7c4dff", "#18ffff"),
    ("#ffd600", "#ffab00", "#00e676"),
)


def _prompt(query: str) -> str:
    return (
        "You are ORBIT's universal holographic blueprint CAD engine. Produce a JSON "
        "object describing a technical 3D blueprint of the following object: "
        f"'{query}'. "
        "Reply with RAW JSON only, no markdown fence, using exactly these keys: "
        'id (snake_case string), label (display name), type (one of aerospace, '
        "automotive, culinary, electronics, biological, energy, architecture, "
        "mechanical, abstract), color_primary (hex), color_secondary (hex), "
        "color_accent (hex), specs (array of 4 to 6 short engineering strings), "
        "description (one or two sentences), voice_intro (a single commanding "
        "sentence that announces the blueprint aloud, addressing the user as 'sir')."
    )


def _procedural(query: str) -> dict:
    label = (query or "object").strip().capitalize() or "Object"
    primary, secondary, accent = _PALETTE[abs(hash(query or "object")) % len(_PALETTE)]
    slug = re.sub(r"[^a-z0-9]+", "_", (query or "object").lower()).strip("_") or "object"
    return {
        "id": slug,
        "label": f"{label} Holographic Blueprint",
        "type": "abstract",
        "color_primary": primary,
        "color_secondary": secondary,
        "color_accent": accent,
        "specs": [
            "Geometry: procedurally generated",
            "Material: holographic wireframe",
            "Lighting: volumetric cyan rim",
            "Grid: 1 mm reference lattice",
        ],
        "description": f"Procedurally generated holographic blueprint of {label}.",
        "voice_intro": f"Rendering holographic {label} blueprint, sir. Deploying 3D schematic now.",
    }


def _normalise(payload: dict, query: str) -> dict:
    fallback = _procedural(query)
    result = dict(fallback)
    for key in ("id", "label", "type", "description", "voice_intro"):
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            result[key] = value.strip()
    for key in ("color_primary", "color_secondary", "color_accent"):
        value = payload.get(key)
        if isinstance(value, str) and re.match(r"^#[0-9a-fA-F]{6}$", value.strip()):
            result[key] = value.strip()
    specs = payload.get("specs")
    if isinstance(specs, list):
        cleaned = [str(s).strip() for s in specs if str(s).strip()]
        if cleaned:
            result["specs"] = cleaned[:8]
    return result


def resolve_any_schematic(query: str) -> dict:
    """Return a blueprint definition for any object, using Gemini when possible."""
    query = (query or "").strip()
    if not query:
        return _procedural("object")

    try:
        from team_agents import call_groq_pool, GROQ_MODEL_CODER
        raw = call_groq_pool(GROQ_MODEL_CODER, _prompt(query))
        if isinstance(raw, str) and raw.startswith("ERROR"):
            raise RuntimeError(raw)
        raw = (raw or "").strip()
        if raw.startswith("```"):
            raw = re.sub(r"^```[a-zA-Z]*\n?", "", raw)
            raw = re.sub(r"```$", "", raw).strip()
        payload = json.loads(raw)
        if isinstance(payload, dict):
            return _normalise(payload, query)
    except Exception as exc:
        print(f"[SCHEMATIC] generative engine failed: {exc}")

    return _procedural(query)
