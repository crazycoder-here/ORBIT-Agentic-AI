import os
import sys
import json
import time
import threading
import subprocess
import logging
from typing import Optional
# ■■ Optional imports ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
try:
    import requests as _requests
    _HAS_REQUESTS = True
except ImportError:
    _HAS_REQUESTS = False
_HAS_WEBVIEW = False
try:
    from flask import Flask, jsonify, render_template_string, request as _flask_req
    _HAS_FLASK = True
except ImportError:
    _HAS_FLASK = False
# ■■ Constants ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
FLASK_PORT = 9393 # Unique port — no conflict with orbital (9191) or globe (9292)
_flask_thread: Optional[threading.Thread] = None
_server_started = False
_current_schematic: dict = {}
_viewer_process: Optional[subprocess.Popen] = None
# ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
# SEMANTIC QUERY RESOLVER
# Maps natural language queries to blueprint configurations.
# ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
_SCHEMATICS: dict = {
    # ■■ Aerospace ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
    "airplane engine": {
        "id": "turbofan",
        "label": "CFM LEAP-1B Turbofan Engine",
        "type": "aerospace",
        "color_primary": "#00e5ff",
        "color_secondary": "#0051ff",
        "color_accent": "#ff6d00",
        "specs": [
            "Bypass Ratio: 11:1",
            "Thrust: 120 kN",
            "Core Temp: 1,650 °C",
            "Fan Diameter: 1.76 m",
            "N1 Speed: 3,800 RPM",
            "Compression Ratio: 40:1",
        ],
        "description": "High-bypass turbofan with composite fan blades, advanced combustor, and full-authority digital engine control.",
        "voice_intro": "Rendering CFM LEAP-1B turbofan engine schematic, sir. Displaying high-pressure turbine stages and bypass duct architecture.",
    },
    "turbofan": {
        "id": "turbofan",
        "label": "CFM LEAP-1B Turbofan Engine",
        "type": "aerospace",
        "color_primary": "#00e5ff",
        "color_secondary": "#0051ff",
        "color_accent": "#ff6d00",
        "specs": ["Bypass Ratio: 11:1", "Thrust: 120 kN", "Core Temp: 1,650 °C", "Fan Diameter: 1.76 m"],
        "description": "High-bypass turbofan engine used in Boeing 737 MAX and Airbus A320neo aircraft.",
        "voice_intro": "Turbofan engine blueprint online, sir.",
    },
    "rocket": {
        "id": "rocket",
        "label": "Multi-Stage Orbital Launch Vehicle",
        "type": "aerospace",
        "color_primary": "#00e5ff",
        "color_secondary": "#ffffff",
        "color_accent": "#ff1744",
        "specs": [
            "Stage 1 Engines: 9 × Merlin 1D",
            "Thrust (Sea Level): 7,607 kN",
            "Payload to LEO: 22,800 kg",
            "Height: 70 m",
            "Diameter: 3.66 m",
            "Fuel: RP-1 / Liquid Oxygen",
        ],
        "description": "Two-stage orbital rocket with reusable first stage booster and deployable payload fairing.",
        "voice_intro": "Multi-stage orbital launch vehicle schematic initialized, sir. Displaying stage separationsystems and engine cluster.",
    },
    "drone": {
        "id": "drone",
        "label": "Advanced Reconnaissance Quadcopter",
        "type": "aerospace",
        "color_primary": "#00e5ff",
        "color_secondary": "#76ff03",
        "color_accent": "#ffd600",
        "specs": [
            "Motors: 4× Brushless 2306 2400KV",
            "Max Speed: 140 km/h",
            "Flight Time: 35 min",
            "Max Range: 12 km",
            "Camera: 4K / 60fps Gimbal",
            "Payload Capacity: 500 g",
        ],
        "description": "X-frame carbon fiber reconnaissance quadcopter with active thermal imaging and autonomousnavigation.",
        "voice_intro": "Quadcopter reconnaissance drone schematic online, sir.",
    },
    # ■■ Energy & Power ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
    "arc reactor": {
        "id": "arc_reactor",
        "label": "Mark II Arc Reactor — Palladium Core",
        "type": "energy",
        "color_primary": "#00e5ff",
        "color_secondary": "#e040fb",
        "color_accent": "#ffffff",
        "specs": [
            "Output: 3 GJ/sec",
            "Core Element: Palladium (Mk.II)",
            "Coil Count: 12 Electromagnetic",
            "Plasma Temp: 8,100 K",
            "Diameter: 12.7 cm",
            "Power Density: 8.1 TW/kg",
        ],
        "description": "Miniaturized arc reactor based on Howard Stark's original toroidal field generator. Palladium-core with 12 copper electromagnetic induction coils.",
        "voice_intro": "Mark II Arc Reactor schematic deployed, sir. Palladium core nominal. Electromagnetic coilarray ready for inspection.",
    },
    "arc reactor mark ii": {
        "id": "arc_reactor",
        "label": "Mark II Arc Reactor — Palladium Core",
        "type": "energy",
        "color_primary": "#00e5ff",
        "color_secondary": "#e040fb",
        "color_accent": "#ffffff",
        "specs": ["Output: 3 GJ/sec", "Core Element: Palladium (Mk.II)", "Coil Count: 12"],
        "description": "Miniaturized arc reactor — Mark II edition.",
        "voice_intro": "Mark II Arc Reactor schematic online, sir.",
    },
    # ■■ Automotive ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
    "v8 engine": {
        "id": "v8_engine",
        "label": "Naturally Aspirated V8 — 5.0L Coyote",
        "type": "automotive",
        "color_primary": "#00e5ff",
        "color_secondary": "#ff6d00",
        "color_accent": "#ffd600",
        "specs": [
            "Displacement: 5.0 L",
            "Power: 460 hp @ 7,250 RPM",
            "Torque: 529 Nm",
            "Cylinders: 8 (V configuration)",
            "Bore × Stroke: 93 × 92.7 mm",
            "Compression: 12:1",
        ],
        "description": "Gen-3 Coyote V8 with Ti-VCT dual variable cam timing, plasma transfer wire-spray cylinderbores, and forged steel crankshaft.",
        "voice_intro": "Five-point-zero Coyote V8 engine schematic online, sir. Displaying crankshaft, connectingrod, and piston assembly.",
    },
    "engine": {
        "id": "v8_engine",
        "label": "Naturally Aspirated V8 — 5.0L Coyote",
        "type": "automotive",
        "color_primary": "#00e5ff",
        "color_secondary": "#ff6d00",
        "color_accent": "#ffd600",
        "specs": ["Displacement: 5.0 L", "Power: 460 hp @ 7,250 RPM", "Cylinders: 8"],
        "description": "Gen-3 Coyote V8 engine.",
        "voice_intro": "V8 engine schematic online, sir.",
    },
    # ■■ Computing ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
    "quantum cpu": {
        "id": "quantum_cpu",
        "label": "72-Qubit Superconducting Quantum Processor",
        "type": "computing",
        "color_primary": "#00e5ff",
        "color_secondary": "#7c4dff",
        "color_accent": "#64ffda",
        "specs": [
            "Qubits: 72 (Sycamore architecture)",
            "Gate Fidelity: 99.87%",
            "Operating Temp: 15 mK",
            "Coherence Time: 300 μs",
            "Gate Speed: 12 ns (single-qubit)",
            "Connectivity: Heavy-hex lattice",
        ],
        "description": "Superconducting transmon qubit processor operating at millikelvin temperatures inside a dilution refrigerator. Gold wire-bonded to cryogenic control electronics.",
        "voice_intro": "Seventy-two qubit quantum processor schematic initialized, sir. Operating at fifteen millikelvin. Displaying cryo-coil architecture and qubit lattice.",
    },
    "processor": {
        "id": "quantum_cpu",
        "label": "72-Qubit Superconducting Quantum Processor",
        "type": "computing",
        "color_primary": "#00e5ff",
        "color_secondary": "#7c4dff",
        "color_accent": "#64ffda",
        "specs": ["Qubits: 72", "Operating Temp: 15 mK", "Gate Fidelity: 99.87%"],
        "description": "Superconducting quantum processor.",
        "voice_intro": "Quantum processor schematic online, sir.",
    },
    # ■■ Biology & Medical ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
    "heart": {
        "id": "cybernetic_heart",
        "label": "Gen-IV Synthetic Cybernetic Heart",
        "type": "biomedical",
        "color_primary": "#00e5ff",
        "color_secondary": "#ff1744",
        "color_accent": "#f50057",
        "specs": [
            "Output: 5.6 L/min (cardiac index)",
            "Valve Material: Titanium alloy leaflets",
            "Power Source: Piezoelectric + Bio-galvanic",
            "Lifespan: 50+ years",
            "Size: 12 × 9 × 6 cm",
            "Weight: 280 g",
        ],
        "description": "Fourth-generation fully synthetic cardiac replacement with dual artificial ventricles, synthetic aorta branch, and autonomous bio-electric power harvesting.",
        "voice_intro": "Synthetic cybernetic heart schematic online, sir. Displaying dual ventricle architecture andbio-galvanic power cell.",
    },
    "cybernetic heart": {
        "id": "cybernetic_heart",
        "label": "Gen-IV Synthetic Cybernetic Heart",
        "type": "biomedical",
        "color_primary": "#00e5ff",
        "color_secondary": "#ff1744",
        "color_accent": "#f50057",
        "specs": ["Output: 5.6 L/min", "Valve Material: Titanium alloy", "Lifespan: 50+ years"],
        "description": "Fully synthetic cybernetic cardiac replacement.",
        "voice_intro": "Cybernetic heart schematic online, sir.",
    },
    # ■■ Iron Man suit ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
    "iron man helmet": {
        "id": "iron_man_helmet",
        "label": "Iron Man Mark LXXXV — Helmet Assembly",
        "type": "exosuit",
        "color_primary": "#ff1744",
        "color_secondary": "#ffd600",
        "color_accent": "#00e5ff",
        "specs": [
            "Shell: Nanoparticle titanium-gold alloy",
            "Visor: AR HUD, 360° awareness",
            "AI Core: F.R.I.D.A.Y. kernel",
            "Communication: Encrypted tri-band",
            "Sensor Suite: Thermal / EM / LiDAR",
            "Impact Rating: Mach 2.5 ballistic",
        ],
        "description": "Mark LXXXV helmet with retractable faceplate nanocomposite, integrated F.R.I.D.A.Y. AI visor, and autonomous threat-assessment sensor suite.",
        "voice_intro": "Iron Man Mark Eighty-Five helmet schematic online, sir. Faceplate assembly and visor arrayready for inspection.",
    },
    "satellite": {
        "id": "satellite",
        "label": "Low Earth Orbit Communication Satellite",
        "type": "aerospace",
        "color_primary": "#00e5ff",
        "color_secondary": "#b0bec5",
        "color_accent": "#ffd600",
        "specs": [
            "Orbit Altitude: 550 km LEO",
            "Solar Panels: 4 deployable (8 kW)",
            "Comms: Ku-band phased array",
            "Thruster: Hall-effect ion propulsion",
            "Mass: 260 kg",
            "Lifespan: 7 years",
        ],
        "description": "Flat-panel LEO communication satellite with four deployable solar arrays, electronically steered antenna, and redundant attitude-control thrusters.",
        "voice_intro": "Low Earth Orbit communication satellite schematic online, sir. Displaying solar panel deployment and phased array antenna.",
    },
}
# Aliases & partial match lookup
_ALIASES = {
    "plane engine": "airplane engine",
    "jet engine": "airplane engine",
    "turbine": "airplane engine",
    "jet": "airplane engine",
    "aircraft engine": "airplane engine",
    "arc": "arc reactor",
    "reactor": "arc reactor",
    "iron man reactor": "arc reactor",
    "quadcopter": "drone",
    "quad": "drone",
    "uav": "drone",
    "v8": "v8 engine",
    "car engine": "v8 engine",
    "quantum": "quantum cpu",
    "cpu": "quantum cpu",
    "chip": "quantum cpu",
    "quantum computer": "quantum cpu",
    "cybernetic": "cybernetic heart",
    "iron man": "iron man helmet",
    "mark 85": "iron man helmet",
    "helmet": "iron man helmet",
    "suit": "iron man helmet",
    "space satellite": "satellite",
    "comsat": "satellite",
}
def resolve_schematic(query: str) -> dict:
    """
    Maps a natural language query to a blueprint configuration dict.
    Falls back to 'turbofan' (airplane engine) if nothing matches.
    """
    q = query.lower().strip()
    # Direct match
    if q in _SCHEMATICS:
        return _SCHEMATICS[q]
    # Alias lookup
    if q in _ALIASES:
        return _SCHEMATICS[_ALIASES[q]]
    # Partial match — check if query contains any schematic key
    for key in _SCHEMATICS:
        if key in q or q in key:
            return _SCHEMATICS[key]
    # Partial alias match
    for alias, target in _ALIASES.items():
        if alias in q:
            return _SCHEMATICS[target]
    # Token overlap match
    q_tokens = set(q.split())
    best_match = None
    best_score = 0
    for key in _SCHEMATICS:
        k_tokens = set(key.split())
        overlap = len(q_tokens & k_tokens)
        if overlap > best_score:
            best_score = overlap
            best_match = key
    if best_match and best_score > 0:
        return _SCHEMATICS[best_match]
    # Universal 3D CAD Generator (Gemini AI + Procedural Fallback)
    try:
        from schematic_generator import resolve_any_schematic
        return resolve_any_schematic(query)
    except Exception as exc:
        logging.error(f"Generative schematic error: {exc}")
        return _SCHEMATICS["airplane engine"]
# ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
# THE THREE.JS HOLOGRAPHIC HUD TEMPLATE
# ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>ORBIT :: PROJECT SCHEMATIC</title>
<style>
  * { margin: 0; padding: 0; box-sizing: border-box; }
  body {
    background: #000608 !important;
    overflow: hidden;
    font-family: 'Courier New', monospace;
    -webkit-app-region: no-drag;
    user-select: none;
  }
  #canvas-container {
    position: fixed;
    inset: 0;
    background: transparent;
  }
  canvas { display: block; background: transparent !important; }
  /* ■■ Drag Handle (top strip) ■■ */
  #drag-bar {
    position: fixed;
    top: 0; left: 0; right: 0;
    height: 36px;
    -webkit-app-region: drag;
    background: linear-gradient(
      90deg,
      rgba(0,229,255,0.06) 0%,
      rgba(0,81,255,0.10) 50%,
      rgba(0,229,255,0.06) 100%
    );
    border-bottom: 1px solid rgba(0,229,255,0.25);
    display: flex;
    align-items: center;
    padding: 0 16px;
    gap: 12px;
    z-index: 9999;
  }
  .drag-dots {
    display: flex; gap: 5px;
  }
  .drag-dot {
    width: 8px; height: 8px; border-radius: 50%;
    background: rgba(0,229,255,0.5);
    box-shadow: 0 0 6px rgba(0,229,255,0.8);
  }
  #title-bar-label {
    flex: 1;
    font-size: 10px;
    letter-spacing: 3px;
    color: rgba(0,229,255,0.8);
    text-transform: uppercase;
  }
  /* ■■ Close Button ■■ */
  #btn-close {
    -webkit-app-region: no-drag;
    width: 20px; height: 20px;
    border: 1px solid rgba(255,50,50,0.5);
    background: rgba(255,50,50,0.08);
    color: rgba(255,80,80,0.9);
    font-size: 12px;
    cursor: pointer;
    display: flex; align-items: center; justify-content: center;
    border-radius: 3px;
    transition: all 0.2s;
  }
  #btn-close:hover { background: rgba(255,50,50,0.3); color: #fff; }
  /* ■■ Control Buttons ■■ */
  #controls {
    position: fixed;
    bottom: 20px; left: 50%;
    transform: translateX(-50%);
    display: flex;
    gap: 10px;
    z-index: 9999;
    -webkit-app-region: no-drag;
  }
  .ctrl-btn {
    padding: 6px 16px;
    font-family: 'Courier New', monospace;
    font-size: 10px;
    letter-spacing: 2px;
    border: 1px solid rgba(0,229,255,0.4);
    background: rgba(0,20,40,0.55);
    color: rgba(0,229,255,0.85);
    cursor: pointer;
    border-radius: 3px;
    transition: all 0.2s;
    text-transform: uppercase;
    backdrop-filter: blur(4px);
  }
  .ctrl-btn:hover {
    background: rgba(0,229,255,0.12);
    border-color: rgba(0,229,255,0.9);
    color: #fff;
    box-shadow: 0 0 12px rgba(0,229,255,0.4);
  }
  .ctrl-btn.active {
    background: rgba(0,229,255,0.2);
    color: #fff;
    box-shadow: 0 0 16px rgba(0,229,255,0.6);
  }
  /* ■■ Tech Specs Panel (Right HUD) ■■ */
  #specs-panel {
    position: fixed;
    right: 20px;
    top: 50%;
    transform: translateY(-50%);
    width: 220px;
    background: rgba(0, 8, 20, 0.55);
    border: 1px solid rgba(0,229,255,0.22);
    border-left: 3px solid rgba(0,229,255,0.6);
    padding: 14px 12px;
    z-index: 9998;
    backdrop-filter: blur(6px);
    -webkit-app-region: no-drag;
  }
  .spec-title {
    font-size: 9px;
    letter-spacing: 3px;
    color: rgba(0,229,255,0.5);
    text-transform: uppercase;
    margin-bottom: 10px;
    border-bottom: 1px solid rgba(0,229,255,0.15);
    padding-bottom: 6px;
  }
  .spec-label { font-size: 10px; color: rgba(0,229,255,0.9); margin-bottom: 6px; }
  .spec-label span { color: rgba(255,255,255,0.65); }
  .spec-name {
    font-size: 11px;
    color: rgba(0,229,255,1);
    font-weight: bold;
    letter-spacing: 1px;
    margin-bottom: 12px;
    line-height: 1.4;
  }
  /* ■■ Status Bar (bottom left) ■■ */
  #status-bar {
    position: fixed;
    bottom: 56px;
    left: 20px;
    font-size: 9px;
    letter-spacing: 2px;
    color: rgba(0,229,255,0.45);
    text-transform: uppercase;
    z-index: 9998;
    -webkit-app-region: no-drag;
  }
  #status-dot {
    display: inline-block;
    width: 6px; height: 6px;
    border-radius: 50%;
    background: #00e5ff;
    box-shadow: 0 0 8px #00e5ff;
    margin-right: 6px;
    animation: pulse-dot 1.5s infinite;
  }
  @keyframes pulse-dot {
    0%,100% { opacity: 1; } 50% { opacity: 0.2; }
  }
  /* ■■ Corner brackets (sci-fi HUD corners) ■■ */
  .hud-corner {
    position: fixed;
    width: 30px; height: 30px;
    border-color: rgba(0,229,255,0.35);
    border-style: solid;
    z-index: 9000;
  }
  #c-tl { top:40px; left:0; border-width: 2px 0 0 2px; }
  #c-tr { top:40px; right:0; border-width: 2px 2px 0 0; }
  #c-bl { bottom:0; left:0; border-width: 0 0 2px 2px; }
  #c-br { bottom:0; right:0; border-width: 0 2px 2px 0; }
  /* ■■ Loading Overlay ■■ */
  #loader {
    position: fixed; inset: 0;
    background: rgba(0,5,15,0.7);
    display: flex; flex-direction: column;
    align-items: center; justify-content: center;
    z-index: 9999;
    transition: opacity 0.5s;
  }
  #loader.gone { opacity: 0; pointer-events: none; }
  .loader-ring {
    width: 60px; height: 60px;
    border: 2px solid rgba(0,229,255,0.15);
    border-top-color: #00e5ff;
    border-radius: 50%;
    animation: spin 0.8s linear infinite;
    margin-bottom: 20px;
    box-shadow: 0 0 20px rgba(0,229,255,0.4);
  }
  @keyframes spin { to { transform: rotate(360deg); } }
  .loader-text {
    font-size: 10px;
    letter-spacing: 4px;
    color: rgba(0,229,255,0.7);
    text-transform: uppercase;
    animation: flicker 2s infinite;
  }
  @keyframes flicker {
    0%,100% { opacity: 1; } 40% { opacity: 0.5; } 60% { opacity: 0.9; }
  }
</style>
</head>
<body>
<!-- HUD Frame Elements -->
<div class="hud-corner" id="c-tl"></div>
<div class="hud-corner" id="c-tr"></div>
<div class="hud-corner" id="c-bl"></div>
<div class="hud-corner" id="c-br"></div>
<!-- Drag Bar -->
<div id="drag-bar">
  <div class="drag-dots">
    <div class="drag-dot"></div>
    <div class="drag-dot"></div>
    <div class="drag-dot"></div>
  </div>
  <div id="title-bar-label">ORBIT :: PROJECT SCHEMATIC ■ HOLOGRAPHIC BLUEPRINT SYSTEM</div>
  <button id="btn-close" onclick="window.close ? window.close() : document.body.remove()">✕</button>
</div>
<!-- Three.js WebGL Canvas -->
<div id="canvas-container"></div>
<!-- Tech Specs Panel -->
<div id="specs-panel">
  <div class="spec-title">■ TECHNICAL SPECIFICATIONS</div>
  <div class="spec-name" id="spec-name">Initializing...</div>
  <div id="spec-lines"></div>
</div>
<!-- Status Bar -->
<div id="status-bar">
  <span id="status-dot"></span>
  <span id="status-text">HOLOGRAPHIC MATRIX: ONLINE</span>
</div>
<!-- Controls -->
<div id="controls">
  <button class="ctrl-btn" id="btn-explode" onclick="toggleExplode()">■ EXPLODE</button>
  <button class="ctrl-btn" id="btn-spin" onclick="toggleSpin()">■ SPIN</button>
  <button class="ctrl-btn" id="btn-xray" onclick="toggleXray()">■ X-RAY</button>
  <button class="ctrl-btn" onclick="resetCamera()">■ RESET</button>
</div>
<!-- Loader -->
<div id="loader">
  <div class="loader-ring"></div>
  <div class="loader-text">Initializing holographic matrix...</div>
</div>
<!-- Three.js r128 & OrbitControls — served locally by Flask (no internet required) -->
<script src="/three.js"></script>
<script src="/OrbitControls.js"></script>
<script>
// ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
// THREE.JS HOLOGRAPHIC BLUEPRINT ENGINE
// ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
const W = window.innerWidth;
const H = window.innerHeight;
// ■■ Renderer (dark space background) ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
const renderer = new THREE.WebGLRenderer({
  antialias: true,
  alpha: false,
});
renderer.setSize(W, H - 36);
renderer.setPixelRatio(window.devicePixelRatio);
renderer.setClearColor(0x000608, 1); // Deep dark space background
document.getElementById('canvas-container').appendChild(renderer.domElement);
renderer.domElement.style.marginTop = '36px';
// ■■ Scene ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
const scene = new THREE.Scene();
scene.background = null;
// ■■ Camera ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
const camera = new THREE.PerspectiveCamera(55, W / (H - 36), 0.1, 1000);
camera.position.set(0, 1.8, 5.2);
// ■■ OrbitControls (Full 360-Degree Camera Rotation & Zoom) ■■■■■■■■■■■■■■■■■■■
const controls = new THREE.OrbitControls(camera, renderer.domElement);
controls.enableDamping = true;
controls.dampingFactor = 0.05;
controls.screenSpacePanning = true;
controls.minDistance = 0.8;
controls.maxDistance = 25.0;
controls.autoRotate = true;
controls.autoRotateSpeed = 1.2;
function resetCamera() {
  camera.position.set(0, 1.8, 5.2);
  controls.target.set(0, 0, 0);
  controls.update();
}
function updateCamera() {
  controls.update();
}
// ■■ Lights ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
const ambientLight = new THREE.AmbientLight(0x001a2e, 0.6);
scene.add(ambientLight);
const hemiLight = new THREE.HemisphereLight(0x00e5ff, 0x0051ff, 0.5);
scene.add(hemiLight);
const pointLight1 = new THREE.PointLight(0x00e5ff, 2.2, 50);
pointLight1.position.set(4, 4, 4);
scene.add(pointLight1);
const pointLight2 = new THREE.PointLight(0x0051ff, 1.8, 50);
pointLight2.position.set(-4, -2, 3);
scene.add(pointLight2);
// ■■ Hologram material factory ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
let primaryColor = 0x00e5ff;
let secondaryColor = 0x0051ff;
let accentColor = 0xff6d00;
function holoMat(color, opacity = 0.85, wireframe = false) {
  return new THREE.MeshBasicMaterial({
    color, wireframe,
    transparent: true,
    opacity,
    depthWrite: false,
    blending: THREE.AdditiveBlending,
  });
}
function lineMat(color, opacity = 0.9) {
  return new THREE.LineBasicMaterial({
    color, transparent: true, opacity,
    blending: THREE.AdditiveBlending,
    depthWrite: false,
  });
}
// ■■ State Flags ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
let exploded = false;
let spinning = true;
let xrayMode = false;
let explodeT = 0;
// ■■ Model Parts registry (for explode / xray) ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
let modelParts = []; // { mesh, originPos, explodeDir }
let modelGroup = new THREE.Group();
scene.add(modelGroup);
// ■■ Particle System ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
function createParticles() {
  const count = 120;
  const geo = new THREE.BufferGeometry();
  const pos = new Float32Array(count * 3);
  for (let i = 0; i < count * 3; i++) {
    pos[i] = (Math.random() - 0.5) * 10;
  }
  geo.setAttribute('position', new THREE.BufferAttribute(pos, 3));
  const mat = new THREE.PointsMaterial({
    color: primaryColor,
    size: 0.04,
    transparent: true,
    opacity: 0.55,
    blending: THREE.AdditiveBlending,
    depthWrite: false,
  });
  return new THREE.Points(geo, mat);
}
let particles = createParticles();
scene.add(particles);
// ■■ Helper: wireframe edges from geometry ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
function addEdges(mesh, color, opacity = 0.7) {
  const edges = new THREE.EdgesGeometry(mesh.geometry);
  const line = new THREE.LineSegments(edges, lineMat(color, opacity));
  line.position.copy(mesh.position);
  line.rotation.copy(mesh.rotation);
  line.scale.copy(mesh.scale);
  return line;
}
// ■■ Helper: register part for animation ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
function registerPart(mesh, explodeDir) {
  const origin = mesh.position.clone();
  modelParts.push({ mesh, originPos: origin, explodeDir: explodeDir.normalize() });
  modelGroup.add(mesh);
}
// ■■ HUD ring (holographic ring around model) ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
function createHUDRing(radius, y, color, opacity = 0.4) {
  const segs = 128;
  const pts = [];
  for (let i = 0; i <= segs; i++) {
    const a = (i / segs) * Math.PI * 2;
    pts.push(new THREE.Vector3(radius * Math.cos(a), y, radius * Math.sin(a)));
  }
  const geo = new THREE.BufferGeometry().setFromPoints(pts);
  const line = new THREE.Line(geo, lineMat(color, opacity));
  scene.add(line);
  return line;
}
// Outer scanning rings
const ring1 = createHUDRing(2.8, -1.2, primaryColor, 0.25);
const ring2 = createHUDRing(3.4, -1.2, secondaryColor, 0.15);
// ■■ Ground grid ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
(function buildGrid() {
  const size = 6, step = 0.5;
  const geo = new THREE.BufferGeometry();
  const verts = [];
  for (let x = -size; x <= size; x += step) {
    verts.push(x, -1.2, -size, x, -1.2, size);
  }
  for (let z = -size; z <= size; z += step) {
    verts.push(-size, -1.2, z, size, -1.2, z);
  }
  geo.setAttribute('position', new THREE.BufferAttribute(new Float32Array(verts), 3));
  scene.add(new THREE.LineSegments(geo, lineMat(primaryColor, 0.08)));
})();
// ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
// PROCEDURAL BLUEPRINT BUILDERS
// ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
function clearModel() {
  // Remove all existing model parts
  modelParts.forEach(p => { modelGroup.remove(p.mesh); p.mesh.geometry.dispose(); });
  modelParts = [];
  // Clear any remaining children in modelGroup
  while (modelGroup.children.length > 0) {
    const c = modelGroup.children[0];
    modelGroup.remove(c);
    if (c.geometry) c.geometry.dispose();
  }
}
// ■■ TURBOFAN ENGINE ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
function buildTurbofan() {
  // Intake cowl
  const cowlGeo = new THREE.CylinderGeometry(0.85, 0.6, 0.4, 32, 1, true);
  const cowl = new THREE.Mesh(cowlGeo, holoMat(primaryColor, 0.18, false));
  cowl.position.set(0, 0, 0.9);
  cowl.rotation.x = Math.PI / 2;
  const cowlEdge = addEdges(cowl, primaryColor, 0.8);
  registerPart(cowlEdge, new THREE.Vector3(0, 0, 1));
  // Fan disk
  const fanGeo = new THREE.CylinderGeometry(0.8, 0.8, 0.08, 32);
  const fan = new THREE.Mesh(fanGeo, holoMat(primaryColor, 0.12));
  fan.position.set(0, 0, 1.1);
  fan.rotation.x = Math.PI / 2;
  const fanEdge = addEdges(fan, primaryColor, 0.9);
  registerPart(fanEdge, new THREE.Vector3(0, 0, 0.8));
  // Fan blades (16 blades)
  for (let i = 0; i < 16; i++) {
    const a = (i / 16) * Math.PI * 2;
    const bladeGeo = new THREE.BoxGeometry(0.07, 0.55, 0.05);
    const blade = new THREE.Mesh(bladeGeo, holoMat(primaryColor, 0.55));
    blade.position.set(
      Math.cos(a) * 0.35, Math.sin(a) * 0.35, 1.1
    );
    blade.rotation.z = a + Math.PI / 4;
    blade.rotation.x = Math.PI / 2;
    const bladeEdge = addEdges(blade, primaryColor, 0.85);
    registerPart(bladeEdge, new THREE.Vector3(Math.cos(a), Math.sin(a), 0.3));
  }
  // Core tube (bypass duct)
  const ducts = [0.88, 0.70, 0.52];
  ducts.forEach((r, i) => {
    const dGeo = new THREE.CylinderGeometry(r, r, 2.2 + i * 0.1, 32, 1, true);
    const duct = new THREE.Mesh(dGeo, holoMat(i === 0 ? primaryColor : secondaryColor, 0.10));
    duct.position.set(0, 0, 0);
    duct.rotation.x = Math.PI / 2;
    const dEdge = addEdges(duct, i === 0 ? primaryColor : secondaryColor, 0.5 - i * 0.1);
    registerPart(dEdge, new THREE.Vector3(0, 0, 0));
  });
  // High-pressure turbine stages (3 discs)
  [-0.4, 0, 0.4].forEach((z, idx) => {
    const tGeo = new THREE.CylinderGeometry(0.42, 0.42, 0.12, 32);
    const turb = new THREE.Mesh(tGeo, holoMat(accentColor, 0.22));
    turb.position.set(0, 0, z);
    turb.rotation.x = Math.PI / 2;
    const tEdge = addEdges(turb, accentColor, 0.85);
    registerPart(tEdge, new THREE.Vector3(0, idx * 0.2, -idx * 0.3));
  });
  // Central shaft
  const shaftGeo = new THREE.CylinderGeometry(0.10, 0.10, 2.6, 16);
  const shaft = new THREE.Mesh(shaftGeo, holoMat(secondaryColor, 0.45));
  shaft.rotation.x = Math.PI / 2;
  const shaftEdge = addEdges(shaft, secondaryColor, 0.9);
  registerPart(shaftEdge, new THREE.Vector3(0, 0, 0));
  // Exhaust cone
  const exGeo = new THREE.ConeGeometry(0.5, 0.6, 32);
  const ex = new THREE.Mesh(exGeo, holoMat(accentColor, 0.22));
  ex.position.set(0, 0, -1.4);
  ex.rotation.x = -Math.PI / 2;
  const exEdge = addEdges(ex, accentColor, 0.8);
  registerPart(exEdge, new THREE.Vector3(0, 0, -1));
}
// ■■ ARC REACTOR ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
function buildArcReactor() {
  // Outer ring
  const outerGeo = new THREE.TorusGeometry(0.9, 0.06, 16, 64);
  const outer = new THREE.Mesh(outerGeo, holoMat(primaryColor, 0.9));
  const outerEdge = addEdges(outer, primaryColor, 0.9);
  registerPart(outerEdge, new THREE.Vector3(0, 0, 1));
  // Inner ring
  const innerGeo = new THREE.TorusGeometry(0.55, 0.04, 16, 48);
  const inner = new THREE.Mesh(innerGeo, holoMat(secondaryColor, 0.85));
  const innerEdge = addEdges(inner, secondaryColor, 0.9);
  registerPart(innerEdge, new THREE.Vector3(0, 0, -0.8));
  // 12 Electromagnetic coils
  for (let i = 0; i < 12; i++) {
    const a = (i / 12) * Math.PI * 2;
    const coilGeo = new THREE.TorusGeometry(0.07, 0.025, 8, 16);
    const coil = new THREE.Mesh(coilGeo, holoMat(accentColor, 0.8));
    coil.position.set(Math.cos(a) * 0.72, Math.sin(a) * 0.72, 0);
    coil.rotation.z = a;
    const coilEdge = addEdges(coil, accentColor, 0.9);
    registerPart(coilEdge, new THREE.Vector3(Math.cos(a), Math.sin(a), 0.5));
  }
  // Connecting spokes (6 spokes)
  for (let i = 0; i < 6; i++) {
    const a = (i / 6) * Math.PI * 2;
    const pts = [
      new THREE.Vector3(0.12 * Math.cos(a), 0.12 * Math.sin(a), 0),
      new THREE.Vector3(0.88 * Math.cos(a), 0.88 * Math.sin(a), 0),
    ];
    const spokeGeo = new THREE.BufferGeometry().setFromPoints(pts);
    const spoke = new THREE.Line(spokeGeo, lineMat(primaryColor, 0.5));
    registerPart(spoke, new THREE.Vector3(Math.cos(a) * 0.3, Math.sin(a) * 0.3, 0));
  }
  // Palladium core
  const coreGeo = new THREE.SphereGeometry(0.15, 32, 32);
  const core = new THREE.Mesh(coreGeo, holoMat(0xffffff, 0.9));
  const coreEdge = addEdges(core, 0xffffff, 1.0);
  registerPart(coreEdge, new THREE.Vector3(0, 0, 0));
  // Housing disc
  const houseGeo = new THREE.CylinderGeometry(1.0, 1.0, 0.16, 32, 1, true);
  const house = new THREE.Mesh(houseGeo, holoMat(secondaryColor, 0.10));
  house.rotation.x = Math.PI / 2;
  const houseEdge = addEdges(house, secondaryColor, 0.3);
  registerPart(houseEdge, new THREE.Vector3(0, 0, -0.5));
}
// ■■ DRONE / QUADCOPTER ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
function buildDrone() {
  // X-frame arms (2 crossing rods)
  [1, -1].forEach(sign => {
    const pts = [
      new THREE.Vector3(-1.2, 0, sign * 1.2),
      new THREE.Vector3( 1.2, 0, sign * -1.2),
    ];
    const armGeo = new THREE.BufferGeometry().setFromPoints(pts);
    const arm = new THREE.Line(armGeo, lineMat(primaryColor, 0.85));
    registerPart(arm, new THREE.Vector3(0, 0.3, 0));
  });
  // Center avionics bay
  const bayGeo = new THREE.BoxGeometry(0.5, 0.12, 0.5);
  const bay = new THREE.Mesh(bayGeo, holoMat(primaryColor, 0.22));
  const bayEdge = addEdges(bay, primaryColor, 0.9);
  registerPart(bayEdge, new THREE.Vector3(0, 0.5, 0));
  // 4 Motor pods + spinning props
  const motorPositions = [
    new THREE.Vector3( 1.2, 0, 1.2),
    new THREE.Vector3(-1.2, 0, 1.2),
    new THREE.Vector3( 1.2, 0, -1.2),
    new THREE.Vector3(-1.2, 0, -1.2),
  ];
  motorPositions.forEach((pos, idx) => {
    // Motor cylinder
    const mGeo = new THREE.CylinderGeometry(0.10, 0.09, 0.15, 20);
    const motor = new THREE.Mesh(mGeo, holoMat(secondaryColor, 0.55));
    motor.position.copy(pos);
    const mEdge = addEdges(motor, secondaryColor, 0.85);
    mEdge.position.copy(pos);
    registerPart(mEdge, new THREE.Vector3(pos.x, 0.6, pos.z).normalize());
    // Propeller disc
    const pGeo = new THREE.CylinderGeometry(0.38, 0.38, 0.02, 32, 1, true);
    const prop = new THREE.Mesh(pGeo, holoMat(primaryColor, 0.15));
    prop.position.set(pos.x, pos.y + 0.11, pos.z);
    const pEdge = addEdges(prop, primaryColor, 0.6);
    pEdge.position.copy(prop.position);
    registerPart(pEdge, new THREE.Vector3(pos.x, 0.8, pos.z).normalize());
  });
  // Gimbal camera pod
  const camGeo = new THREE.BoxGeometry(0.15, 0.10, 0.15);
  const cam = new THREE.Mesh(camGeo, holoMat(accentColor, 0.55));
  cam.position.set(0, -0.10, 0.3);
  const camEdge = addEdges(cam, accentColor, 0.9);
  camEdge.position.copy(cam.position);
  registerPart(camEdge, new THREE.Vector3(0, -0.8, 0.4));
  // Landing legs (4)
  motorPositions.forEach(pos => {
    const legPts = [
      new THREE.Vector3(pos.x * 0.65, -0.06, pos.z * 0.65),
      new THREE.Vector3(pos.x * 0.65, -0.30, pos.z * 0.65),
    ];
    const legGeo = new THREE.BufferGeometry().setFromPoints(legPts);
    const leg = new THREE.Line(legGeo, lineMat(primaryColor, 0.5));
    registerPart(leg, new THREE.Vector3(0, -0.5, 0));
  });
}
// ■■ ROCKET ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
function buildRocket() {
  // Stage 1 fuel tank (main body)
  const s1Geo = new THREE.CylinderGeometry(0.38, 0.38, 2.8, 32);
  const s1 = new THREE.Mesh(s1Geo, holoMat(primaryColor, 0.12));
  s1.position.set(0, -0.6, 0);
  const s1Edge = addEdges(s1, primaryColor, 0.75);
  s1Edge.position.copy(s1.position);
  registerPart(s1Edge, new THREE.Vector3(0, -1, 0));
  // Grid fins (4)
  for (let i = 0; i < 4; i++) {
    const a = (i / 4) * Math.PI * 2;
    const finGeo = new THREE.BoxGeometry(0.25, 0.25, 0.03);
    const fin = new THREE.Mesh(finGeo, holoMat(secondaryColor, 0.45));
    fin.position.set(Math.cos(a) * 0.42, 0.6, Math.sin(a) * 0.42);
    fin.rotation.y = a;
    const finEdge = addEdges(fin, secondaryColor, 0.9);
    finEdge.position.copy(fin.position);
    finEdge.rotation.copy(fin.rotation);
    registerPart(finEdge, new THREE.Vector3(Math.cos(a) * 0.5, 0.2, Math.sin(a) * 0.5));
  }
  // Interstage ring
  const ringGeo = new THREE.CylinderGeometry(0.38, 0.38, 0.18, 32, 1, true);
  const ring = new THREE.Mesh(ringGeo, holoMat(accentColor, 0.18));
  ring.position.set(0, 0.6, 0);
  const ringEdge = addEdges(ring, accentColor, 0.9);
  ringEdge.position.copy(ring.position);
  registerPart(ringEdge, new THREE.Vector3(0, 0.3, 0));
  // Stage 2 tank
  const s2Geo = new THREE.CylinderGeometry(0.32, 0.32, 1.0, 32);
  const s2 = new THREE.Mesh(s2Geo, holoMat(primaryColor, 0.12));
  s2.position.set(0, 1.45, 0);
  const s2Edge = addEdges(s2, primaryColor, 0.7);
  s2Edge.position.copy(s2.position);
  registerPart(s2Edge, new THREE.Vector3(0, 1, 0));
  // Payload fairing (nose cone, two halves)
  [-0.1, 0.1].forEach((dx, idx) => {
    const nGeo = new THREE.ConeGeometry(0.19, 0.7, 24);
    const nose = new THREE.Mesh(nGeo, holoMat(secondaryColor, 0.14));
    nose.position.set(dx, 2.3, 0);
    nose.rotation.z = dx * 2;
    const nEdge = addEdges(nose, secondaryColor, 0.7);
    nEdge.position.copy(nose.position);
    nEdge.rotation.copy(nose.rotation);
    registerPart(nEdge, new THREE.Vector3(dx * 3, 1.2, 0));
  });
  // 9 Engine bells
  for (let i = 0; i < 9; i++) {
    const a = (i / 9) * Math.PI * 2;
    const r = i === 0 ? 0 : 0.22;
    const eGeo = new THREE.ConeGeometry(0.075, 0.22, 16);
    const eng = new THREE.Mesh(eGeo, holoMat(accentColor, 0.45));
    eng.position.set(Math.cos(a) * r, -2.1, Math.sin(a) * r);
    eng.rotation.x = Math.PI;
    const eEdge = addEdges(eng, accentColor, 0.85);
    eEdge.position.copy(eng.position);
    eEdge.rotation.copy(eng.rotation);
    registerPart(eEdge, new THREE.Vector3(Math.cos(a) * 0.3, -1.0, Math.sin(a) * 0.3));
  }
}
// ■■ V8 ENGINE ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
function buildV8Engine() {
  // Engine block (V configuration)
  [-0.28, 0.28].forEach((angle, side) => {
    // 4 cylinder heads per bank
    for (let i = 0; i < 4; i++) {
      const zOff = (i - 1.5) * 0.38;
      // Cylinder head
      const headGeo = new THREE.BoxGeometry(0.28, 0.18, 0.32);
      const head = new THREE.Mesh(headGeo, holoMat(primaryColor, 0.15));
      head.position.set(angle * 1.5, 0.35, zOff);
      head.rotation.z = angle * 0.6;
      const headEdge = addEdges(head, primaryColor, 0.8);
      headEdge.position.copy(head.position);
      headEdge.rotation.copy(head.rotation);
      registerPart(headEdge, new THREE.Vector3(angle * 1.2, 0.8, zOff * 0.5));
      // Piston (oscillating cylinder)
      const pisGeo = new THREE.CylinderGeometry(0.10, 0.10, 0.22, 20);
      const piston = new THREE.Mesh(pisGeo, holoMat(accentColor, 0.45));
      piston.position.set(angle * 0.6, -0.05, zOff);
      piston.rotation.z = angle * 0.8;
      const pisEdge = addEdges(piston, accentColor, 0.85);
      pisEdge.position.copy(piston.position);
      pisEdge.rotation.copy(piston.rotation);
      registerPart(pisEdge, new THREE.Vector3(angle, 0.4, zOff * 0.3));
    }
  });
  // Crankshaft
  const cshaftGeo = new THREE.CylinderGeometry(0.055, 0.055, 1.6, 20);
  const cshaft = new THREE.Mesh(cshaftGeo, holoMat(secondaryColor, 0.5));
  cshaft.rotation.x = Math.PI / 2;
  cshaft.position.set(0, -0.55, 0);
  const cshaftEdge = addEdges(cshaft, secondaryColor, 0.9);
  cshaftEdge.position.copy(cshaft.position);
  cshaftEdge.rotation.copy(cshaft.rotation);
  registerPart(cshaftEdge, new THREE.Vector3(0, -0.8, 0));
  // Oil pan
  const panGeo = new THREE.BoxGeometry(0.9, 0.14, 1.7);
  const pan = new THREE.Mesh(panGeo, holoMat(secondaryColor, 0.10));
  pan.position.set(0, -0.72, 0);
  const panEdge = addEdges(pan, secondaryColor, 0.5);
  panEdge.position.copy(pan.position);
  registerPart(panEdge, new THREE.Vector3(0, -1, 0));
}
// ■■ QUANTUM CPU ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
function buildQuantumCPU() {
  // Silicon die
  const dieGeo = new THREE.BoxGeometry(1.0, 0.06, 1.0);
  const die = new THREE.Mesh(dieGeo, holoMat(primaryColor, 0.15));
  const dieEdge = addEdges(die, primaryColor, 0.9);
  registerPart(dieEdge, new THREE.Vector3(0, 0, 0));
  // Qubit lattice (8x8 dots)
  for (let x = 0; x < 8; x++) {
    for (let z = 0; z < 8; z++) {
      const px = (x - 3.5) * 0.12;
      const pz = (z - 3.5) * 0.12;
      const qGeo = new THREE.SphereGeometry(0.025, 8, 8);
      const q = new THREE.Mesh(qGeo, holoMat(accentColor, 0.9));
      q.position.set(px, 0.05, pz);
      registerPart(q, new THREE.Vector3(px * 0.5, 0.6, pz * 0.5));
    }
  }
  // Connecting lattice wires
  for (let x = 0; x < 7; x++) {
    for (let z = 0; z < 7; z++) {
      const px = (x - 3.5) * 0.12;
      const pz = (z - 3.5) * 0.12;
      const pts1 = [
        new THREE.Vector3(px, 0.05, pz),
        new THREE.Vector3(px + 0.12, 0.05, pz),
      ];
      const pts2 = [
        new THREE.Vector3(px, 0.05, pz),
        new THREE.Vector3(px, 0.05, pz + 0.12),
      ];
      [pts1, pts2].forEach(pts => {
        const wGeo = new THREE.BufferGeometry().setFromPoints(pts);
        const wire = new THREE.Line(wGeo, lineMat(primaryColor, 0.25));
        registerPart(wire, new THREE.Vector3(0, 0.3, 0));
      });
    }
  }
  // Cryo-coil rings (dilution refrigerator)
  [0.5, 0.75, 1.0].forEach((r, i) => {
    const torusGeo = new THREE.TorusGeometry(r, 0.03, 8, 48);
    const torus = new THREE.Mesh(torusGeo, holoMat(secondaryColor, 0.35));
    torus.position.set(0, -(i + 1) * 0.22, 0);
    const torusEdge = addEdges(torus, secondaryColor, 0.6);
    torusEdge.position.copy(torus.position);
    registerPart(torusEdge, new THREE.Vector3(0, -(i + 1) * 0.5, 0));
  });
  // Gold wire bonds (16 around perimeter)
  for (let i = 0; i < 16; i++) {
    const a = (i / 16) * Math.PI * 2;
    const pts = [
      new THREE.Vector3(Math.cos(a) * 0.45, 0.05, Math.sin(a) * 0.45),
      new THREE.Vector3(Math.cos(a) * 0.52, 0.15, Math.sin(a) * 0.52),
      new THREE.Vector3(Math.cos(a) * 0.54, 0.05, Math.sin(a) * 0.54),
    ];
    const wGeo = new THREE.BufferGeometry().setFromPoints(pts);
    const wire = new THREE.Line(wGeo, lineMat(0xffd600, 0.7));
    registerPart(wire, new THREE.Vector3(Math.cos(a) * 0.5, 0.4, Math.sin(a) * 0.5));
  }
}
// ■■ CYBERNETIC HEART ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
function buildCyberneticHeart() {
  // Left ventricle
  const lvGeo = new THREE.SphereGeometry(0.42, 24, 24);
  const lv = new THREE.Mesh(lvGeo, holoMat(primaryColor, 0.14));
  lv.position.set(-0.22, 0, 0);
  lv.scale.set(1, 1.2, 0.85);
  const lvEdge = addEdges(lv, primaryColor, 0.85);
  lvEdge.position.copy(lv.position);
  lvEdge.scale.copy(lv.scale);
  registerPart(lvEdge, new THREE.Vector3(-1, 0.3, 0));
  // Right ventricle
  const rvGeo = new THREE.SphereGeometry(0.35, 24, 24);
  const rv = new THREE.Mesh(rvGeo, holoMat(accentColor, 0.14));
  rv.position.set(0.22, 0.1, 0);
  rv.scale.set(1, 1.1, 0.8);
  const rvEdge = addEdges(rv, accentColor, 0.8);
  rvEdge.position.copy(rv.position);
  rvEdge.scale.copy(rv.scale);
  registerPart(rvEdge, new THREE.Vector3(1, 0.3, 0));
  // Aorta arch
  const aortaPts = [];
  for (let t = 0; t <= 32; t++) {
    const a = (t / 32) * Math.PI;
    aortaPts.push(new THREE.Vector3(
      -0.22 + Math.cos(a) * 0.35,
      0.45 + Math.sin(a) * 0.28,
      0
    ));
  }
  const aortaGeo = new THREE.BufferGeometry().setFromPoints(aortaPts);
  const aorta = new THREE.Line(aortaGeo, lineMat(secondaryColor, 0.9));
  registerPart(aorta, new THREE.Vector3(0, 1, 0));
  // Pulmonary artery
  const paPts = [
    new THREE.Vector3(0.22, 0.4, 0),
    new THREE.Vector3(0.22, 0.7, 0),
    new THREE.Vector3(0.0, 0.8, 0),
  ];
  const paGeo = new THREE.BufferGeometry().setFromPoints(paPts);
  const pa = new THREE.Line(paGeo, lineMat(accentColor, 0.8));
  registerPart(pa, new THREE.Vector3(0.5, 0.8, 0));
  // Valve rings (4)
  const valvePts = [
    { pos: [-0.22, 0, 0], r: 0.15 },
    { pos: [ 0.22, 0, 0], r: 0.12 },
    { pos: [-0.22, 0.45, 0], r: 0.10 },
    { pos: [ 0.22, 0.40, 0], r: 0.09 },
  ];
  valvePts.forEach(({ pos, r }, i) => {
    const vGeo = new THREE.TorusGeometry(r, 0.018, 8, 32);
    const valve = new THREE.Mesh(vGeo, holoMat(0xffffff, 0.55));
    valve.position.set(...pos);
    const vEdge = addEdges(valve, 0xffffff, 0.85);
    vEdge.position.copy(valve.position);
    registerPart(vEdge, new THREE.Vector3(pos[0] * 0.8, 0.6, 0));
  });
}
// ■■ IRON MAN HELMET ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
function buildIronManHelmet() {
  // Main dome
  const domeGeo = new THREE.SphereGeometry(0.7, 32, 24, 0, Math.PI * 2, 0, Math.PI * 0.6);
  const dome = new THREE.Mesh(domeGeo, holoMat(primaryColor, 0.12));
  dome.position.set(0, 0.1, 0);
  const domeEdge = addEdges(dome, primaryColor, 0.8);
  domeEdge.position.copy(dome.position);
  registerPart(domeEdge, new THREE.Vector3(0, 1, 0));
  // Faceplate
  const faceGeo = new THREE.SphereGeometry(0.65, 32, 24, 0, Math.PI * 2, Math.PI * 0.35, Math.PI * 0.35);
  const face = new THREE.Mesh(faceGeo, holoMat(accentColor, 0.15));
  const faceEdge = addEdges(face, accentColor, 0.85);
  registerPart(faceEdge, new THREE.Vector3(0, -0.2, 1));
  // Eye slots (2 rectangular openings)
  [-0.22, 0.22].forEach(x => {
    const eyeGeo = new THREE.BoxGeometry(0.18, 0.07, 0.35);
    const eye = new THREE.Mesh(eyeGeo, holoMat(0xffd600, 0.9));
    eye.position.set(x, 0.15, 0.55);
    const eyeEdge = addEdges(eye, 0xffd600, 1.0);
    eyeEdge.position.copy(eye.position);
    registerPart(eyeEdge, new THREE.Vector3(x * 2, 0.3, 1.5));
  });
  // Chin guard
  const chinGeo = new THREE.BoxGeometry(0.72, 0.20, 0.60);
  const chin = new THREE.Mesh(chinGeo, holoMat(primaryColor, 0.14));
  chin.position.set(0, -0.52, 0.22);
  chin.scale.z = 0.8;
  const chinEdge = addEdges(chin, primaryColor, 0.75);
  chinEdge.position.copy(chin.position);
  chinEdge.scale.copy(chin.scale);
  registerPart(chinEdge, new THREE.Vector3(0, -1, 0.5));
  // Side panels
  [-0.68, 0.68].forEach(x => {
    const panGeo = new THREE.BoxGeometry(0.12, 0.55, 0.55);
    const panel = new THREE.Mesh(panGeo, holoMat(secondaryColor, 0.18));
    panel.position.set(x, 0.0, 0.15);
    const panEdge = addEdges(panel, secondaryColor, 0.75);
    panEdge.position.copy(panel.position);
    registerPart(panEdge, new THREE.Vector3(x * 1.5, 0, 0.5));
  });
}
// ■■ SATELLITE ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
function buildSatellite() {
  // Main satellite body
  const bodyGeo = new THREE.BoxGeometry(0.5, 0.35, 0.65);
  const body = new THREE.Mesh(bodyGeo, holoMat(primaryColor, 0.15));
  const bodyEdge = addEdges(body, primaryColor, 0.85);
  registerPart(bodyEdge, new THREE.Vector3(0, 0.3, 0));
  // 4 Solar panels (2 wings × 2 panels each)
  [[-1.8, 0, 0], [1.8, 0, 0]].forEach((pos, wingIdx) => {
    for (let p = 0; p < 2; p++) {
      const panGeo = new THREE.BoxGeometry(0.9, 0.02, 0.38);
      const pan = new THREE.Mesh(panGeo, holoMat(accentColor, 0.20));
      pan.position.set(pos[0] + (p === 0 ? -0.55 : 0.55), 0, 0);
      const panEdge = addEdges(pan, accentColor, 0.8);
      panEdge.position.copy(pan.position);
      registerPart(panEdge, new THREE.Vector3(pos[0] * 1.3, 0, 0));
    }
    // Panel arm
    const armPts = [new THREE.Vector3(0, 0, 0), new THREE.Vector3(pos[0], 0, 0)];
    const armGeo = new THREE.BufferGeometry().setFromPoints(armPts);
    const arm = new THREE.Line(armGeo, lineMat(primaryColor, 0.7));
    registerPart(arm, new THREE.Vector3(pos[0] * 0.5, 0.3, 0));
  });
  // Phased array antenna (dish approximation)
  const dishGeo = new THREE.CylinderGeometry(0.22, 0.01, 0.14, 32, 1, true);
  const dish = new THREE.Mesh(dishGeo, holoMat(secondaryColor, 0.18));
  dish.position.set(0, 0.25, 0);
  const dishEdge = addEdges(dish, secondaryColor, 0.9);
  dishEdge.position.copy(dish.position);
  registerPart(dishEdge, new THREE.Vector3(0, 1, 0));
  // Thruster nozzles (2)
  [-0.15, 0.15].forEach(x => {
    const nGeo = new THREE.CylinderGeometry(0.04, 0.07, 0.14, 16);
    const nozzle = new THREE.Mesh(nGeo, holoMat(accentColor, 0.55));
    nozzle.position.set(x, -0.25, 0);
    const nEdge = addEdges(nozzle, accentColor, 0.85);
    nEdge.position.copy(nozzle.position);
    registerPart(nEdge, new THREE.Vector3(x, -0.8, 0));
  });
}
// ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
// SCHEMATIC SWITCHER (called when Python polls)
// ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
const BUILDERS = {
  turbofan: buildTurbofan,
  arc_reactor: buildArcReactor,
  drone: buildDrone,
  rocket: buildRocket,
  v8_engine: buildV8Engine,
  quantum_cpu: buildQuantumCPU,
  cybernetic_heart: buildCyberneticHeart,
  iron_man_helmet: buildIronManHelmet,
  satellite: buildSatellite,
};
let currentSchematicId = '';
function loadSchematic(data) {
  if (!data || !data.id) return;
  if (data.id === currentSchematicId) return;
  currentSchematicId = data.id;
  // Update colors
  primaryColor = parseInt((data.color_primary || '#00e5ff').replace('#',''), 16);
  secondaryColor = parseInt((data.color_secondary || '#0051ff').replace('#',''), 16);
  accentColor = parseInt((data.color_accent || '#ff6d00').replace('#',''), 16);
  // Rebuild model
  clearModel();
  const builder = BUILDERS[data.id];
  if (builder) {
    builder();
  } else if (data.parts && data.parts.length > 0) {
    buildDynamicParts(data.parts);
  } else {
    buildTurbofan();
  }
  // Update HUD specs panel
  document.getElementById('spec-name').textContent = data.label || data.id;
  const specLines = document.getElementById('spec-lines');
  specLines.innerHTML = '';
  (data.specs || []).forEach(s => {
    const [key, ...rest] = s.split(':');
    const d = document.createElement('div');
    d.className = 'spec-label';
    d.innerHTML = `${key}: <span>${rest.join(':').trim()}</span>`;
    specLines.appendChild(d);
  });
  // Update status bar
  document.getElementById('status-text').textContent =
    `SCHEMATIC ONLINE — ${(data.type || 'BLUEPRINT').toUpperCase()}`;
  // Dismiss loader immediately
  const ldr = document.getElementById('loader');
  if (ldr) ldr.classList.add('gone');
}
// ■■ UNIVERSAL DYNAMIC PART BUILDER (FOR ANY GENERATED 3D OBJECT) ■■■■■■■■■■■■
function buildDynamicParts(parts) {
  parts.forEach(part => {
    let geo;
    const shape = (part.shape || 'box').toLowerCase();
    const p = part.params || [1, 1, 1];
    try {
      if (shape === 'box') {
        geo = new THREE.BoxGeometry(p[0] || 1, p[1] || 1, p[2] || 1);
      } else if (shape === 'cylinder') {
        geo = new THREE.CylinderGeometry(p[0] || 0.5, p[1] || 0.5, p[2] || 1, p[3] || 24);
      } else if (shape === 'sphere') {
        geo = new THREE.SphereGeometry(p[0] || 0.5, p[1] || 24, p[2] || 24);
      } else if (shape === 'cone') {
        geo = new THREE.ConeGeometry(p[0] || 0.5, p[1] || 1, p[2] || 24);
      } else if (shape === 'torus') {
        geo = new THREE.TorusGeometry(p[0] || 0.8, p[1] || 0.08, p[2] || 12, p[3] || 32);
      } else {
        geo = new THREE.BoxGeometry(p[0] || 1, p[1] || 1, p[2] || 1);
      }
    } catch(e) {
      geo = new THREE.BoxGeometry(1, 1, 1);
    }
    const c = part.color ? parseInt(part.color.replace('#',''), 16) : primaryColor;
    const op = part.opacity !== undefined ? part.opacity : 0.35;
    const mesh = new THREE.Mesh(geo, holoMat(c, op));
    if (part.position) mesh.position.set(part.position[0], part.position[1], part.position[2]);
    if (part.rotation) mesh.rotation.set(part.rotation[0], part.rotation[1], part.rotation[2]);
    if (part.scale) mesh.scale.set(part.scale[0], part.scale[1], part.scale[2]);
    const edge = addEdges(mesh, c, Math.min(1.0, op + 0.45));
    edge.position.copy(mesh.position);
    edge.rotation.copy(mesh.rotation);
    edge.scale.copy(mesh.scale);
    const dir = part.explode_dir
      ? new THREE.Vector3(part.explode_dir[0], part.explode_dir[1], part.explode_dir[2]).normalize()
      : (mesh.position.length() > 0.01 ? mesh.position.clone().normalize() : new THREE.Vector3(0, 1, 0));
    registerPart(mesh, dir);
    registerPart(edge, dir);
  });
}
// ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
// CONTROLS
// ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
function toggleExplode() {
  exploded = !exploded;
  document.getElementById('btn-explode').classList.toggle('active', exploded);
}
function toggleSpin() {
  spinning = !spinning;
  controls.autoRotate = spinning;
  document.getElementById('btn-spin').classList.toggle('active', spinning);
}
function toggleXray() {
  xrayMode = !xrayMode;
  document.getElementById('btn-xray').classList.toggle('active', xrayMode);
  modelParts.forEach(p => {
    if (p.mesh.material) {
      p.mesh.material.wireframe = xrayMode;
      p.mesh.material.opacity = xrayMode ? 0.3 : (p.mesh.material._baseOpacity || 0.85);
    }
  });
}
// ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
// DATA POLLING
// ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
let _lastSchematicKey = '';
async function pollSchematic() {
  try {
    const r = await fetch('/api/schematic');
    if (!r.ok) return;
    const data = await r.json();
    if (!data || !data.id) return;
    const key = data.id;
    if (key !== _lastSchematicKey) {
      _lastSchematicKey = key;
      loadSchematic(data);
    }
  } catch(e) {}
}
setInterval(pollSchematic, 1200);
// ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
// ANIMATION LOOP
// ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
let t = 0;
function animate() {
  requestAnimationFrame(animate);
  t += 0.016;
  // OrbitControls handles smooth 360-degree rotation and mouse damping
  controls.update();
  // Explode / contract parts
  explodeT = exploded
    ? Math.min(1, explodeT + 0.03)
    : Math.max(0, explodeT - 0.03);
  modelParts.forEach(p => {
    const ease = explodeT * explodeT * (3 - 2 * explodeT); // smoothstep
    p.mesh.position.lerpVectors(p.originPos, p.originPos.clone().add(p.explodeDir.clone().multiplyScalar(1.4)),
ease);
  });
  // Pulse HUD rings
  ring1.rotation.y = t * 0.3;
  ring2.rotation.y = -t * 0.2;
  // Particle drift
  const pPos = particles.geometry.attributes.position;
  for (let i = 0; i < pPos.count; i++) {
    let py = pPos.getY(i);
    py += 0.003;
    if (py > 5) py -= 10;
    pPos.setY(i, py);
  }
  pPos.needsUpdate = true;
  renderer.render(scene, camera);
}
// ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
// WINDOW RESIZE
// ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
window.addEventListener('resize', () => {
  const w = window.innerWidth;
  const h = window.innerHeight - 36;
  renderer.setSize(w, h);
  camera.aspect = w / h;
  camera.updateProjectionMatrix();
});
// ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
// BOOT
// ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
function initMatrix() {
  pollSchematic();
  animate();
  setTimeout(() => {
    if (currentSchematicId === '') {
      buildTurbofan();
      document.getElementById('spec-name').textContent = 'CFM LEAP-1B Turbofan Engine';
    }
    const ldr = document.getElementById('loader');
    if (ldr) ldr.classList.add('gone');
  }, 600);
}
if (document.readyState === 'complete' || document.readyState === 'interactive') {
  initMatrix();
} else {
  window.addEventListener('DOMContentLoaded', initMatrix);
}
</script>
</body>
</html>"""
# ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
# FLASK SERVER
# ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
def _make_app():
    app = Flask(__name__)
    # Serve Three.js and OrbitControls from local files (no CDN dependency)
    _threejs_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "three.min.js")
    _orbit_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "OrbitControls.js")
    @app.route("/three.js")
    def serve_threejs():
        if os.path.exists(_threejs_path):
            with open(_threejs_path, "rb") as f:
                content = f.read()
            from flask import Response
            return Response(content, mimetype="application/javascript")
        return "// Three.js not found", 404
    @app.route("/OrbitControls.js")
    def serve_orbitcontrols():
        if os.path.exists(_orbit_path):
            with open(_orbit_path, "rb") as f:
                content = f.read()
            from flask import Response
            return Response(content, mimetype="application/javascript")
        return "// OrbitControls not found", 404
    @app.route("/")
    def index():
        return render_template_string(_HTML)
    @app.route("/api/schematic")
    def get_schematic():
        return jsonify(_current_schematic)
    @app.route("/api/set_schematic", methods=["POST"])
    def set_schematic():
        global _current_schematic
        _current_schematic = _flask_req.get_json(force=True) or {}
        return jsonify({"ok": True})
    return app
def _run_server():
    global _server_started
    if not _HAS_FLASK:
        return
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    _server_started = True
    _make_app().run(
        host="127.0.0.1",
        port=FLASK_PORT,
        debug=False,
        use_reloader=False,
        threaded=True,
    )
def _ensure_server():
    global _flask_thread, _server_started
    if _server_started:
        return
    if not _HAS_FLASK:
        return
    _flask_thread = threading.Thread(target=_run_server, daemon=True)
    _flask_thread.start()
    deadline = time.time() + 6.0
    while time.time() < deadline:
        try:
            _requests.get(f"http://127.0.0.1:{FLASK_PORT}/api/schematic", timeout=0.4)
            break
        except Exception:
            time.sleep(0.1)
def _open_viewer(payload: dict):
    """Ensure server is running, push payload, and open the transparent viewer window."""
    global _viewer_process
    # Step 1: Start Flask and block until it is actually accepting connections
    _ensure_server()
    # Step 2: Push schematic payload BEFORE opening the viewer (retry up to 5 times)
    if payload and _HAS_REQUESTS and _server_started:
        for attempt in range(5):
            try:
                resp = _requests.post(
                    f"http://127.0.0.1:{FLASK_PORT}/api/set_schematic",
                    json=payload,
                    timeout=2,
                )
                if resp.ok:
                    break
            except Exception:
                time.sleep(0.3)
    viewer_py = os.path.join(os.path.dirname(os.path.abspath(__file__)), "schematic_viewer.py")
    if _HAS_WEBVIEW and os.path.exists(viewer_py):
        # Kill any existing viewer process first
        if _viewer_process and _viewer_process.poll() is None:
            try:
                _viewer_process.terminate()
                time.sleep(0.3)
            except Exception:
                pass
        try:
            # Use pythonw.exe on Windows for clean GUI execution without black console
            py_exe = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
            if not os.path.exists(py_exe):
                py_exe = sys.executable
            _viewer_process = subprocess.Popen(
                [py_exe, viewer_py, str(FLASK_PORT)],
            )
            time.sleep(1.0)
        except Exception:
            import webbrowser
            webbrowser.open(f"http://127.0.0.1:{FLASK_PORT}/")
    else:
        import webbrowser
        webbrowser.open(f"http://127.0.0.1:{FLASK_PORT}/")
def _push_schematic(payload: dict):
    """Push a new schematic to an already-running viewer (no new window)."""
    _ensure_server()
    if _HAS_REQUESTS and _server_started:
        try:
            _requests.post(
                f"http://127.0.0.1:{FLASK_PORT}/api/set_schematic",
                json=payload,
                timeout=2,
            )
        except Exception:
            pass
# ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
# PUBLIC API ← called by agent.py
# ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
def launch_schematic_hud(query: str = "airplane engine", auto_open: bool = True) -> str:
    """
    ORBIT TOOL — Project Schematic.
    Deploys a floating, fully transparent 3D holographic blueprint on the desktop.
    The window has no background color, no borders — it hovers directly over
    the wallpaper and any open apps, giving the illusion of a real hologram.
    Args:
        query: Natural language description of the object to render.
                   Examples: "airplane engine", "arc reactor", "drone",
                   "rocket", "v8 engine", "quantum cpu", "cybernetic heart",
                   "iron man helmet", "satellite"
        auto_open: If True, opens/refreshes the viewer window immediately.
    Returns:
        Status string for ORBIT to speak.
    """
    global _current_schematic
    _ensure_server()
    schematic = resolve_schematic(query)
    _current_schematic = schematic
    if auto_open:
        # If viewer already open, just push new schematic; else open new window
        if _viewer_process is not None and _viewer_process.poll() is None:
            _push_schematic(schematic)
        else:
            _open_viewer(schematic)
    label = schematic.get("label", query)
    voice_intro = schematic.get("voice_intro", f"Schematic for {query} is now online, sir.")
    return f"SUCCESS: {voice_intro} | Blueprint: {label}"
def dismiss_schematic() -> str:
    """
    ORBIT TOOL — Dismiss holographic schematic.
    Closes the floating 3D blueprint hologram window.
    Returns:
        Status string for ORBIT to speak.
    """
    global _viewer_process, _current_schematic
    _current_schematic = {}
    if _viewer_process is not None:
        try:
            _viewer_process.terminate()
            _viewer_process = None
            return "SUCCESS: Holographic schematic dismissed, sir."
        except Exception as exc:
            return f"ERROR: Could not dismiss schematic — {exc}"
    return "SUCCESS: No active schematic to dismiss, sir."
# ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
# STANDALONE ENTRYPOINT
# ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
if __name__ == "__main__":
    import sys as _sys
    _sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    query_arg = " ".join(_sys.argv[1:]) if len(_sys.argv) > 1 else "airplane engine"
    result = launch_schematic_hud(query_arg, auto_open=True)
    print(result)
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pass
