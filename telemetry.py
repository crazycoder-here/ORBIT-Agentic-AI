"""
telemetry.py
Desktop telemetry for ORBIT: structured vitals, rolling history, alerts.
Builds on hardware_control (no duplication).
"""
import json
import time
import threading
from pathlib import Path
from datetime import datetime, timedelta
from dotenv import load_dotenv
from core.paths import TELEMETRY_PATH

load_dotenv()

import psutil

try:
    from hardware_control import (
        get_cpu_temperature,
        get_nvidia_gpu_telemetry,
        get_battery_status,
    )
except Exception:
    def get_cpu_temperature():
        return None
    def get_nvidia_gpu_telemetry():
        return "Offline", "0%"
    def get_battery_status():
        return "unknown"

RETENTION_DAYS = 7

_sampler_thread = None
_sampler_stop = threading.Event()
_alert_state = set()  # active alert keys currently triggered
_history = []


def _disk_info():
    out = []
    for p in psutil.disk_partitions(all=False):
        try:
            u = psutil.disk_usage(p.mountpoint)
            out.append({
                "mount": p.mountpoint,
                "total_gb": round(u.total / (1024**3), 1),
                "free_gb": round(u.free / (1024**3), 1),
                "percent_free": round(100 - u.percent, 1),
            })
        except Exception:
            continue
    return out


def _top_processes(by="cpu", n=5):
    procs = []
    for p in psutil.process_iter(["pid", "name", "cpu_percent", "memory_percent"]):
        try:
            procs.append(p.info)
        except Exception:
            continue
    key = "cpu_percent" if by == "cpu" else "memory_percent"
    procs.sort(key=lambda x: x.get(key) or 0, reverse=True)
    return [{"pid": p["pid"], "name": p["name"], key: round(p.get(key) or 0, 1)} for p in procs[:n]]


def sample() -> dict:
    cpu = psutil.cpu_percent(interval=0.1)
    mem = psutil.virtual_memory()
    net = psutil.net_io_counters()
    disks = _disk_info()
    cpu_temp = get_cpu_temperature()
    gpu_temp, gpu_load = get_nvidia_gpu_telemetry()
    battery = psutil.sensors_battery()
    rec = {
        "ts": time.time(),
        "iso": datetime.now().isoformat(timespec="seconds"),
        "cpu_percent": cpu,
        "cpu_temp_c": cpu_temp,
        "ram_percent": mem.percent,
        "ram_used_gb": round(mem.used / (1024**3), 2),
        "ram_total_gb": round(mem.total / (1024**3), 2),
        "gpu_temp": gpu_temp,
        "gpu_load": gpu_load,
        "disks": disks,
        "net_sent_mb": round(net.bytes_sent / (1024**2), 2),
        "net_recv_mb": round(net.bytes_recv / (1024**2), 2),
        "battery_percent": int(battery.percent) if battery else None,
        "charging": bool(battery.power_plugged) if battery else None,
        "top_cpu": _top_processes("cpu", 5),
        "top_ram": _top_processes("ram", 5),
    }
    _history.append(rec)
    if len(_history) > 10000:
        del _history[:1000]
    _append_history(rec)
    _trim_history()
    return rec


def _append_history(rec):
    try:
        TELEMETRY_PATH.parent.mkdir(parents=True, exist_ok=True)
        with open(TELEMETRY_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec) + "\n")
    except Exception:
        pass


def _trim_history():
    try:
        if not TELEMETRY_PATH.exists():
            return
        cutoff = time.time() - RETENTION_DAYS * 86400
        lines = TELEMETRY_PATH.read_text(encoding="utf-8").splitlines()
        kept = []
        for ln in lines:
            try:
                r = json.loads(ln)
                if r.get("ts", 0) >= cutoff:
                    kept.append(ln)
            except Exception:
                kept.append(ln)
        TELEMETRY_PATH.write_text("\n".join(kept) + ("\n" if kept else ""), encoding="utf-8")
    except Exception:
        pass


def load_history():
    global _history
    _history = []
    if not TELEMETRY_PATH.exists():
        return
    for ln in TELEMETRY_PATH.read_text(encoding="utf-8").splitlines():
        try:
            _history.append(json.loads(ln))
        except Exception:
            continue


def latest():
    if _history:
        return _history[-1]
    return sample()


def system_status() -> str:
    r = latest()
    cpu = r["cpu_percent"]
    ram = r["ram_percent"]
    disks = r["disks"]
    disk_str = ", ".join(f"{d['mount']} {d['percent_free']}% free" for d in disks) if disks else "n/a"
    gpu = r["gpu_temp"]
    bat = r["battery_percent"]
    bat_str = f"{bat}%" if bat is not None else "AC"
    return (
        f"CPU {cpu}%, RAM {ram}%, GPU {gpu}, disks: {disk_str}, battery {bat_str}, sir."
    )


def check_alerts(media_playing=False, dnd=False):
    """Return list of NEW alert messages (speak once per condition)."""
    global _alert_state
    if dnd or media_playing:
        return []
    r = latest()
    new_alerts = []
    # disk
    for d in r.get("disks", []):
        key = f"disk:{d['mount']}"
        if d["percent_free"] < 10:
            if key not in _alert_state:
                _alert_state.add(key)
                new_alerts.append(f"Disk {d['mount']} has less than 10 percent free space, sir.")
        else:
            _alert_state.discard(key)
    # ram sustained
    key = "ram"
    if r["ram_percent"] > 90:
        if key not in _alert_state:
            _alert_state.add(key)
            new_alerts.append("RAM usage is above 90 percent, sir.")
    else:
        _alert_state.discard(key)
    # cpu/gpu temp
    ct = r.get("cpu_temp_c")
    if isinstance(ct, (int, float)) and ct >= 90:
        key = "cpu_temp"
        if key not in _alert_state:
            _alert_state.add(key)
            new_alerts.append(f"CPU temperature is high at {ct} degrees, sir.")
    else:
        _alert_state.discard("cpu_temp")
    gt = r.get("gpu_temp")
    try:
        gv = float(str(gt).replace("°C", "").replace("C", "").strip())
        if gv >= 85:
            key = "gpu_temp"
            if key not in _alert_state:
                _alert_state.add(key)
                new_alerts.append(f"GPU temperature is high at {gv} degrees, sir.")
        else:
            _alert_state.discard("gpu_temp")
    except Exception:
        pass
    return new_alerts


def start_sampler(interval=30):
    global _sampler_thread
    if _sampler_thread and _sampler_thread.is_alive():
        return
    _sampler_stop.clear()
    def loop():
        while not _sampler_stop.is_set():
            try:
                sample()
            except Exception:
                pass
            _sampler_stop.wait(interval)
    _sampler_thread = threading.Thread(target=loop, daemon=True)
    _sampler_thread.start()


def stop_sampler():
    _sampler_stop.set()


load_history()

def log_timing(label, ms):
    try:
        import json, datetime
        rec = {'ts': time.time(), 'iso': datetime.datetime.now().isoformat(timespec='seconds'), 'type': 'timing', 'label': label, 'ms': ms}
        with open(TELEMETRY_PATH, 'a', encoding='utf-8') as f:
            f.write(json.dumps(rec) + chr(10))
    except Exception:
        pass

def latency_report():
    timings = []
    if not TELEMETRY_PATH.exists():
        return {'count': 0, 'avg_ms': None}
    import json
    for ln in TELEMETRY_PATH.read_text(encoding='utf-8').splitlines():
        try:
            r = json.loads(ln)
            if r.get('type') == 'timing':
                timings.append(r.get('ms', 0))
        except Exception:
            continue
    if not timings:
        return {'count': 0, 'avg_ms': None}
    return {'count': len(timings), 'avg_ms': round(sum(timings)/len(timings), 1)}
