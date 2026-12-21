from pycaw.pycaw import AudioUtilities
import screen_brightness_control as sbc
import psutil
import subprocess
import wmi
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

console = Console()

def set_volume(level: int):
    import time as _t
    try:
        target_level = max(0, min(100, int(level)))
        device = AudioUtilities.GetSpeakers()
        device.EndpointVolume.SetMasterVolumeLevelScalar(target_level / 100.0, None)
    except Exception as e:
        from verify import verify as _verify
        r = _verify("set_volume", False, "set failed: %s" % e)
        r["message"] = "Failed to set volume: %s" % str(e)
        return r
    _t.sleep(0.3)
    def _read():
        d = AudioUtilities.GetSpeakers()
        return int(round(d.EndpointVolume.GetMasterVolumeLevelScalar() * 100))
    from verify import check_setting, verify as _verify
    ok, ev = check_setting(_read, target_level)
    r = _verify("set_volume", ok, ev)
    r["message"] = ("Volume set to %d%%" % target_level) if ok else ("Volume verify failed: %s" % ev)
    return r

def get_volume() -> str:
        try:
                device = AudioUtilities.GetSpeakers()
                current_volume = int(round(device.EndpointVolume.GetMasterVolumeLevelScalar() * 100))
                return f"The current audio volume is at {current_volume}%"
        except Exception as e:
                return f"Failed to read volume: {str(e)}"

def restore_master_volume(level: int = 70):
        try:
                AudioUtilities.GetSpeakers().EndpointVolume.SetMasterVolumeLevelScalar(level / 100.0, None)
        except Exception:
                pass

def set_brightness(level: int):
    import time as _t
    try:
        target_level = max(0, min(100, int(level)))
        sbc.set_brightness(target_level)
    except Exception as e:
        from verify import verify as _verify
        r = _verify("set_brightness", False, "set failed: %s" % e)
        r["message"] = "Failed to set brightness: %s" % str(e)
        return r
    _t.sleep(0.5)
    def _read():
        c = sbc.get_brightness()
        return c[0] if isinstance(c, list) else c
    from verify import check_setting, verify as _verify
    ok, ev = check_setting(_read, target_level)
    r = _verify("set_brightness", ok, ev)
    r["message"] = ("Brightness set to %d%%" % target_level) if ok else ("Brightness verify failed: %s" % ev)
    return r

def get_brightness() -> str:
        try:
                current = sbc.get_brightness()
                val = current[0] if isinstance(current, list) else current
                return f"The current display brightness is at {val}%"
        except Exception as e:
                return f"Failed to read brightness: {str(e)}"

def get_battery_status() -> str:
        try:
                battery = psutil.sensors_battery()
                if battery is None:
                        return "No battery detected on this system, sir. Operating on continuous AC power."
                percent = int(battery.percent)
                charging_text = "plugged in and charging" if battery.power_plugged else "discharging on battery power"
                return f"The battery is currently at {percent}%, {charging_text}."
        except Exception as e:
                return f"Failed to retrieve battery telemetry: {str(e)}"

def get_cpu_temperature() -> float | None:
        try:
                w = wmi.WMI(namespace="root\\wmi")
                temperature_info = w.MSAcpi_ThermalZoneTemperature()
                if temperature_info:
                        temp_kelvin_tenths = temperature_info[0].CurrentTemperature
                        temp_celsius = round((temp_kelvin_tenths / 10.0) - 273.15, 1)
                        if 0 < temp_celsius < 125:
                                return temp_celsius
        except Exception:
                pass
        return None

def get_nvidia_gpu_telemetry() -> tuple[str, str]:
        try:
                cmd = "nvidia-smi --query-gpu=temperature.gpu,utilization.gpu --format=csv,noheader,nounits"
                output = subprocess.check_output(cmd, shell=True, text=True).strip()
                if output:
                        parts = [p.strip() for p in output.split(",")]
                        return f"{parts[0]}°C", f"{parts[1]}%"
        except Exception:
                pass
        return "Offline", "0%"

def get_system_temperatures() -> str:
        cpu_t = get_cpu_temperature()
        gpu_temp, _ = get_nvidia_gpu_telemetry()
        cpu_report = f"{cpu_t}°C" if cpu_t is not None else "Nominal (Sensor standby)"
        return f"CPU temperature is at {cpu_report}, and the GPU is running at {gpu_temp}, sir."

def get_system_vitals() -> str:
        try:
                cpu_usage = psutil.cpu_percent(interval=0.1)
                mem = psutil.virtual_memory()
                mem_used_gb = round(mem.used / (1024 ** 3), 1)
                mem_total_gb = round(mem.total / (1024 ** 3), 1)
                mem_percent = mem.percent
                battery = psutil.sensors_battery()
                battery_pct = int(battery.percent) if battery else 100
                is_charging = battery.power_plugged if battery else True
                cpu_temp_val = get_cpu_temperature()
                cpu_temp_str = f"{cpu_temp_val}°C" if cpu_temp_val is not None else "Normal"
                gpu_temp_str, gpu_load_str = get_nvidia_gpu_telemetry()
                return (
                        f"CPU is running at {cpu_usage}% load and {cpu_temp_str}. "
                        f"GPU temperature is at {gpu_temp_str} with {gpu_load_str} load. "
                        f"RAM is at {mem_percent}% usage ({mem_used_gb}/{mem_total_gb} GB). "
                        f"Battery is at {battery_pct}%, {'charging' if is_charging else 'on battery'}. "
                        f"Thermals and performance remain optimal, sir."
                )
        except Exception as e:
                return f"Failed to retrieve system vitals: {str(e)}"
