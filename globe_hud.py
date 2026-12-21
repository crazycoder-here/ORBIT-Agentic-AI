import os
import sys
import math
import json
import time
import threading
import webbrowser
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
FLASK_PORT = 9292 # Separate port from orbital_hud to avoid conflicts
_flask_thread: Optional[threading.Thread] = None
_server_started = False
_viewer_process = None
_current_route: dict = {}
_rotation_delta: float = 0.0
_rotation_lock = __import__('threading').Lock()
# ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
# GEOCODING ENGINE
# ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
# Built-in city database — instant, no network for common cities
_CITIES = {
    "new york": (40.7128, -74.0060, "New York"),
    "new york city": (40.7128, -74.0060, "New York"),
    "nyc": (40.7128, -74.0060, "New York"),
    "london": (51.5074, -0.1278, "London"),
    "paris": (48.8566, 2.3522, "Paris"),
    "tokyo": (35.6762, 139.6503, "Tokyo"),
    "beijing": (39.9042, 116.4074, "Beijing"),
    "shanghai": (31.2304, 121.4737, "Shanghai"),
    "dubai": (25.2048, 55.2708, "Dubai"),
    "singapore": (1.3521, 103.8198, "Singapore"),
    "sydney": (-33.8688, 151.2093, "Sydney"),
    "los angeles": (34.0522, -118.2437, "Los Angeles"),
    "la": (34.0522, -118.2437, "Los Angeles"),
    "chicago": (41.8781, -87.6298, "Chicago"),
    "san francisco": (37.7749, -122.4194, "San Francisco"),
    "sf": (37.7749, -122.4194, "San Francisco"),
    "moscow": (55.7558, 37.6173, "Moscow"),
    "berlin": (52.5200, 13.4050, "Berlin"),
    "rome": (41.9028, 12.4964, "Rome"),
    "madrid": (40.4168, -3.7038, "Madrid"),
    "toronto": (43.6532, -79.3832, "Toronto"),
    "mumbai": (19.0760, 72.8777, "Mumbai"),
    "delhi": (28.7041, 77.1025, "Delhi"),
    "new delhi": (28.6139, 77.2090, "New Delhi"),
    "bangalore": (12.9716, 77.5946, "Bangalore"),
    "kolkata": (22.5726, 88.3639, "Kolkata"),
    "chennai": (13.0827, 80.2707, "Chennai"),
    "hyderabad": (17.3850, 78.4867, "Hyderabad"),
    "pune": (18.5204, 73.8567, "Pune"),
    "ahmedabad": (23.0225, 72.5714, "Ahmedabad"),
    "cairo": (30.0444, 31.2357, "Cairo"),
    "johannesburg": (-26.2041, 28.0473, "Johannesburg"),
    "nairobi": (-1.2921, 36.8219, "Nairobi"),
    "istanbul": (41.0082, 28.9784, "Istanbul"),
    "bangkok": (13.7563, 100.5018, "Bangkok"),
    "hong kong": (22.3193, 114.1694, "Hong Kong"),
    "seoul": (37.5665, 126.9780, "Seoul"),
    "amsterdam": (52.3676, 4.9041, "Amsterdam"),
    "zurich": (47.3769, 8.5417, "Zurich"),
    "vienna": (48.2082, 16.3738, "Vienna"),
    "stockholm": (59.3293, 18.0686, "Stockholm"),
    "oslo": (59.9139, 10.7522, "Oslo"),
    "buenos aires": (-34.6037, -58.3816, "Buenos Aires"),
    "sao paulo": (-23.5505, -46.6333, "Sao Paulo"),
    "mexico city": (19.4326, -99.1332, "Mexico City"),
    "seattle": (47.6062, -122.3321, "Seattle"),
    "boston": (42.3601, -71.0589, "Boston"),
    "miami": (25.7617, -80.1918, "Miami"),
    "atlanta": (33.7490, -84.3880, "Atlanta"),
    "dallas": (32.7767, -96.7970, "Dallas"),
    "houston": (29.7604, -95.3698, "Houston"),
    "phoenix": (33.4484, -112.0740, "Phoenix"),
    "denver": (39.7392, -104.9903, "Denver"),
    "washington": (38.9072, -77.0369, "Washington DC"),
    "washington dc": (38.9072, -77.0369, "Washington DC"),
    "taipei": (25.0330, 121.5654, "Taipei"),
    "jakarta": (-6.2088, 106.8456, "Jakarta"),
    "kuala lumpur": (3.1390, 101.6869, "Kuala Lumpur"),
    "kl": (3.1390, 101.6869, "Kuala Lumpur"),
    "manila": (14.5995, 120.9842, "Manila"),
    "karachi": (24.8607, 67.0011, "Karachi"),
    "lahore": (31.5204, 74.3587, "Lahore"),
    "dhaka": (23.8103, 90.4125, "Dhaka"),
    "tehran": (35.6892, 51.3890, "Tehran"),
    "baghdad": (33.3152, 44.3661, "Baghdad"),
    "riyadh": (24.7136, 46.6753, "Riyadh"),
    "abu dhabi": (24.4539, 54.3773, "Abu Dhabi"),
    "doha": (25.2854, 51.5310, "Doha"),
    "cape town": (-33.9249, 18.4241, "Cape Town"),
    "lagos": (6.5244, 3.3792, "Lagos"),
    "accra": (5.6037, -0.1870, "Accra"),
    "casablanca": (33.5731, -7.5898, "Casablanca"),
    "addis ababa": (9.0320, 38.7469, "Addis Ababa"),
    "dar es salaam": (-6.7924, 39.2083, "Dar es Salaam"),
    "lima": (-12.0464, -77.0428, "Lima"),
    "bogota": (4.7110, -74.0721, "Bogota"),
    "santiago": (-33.4489, -70.6693, "Santiago"),
    "caracas": (10.4806, -66.9036, "Caracas"),
    "montreal": (45.5017, -73.5673, "Montreal"),
    "vancouver": (49.2827, -123.1207, "Vancouver"),
    "calgary": (51.0447, -114.0719, "Calgary"),
    "melbourne": (-37.8136, 144.9631, "Melbourne"),
    "brisbane": (-27.4698, 153.0251, "Brisbane"),
    "perth": (-31.9505, 115.8605, "Perth"),
    "auckland": (-36.8485, 174.7633, "Auckland"),
    "munich": (48.1351, 11.5820, "Munich"),
    "frankfurt": (50.1109, 8.6821, "Frankfurt"),
    "hamburg": (53.5753, 10.0153, "Hamburg"),
    "brussels": (50.8503, 4.3517, "Brussels"),
    "lisbon": (38.7223, -9.1393, "Lisbon"),
    "warsaw": (52.2297, 21.0122, "Warsaw"),
    "prague": (50.0755, 14.4378, "Prague"),
    "budapest": (47.4979, 19.0402, "Budapest"),
    "bucharest": (44.4268, 26.1025, "Bucharest"),
    "kyiv": (50.4501, 30.5234, "Kyiv"),
    "kiev": (50.4501, 30.5234, "Kyiv"),
    "athens": (37.9838, 23.7275, "Athens"),
    "tel aviv": (32.0853, 34.7818, "Tel Aviv"),
    "beirut": (33.8938, 35.5018, "Beirut"),
    "amman": (31.9454, 35.9284, "Amman"),
    "islamabad": (33.6844, 73.0479, "Islamabad"),
    "kathmandu": (27.7172, 85.3240, "Kathmandu"),
    "colombo": (6.9271, 79.8612, "Colombo"),
    "yangon": (16.8661, 96.1951, "Yangon"),
    "hanoi": (21.0278, 105.8342, "Hanoi"),
    "ho chi minh": (10.8231, 106.6297, "Ho Chi Minh City"),
    "ho chi minh city": (10.8231, 106.6297, "Ho Chi Minh City"),
    "phnom penh": (11.5564, 104.9282, "Phnom Penh"),
    "dhaka": (23.8103, 90.4125, "Dhaka"),
    "ulaanbaatar": (47.8864, 106.9057, "Ulaanbaatar"),
    "tashkent": (41.2995, 69.2401, "Tashkent"),
    "baku": (40.4093, 49.8671, "Baku"),
    "tbilisi": (41.7151, 44.8271, "Tbilisi"),
    "yerevan": (40.1792, 44.4991, "Yerevan"),
    "almaty": (43.2220, 76.8512, "Almaty"),
}
def geocode_location(name: str) -> tuple:
    """Returns (lat, lon, display_name). Fast built-in DB + Nominatim fallback."""
    key = name.strip().lower()
    if key in _CITIES:
        return _CITIES[key]
    if _HAS_REQUESTS:
        try:
            r = _requests.get(
                "https://nominatim.openstreetmap.org/search",
                params={"q": name, "format": "json", "limit": 1},
                headers={"User-Agent": "ORBIT-Sentinel/2.0"},
                timeout=7,
            )
            r.raise_for_status()
            data = r.json()
            if data:
                lat = float(data[0]["lat"])
                lon = float(data[0]["lon"])
                disp = data[0].get("display_name", name).split(",")[0].strip()
                return lat, lon, disp
        except Exception:
            pass
    raise ValueError(f"Cannot resolve location: '{name}'")
def haversine_km(lat1, lon1, lat2, lon2) -> float:
    """Great-circle distance in kilometres."""
    R = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp/2)**2 + math.cos(p1)*math.cos(p2)*math.sin(dl/2)**2
    return R * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
def flight_time_str(km: float) -> str:
    """Rough commercial flight time at 900 km/h."""
    h = int(km / 900)
    m = int((km / 900 - h) * 60)
    return f"{h}h {m:02d}m" if h else f"{m}m"
# ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
# FLASK SERVER
# ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
def _make_app():
    app = Flask(__name__)
    @app.route("/")
    def index():
        return render_template_string(_HTML)
    @app.route("/api/route")
    def get_route():
        return jsonify(_current_route)
    @app.route("/api/set_route", methods=["POST"])
    def set_route():
        global _current_route
        _current_route = _flask_req.get_json(force=True) or {}
        return jsonify({"ok": True})
    @app.route("/api/rotate", methods=["POST"])
    def rotate():
        global _rotation_delta
        data = _flask_req.get_json(force=True) or {}
        with _rotation_lock:
            _rotation_delta += float(data.get("delta", 0.0))
        return jsonify({"ok": True})
    @app.route("/api/rotation")
    def rotation():
        global _rotation_delta
        with _rotation_lock:
            d = _rotation_delta
            _rotation_delta = 0.0
        return jsonify({"delta": d})
    return app
def _run_server():
    global _server_started
    if not _HAS_FLASK:
        return
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    _server_started = True
    _make_app().run(host="127.0.0.1", port=FLASK_PORT,
                    debug=False, use_reloader=False, threaded=True)
def _ensure_server():
    global _flask_thread, _server_started
    if _server_started:
        return
    if not _HAS_FLASK:
        return
    _flask_thread = threading.Thread(target=_run_server, daemon=True)
    _flask_thread.start()
    deadline = time.time() + 5.0
    while time.time() < deadline:
        try:
            _requests.get(f"http://127.0.0.1:{FLASK_PORT}/api/route", timeout=0.4)
            break
        except Exception:
            time.sleep(0.1)
# ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
# PUBLIC API ← called by agent.py
# ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
def launch_globe_hud(origin: str = "", destination: str = "", auto_open: bool = True) -> str:
    """
    ORBIT TOOL — Project Sentinel.
    Deploys a CesiumJS Google-Earth-quality 3D globe with a glowing
    trajectory arc between two global locations.
    Args:
        origin: e.g. 'Mumbai'
        destination: e.g. 'New York'
        auto_open: open the window immediately
    Returns:
        Status string for ORBIT to speak.
    """
    global _current_route
    payload: dict = {}
    if origin and destination:
        try:
            lat1, lon1, n1 = geocode_location(origin)
            lat2, lon2, n2 = geocode_location(destination)
            km = haversine_km(lat1, lon1, lat2, lon2)
            payload = {
                "origin": {"lat": lat1, "lon": lon1, "name": n1},
                "destination": {"lat": lat2, "lon": lon2, "name": n2},
                "distance_km": round(km, 1),
                "distance_mi": round(km * 0.621371, 1),
                "flight_time": flight_time_str(km),
            }
            _current_route = payload
        except ValueError as e:
            return f"GEOCODING ERROR: {e}"
    if auto_open:
        _open_window(payload)
    if payload:
        n1 = payload["origin"]["name"]
        n2 = payload["destination"]["name"]
        km = payload["distance_km"]
        ft = payload["flight_time"]
        return (
            f"SUCCESS: Sentinel Globe deployed. "
            f"Trajectory arc: {n1} to {n2}. "
            f"Distance: {km:,} km. Flight time: {ft}."
        )
    return "SUCCESS: ORBIT Sentinel Globe deployed."
def _open_window(payload: dict):
    _ensure_server()
    if payload and _HAS_REQUESTS and _server_started:
        try:
            _requests.post(
                f"http://127.0.0.1:{FLASK_PORT}/api/set_route",
                json=payload, timeout=2,
            )
        except Exception:
            pass
    viewer_py = os.path.join(os.path.dirname(os.path.abspath(__file__)), "globe_viewer.py")
    if _HAS_WEBVIEW and os.path.exists(viewer_py):
        try:
            global _viewer_process
            flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
            _viewer_process = subprocess.Popen([sys.executable, viewer_py, str(FLASK_PORT)],
                             creationflags=flags)
            return
        except Exception as e:
            print(f"[Sentinel] viewer subprocess failed: {e}")
    webbrowser.open(f"http://127.0.0.1:{FLASK_PORT}/")


def dismiss_globe() -> str:
    """
    ORBIT TOOL - Dismiss the Sentinel 3D globe.
    Closes the floating globe viewer window.
    Returns:
        Status string for ORBIT to speak.
    """
    global _viewer_process
    if _viewer_process is not None:
        try:
            _viewer_process.terminate()
            _viewer_process = None
            return "SUCCESS: Sentinel 3D globe dismissed, sir."
        except Exception as exc:
            return f"ERROR: Could not dismiss the globe - {exc}"
    return "SUCCESS: No active globe to dismiss, sir."
# ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
# HTML / CESIUMJS TEMPLATE
# ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8"/>
<meta name="viewport" content="width=device-width,initial-scale=1.0"/>
<title>ORBIT :: SENTINEL</title>
<!-- CesiumJS 1.104 — battle-tested, stable, full feature set -->
<script src="https://cesium.com/downloads/cesiumjs/releases/1.104/Build/Cesium/Cesium.js"></script>
<link href="https://cesium.com/downloads/cesiumjs/releases/1.104/Build/Cesium/Widgets/widgets.css"
rel="stylesheet"/>
<style>
/* ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
   ORBIT SENTINEL — Master Stylesheet
   ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■ */
:root {
  --c: #00e5ff; /* primary cyan */
  --c2: #0af; /* mid cyan */
  --b: #0066ff; /* blue */
  --g: #00ff88; /* green */
  --r: #ff3860; /* red */
  --bg: #00060d; /* near-black bg */
  --p: rgba(0,14,24,0.82); /* panel bg */
  --br: rgba(0,229,255,0.22); /* border */
  --tx: #8dd8ef; /* body text */
  --wh: #dff5ff; /* near-white */
}
* { margin:0; padding:0; box-sizing:border-box; }
html, body {
  width:100%; height:100%;
  background: var(--bg);
  font-family: 'Courier New', monospace;
  color: var(--tx);
  overflow: hidden;
  user-select: none;
}
/* ■■ Cesium fills entire viewport ■■ */
#cesiumContainer {
  position: fixed;
  inset: 36px 0 32px 0;
  background: #000;
}
/* Strip ALL Cesium built-in chrome */
.cesium-widget-credits,
.cesium-credit-lightbox-overlay,
.cesium-credit-textContainer { display:none !important; }
.cesium-viewer-toolbar { display:none !important; }
.cesium-viewer-animationContainer { display:none !important; }
.cesium-viewer-timelineContainer { display:none !important; }
.cesium-viewer-bottom { display:none !important; }
/* ■■ DRAG / TITLE BAR ■■ */
#titlebar {
  position:fixed; top:0; left:0; right:0; height:36px; z-index:1000;
  background: linear-gradient(90deg,
    #000a12 0%, rgba(0,229,255,0.07) 45%, rgba(0,102,255,0.07) 55%, #000a12 100%);
  border-bottom: 1px solid var(--br);
  display:flex; align-items:center; justify-content:space-between;
  padding: 0 14px;
  -webkit-app-region: drag; cursor:move;
}
.tb-logo {
  display:flex; align-items:center; gap:10px;
}
.tb-logo .hex {
  width:20px; height:20px;
  background: var(--c);
  clip-path: polygon(50% 0%,100% 25%,100% 75%,50% 100%,0% 75%,0% 25%);
  animation: hex-pulse 2s ease-in-out infinite;
}
@keyframes hex-pulse {
  0%,100%{ box-shadow:0 0 0 0 rgba(0,229,255,0.6); }
  50% { box-shadow:0 0 0 6px rgba(0,229,255,0); }
}
.tb-title {
  font-size:11px; letter-spacing:5px;
  color:var(--c); text-shadow:0 0 10px var(--c);
  font-weight:bold; text-transform:uppercase;
}
.tb-sub {
  font-size:9px; letter-spacing:3px; color:rgba(0,229,255,0.4);
  margin-top:1px;
}
.win-btns {
  display:flex; gap:8px; -webkit-app-region:no-drag;
}
.wb {
  width:13px; height:13px; border-radius:50%; border:none;
  cursor:pointer; transition:filter 0.2s, transform 0.15s;
}
.wb:hover { filter:brightness(1.5); transform:scale(1.2); }
.wb.close { background:#ff5f57; }
.wb.min { background:#febc2e; }
/* ■■ SCANLINES ■■ */
#scanlines {
  position:fixed; inset:36px 0 32px 0;
  pointer-events:none; z-index:50;
  background: repeating-linear-gradient(
    0deg, transparent, transparent 3px,
    rgba(0,229,255,0.009) 3px, rgba(0,229,255,0.009) 4px);
}
/* ■■ CORNER BRACKETS ■■ */
.corner {
  position:fixed; width:36px; height:36px;
  pointer-events:none; z-index:300;
}
.corner.tl { top:44px; left:8px; border-top:2px solid var(--c); border-left:2px solid var(--c); }
.corner.tr { top:44px; right:8px; border-top:2px solid var(--c); border-right:2px solid var(--c); }
.corner.bl { bottom:40px; left:8px; border-bottom:2px solid var(--c); border-left:2px solid var(--c); }
.corner.br { bottom:40px; right:8px; border-bottom:2px solid var(--c); border-right:2px solid var(--c); }
/* ■■ HUD PANELS ■■ */
#panel-l {
  position:fixed; left:14px; top:54px; bottom:44px;
  width:210px; z-index:200;
  display:flex; flex-direction:column; gap:8px;
  pointer-events:none;
}
#panel-r {
  position:fixed; right:14px; top:54px; bottom:44px;
  width:210px; z-index:200;
  display:flex; flex-direction:column; gap:8px;
  pointer-events:none;
}
/* ■■ CARD ■■ */
.card {
  background:var(--p);
  border:1px solid var(--br);
  border-radius:3px;
  padding:11px 13px;
  backdrop-filter: blur(16px);
  position:relative; overflow:hidden;
}
.card::after {
  content:'';
  position:absolute; inset:0;
  background: linear-gradient(135deg,
    rgba(0,229,255,0.025) 0%, transparent 60%);
  pointer-events:none;
}
.card::before {
  content:'';
  position:absolute; top:0; left:0; right:0; height:1px;
  background: linear-gradient(90deg, transparent 0%, var(--c) 50%, transparent 100%);
}
.c-title {
  font-size:8px; letter-spacing:3px; color:var(--c);
  text-transform:uppercase; opacity:0.7;
  margin-bottom:8px;
}
.c-val {
  font-size:21px; font-weight:bold; color:var(--wh);
  text-shadow:0 0 14px rgba(0,229,255,0.6);
  line-height:1.1;
}
.c-val .unit {
  font-size:11px; color:var(--c2); margin-left:3px; font-weight:normal;
}
.c-sub {
  font-size:9px; color:var(--tx); margin-top:4px;
  letter-spacing:1px; opacity:0.8;
}
/* ■■ ROUTE CARD ■■ */
.route-card {
  background:var(--p);
  border:1px solid rgba(0,229,255,0.35);
  border-radius:3px; padding:12px;
  backdrop-filter:blur(16px);
  position:relative; overflow:hidden;
}
.route-card::before {
  content:'';
  position:absolute; top:0; left:0; right:0; height:2px;
  background: linear-gradient(90deg, var(--b), var(--c), var(--b));
  background-size:200% 100%;
  animation:slide 3s linear infinite;
}
@keyframes slide {
  0% { background-position:200% 0; }
  100%{ background-position:-200% 0; }
}
.rl { font-size:8px; letter-spacing:2px; color:var(--c); opacity:0.65; text-transform:uppercase; }
.rc { font-size:14px; font-weight:bold; color:var(--wh);
      text-shadow:0 0 10px rgba(0,229,255,0.5);
      margin:2px 0 0 0; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.rarr {
  color:var(--c); font-size:16px; text-align:center;
  margin:5px 0;
  animation:parr 1.8s ease-in-out infinite;
}
@keyframes parr {
  0%,100%{ opacity:0.3; text-shadow:none; }
  50%{ opacity:1; text-shadow:0 0 12px var(--c); }
}
/* ■■ METRIC ROW ■■ */
.mrow {
  display:flex; justify-content:space-between; align-items:baseline;
  padding:4px 0;
  border-bottom:1px solid rgba(0,229,255,0.08);
}
.mrow:last-child { border:none; }
.ml { font-size:8px; letter-spacing:2px; color:var(--tx); opacity:0.6; }
.mv { font-size:12px; color:var(--wh); font-weight:bold; }
.mv.ok { color:var(--g); }
.mv.hot { color:var(--c); }
/* ■■ PROGRESS BAR ■■ */
.bar-wrap { margin-top:8px; }
.bar-lbl { font-size:8px; letter-spacing:2px; color:var(--tx); margin-bottom:3px; }
.bar-trk { height:2px; background:rgba(0,229,255,0.08); border-radius:1px; }
.bar-fill {
  height:100%;
  background:linear-gradient(90deg, var(--b), var(--c));
  border-radius:1px;
  box-shadow:0 0 6px var(--c);
  transition: width 1.5s ease;
}
/* ■■ STATUS BAR ■■ */
#statusbar {
  position:fixed; bottom:0; left:0; right:0; height:32px; z-index:1000;
  background: linear-gradient(90deg,
    #000a12 0%, rgba(0,229,255,0.05) 50%, #000a12 100%);
  border-top:1px solid var(--br);
  display:flex; align-items:center; justify-content:space-between;
  padding:0 16px;
  font-size:9px; letter-spacing:2px; color:rgba(0,229,255,0.45);
}
#clock-big {
  font-size:13px; color:var(--c); letter-spacing:2px;
  text-shadow:0 0 8px var(--c);
}
/* ■■ TRAJECTORY BADGE ■■ */
#traj-badge {
  position:fixed; bottom:44px; left:50%; transform:translateX(-50%);
  z-index:400; pointer-events:none;
  opacity:0; transition:opacity 0.7s;
}
#traj-badge.show { opacity:1; }
.badge-inner {
  background:rgba(0,229,255,0.07);
  border:1px solid var(--c);
  padding:7px 22px; border-radius:2px;
  font-size:10px; letter-spacing:3px; color:var(--c);
  text-shadow:0 0 12px var(--c);
  text-transform:uppercase; white-space:nowrap;
}
/* ■■ BOOT LOADER ■■ */
#loader {
  position:fixed; inset:0; background:var(--bg);
  display:flex; flex-direction:column;
  align-items:center; justify-content:center;
  z-index:9999; transition:opacity 0.9s;
}
#loader.gone { opacity:0; pointer-events:none; }
.ld-ring {
  width:72px; height:72px; border-radius:50%;
  border:2px solid transparent;
  border-top-color:var(--c); border-right-color:var(--b);
  animation:spin 0.9s linear infinite; margin-bottom:20px;
}
@keyframes spin{ to{ transform:rotate(360deg); } }
.ld-txt {
  font-size:9px; letter-spacing:5px; color:var(--c);
  animation:blink 1.1s ease-in-out infinite;
}
@keyframes blink { 0%,100%{opacity:0.2;} 50%{opacity:1;} }
.ld-progress {
  margin-top:16px; width:200px; height:1px;
  background:rgba(0,229,255,0.1); border-radius:1px; overflow:hidden;
}
.ld-progress-fill {
  height:100%;
  background:linear-gradient(90deg,var(--b),var(--c));
  width:0%; animation:prog 2.5s ease forwards;
}
@keyframes prog { to{width:100%;} }
/* ■■ RESPONSIVE ■■ */
@media(max-width:900px){ #panel-l,#panel-r{ display:none; } }
</style>
</head>
<body>
<!-- BOOT LOADER -->
<div id="loader">
  <div class="ld-ring"></div>
  <div class="ld-txt">INITIALIZING SENTINEL GLOBE</div>
  <div class="ld-progress"><div class="ld-progress-fill"></div></div>
</div>
<!-- TITLE BAR -->
<div id="titlebar">
  <div class="tb-logo">
    <div class="hex"></div>
    <div>
      <div class="tb-title">ORBIT :: SENTINEL GLOBE</div>
      <div class="tb-sub">PROJECT SENTINEL — GLOBAL TRAJECTORY SYSTEM</div>
    </div>
  </div>
  <div class="win-btns">
    <button class="wb min" onclick="minimizeWindow()"></button>
    <button class="wb close" onclick="closeWindow()"></button>
  </div>
</div>
<!-- CORNER BRACKETS -->
<div class="corner tl"></div>
<div class="corner tr"></div>
<div class="corner bl"></div>
<div class="corner br"></div>
<!-- SCANLINES -->
<div id="scanlines"></div>
<!-- CESIUM GLOBE -->
<div id="cesiumContainer"></div>
<!-- LEFT PANEL -->
<div id="panel-l">
  <div class="route-card" id="route-card" style="display:none">
    <div class="rl">TRAJECTORY ORIGIN</div>
    <div class="rc" id="p-origin">—</div>
    <div class="rarr">▼ ▼ ▼</div>
    <div class="rl">DESTINATION</div>
    <div class="rc" id="p-dest">—</div>
  </div>
  <div class="card" id="dist-card" style="display:none">
    <div class="c-title">Great-Circle Distance</div>
    <div class="c-val"><span id="p-km">—</span><span class="unit">KM</span></div>
    <div class="c-sub" id="p-mi">—</div>
    <div class="bar-wrap">
      <div class="bar-lbl">RANGE COVERAGE</div>
      <div class="bar-trk"><div class="bar-fill" id="p-bar" style="width:0%"></div></div>
    </div>
  </div>
  <div class="card" id="ft-card" style="display:none">
    <div class="c-title">Estimated Flight Time</div>
    <div class="c-val" id="p-ft">—</div>
    <div class="c-sub">@ 900 KM/H CRUISE SPEED</div>
  </div>
</div>
<!-- RIGHT PANEL -->
<div id="panel-r">
  <div class="card">
    <div class="c-title">System Telemetry</div>
    <div class="mrow"><span class="ml">GLOBE ENGINE</span><span class="mv ok">CESIUM 1.104</span></div>
    <div class="mrow"><span class="ml">IMAGERY</span><span class="mv ok">ESRI WORLD SAT</span></div>
    <div class="mrow"><span class="ml">TRAJECTORY</span><span class="mv hot" id="arc-st">STANDBY</span></div>
    <div class="mrow"><span class="ml">PROJECTION</span><span class="mv">PERSPECTIVE</span></div>
    <div class="mrow"><span class="ml">TERRAIN</span><span class="mv ok">ACTIVE</span></div>
  </div>
  <div class="card">
    <div class="c-title">Navigation</div>
    <div class="c-sub" style="line-height:2; letter-spacing:1px; font-size:9px">
      LEFT-DRAG &nbsp;→ ORBIT<br>
      RIGHT-DRAG → PAN<br>
      SCROLL &nbsp;&nbsp;&nbsp;→ ZOOM<br>
      DOUBLE-CLICK → FLY TO<br>
      HOME &nbsp;&nbsp;&nbsp;&nbsp;→ RESET VIEW
    </div>
  </div>
  <div class="card">
    <div class="c-title">Local Time</div>
    <div id="clock-big">--:--:--</div>
    <div class="c-sub" id="p-date" style="margin-top:4px">—</div>
  </div>
</div>
<!-- TRAJECTORY BADGE -->
<div id="traj-badge">
  <div class="badge-inner" id="badge-txt">TRAJECTORY LOCK ACQUIRED</div>
</div>
<!-- STATUS BAR -->
<div id="statusbar">
  <span>SENTINEL GLOBE v2.0 :: CESIUM + ESRI WORLD IMAGERY</span>
  <span id="sb-fps">FPS: --</span>
  <span>BUILT BY MUKUL YADAV</span>
</div>
<!-- ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
     CESIUM + ORBIT ENGINE
     ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■ -->
<script>
'use strict';
// ■■ Window controls ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
function closeWindow() { try{ pywebview.api.close(); }catch(e){ window.close(); } }
function minimizeWindow() { try{ pywebview.api.minimize(); }catch(e){} }
// ■■ Clock ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
const DAYS = ['SUN','MON','TUE','WED','THU','FRI','SAT'];
const MONTHS = ['JAN','FEB','MAR','APR','MAY','JUN','JUL','AUG','SEP','OCT','NOV','DEC'];
function tick() {
  const n = new Date();
  const hh = String(n.getHours()).padStart(2,'0');
  const mm = String(n.getMinutes()).padStart(2,'0');
  const ss = String(n.getSeconds()).padStart(2,'0');
  document.getElementById('clock-big').textContent = `${hh}:${mm}:${ss}`;
  document.getElementById('p-date').textContent =
    `${DAYS[n.getDay()]} ${n.getDate()} ${MONTHS[n.getMonth()]} ${n.getFullYear()}`;
}
setInterval(tick, 1000); tick();
// ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
// CESIUM INITIALIZATION
// ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
// Suppress Ion token errors — we use ESRI, which is free and needs no token
Cesium.Ion.defaultAccessToken = '';
// ■■ Viewer setup ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
const viewer = new Cesium.Viewer('cesiumContainer', {
  // ESRI World Imagery — identical quality to Google Earth, 100% free
  imageryProvider: new Cesium.ArcGisMapServerImageryProvider({
    url: 'https://services.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer',
    enablePickFeatures: false,
  }),
  // Ellipsoid terrain (smooth, no token required)
  terrainProvider: new Cesium.EllipsoidTerrainProvider(),
  // Disable ALL default Cesium UI chrome
  baseLayerPicker: false,
  navigationHelpButton: false,
  animation: false,
  timeline: false,
  fullscreenButton: false,
  homeButton: false,
  geocoder: false,
  sceneModePicker: false,
  infoBox: false,
  selectionIndicator: false,
  creditContainer: document.createElement('div'), // discard credits UI
  // Performance
  requestRenderMode: false,
  maximumRenderTimeChange: Infinity,
});
const scene = viewer.scene;
const camera = viewer.camera;
const globe = scene.globe;
// ■■ Globe visual settings ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
scene.backgroundColor = new Cesium.Color(0, 0, 0, 1);
globe.enableLighting = true; // day/night terminator
globe.atmosphereLightIntensity = 10.0;
globe.showGroundAtmosphere = true;
globe.atmosphereBrightnessShift = 0.1;
globe.atmosphereSaturationShift = 0.5;
scene.skyAtmosphere.show = true;
scene.skyAtmosphere.atmosphereLightIntensity = 15.0;
// Label layer for city names
globe.showGroundAtmosphere = true;
// ■■ Add ESRI City Labels layer on top of satellite imagery ■■■■■■■■■■■■■■■■■■■
// This adds street/city name overlays (like Google Maps labels) over the imagery
viewer.imageryLayers.addImageryProvider(
  new Cesium.ArcGisMapServerImageryProvider({
    url: 'https://services.arcgisonline.com/ArcGIS/rest/services/Reference/World_Boundaries_and_Places/MapServer',
    enablePickFeatures: false,
  })
);
// ■■ ORBIT cyan grid overlay on the globe (very subtle, sci-fi feel) ■■■■■■■■■
viewer.imageryLayers.addImageryProvider(
  new Cesium.GridImageryProvider({
    color: new Cesium.Color(0, 0.9, 1.0, 0.04), // very faint cyan grid
  })
);
// ■■ Initial camera: orbital overview ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
camera.setView({
  destination: Cesium.Cartesian3.fromDegrees(20, 20, 25000000),
  orientation: {
    heading: Cesium.Math.toRadians(0),
    pitch: Cesium.Math.toRadians(-90),
    roll: 0,
  }
});
// ■■ FPS counter ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
let _frames = 0, _lastFpsT = performance.now();
scene.postRender.addEventListener(() => {
  _frames++;
  const now = performance.now();
  if (now - _lastFpsT >= 1000) {
    document.getElementById('sb-fps').textContent = `FPS: ${_frames}`;
    _frames = 0; _lastFpsT = now;
  }
});
// ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
// GREAT-CIRCLE ARC ENGINE
// ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
/**
 * Compute positions along a great-circle arc with a parabolic altitude peak.
 * @param {number} lat1,lon1,lat2,lon2 — degrees
 * @param {number} steps — number of arc segments
 * @param {number} maxAltKm — peak altitude in km (visible from orbit)
 * @returns {Cesium.Cartesian3[]}
 */
function buildArcPositions(lat1, lon1, lat2, lon2, steps=200, maxAltKm=900) {
  const start = new Cesium.Cartographic(
    Cesium.Math.toRadians(lon1), Cesium.Math.toRadians(lat1)
  );
  const end = new Cesium.Cartographic(
    Cesium.Math.toRadians(lon2), Cesium.Math.toRadians(lat2)
  );
  const geodesic = new Cesium.EllipsoidGeodesic(start, end);
  const positions = [];
  for (let i = 0; i <= steps; i++) {
    const t = i / steps;
    const mid = geodesic.interpolateUsingFraction(t);
    mid.height = Math.sin(t * Math.PI) * maxAltKm * 1000;
    positions.push(Cesium.Cartographic.toCartesian(mid));
  }
  return positions;
}
// ■■ Route state ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
let _arcPositions = [];
let _revealIdx = 0;
let _arcEntity = null;
let _glowEntity = null;
let _dotEntity = null;
let _dotIdx = 0;
let _originPin = null;
let _destPin = null;
let _routeKey = '';
let _revealDone = false;
function clearRoute() {
  [_arcEntity, _glowEntity, _dotEntity, _originPin, _destPin].forEach(e => {
    if (e) viewer.entities.remove(e);
  });
  _arcEntity = _glowEntity = _dotEntity = _originPin = _destPin = null;
  _arcPositions = []; _revealIdx = 0; _dotIdx = 0; _revealDone = false;
}
// ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
// RENDER ROUTE
// ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
function renderRoute(data) {
  clearRoute();
  const { origin: O, destination: D,
          distance_km: km, distance_mi: mi, flight_time: ft } = data;
  // Update HUD panels
  document.getElementById('p-origin').textContent = O.name;
  document.getElementById('p-dest').textContent = D.name;
  document.getElementById('p-km').textContent = km.toLocaleString();
  document.getElementById('p-mi').textContent = `${mi.toLocaleString()} MI`;
  document.getElementById('p-ft').textContent = ft;
  document.getElementById('p-bar').style.width = `${Math.min(km/20000*100,100).toFixed(1)}%`;
  document.getElementById('route-card').style.display = 'block';
  document.getElementById('dist-card').style.display = 'block';
  document.getElementById('ft-card').style.display = 'block';
  document.getElementById('arc-st').textContent = 'RENDERING';
  document.getElementById('arc-st').style.color = '#febc2e';
  const badge = document.getElementById('traj-badge');
  document.getElementById('badge-txt').textContent =
    `TRAJECTORY LOCK :: ${O.name.toUpperCase()} \u2192 ${D.name.toUpperCase()}`;
  // Build arc point array (200 steps, 900 km peak altitude)
  _arcPositions = buildArcPositions(O.lat, O.lon, D.lat, D.lon, 200, 900);
  // ■■ Origin marker ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
  const oPt = Cesium.Cartesian3.fromDegrees(O.lon, O.lat, 0);
  _originPin = viewer.entities.add({
    position: oPt,
    point: { pixelSize:14, color:Cesium.Color.fromCssColorString('#00ff88'),
             outlineWidth:2, outlineColor:Cesium.Color.WHITE,
             scaleByDistance: new Cesium.NearFarScalar(1e5,1.5,1e8,0.6) },
    label: {
      text: O.name,
      font: '13px Courier New',
      fillColor: Cesium.Color.fromCssColorString('#00ff88'),
      outlineColor: Cesium.Color.BLACK, outlineWidth:2,
      style: Cesium.LabelStyle.FILL_AND_OUTLINE,
      pixelOffset: new Cesium.Cartesian2(0, -24),
      scaleByDistance: new Cesium.NearFarScalar(1e5,1.2,2e7,0.5),
      translucencyByDistance: new Cesium.NearFarScalar(5e6,1.0,2e7,0.0),
    }
  });
  // ■■ Destination marker ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
  const dPt = Cesium.Cartesian3.fromDegrees(D.lon, D.lat, 0);
  _destPin = viewer.entities.add({
    position: dPt,
    point: { pixelSize:14, color:Cesium.Color.fromCssColorString('#ff6b35'),
             outlineWidth:2, outlineColor:Cesium.Color.WHITE,
             scaleByDistance: new Cesium.NearFarScalar(1e5,1.5,1e8,0.6) },
    label: {
      text: D.name,
      font: '13px Courier New',
      fillColor: Cesium.Color.fromCssColorString('#ff6b35'),
      outlineColor: Cesium.Color.BLACK, outlineWidth:2,
      style: Cesium.LabelStyle.FILL_AND_OUTLINE,
      pixelOffset: new Cesium.Cartesian2(0, -24),
      scaleByDistance: new Cesium.NearFarScalar(1e5,1.2,2e7,0.5),
      translucencyByDistance: new Cesium.NearFarScalar(5e6,1.0,2e7,0.0),
    }
  });
  // ■■ Ghost arc (full path, very dim) ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
  _glowEntity = viewer.entities.add({
    polyline: {
      positions: new Cesium.ConstantProperty(_arcPositions),
      width: 12,
      material: new Cesium.PolylineGlowMaterialProperty({
        glowPower: 0.25,
        color: Cesium.Color.fromCssColorString('rgba(0,100,180,0.15)'),
      }),
      arcType: Cesium.ArcType.NONE,
    }
  });
  // ■■ Active reveal arc (starts empty, fills progressively) ■■■■■■■■■■■■■■■■■
  _arcEntity = viewer.entities.add({
    polyline: {
      positions: new Cesium.ConstantProperty([_arcPositions[0]]),
      width: 6,
      material: new Cesium.PolylineGlowMaterialProperty({
        glowPower: 0.5,
        color: Cesium.Color.fromCssColorString('#00e5ff'),
      }),
      arcType: Cesium.ArcType.NONE,
      clampToGround: false,
    }
  });
  // ■■ Travel dot ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
  _dotEntity = viewer.entities.add({
    position: new Cesium.ConstantPositionProperty(_arcPositions[0]),
    point: {
      pixelSize: 14,
      color: Cesium.Color.fromCssColorString('#00e5ff'),
      outlineColor: Cesium.Color.WHITE,
      outlineWidth: 2,
      scaleByDistance: new Cesium.NearFarScalar(1e5,1.4,1e8,0.5),
    }
  });
  // ■■ Camera: Fly back to show full arc context ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
  // Compute bounding sphere of all arc points
  setTimeout(() => {
    try {
      const bs = Cesium.BoundingSphere.fromPoints(_arcPositions);
      const multiplier = km > 10000 ? 2.4 : km > 5000 ? 2.0 : 1.6;
      bs.radius *= multiplier;
      camera.flyToBoundingSphere(bs, {
        duration: 3.0,
        offset: new Cesium.HeadingPitchRange(0, Cesium.Math.toRadians(-35), 0),
      });
    } catch(e) {}
  }, 300);
  _revealIdx = 0;
  _dotIdx = 0;
  // Show badge after reveal finishes
  setTimeout(() => {
    badge.classList.add('show');
    document.getElementById('arc-st').textContent = 'ACTIVE';
    document.getElementById('arc-st').style.color = '#00e5ff';
    setTimeout(() => badge.classList.remove('show'), 5000);
  }, 4000);
}
// ■■ Animation loop: progressive arc reveal + dot travel ■■■■■■■■■■■■■■■■■■■■■
let _lastT = performance.now();
scene.postRender.addEventListener(() => {
  const now = performance.now();
  const delta = (now - _lastT) / 1000;
  _lastT = now;
  if (!_arcPositions.length) return;
  // Arc reveal: expose ~40 points per second
  if (_revealIdx < _arcPositions.length) {
    _revealIdx = Math.min(_revealIdx + Math.ceil(delta * 35), _arcPositions.length);
    if (_arcEntity) {
      _arcEntity.polyline.positions = new Cesium.ConstantProperty(
        _arcPositions.slice(0, _revealIdx)
      );
    }
    if (_revealIdx >= _arcPositions.length) _revealDone = true;
  }
  // Travel dot: loops continuously along the revealed arc
  if (_revealDone && _dotEntity) {
    _dotIdx = (_dotIdx + delta * 30) % _arcPositions.length;
    const idx = Math.floor(_dotIdx);
    _dotEntity.position = new Cesium.ConstantPositionProperty(_arcPositions[idx]);
  } else if (_arcPositions.length && _dotEntity) {
    // During reveal, keep dot at leading edge
    const idx = Math.min(_revealIdx, _arcPositions.length - 1);
    _dotEntity.position = new Cesium.ConstantPositionProperty(_arcPositions[idx]);
  }
});
// ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
// ROUTE DATA POLLING (from Flask backend)
// ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
let _lastKey = '';
async function pollRoute() {
  try {
    const r = await fetch('/api/route');
    if (!r.ok) return;
    const data = await r.json();
    if (!data || !data.origin) return;
    const key = `${data.origin.name}|${data.destination.name}`;
    if (key !== _lastKey) {
      _lastKey = key;
      renderRoute(data);
    }
  } catch(e) {}
}
// Poll every 1.5 seconds for new routes pushed from Python
setInterval(pollRoute, 1500);
// ■■ Boot sequence ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
window.addEventListener('load', () => {
  // First poll immediately
  pollRoute();
// Gesture-driven rotation
setInterval(async () => {
  try {
    const r = await fetch('/api/rotation');
    const d = await r.json();
    if (d && d.delta) { viewer.camera.rotate(Cesium.Cartesian3.UNIT_Z, d.delta * 0.5); }
  } catch(e) {}
}, 100);

  // Hide loader when Cesium globe is ready
  const hideLoader = () => {
    document.getElementById('loader').classList.add('gone');
  };
  // Try scene ready event first, fall back to timer
  if (scene.globe.tilesLoaded) {
    setTimeout(hideLoader, 1200);
  } else {
    const unsub = scene.globe.tileLoadProgressEvent.addEventListener(n => {
      if (n === 0) { unsub(); setTimeout(hideLoader, 600); }
    });
    setTimeout(hideLoader, 4000); // hard timeout
  }
});
</script>
</body>
</html>
"""
# ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
# STANDALONE ENTRYPOINT
# ■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■■
if __name__ == "__main__":
    import sys as _sys
    _sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    origin_arg = _sys.argv[1] if len(_sys.argv) > 1 else "Mumbai"
    dest_arg = _sys.argv[2] if len(_sys.argv) > 2 else "New York"
    result = launch_globe_hud(origin_arg, dest_arg, auto_open=True)
    print(result)
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pass
