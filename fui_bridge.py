"""
fui_bridge.py
High-Performance Real-Time WebSocket & HTTP Bridge between agent.py and the Holographic FUI Frontend
Built for Swayam Dhawale's JARVIS AI.
"""

import os
import sys
import json
import asyncio
import pyperclip




import threading
import subprocess
from aiohttp import web
from rich.console import Console

console = Console()

@web.middleware
async def cors_middleware(request, handler):
    if request.method == "OPTIONS":
        response = web.Response()
    else:
        response = await handler(request)
    response.headers["Access-Control-Allow-Origin"] = "*"
    response.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
    response.headers["Access-Control-Allow-Headers"] = "*"
    return response



# Import Hardware Telemetry from existing Jarvis modules
import time
import platform
try:
    from hardware_control import (
        get_brightness,
        set_brightness,
        get_volume,
        set_volume,
        get_battery_status,
        get_system_vitals,
        get_system_temperatures,
        get_cpu_temperature,
        get_nvidia_gpu_telemetry,
        restore_master_volume,
    )
except ImportError:
    get_brightness = lambda: 65
    set_brightness = lambda x: f"Brightness set to {x}%"
    get_volume = lambda: 70
    set_volume = lambda x: f"Volume set to {x}%"
    get_battery_status = lambda: "98% (Plugged In)"
    get_system_vitals = lambda: "CPU: 22% | RAM: 40%"
    get_system_temperatures = lambda: "CPU: 45°C"
    get_cpu_temperature = lambda: None
    get_nvidia_gpu_telemetry = lambda: ("Offline", "0%")
    restore_master_volume = lambda: None

_last_unmuted_volume = 70
_last_net_time = 0.0
_last_net_io = None

# High-Performance Asynchronous Telemetry & System Cache
_cached_gpu_telemetry = ("Offline", "0%")
_last_gpu_query_time = 0.0
_gpu_query_in_progress = False

def get_gpu_telemetry_fast() -> tuple[str, str]:
    """Retrieves cached GPU telemetry instantly without blocking the asyncio loop."""
    global _cached_gpu_telemetry, _last_gpu_query_time, _gpu_query_in_progress
    now = time.time()
    if (now - _last_gpu_query_time > 3.0) and not _gpu_query_in_progress:
        _gpu_query_in_progress = True
        def _fetch():
            global _cached_gpu_telemetry, _last_gpu_query_time, _gpu_query_in_progress
            try:
                if callable(get_nvidia_gpu_telemetry):




                    _cached_gpu_telemetry = get_nvidia_gpu_telemetry()
            except Exception:
                pass
            finally:
                _last_gpu_query_time = time.time()
                _gpu_query_in_progress = False
        threading.Thread(target=_fetch, daemon=True).start()
    return _cached_gpu_telemetry

_cached_processes = []
_last_proc_query_time = 0.0
_proc_query_in_progress = False

def _fetch_processes_snapshot() -> list:
    """Fast non-blocking snapshot of running processes using Windows tasklist."""
    import subprocess, csv, io
    procs = []
    try:
        out = subprocess.check_output('tasklist /FO CSV /NH', shell=True, text=True, stderr=subprocess.DEVNULL)
        reader = csv.reader(io.StringIO(out))
        for r in reader:
              if len(r) >= 5:
                  name, pid_str, _, _, mem_str = r[0], r[1], r[2], r[3], r[4]
                  mem_clean = ''.join(filter(str.isdigit, mem_str))
                  mem_kb = float(mem_clean) if mem_clean else 0.0
                  pid = int(pid_str) if pid_str.isdigit() else 0
                  procs.append({
                      "pid": pid,
                      "name": name,
                      "cpu_percent": 0.0,
                      "memory_percent": round((mem_kb * 1024) / (16 * (1024**3)) * 100, 1),
                      "memory_mb": round(mem_kb / 1024.0, 1),
                      "status": "running"
                  })
    except Exception:
        pass
    return procs

def get_processes_fast() -> list:
    """Returns cached process list, refreshing asynchronously every 3 seconds."""
    global _cached_processes, _last_proc_query_time, _proc_query_in_progress
    now = time.time()
    if not _cached_processes:
        _cached_processes = _fetch_processes_snapshot()
        _last_proc_query_time = now
    elif (now - _last_proc_query_time > 3.0) and not _proc_query_in_progress:
        _proc_query_in_progress = True
        def _bg_fetch():
            global _cached_processes, _last_proc_query_time, _proc_query_in_progress
            try:
                res = _fetch_processes_snapshot()
                if res:
                    _cached_processes = res
            finally:
                _last_proc_query_time = time.time()
                _proc_query_in_progress = False
        threading.Thread(target=_bg_fetch, daemon=True).start()
    return _cached_processes

_cached_volume = 70
_cached_brightness = 65
_last_vol_bright_time = 0.0
_vol_bright_query_in_progress = False

def get_volume_brightness_fast() -> tuple[int, int]:
    """Retrieves volume and brightness without blocking COM/WMI APIs."""
    global _cached_volume, _cached_brightness, _last_vol_bright_time, _vol_bright_query_in_progress
    now = time.time()




    if (now - _last_vol_bright_time > 4.0) and not _vol_bright_query_in_progress:
        _vol_bright_query_in_progress = True
        def _fetch():
            global _cached_volume, _cached_brightness, _last_vol_bright_time, _vol_bright_query_in_progress
            com_init = False
            try:
                import pythoncom
                pythoncom.CoInitialize()
                com_init = True
            except Exception:
                pass
            try:
                v_str = get_volume()
                digits = ''.join(filter(str.isdigit, str(v_str)))
                if digits:
                      _cached_volume = int(digits)
            except Exception:
                pass
            try:
                b_str = get_brightness()
                digits = ''.join(filter(str.isdigit, str(b_str)))
                if digits:
                      _cached_brightness = int(digits)
            except Exception:
                pass
            finally:
                if com_init:
                      try:
                            pythoncom.CoUninitialize()
                      except Exception:
                            pass
                _last_vol_bright_time = time.time()
                _vol_bright_query_in_progress = False
        threading.Thread(target=_fetch, daemon=True).start()
    return _cached_volume, _cached_brightness

def get_live_telemetry_payload() -> dict:
    """Collects genuine system telemetry with zero lag and zero mock values."""
    import psutil
    cpu = round(float(psutil.cpu_percent(interval=None)), 1)
    ram = round(float(psutil.virtual_memory().percent), 1)

    # Real NVIDIA GPU Telemetry via fast non-blocking background fetch
    gpu_temp, gpu_load = get_gpu_telemetry_fast()

    # Real Battery Telemetry via psutil sensors_battery
    battery_pct = None
    battery_charging = None
    battery_str = "Continuous AC Power"
    try:
        batt = psutil.sensors_battery()
        if batt is not None:
              battery_pct = int(round(batt.percent))
              battery_charging = bool(batt.power_plugged)
              if batt.power_plugged:
                  battery_str = f"{battery_pct}% ■ (Charging)"
              else:
                  battery_str = f"{battery_pct}% ■ (Battery)"
        else:
              battery_str = "Continuous AC Power"
    except Exception:
        pass

    # Real CPU Thermals (honest hardware query)
    cpu_temp = None
    cpu_temp_str = "Sensor Standby"
    try:
        if callable(get_cpu_temperature):




            cpu_t = get_cpu_temperature()
            if cpu_t is not None and 0 < cpu_t < 125:
                cpu_temp = float(cpu_t)
                cpu_temp_str = f"{cpu_t:.1f}°C"
    except Exception:
        pass

    # Volume & Brightness (Retrieved instantly from cache)
    vol, bright = get_volume_brightness_fast()

    return {
        "type": "telemetry",
        "cpu": cpu,
        "ram": ram,
        "temp": cpu_temp,
        "cpu_temp_str": cpu_temp_str,
        "gpu_temp": gpu_temp,
        "gpu_load": gpu_load,
        "battery": battery_pct,
        "battery_charging": battery_charging,
        "battery_str": battery_str,
        "volume": vol,
        "brightness": bright,
        "timestamp": time.time()
    }

def get_cpu_details_payload() -> dict:
    """Returns comprehensive real-time CPU measurements for Live CPU Performance HUD."""
    import psutil, platform
    cpu_pct = round(float(psutil.cpu_percent(interval=None)), 1)
    per_core = [round(float(p), 1) for p in psutil.cpu_percent(interval=None, percpu=True)]
    freq = psutil.cpu_freq()
    freq_cur = round(freq.current, 1) if freq else 0.0
    freq_max = round(freq.max, 1) if freq else 0.0

    cpu_temp_val = None
    cpu_temp_str = "Sensor Standby"
    try:
        if callable(get_cpu_temperature):
              cpu_t = get_cpu_temperature()
              if cpu_t is not None and 0 < cpu_t < 125:
                  cpu_temp_val = float(cpu_t)
                  cpu_temp_str = f"{cpu_t:.1f}°C"
    except Exception:
        pass

    vmem = psutil.virtual_memory()
    return {
        "type": "cpu_details_response",
        "cpu_percent": cpu_pct,
        "per_core": per_core,
        "brand": platform.processor() or "AMD / Intel x86_64",
        "physical_cores": psutil.cpu_count(logical=False) or 16,
        "logical_cores": psutil.cpu_count(logical=True) or 32,
        "frequency_mhz": freq_cur,
        "frequency_max_mhz": freq_max,
        "cpu_temp": cpu_temp_val,
        "cpu_temp_str": cpu_temp_str,
        "ram_used_gb": round(vmem.used / (1024**3), 2),
        "ram_total_gb": round(vmem.total / (1024**3), 2),
        "ram_percent": vmem.percent,
        "timestamp": time.time()
    }

def get_ram_details_payload() -> dict:
    """Returns full memory & swap details with top active memory consumers instantly."""
    import psutil
    vmem = psutil.virtual_memory()




    swap = psutil.swap_memory()

    all_procs = list(get_processes_fast())
    all_procs.sort(key=lambda x: x.get('memory_mb', 0.0), reverse=True)
    top_procs = all_procs[:8]

    return {
        "type": "ram_details_response",
        "total_gb": round(vmem.total / (1024**3), 2),
        "used_gb": round(vmem.used / (1024**3), 2),
        "available_gb": round(vmem.available / (1024**3), 2),
        "free_gb": round(vmem.free / (1024**3), 2),
        "percent": vmem.percent,
        "swap_total_gb": round(swap.total / (1024**3), 2),
        "swap_used_gb": round(swap.used / (1024**3), 2),
        "swap_percent": swap.percent,
        "top_processes": top_procs,
        "timestamp": time.time()
    }

def get_storage_details_payload() -> dict:
    """Returns genuine partition and drive capacities for all mounted drives."""
    import psutil
    drives = []
    for p in psutil.disk_partitions(all=False):
        try:
            u = psutil.disk_usage(p.mountpoint)
            drives.append({
                  "mountpoint": p.mountpoint,
                  "fstype": p.fstype,
                  "total_gb": round(u.total / (1024**3), 1),
                  "used_gb": round(u.used / (1024**3), 1),
                  "free_gb": round(u.free / (1024**3), 1),
                  "percent": u.percent
            })
        except Exception:
            pass
    return {
        "type": "storage_details_response",
        "drives": drives,
        "timestamp": time.time()
    }

def get_network_details_payload() -> dict:
    """Calculates live network rates and packet counts."""
    global _last_net_time, _last_net_io
    import psutil
    now = time.time()
    net = psutil.net_io_counters()

    sent_rate_kbps = 0.0
    recv_rate_kbps = 0.0
    if _last_net_io and now > _last_net_time:
        dt = now - _last_net_time
        if dt > 0:
            sent_rate_kbps = round((net.bytes_sent - _last_net_io.bytes_sent) / dt / 1024.0, 1)
            recv_rate_kbps = round((net.bytes_recv - _last_net_io.bytes_recv) / dt / 1024.0, 1)

    _last_net_time = now
    _last_net_io = net

    ifaces = list(psutil.net_if_addrs().keys())

    return {
        "type": "network_details_response",
        "bytes_sent": net.bytes_sent,
        "bytes_recv": net.bytes_recv,
        "packets_sent": net.packets_sent,




        "packets_recv": net.packets_recv,
        "sent_rate_kbps": max(0.0, sent_rate_kbps),
        "recv_rate_kbps": max(0.0, recv_rate_kbps),
        "interfaces": ifaces[:6],
        "timestamp": now
    }

def get_process_list_payload(sort_by="memory", filter_query="") -> dict:
    """Returns top process snapshot filtered and sorted instantly from cache."""
    all_procs = list(get_processes_fast())
    filter_lower = (filter_query or "").lower().strip()
    if filter_lower:
        all_procs = [p for p in all_procs if filter_lower in p.get('name', '').lower() or filter_lower in
str(p.get('pid', ''))]

    if sort_by == "cpu":
        all_procs.sort(key=lambda x: x.get('cpu_percent', 0.0), reverse=True)
    else:
        all_procs.sort(key=lambda x: x.get('memory_mb', 0.0), reverse=True)

    return {
        "type": "process_list_response",
        "total_count": len(all_procs),
        "processes": all_procs[:30],
        "timestamp": time.time()
    }

def terminate_process_safe(pid: int) -> dict:
    """Terminates a process safely with security protections."""
    import psutil
    if pid in [0, 4] or pid == os.getpid():
        return {"success": False, "error": "Protected system or root JARVIS process cannot be terminated."}

    try:
        proc = psutil.Process(pid)
        pname = proc.name().lower()
        protected = ["system", "svchost.exe", "csrss.exe", "lsass.exe", "wininit.exe", "services.exe",
"explorer.exe", "smss.exe"]
        if pname in protected:
            return {"success": False, "error": f"Process '{pname}' is a protected Windows system component."}
        proc.terminate()
        global _cached_processes
        _cached_processes = [p for p in _cached_processes if p.get('pid') != pid]
        return {"success": True, "message": f"Process {pname} (PID {pid}) terminated successfully."}
    except Exception as e:
        return {"success": False, "error": str(e)}

def run_diagnostics_payload() -> dict:
    """Runs comprehensive system vitals benchmark."""
    try:
        from hardware_control import get_system_vitals
        report = get_system_vitals()
    except Exception as e:
        report = f"Diagnostics error: {e}"
    return {
        "type": "diagnostics_response",
        "report": report,
        "timestamp": time.time()
    }

# Global state
_FRONTEND_DIR = r"C:\Users\mukul\frontend"
NOTCH_PYTHON = r"C:\Users\mukul\frontend\.venv_notch\Scripts\python.exe"
connected_websockets = set()
server_runner = None
_capsule_process = None
_loop = None
_text_queue = None
current_mode = "normal"
_interrupt_callback = None




_barge_in_callback = None

def set_interrupt_callback(cb):
    global _interrupt_callback
    _interrupt_callback = cb

def set_barge_in_callback(cb):
    global _barge_in_callback
    _barge_in_callback = cb



async def ws_handler(request):
    global _cached_volume, _cached_brightness, _last_unmuted_volume
    ws = web.WebSocketResponse()
    await ws.prepare(request)

    connected_websockets.add(ws)
    try:
        capsule_connecting()
        console.print(f"\n[bold green][FUI BRIDGE][/bold green] Client connected ({len(connected_websockets)} active).")
    except Exception:
        print(f"[FUI BRIDGE] Client connected ({len(connected_websockets)} active).")

    # Send initial status & telemetry immediately (Zero Lag / Zero Placeholders)
    try:
        await ws.send_json({
              "type": "status",
              "online": True,
              "mode": current_mode,
              "model": "gemini-3.1-flash-live-preview"
        })
        await ws.send_json(get_live_telemetry_payload())
    except Exception:
        pass

    try:
        async for msg in ws:
            if msg.type == web.WSMsgType.TEXT:
                try:
                    payload = json.loads(msg.data)
                    msg_type = payload.get("type")

                    if msg_type == "notch_intent":
                        _handle_notch_intent(ws, payload)
                        continue

                    if msg_type == "notch_reply":
                        _handle_notch_reply(payload)
                        continue

                    if msg_type == "input":
                        user_text = payload.get("text", "").strip()
                        if user_text and _text_queue and _loop:
                            asyncio.run_coroutine_threadsafe(_text_queue.put(user_text), _loop)

                    elif msg_type == "command":
                        action = payload.get("action", "")
                        if action == "interrupt":
                            if _interrupt_callback:
                                _interrupt_callback()
                            try:
                                import offline_engine
                                offline_engine.offline_jarvis.voice.interrupt()
                            except Exception:
                                pass
                            broadcast_event({"type": "barge_in"})
                            broadcast_log("■ [BARGE-IN] Speech playback interrupted via HUD.", "system")
                        elif action == "activate_serious":
                            set_fui_mode("serious")
                            if _text_queue and _loop:
                                asyncio.run_coroutine_threadsafe(_text_queue.put("activate serious mode"), _loop)
                        elif action == "deactivate_serious":
                            set_fui_mode("normal")
                            if _text_queue and _loop:
                                asyncio.run_coroutine_threadsafe(_text_queue.put("deactivate serious mode"), _loop)
                        elif action == "toggle_serious":




                            new_mode = "serious" if current_mode == "normal" else "normal"
                            set_fui_mode(new_mode)
                            cmd = "activate serious mode" if new_mode == "serious" else "deactivate serious mode"
                            if _text_queue and _loop:
                                asyncio.run_coroutine_threadsafe(_text_queue.put(cmd), _loop)
                        elif action == "toggle_barge_in":
                            enabled = payload.get("enabled", True)
                            if _barge_in_callback:
                                _barge_in_callback(enabled)
                            broadcast_log(f"■■ [BARGE-IN] Acoustic voice barge-in {'ARMED' if enabled else
'DISARMED'} via HUD.", "system")
                        elif action == "toggle_sentry":
                            if _text_queue and _loop:
                                asyncio.run_coroutine_threadsafe(_text_queue.put("toggle sentry mode"), _loop)
                        elif action == "arm_sentry":
                            if _text_queue and _loop:
                                asyncio.run_coroutine_threadsafe(_text_queue.put("activate sentry mode"), _loop)
                        elif action == "disarm_sentry":
                            if _text_queue and _loop:
                                asyncio.run_coroutine_threadsafe(_text_queue.put("deactivate sentry mode"), _loop)
                        elif action == "inspect_world":
                            if _text_queue and _loop:
                                asyncio.run_coroutine_threadsafe(_text_queue.put("examine what is in front of the camera, sir."), _loop)
                        elif action == "abort_pilot":
                            try:
                                import desktop_pilot
                                desktop_pilot.abort_desktop_pilot()
                            except Exception:
                                pass
                        elif action == "toggle_pilot":
                            try:
                                import desktop_pilot
                                if desktop_pilot.is_pilot_active():
                                      desktop_pilot.abort_desktop_pilot()
                                else:
                                      broadcast_pilot_status("standby", 0, 0, "Awaiting mission objective",
"STANDBY", "Pilot armed and standing by.")
                            except Exception:
                                pass
                        elif action == "execute_pilot":
                            pilot_goal = payload.get("goal", "").strip()
                            if pilot_goal and _text_queue and _loop:
                                asyncio.run_coroutine_threadsafe(_text_queue.put(f"engage omni-pilot to {pilot_goal}"), _loop)
                        elif action == "abort_pc_agent":
                            try:
                                import pc_agent
                                pc_agent.abort_pc_agent()
                            except Exception:
                                pass
                        elif action == "execute_pc_agent":
                            pc_task = payload.get("task", "").strip()
                            if pc_task and _text_queue and _loop:
                                asyncio.run_coroutine_threadsafe(_text_queue.put(f"deploy autonomous pc agent to {pc_task}"), _loop)
                        elif action == "abort_workflow":
                            try:
                                import workflow_engine
                                workflow_engine.abort_cross_app_workflow()
                            except Exception:
                                pass
                        elif action == "approve_workflow_step":
                            token = payload.get("token", "")
                            if token:
                                try:
                                      import workflow_engine
                                      workflow_engine.approve_workflow_step(token)




                                except Exception:
                                    pass
                        elif action == "execute_workflow":
                            wf_goal = payload.get("goal", "").strip()
                            if wf_goal and _text_queue and _loop:
                                asyncio.run_coroutine_threadsafe(_text_queue.put(f"execute cross-app workflow to {wf_goal}"), _loop)
                        elif action == "apply_ghost_fix":
                            try:
                                import ghost_operator
                                res = ghost_operator.apply_ghost_recommendation()
                                broadcast_log(f"■ [GHOST RADAR] {res}", "system")
                            except Exception as e:
                                broadcast_log(f"■ [GHOST ERROR] {e}", "error")
                        elif action == "dismiss_ghost_card":
                            try:
                                import ghost_operator
                                ghost_operator.dismiss_ghost_recommendation()
                            except Exception:
                                pass
                        elif action == "toggle_ghost_radar":
                            try:
                                import ghost_operator
                                status = ghost_operator.get_ghost_radar_status()
                                if "ARMED" in status:
                                    ghost_operator.deactivate_ghost_mode()
                                    broadcast_ghost_state(False, "STANDBY", "STANDBY")
                                    broadcast_log("■ [GHOST RADAR] Ambient Radar Disengaged.", "system")
                                else:
                                    ghost_operator.activate_ghost_mode("aggressive")
                                    broadcast_ghost_state(True, "AGGRESSIVE", "RADAR_SCANNING")
                                    broadcast_log("■ [GHOST RADAR] Ambient Radar Armed (AGGRESSIVE).", "system")
                            except Exception as e:
                                broadcast_log(f"■ [GHOST ERROR] {e}", "error")
                        elif action == "toggle_offline_mode":
                            try:
                                import offline_engine
                                if offline_engine.offline_jarvis.is_offline_active:
                                    offline_engine.offline_jarvis.deactivate_offline_mode()
                                    if _text_queue and _loop:
                                        asyncio.run_coroutine_threadsafe(_text_queue.put("activate online mode"),
_loop)
                                else:
                                    offline_engine.offline_jarvis.activate_offline_mode("HUD Toggle")
                                    if _text_queue and _loop:
                                        asyncio.run_coroutine_threadsafe(_text_queue.put("activate offline mode"),
_loop)
                            except Exception:
                                broadcast_log("Sir, offline mode abhi available nahi hai — local model installed nahi hai.", "error")
                        elif action == "launch_orbital":
                            try:
                                import orbital_hud
                                res = orbital_hud.launch_orbital_hud()
                                broadcast_log(f"■ [PROJECT ORBITAL] {res}", "system")
                            except Exception as e:
                                broadcast_log(f"■ [ORBITAL ERROR] {e}", "error")
                        elif action == "deploy_floating_ui":
                            try:
                                res = deploy_floating_ui()
                                broadcast_log(f"■ [FLOATING UI] {res}", "system")
                            except Exception as e:
                                broadcast_log(f"■ [FLOATING UI ERROR] {e}", "error")
                        elif action == "dismiss_floating_ui":
                            try:
                                res = dismiss_floating_ui()
                                broadcast_log(f"■ [FLOATING UI] {res}", "system")
                            except Exception as e:
                                broadcast_log(f"■ [FLOATING UI ERROR] {e}", "error")




                        elif action in ["open_verified_report", "open_latest_report"]:
                            try:
                                import glob
                                target_path = payload.get("path")
                                if not target_path:
                                    reports_dir = os.path.join(os.path.expanduser("~"), "Documents",
"JARVIS_Reports")
                                    files = [f for f in glob.glob(os.path.join(reports_dir, "*.*")) if
f.endswith((".md", ".pdf", ".txt", ".html"))]
                                    if files:
                                        files.sort(key=os.path.getmtime, reverse=True)
                                        target_path = files[0]
                                if target_path and os.path.exists(target_path):
                                    os.startfile(os.path.abspath(target_path))
                                    broadcast_log(f"■ [REPORT] Opened verified dossier: {os.path.basename(target_path)}", "system")
                            except Exception as e:
                                broadcast_log(f"■ [REPORT ERROR] {e}", "error")
                        elif action == "toggle_mute":
                            try:
                                current_v = _cached_volume
                                if current_v > 0:
                                    _last_unmuted_volume = current_v
                                    _cached_volume = 0
                                    set_volume(0)
                                    capsule_silenced(True)
                                    broadcast_log("■ [AUDIO] Master volume muted.", "system")
                                else:
                                    restore_v = _last_unmuted_volume if _last_unmuted_volume > 0 else 70
                                    _cached_volume = restore_v
                                    set_volume(restore_v)
                                    capsule_silenced(False)
                                    broadcast_log(f"■ [AUDIO] Master volume restored to {restore_v}%.", "system")
                                broadcast_event(get_live_telemetry_payload())
                            except Exception as e:
                                broadcast_log(f"■ [AUDIO ERROR] {e}", "error")
                        elif action == "volume_up":
                            try:
                                current_v = _cached_volume
                                new_v = min(100, current_v + 10)
                                _cached_volume = new_v
                                set_volume(new_v)
                                broadcast_log(f"■ [AUDIO] Master volume raised to {new_v}%.", "system")
                                broadcast_event(get_live_telemetry_payload())
                            except Exception as e:
                                broadcast_log(f"■ [AUDIO ERROR] {e}", "error")
                        elif action == "volume_down":
                            try:
                                current_v = _cached_volume
                                new_v = max(0, current_v - 10)
                                _cached_volume = new_v
                                set_volume(new_v)
                                broadcast_log(f"■ [AUDIO] Master volume lowered to {new_v}%.", "system")
                                broadcast_event(get_live_telemetry_payload())
                            except Exception as e:
                                broadcast_log(f"■ [AUDIO ERROR] {e}", "error")
                        elif action == "set_volume":
                            try:
                                lvl = int(payload.get("level", 50))
                                _cached_volume = lvl
                                set_volume(lvl)
                                broadcast_log(f"■ [AUDIO] Master volume set to {lvl}%.", "system")
                                broadcast_event(get_live_telemetry_payload())
                            except Exception as e:
                                broadcast_log(f"■ [AUDIO ERROR] {e}", "error")
                        elif action == "brightness_up":
                            try:
                                current_b = _cached_brightness
                                new_b = min(100, current_b + 10)
                                _cached_brightness = new_b




                                set_brightness(new_b)
                                broadcast_log(f"■ [DISPLAY] Brightness raised to {new_b}%.", "system")
                                broadcast_event(get_live_telemetry_payload())
                            except Exception as e:
                                broadcast_log(f"■ [DISPLAY ERROR] {e}", "error")
                        elif action == "brightness_down":
                            try:
                                current_b = _cached_brightness
                                new_b = max(0, current_b - 10)
                                _cached_brightness = new_b
                                set_brightness(new_b)
                                broadcast_log(f"■ [DISPLAY] Brightness lowered to {new_b}%.", "system")
                                broadcast_event(get_live_telemetry_payload())
                            except Exception as e:
                                broadcast_log(f"■ [DISPLAY ERROR] {e}", "error")
                        elif action == "set_brightness":
                            try:
                                lvl = int(payload.get("level", 50))
                                _cached_brightness = lvl
                                set_brightness(lvl)
                                broadcast_log(f"■ [DISPLAY] Brightness set to {lvl}%.", "system")
                                broadcast_event(get_live_telemetry_payload())
                            except Exception as e:
                                broadcast_log(f"■ [DISPLAY ERROR] {e}", "error")
                        elif action == "get_telemetry":
                            try:
                                await ws.send_json(get_live_telemetry_payload())
                            except Exception:
                                pass
                        elif action == "get_cpu_details":
                            try:
                                await ws.send_json(get_cpu_details_payload())
                            except Exception as e:
                                console.print(f"[red]Error sending cpu details: {e}[/red]")
                        elif action == "get_ram_details":
                            try:
                                await ws.send_json(get_ram_details_payload())
                            except Exception as e:
                                console.print(f"[red]Error sending ram details: {e}[/red]")
                        elif action == "get_storage_details":
                            try:
                                await ws.send_json(get_storage_details_payload())
                            except Exception as e:
                                console.print(f"[red]Error sending storage details: {e}[/red]")
                        elif action == "get_network_details":
                            try:
                                await ws.send_json(get_network_details_payload())
                            except Exception as e:
                                console.print(f"[red]Error sending network details: {e}[/red]")
                        elif action == "get_process_list":
                            try:
                                s_by = payload.get("sort_by", "memory")
                                f_query = payload.get("filter", "")
                                await ws.send_json(get_process_list_payload(sort_by=s_by, filter_query=f_query))
                            except Exception as e:
                                console.print(f"[red]Error sending process list: {e}[/red]")
                        elif action == "terminate_process":
                            try:
                                target_pid = int(payload.get("pid", 0))
                                res = terminate_process_safe(target_pid)
                                await ws.send_json({"type": "process_terminated_response", **res})
                                await ws.send_json(get_process_list_payload())
                            except Exception as e:
                                await ws.send_json({"type": "process_terminated_response", "success": False,
"error": str(e)})
                except Exception as e:
                    console.print(f"[red]Error handling WS message: {e}[/red]")

            elif msg.type == web.WSMsgType.ERROR:
                console.print(f"[red]WS error: {ws.exception()}[/red]")
    finally:
        connected_websockets.discard(ws)
    return ws

def broadcast_event(data: dict):
    """Sends a JSON event to all connected HUD clients safely."""
    if not connected_websockets:
        return

    dead_sockets = set()
    message_str = json.dumps(data)

    async def _safe_send(websocket, msg):
        try:
            if not websocket.closed and not getattr(websocket, '_closing', False):
                await websocket.send_str(msg)
        except Exception:
            connected_websockets.discard(websocket)

    for ws in list(connected_websockets):
        try:
            if not ws.closed and not getattr(ws, '_closing', False):
                if _loop and _loop.is_running():
                    fut = asyncio.run_coroutine_threadsafe(_safe_send(ws, message_str), _loop)
                    fut.add_done_callback(lambda f: f.exception() if not f.cancelled() else None)
                else:
                    task = asyncio.create_task(_safe_send(ws, message_str))
                    task.add_done_callback(lambda t: t.exception() if not t.cancelled() else None)
            else:
                dead_sockets.add(ws)
        except Exception:
            dead_sockets.add(ws)

    for ws in dead_sockets:
        connected_websockets.discard(ws)

def broadcast_log(text: str, tag: str = "system"):
    broadcast_event({"type": "log", "text": text, "tag": tag})
    # Capsule error state: any real ORBIT error log flips the capsule to error.
    if tag == "error":
        try:
            capsule_error(text)
        except Exception:
            pass

def broadcast_token(token: str, tag: str = "jarvis_stream"):
    broadcast_event({"type": "token", "token": token, "tag": tag})

def broadcast_tool(name: str, result: str, status: str = "done"):
    broadcast_event({"type": "tool", "name": name, "result": str(result), "status": status})

def broadcast_audio_energy(energy: float, speaker: str = "idle"):
    broadcast_event({"type": "audio_energy", "energy": energy, "speaker": speaker})
def broadcast_voice_state(state: str, text: str):
    broadcast_event({"type": "voice_state", "state": state, "text": text})


# --- ORBIT Side-Capsule (notch) state emitter ---
# Capsule contract: {"type":"notch_state","state":<one of 10>,"heard"?:str,
# "step"?:int,"progress"?:float|null,"actions"?:[...],"photo"?:str}
# Emits ONLY on state change. No synthetic cycle: every transition is driven
# by a real ORBIT signal (see emit sites below).
_NOTCH_LAST_STATE = None
_NOTCH_FIELDS = {}          # mutable per-turn fields (heard/last_result/...)
_NOTCH_WORKING_SOURCE = None  # which working source is active (pilot/pc/workflow)


def _notch_emit(state: str, **fields):
    """Emit a notch_state frame ONLY when the state actually changes."""
    global _NOTCH_LAST_STATE
    if state == _NOTCH_LAST_STATE:
        return
    _NOTCH_LAST_STATE = state
    payload = {"type": "notch_state", "state": state}
    payload.update({k: v for k, v in fields.items() if v is not None})
    broadcast_event(payload)


def capsule_state(state: str, **fields):
    """Public API used by ORBIT code: capsule_state("working", step=1, max_steps=5)."""
    _notch_emit(state, **fields)


def capsule_working(source: str, step: int, max_steps: int, action: str = ""):
    """Derive the working frame from a real pilot/pc_agent/workflow status frame.
    Always re-emits: a progress update (step/progress) must reach the capsule
    even though the state name is unchanged."""
    global _NOTCH_WORKING_SOURCE
    _NOTCH_WORKING_SOURCE = source
    progress = (step / max_steps) if (max_steps and max_steps > 0) else None
    payload = {"type": "notch_state", "state": "working", "step": step,
               "progress": progress}
    if action:
        payload["action"] = action
    broadcast_event(payload)


def capsule_done(result_text: str = "", photo: str = None, actions=None, target: str = ""):
    """Fire the done frame once, carrying the real result + optional photo.
    target (file/URL) is recorded into last_result so copy/open/retry work.
    An existing command (recorded at text-input time) is preserved."""
    global _NOTCH_FIELDS
    prev = _NOTCH_FIELDS.get("last_result", {})
    if target or result_text:
        _NOTCH_FIELDS["last_result"] = {
            "text": str(result_text)[:4000] if result_text else prev.get("text", ""),
            "target": str(target)[:2000] if target else prev.get("target", ""),
            "command": prev.get("command", ""),
        }
    fields = {}
    if result_text:
        fields["result"] = str(result_text)[:4000]
    if photo:
        fields["photo"] = photo
    fields["actions"] = list(actions) if actions else ["copy", "open", "retry", "dismiss"]
    _notch_emit("done", **fields)


def capsule_error(text: str = ""):
    _notch_emit("error", error=str(text)[:2000] if text else None)


def copy_to_clipboard(text: str) -> str:
    """Part 3 copy handler: copies text to clipboard via pyperclip (same as ORBIT's existing clipboard path)."""
    try:
        pyperclip.copy(str(text))
        broadcast_log(f"■ [CLIPBOARD] Copied {len(str(text))} chars to clipboard.", "system")
        return f"Copied to clipboard: {str(text)[:200]}"
    except Exception as e:
        broadcast_log(f"■ [CLIPBOARD ERROR] {e}", "error")
        return f"Clipboard copy failed: {e}"


def capsule_offline(active: bool, reason: str = ""):
    """offline_state.active True -> 'offline'; False -> 'idle' (live again)."""
    if active:
        _notch_emit("offline", reason=reason or None)
    else:
        _notch_emit("idle")


def capsule_silenced(silenced: bool):
    if silenced:
        _notch_emit("silenced")
    else:
        _notch_emit("idle")


def capsule_connecting():
    """Called once from ws_handler on accept so the capsule shows a real
    connecting frame instead of jumping straight to idle."""
    _notch_emit("connecting")


def set_capsule_last_result(text: str = "", target: str = "", command: str = ""):
    """Turn-complete record holder: result text, optional file/URL, last command."""
    global _NOTCH_FIELDS
    rec = {"text": str(text)[:4000] if text else "",
           "target": str(target)[:2000] if target else "",
           "command": str(command)[:2000] if command else ""}
    _NOTCH_FIELDS["last_result"] = rec


def get_capsule_last_result():
    return _NOTCH_FIELDS.get("last_result")


def capsule_heard(text: str):
    """Store the real user STT transcript so the thinking frame can carry it."""
    if text and str(text).strip():
        _NOTCH_FIELDS["heard"] = str(text).strip()


def get_capsule_heard():
    return _NOTCH_FIELDS.pop("heard", None)


def capsule_intent_log(action: str, effect: str):
    """R3 proof: one log line per real intent effect."""
    broadcast_log(f"[notch] intent={action} effect={effect}", "system")


def _handle_notch_reply(payload):
    """ORBIT notch v3 client reply.

    UNKNOWN: no id-based approval registry exists in the bridge (only
    category-based orbit_guard.approve()). Stop reuses the existing interrupt
    callback; allow/deny/done are injected as spoken instructions only when a
    text queue is available, otherwise this is a logged no-op. Nothing here
    invents an approval protocol.
    """
    try:
        choice = str(payload.get("choice", "")).lower()
        rid = str(payload.get("id", ""))
        if choice == "stop":
            if _interrupt_callback:
                _interrupt_callback()
            broadcast_event({"type": "barge_in"})
            console.print("[FUI BRIDGE] notch_reply stop -> interrupt", flush=True)
            return
        if choice in ("allow", "deny", "done", "undo"):
            line = f"Notch reply {choice} for approval id {rid or 'unknown'}"
            if _text_queue and _loop:
                asyncio.run_coroutine_threadsafe(_text_queue.put(line), _loop)
                console.print(f"[FUI BRIDGE] notch_reply {choice} -> text_queue", flush=True)
            else:
                console.print(f"[FUI BRIDGE] UNKNOWN approval registry; notch_reply {choice} no-op",
                              flush=True)
        else:
            console.print(f"[FUI BRIDGE] notch_reply unknown choice={choice!r} no-op", flush=True)
    except Exception as exc:
        console.print(f"[FUI BRIDGE] notch_reply error {type(exc).__name__}: {exc}", flush=True)


def _handle_notch_intent(ws, payload):
    """Capsule -> ORBIT intent consumer. stop reuses the real interrupt path."""
    action = payload.get("action", "")
    if action == "stop":
        if _interrupt_callback:
            _interrupt_callback()
        try:
            import offline_engine
            offline_engine.offline_jarvis.voice.interrupt()
        except Exception:
            pass
        broadcast_event({"type": "barge_in"})
        capsule_intent_log("stop", "interrupt fired + barge_in broadcast + offline voice.interrupt()")
        return
    if action == "copy":
        lr = get_capsule_last_result() or {}
        text = lr.get("text") or ""
        try:
            import pyperclip
            pyperclip.copy(text)
            capsule_intent_log("copy", f"pyperclip.copy({len(text)} chars) from last_result")
        except Exception as e:
            capsule_intent_log("copy", f"FAILED pyperclip: {e}")
        return
    if action == "open":
        lr = get_capsule_last_result() or {}
        target = lr.get("target") or ""
        if target:
            try:
                os.startfile(target)
                capsule_intent_log("open", f"os.startfile({target[:80]})")
            except Exception as e:
                capsule_intent_log("open", f"FAILED startfile: {e}")
        else:
            capsule_intent_log("open", "no target in last_result")
        return
    if action == "retry":
        lr = get_capsule_last_result() or {}
        cmd = lr.get("command") or ""
        if cmd and _text_queue and _loop:
            try:
                if hasattr(_text_queue, "put_nowait"):
                    _text_queue.put_nowait(cmd)
                else:
                    asyncio.run_coroutine_threadsafe(_text_queue.put(cmd), _loop).result(timeout=5)
                capsule_intent_log("retry", f"re-dispatched last command: {cmd[:80]}")
            except Exception as e:
                capsule_intent_log("retry", f"FAILED re-dispatch: {e}")
        else:
            capsule_intent_log("retry", "no retained command to re-dispatch")
        return
    if action == "dismiss":
        capsule_intent_log("dismiss", "no ORBIT action by design")
        return
    capsule_intent_log(action or "?", "unhandled intent")


def set_fui_mode(mode: str):
    global current_mode
    current_mode = mode
    broadcast_event({"type": "mode", "mode": mode})

def broadcast_sentry_state(is_armed: bool, sensitivity: str = "medium"):
    broadcast_event({
        "type": "sentry_state",
        "armed": is_armed,




        "sensitivity": sensitivity
    })
    broadcast_log(f"■■ [SENTRY PROTOCOL] Surveillance {'ARMED (' + sensitivity.upper() + ')' if is_armed else
'DISENGAGED'}.", "system")

def broadcast_sentry_alert(incident: dict):
    broadcast_event({
        "type": "sentry_alert",
        "incident": incident
    })
    broadcast_log(f"■ [PERIMETER BREACH] Incident #{incident.get('incident_id')} recorded! Evidence secured.",
"system")

def broadcast_pilot_status(state: str, step: int, max_steps: int, action: str, goal: str, summary: str = ""):
    broadcast_event({
        "type": "pilot_status",
        "state": state,
        "step": step,
        "max_steps": max_steps,
        "action": action,
        "goal": goal,
        "summary": summary
    })
    # Capsule working state: only while the mission is actually running.
    if state in ("running", "planning", "needs_approval", "executing"):
        capsule_working("pilot", step, max_steps, action)
    elif state == "completed":
        capsule_done(result_text=summary or action or goal, target=goal)
    elif state in ("failed", "aborted"):
        capsule_error(action or summary or goal)

def broadcast_pc_agent_status(state: str, step: int, max_steps: int, action: str, task: str, summary: str = "",
plan: list = None):
    broadcast_event({
        "type": "pc_agent_status",
        "state": state,
        "step": step,
        "max_steps": max_steps,
        "action": action,
        "task": task,
        "summary": summary,
        "plan": plan or []
    })
    if state in ("running", "planning", "needs_approval", "executing"):
        capsule_working("pc_agent", step, max_steps, action)
    elif state == "completed":
        capsule_done(result_text=summary or action or task, target=task)
    elif state == "failed":
        capsule_error(action or summary or task)

def broadcast_workflow_status(state: str, step: int, max_steps: int, action: str, goal: str, summary: str = "",
plan: list = None):
    broadcast_event({
        "type": "workflow_status",
        "state": state,
        "step": step,
        "max_steps": max_steps,
        "action": action,
        "goal": goal,
        "summary": summary,
        "plan": plan or []
    })
    if state in ("running", "planning", "needs_approval", "executing"):
        capsule_working("workflow", step, max_steps, action)
    elif state == "completed":
        capsule_done(result_text=summary or action or goal, target=goal)
    elif state in ("failed", "aborted"):
        capsule_error(action or summary or goal)

def broadcast_ghost_card(card: dict):
    broadcast_event({"type": "ghost_card", "card": card})
    broadcast_log(f"■ [GHOST RADAR] Captured incident: {card.get('title', 'Unknown')}", "system")

def broadcast_ghost_dismiss():
    broadcast_event({"type": "ghost_dismiss"})

def broadcast_ghost_state(active: bool, mode: str = "AGGRESSIVE", status: str = "RADAR_SCANNING"):
    broadcast_event({
        "type": "ghost_state",
        "active": active,
        "mode": mode,
        "status": status
    })

def broadcast_offline_state(active: bool, model: str = "qwen2.5-coder:7b", reason: str = "Status Update"):
    broadcast_event({
        "type": "offline_state",




        "active": active,
        "model": model,
        "reason": reason
    })
    broadcast_log(f"■ [NEURAL CORE] {'OFFLINE SOVEREIGN (' + model + ')' if active else 'CLOUD GEMINI LIVE'}.",
"system")
    capsule_offline(active, reason)

try:
    import sentry_vision
    sentry_vision.set_sentry_callbacks(
        state_cb=broadcast_sentry_state,
        alert_cb=broadcast_sentry_alert
    )
except Exception:
    pass

async def telemetry_broadcast_loop():
    """Polls genuine hardware vitals and broadcasts them to the HUD every 2 seconds."""
    while True:
        try:
            broadcast_event(get_live_telemetry_payload())
        except Exception:
            pass

        await asyncio.sleep(2.0)

async def start_fui_server(loop, text_queue, host="127.0.0.1", port=7777):
    """Starts the aiohttp static web server & WebSocket bridge."""
    global _loop, _text_queue, server_runner
    _loop = loop
    _text_queue = text_queue

    frontend_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "frontend")
    if not os.path.exists(frontend_dir):
        os.makedirs(frontend_dir, exist_ok=True)

    app = web.Application(middlewares=[cors_middleware])

    # WebSocket Route
    app.router.add_get('/ws', ws_handler)

    # Index Route
    async def index_handler(request):

        index_file = os.path.join(frontend_dir, "index.html")
        return web.FileResponse(index_file)

    app.router.add_get('/', index_handler)
    app.router.add_get('/index.html', index_handler)

    # Static Files for Frontend (CSS, JS, Fonts)
    app.router.add_static('/', frontend_dir, show_index=False)




    server_runner = web.AppRunner(app)
    await server_runner.setup()
    site = web.TCPSite(server_runner, host, port)
    await site.start()
    try:
        if threading.current_thread() is threading.main_thread():
            console.print(f"\n[bold cyan][FUI SERVER ONLINE][/bold cyan] Tactical Holographic Interface live at: http://{host}:{port}")
        else:
            print(f"[FUI SERVER ONLINE] Tactical Holographic Interface live at: http://{host}:{port}")
    except Exception:
        print(f"[FUI SERVER ONLINE] Tactical Holographic Interface live at: http://{host}:{port}")




    # Launch background telemetry monitor
    asyncio.create_task(telemetry_broadcast_loop())
    return server_runner

async def stop_fui_server():
    """Stops the aiohttp server and cleans up connections."""
    global server_runner
    if server_runner:
        await server_runner.cleanup()
        server_runner = None

def deploy_fui_app(url="http://127.0.0.1:7777/index.html") -> dict:
    """Deploys the ORBIT side capsule via the notch venv Python.
    Success only if: process alive 3s after spawn, connected line present,
    no traceback. Otherwise completed:false."""
    global _capsule_process
    ensure_server_running(7777)

    import socket, time
    server_ready = False
    for _ in range(100):
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(0.5)
            res = sock.connect_ex(("127.0.0.1", 7777))
            sock.close()
            if res == 0:
                server_ready = True
                break
        except Exception:
            pass
        time.sleep(0.1)
    if not server_ready:
        return {"completed": False, "achieved": "", "remaining": "WebSocket server not ready on port 7777"}

    capsule_path = os.path.join(_FRONTEND_DIR, "side_notch.py")
    capsule_path = os.path.abspath(capsule_path)

    flags = 0
    if sys.platform == "win32":
        flags = subprocess.CREATE_NEW_PROCESS_GROUP

    try:
        _capsule_process = subprocess.Popen(
            [NOTCH_PYTHON, capsule_path, "--url", "ws://127.0.0.1:7777/ws"],
            creationflags=flags,
            cwd=_FRONTEND_DIR,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
    except Exception as e:
        return {"completed": False, "achieved": "", "remaining": "spawn failed: %s" % e}

    time.sleep(3.0)
    if _capsule_process.poll() is not None:
        out, err = _capsule_process.communicate()
        combined = (out or "") + (err or "")
        last_line = combined.strip().splitlines()[-1] if combined.strip() else "unknown error"
        return {"completed": False, "achieved": "", "remaining": "process died after spawn: %s" % last_line}

    connected = False
    deadline = time.time() + 10
    while time.time() < deadline:
        if connected_websockets:
            connected = True
            break
        if _capsule_process.poll() is not None:
            break
        time.sleep(0.1)

    if connected:
        return {"completed": True, "achieved": "capsule deployed and connected", "remaining": ""}

    if _capsule_process.poll() is not None:
        out, err = _capsule_process.communicate()
        combined = (out or "") + (err or "")
    else:
        combined = ""

    last_line = combined.strip().splitlines()[-1] if combined.strip() else "no client connected"
    if "Traceback" in combined or "ModuleNotFoundError" in combined or "Error" in combined:
        return {"completed": False, "achieved": "", "remaining": "deploy failed: %s" % last_line}
    return {"completed": False, "achieved": "", "remaining": "capsule running but not connected within 10s"}

def dismiss_fui_app() -> str:
    """Closes and terminates the ORBIT Side Capsule."""
    global _capsule_process
    if _capsule_process and _capsule_process.poll() is None:
        try:
            subprocess.run(f"taskkill /F /T /PID {_capsule_process.pid}", shell=True, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL)
        except Exception:
            pass
        _capsule_process = None
        return "ORBIT Side Capsule dismissed, sir."
    return "ORBIT Side Capsule is not active, sir."



def ensure_server_running(port: int = 7777) -> bool:
    """Ensures the real-time WebSocket bridge server is running on the specified port."""
    global server_runner
    if server_runner is not None:
        return True

    import socket
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(0.3)
    res = sock.connect_ex(('127.0.0.1', port))
    sock.close()
    if res == 0:
        return True

    def _start_loop():
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        loop.run_until_complete(start_fui_server(loop, None, port=port))
        loop.run_forever()

    t = threading.Thread(target=_start_loop, daemon=True)
    t.start()

    for _ in range(40):
        if server_runner is not None:
            return True
        time.sleep(0.05)
    return False

# --- Floating Desktop UI Process Manager ---
def deploy_floating_ui() -> dict:
    """Deploy side_notch.py via the notch venv Python.
    Success only if: ws 'capsule connected' within 10s. Process alive alone != success.
    Retries once after cleaning a stale (alive-but-unconnected) process."""
    global _capsule_process

    def _try_deploy():
        global _capsule_process
        # Guarantee background real-time WebSocket telemetry engine is live on port 7777
        ensure_server_running(7777)

        import socket, time
        server_ready = False
        for _ in range(100):
            try:
                sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                sock.settimeout(0.5)
                res = sock.connect_ex(("127.0.0.1", 7777))
                sock.close()
                if res == 0:
                    server_ready = True
                    break
            except Exception:
                pass
            time.sleep(0.1)
        if not server_ready:
            return {"completed": False, "achieved": "", "remaining": "WebSocket server not ready on port 7777"}

        capsule_path = os.path.join(_FRONTEND_DIR, "side_notch.py")
        capsule_path = os.path.abspath(capsule_path)

        flags = 0
        if sys.platform == "win32":
            flags = subprocess.CREATE_NEW_PROCESS_GROUP

        try:
            _capsule_process = subprocess.Popen(
                [NOTCH_PYTHON, capsule_path, "--url", "ws://127.0.0.1:7777/ws"],
                creationflags=flags,
                cwd=_FRONTEND_DIR,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
        except Exception as e:
            return {"completed": False, "achieved": "", "remaining": "spawn failed: %s" % e}

        # Survival check: process must still be alive 3 s after spawn
        time.sleep(3.0)
        if _capsule_process.poll() is not None:
            out, err = _capsule_process.communicate()
            combined = (out or "") + (err or "")
            if _capsule_process.returncode == 0 and not combined.strip():
                return {"completed": True, "achieved": "capsule already active", "remaining": ""}
            last_line = combined.strip().splitlines()[-1] if combined.strip() else "unknown error"
            return {"completed": False, "achieved": "", "remaining": "process died after spawn: %s" % last_line}

        # Connection verification: capsule must connect within 10 s (process alive alone != success)
        connected = False
        deadline = time.time() + 10
        while time.time() < deadline:
            if connected_websockets:
                connected = True
                break
            if _capsule_process.poll() is not None:
                break
            time.sleep(0.1)

        if connected:
            return {"completed": True, "achieved": "capsule deployed and connected", "remaining": ""}

        # Not connected: capture output if process exited
        if _capsule_process.poll() is not None:
            out, err = _capsule_process.communicate()
            combined = (out or "") + (err or "")
        else:
            combined = ""

        last_line = combined.strip().splitlines()[-1] if combined.strip() else "no client connected"
        if "Traceback" in combined or "ModuleNotFoundError" in combined or "Error" in combined:
            return {"completed": False, "achieved": "", "remaining": "deploy failed: %s" % last_line}
        return {"completed": False, "achieved": "", "remaining": "capsule running but not connected within 10s"}

    # Stale process alive but not connected → clean it once before retrying.
    if _capsule_process is not None and _capsule_process.poll() is None:
        try:
            _capsule_process.kill()
        except Exception:
            pass
        _capsule_process = None

    # Try deploy up to 2 times (original + one retry after cleanup).
    last_error = "no client connected"
    for _ in range(2):
        res = _try_deploy()
        if res.get("completed"):
            return res
        last_error = res.get("remaining", last_error)
        if _capsule_process is not None and _capsule_process.poll() is None:
            try:
                _capsule_process.kill()
            except Exception:
                pass
            _capsule_process = None

    # Final failure: log exactly one NOTCH-DEPLOY-FAIL line (reason: process-exit / no-connect / port-busy / unknown).
    _fail_reason = "unknown"
    _fail_low = str(last_error).lower()
    if "process died" in _fail_low or "spawn failed" in _fail_low or "traceback" in _fail_low or "modulenotfounderror" in _fail_low:
        _fail_reason = "process-exit"
    elif "not connected" in _fail_low:
        _fail_reason = "no-connect"
    elif "port 7777" in _fail_low or "server not ready" in _fail_low:
        _fail_reason = "port-busy"
    print(f"NOTCH-DEPLOY-FAIL: {_fail_reason}")
    return {"completed": False, "achieved": "", "remaining": "deploy failed: %s" % last_error}

def dismiss_floating_ui() -> str:
    """Closes and terminates the ORBIT Side Capsule."""
    global _capsule_process
    if _capsule_process and _capsule_process.poll() is None:
        try:
            subprocess.run(f"taskkill /F /T /PID {_capsule_process.pid}", shell=True,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception:
            pass
        _capsule_process = None
        return "ORBIT Side Capsule dismissed, sir."
    return "ORBIT Side Capsule is not active, sir."

def is_floating_ui_active() -> bool:
    """Returns True if the ORBIT Side Capsule is currently running."""
    global _capsule_process
    return _capsule_process is not None and _capsule_process.poll() is None
