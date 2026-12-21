import os
import sys
import re
import json
import time
import threading
import subprocess
import logging
from typing import Optional
# Optional imports
try:
    import requests as _requests
    _HAS_REQUESTS = True
except ImportError:
    _HAS_REQUESTS = False
_HAS_WEBVIEW = False
try:
    from flask import Flask, jsonify, render_template_string, request as _flask_req, send_from_directory
    _HAS_FLASK = True
except ImportError:
    _HAS_FLASK = False
try:
    from team_agents import call_groq_pool, GROQ_MODEL_FAST
    _HAS_GROQ = True
except Exception:
    _HAS_GROQ = False
    def call_groq_pool(model, prompt, timeout=60, max_tokens=4096):
        return "ERROR: team_agents unavailable."
    GROQ_MODEL_FAST = os.getenv("GROQ_MODEL_FAST", "openai/gpt-oss-20b")
try:
    import keyring
    _HAS_KEYRING = True
except ImportError:
    _HAS_KEYRING = False
# ■■ Constants & State ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
FLASK_PORT = 9494 # Dedicated port for EDITH (avoids 9191, 9292, 9393)
WINDOW_TITLE = "ORBIT :: PROJECT EDITH (3D NEURAL REASONING CORE)"
_flask_thread: Optional[threading.Thread] = None
_server_started = False
_viewer_process: Optional[subprocess.Popen] = None
def _get_window_hwnd():
    """Finds the HWND of the EDITH transparent pywebview window."""
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        hwnd = ctypes.windll.user32.FindWindowW(None, WINDOW_TITLE)
        if hwnd:
            return hwnd
    except Exception:
        pass
    return None
CACHE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "edith_cache")
os.makedirs(CACHE_DIR, exist_ok=True)
_current_graph = {
    "topic": "Neural Reasoning",
    "stage": "idle",
    "status": "STANDBY",
    "nodes": [],
    "links": [],
}
# ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
# PROCEDURAL FALLBACK PRESETS (ZERO-LATENCY INSTANT DEMOS)
# ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
def _get_preset_mcu() -> dict:
    return {
        "topic": "Marvel Cinematic Universe",
        "summary": "Core superheroes, villains, cosmic artifacts, and interdimensional alliances.",
        "nodes": [
            {"id": "iron_man", "name": "Tony Stark (Iron Man)", "group": "Original Avengers", "val": 30, "color":
"#ff1744", "desc": "Billionaire tech genius, creator of the Arc Reactor and Nanotech Mark 85 armor."},
            {"id": "captain_america", "name": "Steve Rogers (Cap)", "group": "Original Avengers", "val": 28,
"color": "#00e5ff", "desc": "Super-soldier leader wielding the Vibranium shield and Mjolnir."},
            {"id": "thor", "name": "Thor Odinson", "group": "Original Avengers", "val": 28, "color": "#ffd600",
"desc": "God of Thunder, wielder of Stormbreaker, defender of Asgard."},
            {"id": "thanos", "name": "Thanos", "group": "Cosmic Threat", "val": 32, "color": "#7c4dff", "desc": "TheMad Titan seeking cosmic balance through the Infinity Gauntlet."},
            {"id": "infinity_stones", "name": "Infinity Stones", "group": "Cosmic Artifacts", "val": 35, "color":
"#ffb300", "desc": "Six singularities of immense power controlling Space, Mind, Reality, Power, Time, and Soul."},
            {"id": "spider_man", "name": "Peter Parker (Spider-Man)", "group": "Avengers", "val": 24, "color":
"#ff3d00", "desc": "Protector of New York mentored by Tony Stark, equipped with the Iron Spider suit."},
            {"id": "doctor_strange", "name": "Stephen Strange", "group": "Masters of Mystic Arts", "val": 26,
"color": "#00e676", "desc": "Sorcerer Supreme guardian of the Time Stone and Multiversal nexus."},
            {"id": "hulk", "name": "Bruce Banner (Hulk)", "group": "Original Avengers", "val": 26, "color":
"#76ff03", "desc": "Gamma radiation scientist and unstoppable powerhouse of the Avengers."},
            {"id": "black_widow", "name": "Natasha Romanoff", "group": "Original Avengers", "val": 22, "color":
"#ff5252", "desc": "Master espionage operative and key cohesive force of S.H.I.E.L.D."},
            {"id": "shield", "name": "S.H.I.E.L.D.", "group": "Intelligence Agency", "val": 25, "color": "#607d8b",
"desc": "Global intelligence network founded by Peggy Carter and led by Nick Fury."},
            {"id": "wakanda", "name": "Wakanda (Black Panther)", "group": "Global Powers", "val": 27, "color":
"#e040fb", "desc": "Advanced isolationist nation powered by subterranean Vibranium reserves."},
            {"id": "guardians", "name": "Guardians of the Galaxy", "group": "Cosmic Heroes", "val": 25, "color":
"#ff9100", "desc": "Star-Lord, Rocket, Groot, Gamora, and Drax defending the galaxy."},
            {"id": "loki", "name": "Loki Laufeyson", "group": "Multiverse / Cosmic", "val": 26, "color": "#00b0ff",
"desc": "God of Mischief who became the guardian of the sacred Multiversal timeline Yggdrasil."},
            {"id": "quantum_realm", "name": "Quantum Realm", "group": "Microverse / Time", "val": 27, "color":
"#651fff", "desc": "Subatomic dimension enabling time travel via Pym particles."},
            {"id": "vision", "name": "Vision", "group": "Synthezoids", "val": 24, "color": "#00e5ff", "desc":
"Synthezoid vibranium body powered by the Mind Stone and J.A.R.V.I.S. matrix."},
            {"id": "scarlet_witch", "name": "Wanda Maximoff", "group": "Nexus Being", "val": 28, "color": "#d50000",
"desc": "Reality-warping Nexus Being wielding ancient Chaos Magic."}
        ],
        "links": [
            {"source": "iron_man", "target": "thanos", "label": "Performs decisive Nano-Gauntlet snap", "value": 3,
"color": "#ff1744"},
            {"source": "thanos", "target": "infinity_stones", "label": "Collects all six cosmic stones", "value": 4,
"color": "#ffd600"},
            {"source": "iron_man", "target": "spider_man", "label": "Mentors and equips with nanotech", "value": 2,
"color": "#00e5ff"},
            {"source": "iron_man", "target": "vision", "label": "Uploads ORBIT consciousness", "value": 3, "color":
"#00e5ff"},
            {"source": "vision", "target": "infinity_stones", "label": "Houses the Mind Stone", "value": 2, "color":
"#ffd600"},
            {"source": "scarlet_witch", "target": "vision", "label": "Bound by love and Mind Stone energy", "value":
3, "color": "#ff1744"},
            {"source": "doctor_strange", "target": "infinity_stones", "label": "Guards the Time Stone (Eye of Agamotto)", "value": 3, "color": "#00e676"},
            {"source": "doctor_strange", "target": "iron_man", "label": "Envisions 1 out of 14,000,605 winning futures", "value": 2, "color": "#00e676"},
            {"source": "captain_america", "target": "iron_man", "label": "Co-leads the Avengers Initiative",
"value": 3, "color": "#00e5ff"},
            {"source": "thor", "target": "thanos", "label": "Strikes with Stormbreaker in Wakanda", "value": 3,
"color": "#ffd600"},
            {"source": "shield", "target": "captain_america", "label": "Recovers Cap from Arctic ice", "value": 2,
"color": "#607d8b"},
            {"source": "wakanda", "target": "captain_america", "label": "Forges vibranium shields and tech",
"value": 2, "color": "#e040fb"},
            {"source": "guardians", "target": "thanos", "label": "Gamora and Nebula daughters of Thanos", "value":
2, "color": "#ff9100"},
            {"source": "quantum_realm", "target": "iron_man", "label": "Provides time-heist navigational geometry",
"value": 3, "color": "#651fff"},
            {"source": "loki", "target": "thor", "label": "Adoptive brothers of Asgard", "value": 2, "color":
"#00b0ff"}
        ]
    }
def _get_preset_ai_hardware() -> dict:
    return {
        "topic": "AI Hardware Industry",
        "summary": "Global semiconductor value chain, advanced packaging, and AI accelerator architectures.",
        "nodes": [
            {"id": "nvidia", "name": "NVIDIA", "group": "AI Accelerators", "val": 35, "color": "#76ff03", "desc":
"Dominant GPU designer (H100, B200) controlling CUDA software ecosystem."},
            {"id": "tsmc", "name": "TSMC", "group": "Advanced Foundry", "val": 34, "color": "#00e5ff", "desc":
"Taiwanese foundry producing 90%+ of world's leading-edge 3nm/4nm AI chips."},
            {"id": "asml", "name": "ASML", "group": "Lithography Monopoly", "val": 32, "color": "#ffd600", "desc":
"Sole global manufacturer of Extreme Ultraviolet (EUV) lithography scanners."},
            {"id": "sk_hynix", "name": "SK Hynix", "group": "High-Bandwidth Memory", "val": 28, "color": "#ff3d00",
"desc": "Leading supplier of HBM3e stacked memory for NVIDIA Blackwell architecture."},
            {"id": "amd", "name": "AMD", "group": "AI Accelerators", "val": 28, "color": "#d50000", "desc": "Major rival with Instinct MI300X accelerators and ROCm open software stack."},
            {"id": "broadcom", "name": "Broadcom", "group": "Custom Silicon & Networking", "val": 27, "color":
"#2979ff", "desc": "Designs custom AI ASICs (Google TPU, Meta) and PCIe/Ethernet switching silicon."},
            {"id": "google_tpu", "name": "Google TPU", "group": "Custom Cloud ASIC", "val": 26, "color": "#00c853",
"desc": "Proprietary Tensor Processing Units powering Gemini models and Google Cloud."},
            {"id": "arm", "name": "ARM Holdings", "group": "IP & CPU Architecture", "val": 26, "color": "#00b0ff",
"desc": "Architects energy-efficient CPU cores used in NVIDIA Grace and hyperscaler chips."},
            {"id": "intel", "name": "Intel", "group": "IDM & Foundry Rival", "val": 26, "color": "#0091ea", "desc":
"Traditional CPU giant deploying Gaudi3 accelerators and Intel Foundry Services."},
            {"id": "samsung", "name": "Samsung Electronics", "group": "Memory & Foundry", "val": 28, "color":
"#304ffe", "desc": "Memory giant producing HBM3/DRAM and competing in 3nm Gate-All-Around foundry."},
            {"id": "micron", "name": "Micron Technology", "group": "High-Bandwidth Memory", "val": 24, "color":
"#aa00ff", "desc": "US-based DRAM producer manufacturing energy-efficient 24GB HBM3e modules."}
        ],
        "links": [
            {"source": "asml", "target": "tsmc", "label": "Supplies High-NA EUV lithography tools", "value": 4,
"color": "#ffd600"},
            {"source": "tsmc", "target": "nvidia", "label": "Fabricates 4NP Blackwell & CoWoS-L packages", "value":
4, "color": "#00e5ff"},
            {"source": "sk_hynix", "target": "nvidia", "label": "Primary supplier of 8-Hi & 12-Hi HBM3e", "value":
3, "color": "#ff3d00"},
            {"source": "tsmc", "target": "amd", "label": "Fabricates MI300X 3D chiplet modules", "value": 3,
"color": "#00e5ff"},
            {"source": "broadcom", "target": "google_tpu", "label": "Co-designs and fabricates TPU v5p & v6",
"value": 3, "color": "#2979ff"},
            {"source": "arm", "target": "nvidia", "label": "Licenses Neoverse V2 cores for Grace CPU", "value": 2,
"color": "#00b0ff"},
            {"source": "samsung", "target": "nvidia", "label": "Validates 12-layer HBM3e memory supply", "value": 2,
"color": "#304ffe"},
            {"source": "asml", "target": "intel", "label": "First customer for High-NA Twinscan EXE:5000", "value":
3, "color": "#ffd600"},
            {"source": "micron", "target": "nvidia", "label": "Supplies HBM3e for H200 accelerators", "value": 2,
"color": "#aa00ff"}
        ]
    }
def _get_preset_orbit() -> dict:
    return {
        "topic": "ORBIT Autonomous Core",
        "summary": "Full multi-agent architecture, sensory pipelines, and transparent visual HUDs.",
        "nodes": [
            {"id": "gemini_live", "name": "Gemini Live Core", "group": "Cognitive Engine", "val": 35, "color":
"#00e5ff", "desc": "Bi-directional audio streaming reasoning engine using gemini-3.1-flash-live."},
            {"id": "pywebview", "name": "PyWebView Canvas", "group": "Visual Engine", "val": 28, "color": "#76ff03",
"desc": "Frameless, 100% transparent Windows desktop window manager."},
            {"id": "flask_bridge", "name": "Flask API Bridge", "group": "Telemetry Hub", "val": 26, "color":
"#ffd600", "desc": "Local REST/SSE endpoints coordinating JSON state across threads."},
            {"id": "project_edith", "name": "Project EDITH", "group": "3D Visual Reasoning", "val": 32, "color":
"#ff3d00", "desc": "3D WebGL physics-based force-directed neural web engine."},
            {"id": "project_schematic", "name": "Project Schematic", "group": "3D CAD Holograms", "val": 28,
"color": "#00b0ff", "desc": "Universal 3D wireframe blueprint generator for physical assemblies."},
            {"id": "project_sentinel", "name": "Project Sentinel", "group": "Orbital Globe HUD", "val": 27, "color":
"#e040fb", "desc": "CesiumJS satellite globe computing supersonic trajectories and distances."},
            {"id": "desktop_pilot", "name": "Desktop Pilot", "group": "Autonomous GUI", "val": 25, "color":
"#651fff", "desc": "Computer vision and auto-clicker for hands-free OS control."},
            {"id": "sentry_vision", "name": "Sentry Vision Core", "group": "Optical Perception", "val": 24, "color":
"#ff1744", "desc": "Real-time webcam inspection and physical intruder tracking."}
        ],
        "links": [
            {"source": "gemini_live", "target": "project_edith", "label": "Streams extracted entity & relationship graph", "value": 4, "color": "#00e5ff"},
            {"source": "project_edith", "target": "flask_bridge", "label": "Polls /api/graph_data on port 9494",
"value": 3, "color": "#ffd600"},
            {"source": "flask_bridge", "target": "pywebview", "label": "Serves 3D WebGL renderer into transparent glass", "value": 3, "color": "#76ff03"},
            {"source": "gemini_live", "target": "project_schematic", "label": "Synthesizes parametric 3D CAD parts",
"value": 3, "color": "#00b0ff"},
            {"source": "gemini_live", "target": "project_sentinel", "label": "Triggers geocoding and neon orbital arcs", "value": 2, "color": "#e040fb"},
            {"source": "gemini_live", "target": "desktop_pilot", "label": "Issues coordinates and keyboard typing macros", "value": 2, "color": "#651fff"}
        ]
    }
# ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
# AI EXTRACTION ENGINE (GEMINI FLASH)
# ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
def _get_api_key() -> Optional[str]:
    api_key = os.getenv("GOOGLE_API_KEY")
    if api_key:
        return api_key
    if _HAS_KEYRING:
        try:
            # The ORBIT keyring services (written by Setup.py)
            for service, user in (("ORBIT", "GOOGLE_API_KEY"), ("ORBIT_AI", "GOOGLE_API_KEY")):
                stored = keyring.get_password(service, user)
                if stored:
                    return stored
        except Exception:
            pass
    return None
def synthesize_neural_graph(topic: str) -> dict:
    """
    Extracts entities and directional relationships for any requested topic.
    1. Checks disk cache.
    2. Matches procedural presets (MCU, AI Hardware, ORBIT).
    3. Calls Gemini Flash with strict JSON schema.
    4. Caches and returns normalized graph dict.
    """
    t_clean = topic.strip()
    t_lower = t_clean.lower()
    slug = re.sub(r'[^a-z0-9_]', '', t_lower.replace(' ', '_'))[:40]
    cache_path = os.path.join(CACHE_DIR, f"{slug}.json")
    # 1. Disk cache
    if os.path.exists(cache_path):
        try:
            with open(cache_path, "r", encoding="utf-8") as f:
                cached = json.load(f)
                if "nodes" in cached and len(cached["nodes"]) > 0:
                    return cached
        except Exception:
            pass
    # 2. Preset matchers (instant zero-latency demos for exact benchmark queries)
    if t_lower in ["marvel", "marvel cinematic universe", "mcu", "marvel universe", "marvel lore"]:
        data = _get_preset_mcu()
        _save_cache(cache_path, data)
        return data
    if t_lower in ["ai hardware", "ai hardware industry", "semiconductor industry", "semiconductor supply chain"]:
        data = _get_preset_ai_hardware()
        _save_cache(cache_path, data)
        return data
    if t_lower in ["orbit architecture", "orbit core", "orbit autonomous core", "orbit pipeline"]:
        data = _get_preset_orbit()
        _save_cache(cache_path, data)
        return data
    # 3. Groq AI Extraction (Google is voice-only)
    if _HAS_GROQ:
        prompt = f"""
You are the reasoning engine of ORBIT Project EDITH.
The user wants a 3D visual neural graph mapping: "{t_clean}".
Deconstruct this subject into 10 to 18 key entities (nodes) and their directional relationships (links).
Output a STRICT JSON object with this exact structure:
{{
  "topic": "{t_clean}",
  "summary": "Brief 1-sentence technical synthesis",
  "nodes": [
    {{
      "id": "unique_lowercase_id",
      "name": "Readable Display Name",
      "group": "Cluster/Category Name",
      "val": 25, // integer 15 to 35 denoting visual node size/influence
      "color": "#00e5ff", // vibrant neon hex color (e.g. #00e5ff, #ff1744, #76ff03, #ffd600, #7c4dff, #ff9100)
      "desc": "1-2 sentence description of entity's role"
    }}
  ],
  "links": [
    {{
      "source": "source_node_id",
      "target": "target_node_id",
      "label": "active directional verb phrase (e.g., 'powers', 'relies on', 'supplies')",
      "value": 3, // integer 1 to 4 connection strength
      "color": "#00e5ff" // laser connection line color
    }}
  ]
}}
Ensure all source and target IDs strictly match an ID in the nodes array.
Return RAW JSON only. Do not wrap in markdown quotes.
"""
        models_to_try = [GROQ_MODEL_FAST]
        for mod in models_to_try:
            try:
                raw = call_groq_pool(mod, prompt)
                if isinstance(raw, str) and raw.startswith("ERROR"):
                    continue
                raw = raw.strip()
                if raw.startswith("```json"):
                    raw = raw[7:]
                if raw.startswith("```"):
                    raw = raw[3:]
                if raw.endswith("```"):
                    raw = raw[:-3]
                raw = raw.strip()
                parsed = json.loads(raw)
                if "nodes" in parsed and len(parsed["nodes"]) >= 3:
                    _save_cache(cache_path, parsed)
                    return parsed
            except Exception:
                continue
    # 4. Dynamic procedural fallback if AI offline
    fallback = {
        "topic": t_clean,
        "summary": f"Parametric neural map for {t_clean}.",
        "nodes": [
            {"id": "core", "name": t_clean, "group": "Primary Core", "val": 35, "color": "#00e5ff", "desc":
f"Central root node of {t_clean}."},
            {"id": "layer_alpha", "name": f"{t_clean} Architecture", "group": "Foundational", "val": 25, "color":
"#76ff03", "desc": "Structural framework and core principles."},
            {"id": "layer_beta", "name": f"{t_clean} Dynamics", "group": "Execution", "val": 24, "color": "#ffd600",
"desc": "Operational mechanics and data exchange."},
            {"id": "layer_gamma", "name": f"{t_clean} Synthesis", "group": "Integration", "val": 22, "color":
"#ff3d00", "desc": "Interfacing with external environments."},
            {"id": "layer_delta", "name": f"{t_clean} Intelligence", "group": "Cognition", "val": 26, "color":
"#7c4dff", "desc": "Higher-order reasoning and autonomous logic."}
        ],
        "links": [
            {"source": "core", "target": "layer_alpha", "label": "Establishes", "value": 3, "color": "#00e5ff"},
            {"source": "layer_alpha", "target": "layer_beta", "label": "Drives", "value": 2, "color": "#76ff03"},
            {"source": "layer_beta", "target": "layer_gamma", "label": "Exchanges data with", "value": 2, "color":
"#ffd600"},
            {"source": "core", "target": "layer_delta", "label": "Governs", "value": 3, "color": "#7c4dff"},
            {"source": "layer_delta", "target": "layer_gamma", "label": "Optimizes", "value": 2, "color": "#ff3d00"}
        ]
    }
    _save_cache(cache_path, fallback)
    return fallback
def _save_cache(path: str, data: dict):
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
    except Exception:
        pass
# ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
# EMBEDDED 3D FORCE GRAPH WEBGL HTML TEMPLATE
# ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>ORBIT :: PROJECT EDITH</title>
  <style>
    * {
      box-sizing: border-box;
      user-select: none;
      -webkit-user-select: none;
    }
    html, body {
      margin: 0;
      padding: 0;
      width: 100vw;
      height: 100vh;
      overflow: hidden;
      background: #000608 !important;
      font-family: 'Consolas', 'Segoe UI', monospace;
      color: #00e5ff;
      -webkit-app-region: no-drag !important;
    }
    /* Top Integrated Drag Bar — Native C++ dragging via -webkit-app-region */
    #drag-bar {
      position: fixed;
      top: 0;
      left: 0;
      right: 0;
      height: 48px;
      z-index: 9999;
      -webkit-app-region: drag;
      cursor: move;
      background: linear-gradient(180deg, rgba(2, 9, 20, 0.95) 0%, rgba(0, 6, 14, 0.85) 100%);
      border-bottom: 1px solid rgba(0, 229, 255, 0.35);
      display: flex;
      align-items: center;
      justify-content: space-between;
      padding: 0 16px;
      backdrop-filter: blur(12px);
      box-shadow: 0 4px 20px rgba(0, 0, 0, 0.7);
    }
    .drag-left {
      display: flex;
      align-items: center;
      gap: 16px;
      overflow: hidden;
    }
    .hud-brand {
      display: flex;
      align-items: center;
      gap: 8px;
      font-size: 13px;
      font-weight: bold;
      letter-spacing: 2px;
      color: #ffffff;
      text-shadow: 0 0 10px #00e5ff;
      white-space: nowrap;
    }
    .hud-brand-symbol {
      color: #00e5ff;
      font-size: 16px;
      text-shadow: 0 0 12px #00e5ff;
    }
    .hud-status-badge {
      display: inline-block;
      font-size: 10px;
      letter-spacing: 1px;
      padding: 2px 7px;
      border-radius: 3px;
      background: rgba(0, 229, 255, 0.15);
      border: 1px solid #00e5ff;
      color: #00e5ff;
      transition: all 0.3s ease;
    }
    .hud-status-badge.pulse {
      animation: pulseGlow 1.5s infinite;
    }
    @keyframes pulseGlow {
      0% { opacity: 0.5; box-shadow: 0 0 2px #00e5ff; }
      50% { opacity: 1; box-shadow: 0 0 12px #00e5ff; }
      100% { opacity: 0.5; box-shadow: 0 0 2px #00e5ff; }
    }
    .hud-meta {
      display: flex;
      align-items: center;
      gap: 10px;
      font-size: 11px;
      color: rgba(226, 232, 240, 0.85);
      white-space: nowrap;
    }
    .hud-pipe {
      color: rgba(0, 229, 255, 0.3);
    }
    .drag-controls {
      display: flex;
      align-items: center;
      gap: 8px;
      -webkit-app-region: no-drag !important;
    }
    .hud-btn {
      -webkit-app-region: no-drag !important;
      background: rgba(4, 14, 28, 0.8);
      border: 1px solid rgba(0, 229, 255, 0.4);
      color: #00e5ff;
      font-family: inherit;
      font-size: 11px;
      letter-spacing: 1px;
      padding: 6px 12px;
      border-radius: 3px;
      cursor: pointer;
      backdrop-filter: blur(8px);
      transition: all 0.2s ease;
      white-space: nowrap;
    }
    .hud-btn:hover {
      background: rgba(0, 229, 255, 0.25);
      border-color: #00e5ff;
      color: #ffffff;
      box-shadow: 0 0 14px rgba(0, 229, 255, 0.6);
    }
    .hud-btn.explode-btn {
      border-color: rgba(255, 145, 0, 0.6);
      color: #ff9100;
    }
    .hud-btn.explode-btn:hover {
      background: rgba(255, 145, 0, 0.3);
      border-color: #ff9100;
      color: #ffffff;
      box-shadow: 0 0 14px rgba(255, 145, 0, 0.6);
    }
    .hud-btn.close-btn {
      border-color: rgba(255, 23, 68, 0.6);
      color: #ff5252;
    }
    .hud-btn.close-btn:hover {
      background: rgba(255, 23, 68, 0.3);
      border-color: #ff1744;
      color: #ffffff;
      box-shadow: 0 0 14px rgba(255, 23, 68, 0.6);
    }
    /* 3D Force Graph WebGL Container */
    #graph-container {
      position: absolute;
      top: 48px;
      left: 0;
      width: 100vw;
      height: calc(100vh - 48px);
      z-index: 1;
      background: #000608 !important;
      -webkit-app-region: no-drag !important;
    }
    canvas {
      -webkit-app-region: no-drag !important;
      touch-action: none;
    }
    /* Bottom Hover Inspection Dossier */
    .hud-dossier {
      position: fixed;
      bottom: 20px;
      left: 20px;
      z-index: 1000;
      -webkit-app-region: no-drag !important;
      background: rgba(3, 10, 22, 0.9);
      border: 1px solid rgba(0, 229, 255, 0.4);
      border-left: 3px solid #00e5ff;
      border-radius: 4px;
      padding: 12px 18px;
      max-width: 440px;
      backdrop-filter: blur(12px);
      box-shadow: 0 0 25px rgba(0, 229, 255, 0.15);
      transition: opacity 0.25s ease;
      display: none;
    }
    .dossier-title {
      font-size: 13px;
      font-weight: bold;
      color: #ffd600;
      letter-spacing: 1px;
      margin-bottom: 4px;
    }
    .dossier-group {
      font-size: 10px;
      color: #00e5ff;
      text-transform: uppercase;
      letter-spacing: 1px;
      margin-bottom: 6px;
    }
    .dossier-desc {
      font-size: 11px;
      color: #e2e8f0;
      line-height: 1.4;
    }
  </style>
  <script src="/three.min.js"
onerror="this.onerror=null;this.src='https://cdnjs.cloudflare.com/ajax/libs/three.js/r128/three.min.js';"></script>
  <script src="/assets/3d-force-graph.min.js" onerror="this.onerror=null;this.src='https://unpkg.com/3d-force-graph
@1.73.4/dist/3d-force-graph.min.js';"></script>
</head>
<body>
  <!-- Top Native Drag Bar -->
  <div id="drag-bar" class="pywebview-drag-region">
    <div class="drag-left">
      <div class="hud-brand">
        <span class="hud-brand-symbol">■</span>
        <span>// PROJECT EDITH</span>
        <span id="hud-badge" class="hud-status-badge pulse">REASONING CORE ONLINE</span>
      </div>
      <div class="hud-meta">
        <span id="hud-topic">TOPIC // SYNTHESIZING NEURAL WEB...</span>
        <span class="hud-pipe">|</span>
        <span id="tel-nodes">NODES: 0</span>
        <span class="hud-pipe">|</span>
        <span id="tel-links">LINKS: 0</span>
        <span class="hud-pipe">|</span>
        <span id="tel-sim" style="color:#76ff03;">PHYSICS: LIVE</span>
      </div>
    </div>
    <div class="drag-controls" onmousedown="event.stopPropagation()">
      <button class="hud-btn" onclick="recenterCamera()" onmousedown="event.stopPropagation()" title="Recenter 3D
View">■ RECENTER</button>
      <button class="hud-btn explode-btn" onclick="triggerExplosion()" onmousedown="event.stopPropagation()"
title="Detonate Physics Explosion">■ EXPLODE</button>
      <button class="hud-btn" onclick="minimizeHUD()" onmousedown="event.stopPropagation()" title="Minimize
Window">■ MIN</button>
      <button class="hud-btn" id="btn-max" onclick="toggleMaximizeHUD()" onmousedown="event.stopPropagation()"
title="Maximize / Restore Window">■ MAX</button>
      <button class="hud-btn close-btn" onclick="closeHUD()" onmousedown="event.stopPropagation()" title="Dismiss
Neural Web">✕ DISMISS</button>
    </div>
  </div>
  <!-- 3D Force Graph WebGL Container -->
  <div id="graph-container"></div>
  <!-- Entity Dossier Card -->
  <div id="hud-dossier" class="hud-dossier">
    <div id="dos-title" class="dossier-title">ENTITY INSPECTION</div>
    <div id="dos-group" class="dossier-group">CLUSTER</div>
    <div id="dos-desc" class="dossier-desc">Hover over any node to inspect semantic reasoning metadata.</div>
  </div>
  <script>
    window.onerror = function(msg, url, line) {
      console.error('EDITH Script Error:', msg, 'at line', line);
      const b = document.getElementById('hud-badge');
      if (b) b.innerText = 'JS ERR: ' + msg;
    };
    let Graph = null;
    let currentData = { nodes: [], links: [] };
    let currentStage = 'idle';
    function initGraph() {
      const container = document.getElementById('graph-container');

      Graph = ForceGraph3D({
        controlType: 'orbit',
        rendererConfig: { alpha: false, antialias: true }
      })(container)
        .backgroundColor('#000608')
        .showNavInfo(false)
        .nodeRelSize(5)
        .nodeVal(node => node.val || 20)
        .nodeColor(node => node.color || '#00e5ff')
        .nodeLabel(node => `<div style="background:rgba(4,10,20,0.95);border:1px solid #00e5ff;padding:6px
10px;border-radius:4px;color:#fff;font-family:monospace;font-size:12px;"><b>${node.name || node.id}</b><br><span
style="color:#00e5ff;font-size:10px;">${node.group || ''}</span></div>`)
        .nodeResolution(24)
        // Laser Links & Directional Particles
        .linkColor(link => link.color || 'rgba(0, 229, 255, 0.45)')
        .linkWidth(link => link.value ? Math.max(1.5, link.value * 0.7) : 2)
        .linkDirectionalParticles(4)
        .linkDirectionalParticleSpeed(0.006)
        .linkDirectionalParticleWidth(2.6)
        .linkDirectionalParticleColor(link => link.color || '#00ffff')
        .linkDirectionalArrowLength(3.5)
        .linkDirectionalArrowRelPos(0.95)
        // 3D Glowing Aura & Floating Text Sprite
        .nodeThreeObject(node => {
          try {
            if (typeof THREE === 'undefined') return false;
            const group = new THREE.Group();

            // Core sphere
            const size = Math.max(3.5, (node.val || 20) * 0.3);
            const colorHex = node.color ? parseInt(node.color.replace('#', ''), 16) : 0x00e5ff;

            const coreGeo = new THREE.SphereGeometry(size, 24, 24);
            const coreMat = new THREE.MeshPhongMaterial({
              color: colorHex,
              emissive: colorHex,
              emissiveIntensity: 0.65,
              shininess: 90
            });
            const coreMesh = new THREE.Mesh(coreGeo, coreMat);
            group.add(coreMesh);
            // Glowing wireframe outer aura
            const auraGeo = new THREE.SphereGeometry(size * 1.35, 12, 12);
            const auraMat = new THREE.MeshBasicMaterial({
              color: colorHex,
              wireframe: true,
              transparent: true,
              opacity: 0.25
            });
            const auraMesh = new THREE.Mesh(auraGeo, auraMat);
            group.add(auraMesh);
            // Floating Billboard Sprite Text Label
            const canvas = document.createElement('canvas');
            const ctx = canvas.getContext('2d');
            canvas.width = 384;
            canvas.height = 80;
            ctx.fillStyle = 'rgba(0, 8, 20, 0.85)';
            if (ctx.roundRect) {
              ctx.roundRect(4, 4, 376, 72, 8);
            } else {
              ctx.rect(4, 4, 376, 72);
            }
            ctx.fill();
            ctx.strokeStyle = node.color || '#00e5ff';
            ctx.lineWidth = 2.5;
            if (ctx.roundRect) {
              ctx.roundRect(4, 4, 376, 72, 8);
            } else {
              ctx.rect(4, 4, 376, 72);
            }
            ctx.stroke();
            ctx.font = 'bold 24px Consolas, monospace';
            ctx.fillStyle = '#ffffff';
            ctx.textAlign = 'center';
            ctx.textBaseline = 'middle';
            ctx.fillText(node.name || node.id, 192, 40);
            const texture = new THREE.CanvasTexture(canvas);
            const spriteMat = new THREE.SpriteMaterial({ map: texture, transparent: true, opacity: 0.95 });
            const sprite = new THREE.Sprite(spriteMat);
            sprite.scale.set(size * 4.5, size * 1.0, 1);
            sprite.position.set(0, size + 5, 0);
            group.add(sprite);
            return group;
          } catch (e) {
            console.error('nodeThreeObject fallback:', e);
            return false;
          }
        })
        .onNodeHover(node => {
          container.style.cursor = node ? 'pointer' : 'default';
          const dossier = document.getElementById('hud-dossier');
          if (node) {
            document.getElementById('dos-title').innerText = node.name || node.id;
            document.getElementById('dos-title').style.color = node.color || '#ffd600';
            document.getElementById('dos-group').innerText = `CLUSTER: ${node.group || 'GENERAL'}`;
            document.getElementById('dos-desc').innerText = node.desc || 'No entity telemetry available.';
            dossier.style.display = 'block';
          } else {
            dossier.style.display = 'none';
          }
        })
        .onNodeClick(node => {
          if (!node) return;
          const x = typeof node.x === 'number' ? node.x : 0;
          const y = typeof node.y === 'number' ? node.y : 0;
          const z = typeof node.z === 'number' ? node.z : 0;
          const dist = Math.hypot(x, y, z) || 1;
          const targetDist = 90;
          const ratio = 1 + (targetDist / dist);
          Graph.cameraPosition(
            { x: x * ratio, y: y * ratio, z: z * ratio },
            { x, y, z },
            1200
          );
        });
      // Physics tuning: natural repulsion and spring connections
      try {
        const charge = Graph.d3Force('charge');
        if (charge && charge.strength) charge.strength(-190);
        const link = Graph.d3Force('link');
        if (link && link.distance) link.distance(75);
      } catch (e) {}
    }
    function recenterCamera() {
      if (Graph) {
        Graph.cameraPosition({ x: 0, y: 0, z: 280 }, { x: 0, y: 0, z: 0 }, 1200);
      }
    }
    function triggerExplosion() {
      if (!Graph) return;
      const data = Graph.graphData();
      if (!data || !data.nodes || data.nodes.length === 0) return;
      console.log('EDITH: Detonating explosion shockwave on', data.nodes.length, 'nodes');
      data.nodes.forEach(n => {
        const x = typeof n.x === 'number' ? n.x : (Math.random() - 0.5) * 20;
        const y = typeof n.y === 'number' ? n.y : (Math.random() - 0.5) * 20;
        const z = typeof n.z === 'number' ? n.z : (Math.random() - 0.5) * 20;
        const dist = Math.hypot(x, y, z) || 1;
        const blast = 200 + Math.random() * 120;
        n.vx = (x / dist) * blast;
        n.vy = (y / dist) * blast;
        n.vz = (z / dist) * blast;
      });
      try {
        const charge = Graph.d3Force('charge');
        if (charge && charge.strength) charge.strength(-850);
        const link = Graph.d3Force('link');
        if (link && link.distance) link.distance(120);
      } catch (e) {}
      Graph.d3ReheatSimulation();
      const badge = document.getElementById('hud-badge');
      if (badge) {
        badge.innerText = '■ SHOCKWAVE ACTIVE';
        badge.style.borderColor = '#ff3d00';
        badge.style.color = '#ff3d00';
      }
      setTimeout(() => {
        try {
          const charge = Graph.d3Force('charge');
          if (charge && charge.strength) charge.strength(-190);
          const link = Graph.d3Force('link');
          if (link && link.distance) link.distance(75);
        } catch (e) {}
        Graph.d3ReheatSimulation();
        if (badge) {
          badge.innerText = 'CONSTELLATION STABILIZED';
          badge.style.borderColor = '#76ff03';
          badge.style.color = '#76ff03';
        }
      }, 1500);
    }
    function minimizeHUD() {
      fetch('/api/window/minimize', { method: 'POST' }).catch(() => {});
    }
    function toggleMaximizeHUD() {
      fetch('/api/window/maximize', { method: 'POST' })
        .then(r => r.json())
        .then(data => {
          const btn = document.getElementById('btn-max');
          if (btn && data) {
            btn.innerText = data.is_maximized ? '■ RESTORE' : '■ MAX';
          }
        })
        .catch(() => {});
    }
    function closeHUD() {
      const badge = document.getElementById('hud-badge');
      if (badge) badge.innerText = 'DISMISSING CORE...';
      fetch('/api/dismiss', { method: 'POST' }).catch(() => {});
      setTimeout(() => {
        try { window.close(); } catch(e) {}
      }, 150);
    }
    async function pollGraphData() {
      try {
        const resp = await fetch('/api/graph_data');
        if (!resp.ok) return;
        const data = await resp.json();
        if (data.topic) {
          document.getElementById('hud-topic').innerText = `TOPIC // ${data.topic.toUpperCase()}`;
        }
        const nodesCount = data.nodes ? data.nodes.length : 0;
        const linksCount = data.links ? data.links.length : 0;
        document.getElementById('tel-nodes').innerText = `NODES: ${nodesCount}`;
        document.getElementById('tel-links').innerText = `LINKS: ${linksCount}`;
        // Check if data changed or transitioned from seed to full explosion
        if (data.stage !== currentStage || nodesCount !== currentData.nodes.length) {
          currentStage = data.stage;
          currentData = data;
          if (Graph) {
            Graph.graphData({ nodes: [...data.nodes], links: [...data.links] });
            if (data.stage === 'full') {
              document.getElementById('hud-badge').innerText = 'CONSTELLATION STABILIZED';
              document.getElementById('hud-badge').classList.remove('pulse');
              document.getElementById('hud-badge').style.borderColor = '#76ff03';
              document.getElementById('hud-badge').style.color = '#76ff03';
              triggerExplosion();
            } else if (data.stage === 'seed') {
              document.getElementById('hud-badge').innerText = 'MAPPING ENTITIES...';
              document.getElementById('hud-badge').classList.add('pulse');
            }
          }
        }
      } catch (e) {
        // Silent poll error catch
      }
    }
    window.addEventListener('DOMContentLoaded', () => {
      initGraph();
      recenterCamera();
      pollGraphData();
      setInterval(pollGraphData, 1200);
    });
    window.addEventListener('resize', () => {
      if (Graph) {
        const container = document.getElementById('graph-container');
        Graph.width(container.clientWidth);
        Graph.height(container.clientHeight);
      }
    });
  </script>
</body>
</html>
"""
# ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
# FLASK SERVER & CONTROLLER
# ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
def _create_flask_app():
    if not _HAS_FLASK:
        return None
    app = Flask(__name__)
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    @app.route("/")
    def index():
        return render_template_string(_HTML)
    @app.route("/three.min.js")
    def serve_three():
        three_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "three.min.js")
        if not os.path.exists(three_path):
            three_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "three.min.js")
        if os.path.exists(three_path):
            with open(three_path, "r", encoding="utf-8") as f:
                return f.read(), 200, {"Content-Type": "application/javascript"}
        return "", 404
    @app.route("/assets/<path:filename>")
    def serve_assets(filename):
        assets_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")
        return send_from_directory(assets_dir, filename)
    @app.route("/api/graph_data", methods=["GET"])
    def get_graph_data():
        return jsonify(_current_graph)
    @app.route("/api/set_graph", methods=["POST"])
    def set_graph():
        global _current_graph
        payload = _flask_req.get_json(silent=True) or {}
        _current_graph.update(payload)
        return jsonify({"status": "updated"})
    @app.route("/api/window/minimize", methods=["POST"])
    def api_minimize():
        hwnd = _get_window_hwnd()
        if hwnd:
            try:
                import ctypes
                ctypes.windll.user32.ShowWindow(hwnd, 6) # SW_MINIMIZE = 6
                return jsonify({"status": "minimized"})
            except Exception as e:
                return jsonify({"status": "error", "message": str(e)}), 500
        return jsonify({"status": "not_found"}), 200
    @app.route("/api/window/maximize", methods=["POST"])
    def api_maximize():
        hwnd = _get_window_hwnd()
        if hwnd:
            try:
                import ctypes
                user32 = ctypes.windll.user32
                is_zoomed = bool(user32.IsZoomed(hwnd))
                if is_zoomed:
                    user32.ShowWindow(hwnd, 9) # SW_RESTORE = 9
                else:
                    user32.ShowWindow(hwnd, 3) # SW_MAXIMIZE = 3
                return jsonify({"status": "toggled", "is_maximized": not is_zoomed})
            except Exception as e:
                return jsonify({"status": "error", "message": str(e)}), 500
        return jsonify({"status": "not_found"}), 200
    @app.route("/api/dismiss", methods=["POST"])
    def api_dismiss():
        res = dismiss_edith()
        return jsonify({"status": "dismissed", "detail": res})
    @app.route("/api/ping", methods=["GET"])
    def ping():
        return jsonify({"status": "online", "port": FLASK_PORT})
    return app
def _run_server():
    global _server_started
    app = _create_flask_app()
    if app:
        _server_started = True
        try:
            app.run(host="127.0.0.1", port=FLASK_PORT, debug=False, use_reloader=False)
        except Exception:
            _server_started = False
def _ensure_server():
    global _flask_thread, _server_started
    if _server_started:
        return
    _flask_thread = threading.Thread(target=_run_server, daemon=True)
    _flask_thread.start()
    deadline = time.time() + 5.0
    while time.time() < deadline:
        try:
            if _HAS_REQUESTS:
                resp = _requests.get(f"http://127.0.0.1:{FLASK_PORT}/api/ping", timeout=0.3)
                if resp.ok:
                    _server_started = True
                    break
        except Exception:
            pass
        time.sleep(0.1)
def _open_viewer():
    """Launches the transparent pywebview window in a dedicated subprocess."""
    global _viewer_process
    _ensure_server()
    viewer_py = os.path.join(os.path.dirname(os.path.abspath(__file__)), "edith_viewer.py")
    if _HAS_WEBVIEW and os.path.exists(viewer_py):
        if _viewer_process and _viewer_process.poll() is None:
            return # Viewer already running and polling
        try:
            py_exe = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
            if not os.path.exists(py_exe):
                py_exe = sys.executable
            _viewer_process = subprocess.Popen([py_exe, viewer_py, str(FLASK_PORT)])
            time.sleep(0.5)
            if _viewer_process.poll() is not None:
                import webbrowser
                webbrowser.open(f"http://127.0.0.1:{FLASK_PORT}/")
        except Exception:
            import webbrowser
            webbrowser.open(f"http://127.0.0.1:{FLASK_PORT}/")
    else:
        import webbrowser
        webbrowser.open(f"http://127.0.0.1:{FLASK_PORT}/")
# ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
# PUBLIC API — CALLED BY agent.py
# ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
def launch_edith_hud(topic: str = "Marvel Cinematic Universe", auto_open: bool = True) -> str:
    """
    ORBIT TOOL — Project EDITH (3D Visual Reasoning Engine).
    Builds an interactive, physics-based neural web floating transparently
    directly over the Windows desktop to visualize entities and relationships.
    Stage 1: Instantly renders central seed node.
    Stage 2: Asynchronously synthesizes full nodes/links and triggers explosion.
    Args:
        topic: Natural language topic/industry to map (e.g. 'Marvel Cinematic Universe',
               'AI hardware industry', 'Semiconductor supply chain', 'Quantum computing').
        auto_open: If True, spawns/refreshes the transparent 3D window.
    Returns:
        Spoken confirmation string for ORBIT.
    """
    global _current_graph
    _ensure_server()
    t_clean = topic.strip().title()
    # Step 1: Immediate Seed Stage (Central Pulsing Entity)
    seed_node = {
        "id": "core_root",
        "name": t_clean,
        "group": "Core Root Entity",
        "val": 35,
        "color": "#00f0ff",
        "desc": f"Central thought-process entity for {t_clean}. Synthesizing neural web..."
    }
    _current_graph = {
        "topic": t_clean,
        "stage": "seed",
        "status": "MAPPING ENTITIES",
        "nodes": [seed_node],
        "links": []
    }
    # Step 2: Open transparent window
    if auto_open:
        _open_viewer()
    # Step 3: Background explosion pipeline
    def _async_synthesize():
        time.sleep(0.8) # Let seed node appear first
        full_data = synthesize_neural_graph(topic)
        _current_graph.update({
            "topic": full_data.get("topic", t_clean),
            "stage": "full",
            "status": "STABILIZED",
            "nodes": full_data.get("nodes", [seed_node]),
            "links": full_data.get("links", [])
        })
    threading.Thread(target=_async_synthesize, daemon=True).start()
    return f"SUCCESS: Project EDITH initialized for {t_clean}. Synthesizing neural web, sir. Mapping entities now."
def dismiss_edith() -> str:
    """
    ORBIT TOOL — Dismiss Project EDITH Neural Web.
    Closes the transparent 3D force graph window.
    """
    global _viewer_process, _current_graph
    _current_graph = {
        "topic": "Neural Reasoning",
        "stage": "idle",
        "status": "DISMISSED",
        "nodes": [],
        "links": []
    }
    # Signal window directly via Win32 WM_CLOSE
    hwnd = _get_window_hwnd()
    if hwnd:
        try:
            import ctypes
            ctypes.windll.user32.PostMessageW(hwnd, 0x0010, 0, 0) # WM_CLOSE
        except Exception:
            pass
    if _viewer_process is not None:
        try:
            pid = _viewer_process.pid
            if sys.platform == "win32":
                subprocess.run(
                    ["taskkill", "/F", "/T", "/PID", str(pid)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            _viewer_process.terminate()
            _viewer_process.kill()
        except Exception:
            pass
        _viewer_process = None
        return "SUCCESS: Project EDITH neural web dismissed, sir."
    return "SUCCESS: Project EDITH window closed."
if __name__ == "__main__":
    query_arg = " ".join(sys.argv[1:]) if len(sys.argv) > 1 else "Marvel Cinematic Universe"
    res = launch_edith_hud(query_arg, auto_open=True)
    print(res)
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pass
