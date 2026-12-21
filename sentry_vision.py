import os
import sys
import time
import json
import datetime
import threading
import cv2
import winsound
from PIL import Image
from dotenv import load_dotenv
from rich.console import Console
if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass
load_dotenv()
console = Console()
def _safe_log(text: str, style: str = ""):
    try:
        if style:
            console.print(f"[{style}]{text}[/{style}]")
        else:
            console.print(text)
    except Exception:
        clean_text = text.encode("ascii", "replace").decode("ascii")
        print(clean_text)
# Secure Keyring / Env integration
try:
    from Setup import get_or_prompt_api_key
    API_KEY = get_or_prompt_api_key()
except Exception:
    API_KEY = os.getenv("GOOGLE_API_KEY")
try:
    from team_agents import call_groq_vision_pool, GROQ_MODEL_VISION
except Exception:
    call_groq_vision_pool = None
    GROQ_MODEL_VISION = os.getenv("GROQ_MODEL_VISION", "meta-llama/llama-4-scout-17b-16e-instruct")
GROQ_FALLBACK_VISION = "llama-3.3-70b-versatile"
# Desktop storage directory for Sentry surveillance logs & snapshots
DESKTOP_DIR = os.path.join(os.path.expanduser("~"), "Desktop")
SENTRY_DIR = os.path.join(DESKTOP_DIR, "Orbit_Sentry")
SENTRY_LOG_FILE = os.path.join(SENTRY_DIR, "sentry_security_log.json")
# Sentry State
sentry_active = False
sentry_thread = None
sentry_lock = threading.Lock()
sentry_session_breaches = 0
sentry_sensitivity_thresholds = {
    "low": 4500,     # Large movement (entire body walking past)
    "medium": 2500,  # Standard room movement / approaching desk
    "high": 1200     # Subtle movement / hand reaching for keyboard
}
# Bridge callbacks (injected by fui_bridge or agent)
_fui_sentry_callback = None
_fui_alert_callback = None
def set_sentry_callbacks(state_cb=None, alert_cb=None):
    global _fui_sentry_callback, _fui_alert_callback
    if state_cb:
        _fui_sentry_callback = state_cb
    if alert_cb:

        _fui_alert_callback = alert_cb
def _ensure_sentry_dir():
    if not os.path.exists(SENTRY_DIR):
        try:
            os.makedirs(SENTRY_DIR, exist_ok=True)
        except Exception:
            pass
def _play_sentry_arm_sound():
    try:
        winsound.Beep(800, 100)
        winsound.Beep(1200, 100)
        winsound.Beep(1600, 150)
    except Exception:
        pass
def _play_sentry_breach_sound():
    try:
        for _ in range(3):
            winsound.Beep(2400, 80)
            time.sleep(0.04)
            winsound.Beep(1800, 100)
            time.sleep(0.04)
    except Exception:
        pass
def _play_sentry_disarm_sound():
    try:
        winsound.Beep(1600, 100)
        winsound.Beep(1200, 100)
        winsound.Beep(800, 150)
    except Exception:
        pass
def capture_hardware_frame(device_index: int = 0, warmup_frames: int = 3):
    """
    Safely captures a crisp BGR frame from the hardware camera.
    Releases hardware resource immediately to prevent device locking.
    """
    cap = cv2.VideoCapture(device_index, cv2.CAP_DSHOW if sys.platform == "win32" else cv2.CAP_ANY)
    if not cap.isOpened():
        cap = cv2.VideoCapture(device_index)
        if not cap.isOpened():
            return None
    try:
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)

        # Flush initial dark/auto-exposure transient frames
        for _ in range(warmup_frames):
            cap.read()

        ret, frame = cap.read()
        if ret and frame is not None:
            return frame
        return None
    finally:
        cap.release()
def inspect_physical_world(prompt: str = "Analyze what is visible in front of the camera, sir.") -> str:
    """
    Captures a high-resolution frame from the physical camera and inspects the physical world,
    objects held by the user, documents, handwriting, hardware, or room environment.
    Uses Gemini 3.8 Flash multimodal vision.
    """
    try:
        _safe_log("[OPTICAL VISION] Capturing physical frame from camera...", "bold cyan")
        frame = capture_hardware_frame()
        if frame is None:

            return "Unable to access optical sensors, sir. Please verify the hardware webcam is connected and not in use by another application."
        # Convert to RGB PIL Image
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        pil_img = Image.fromarray(rgb)
        system_instruction = (
            "You are ORBIT, a sophisticated AI assistant created and built by Mukul Yadav. "
            "You have just captured a live optical snapshot from the user's physical camera. "
            f"User command: '{prompt}'. "
            "Examine the physical scene carefully. If the user is holding an object, book, phone, note, circuit, or device, "
            "identify and analyze it precisely. If the user asks about their appearance, posture, or physical environment, "
            "provide an articulate, respectful, and observant response. "
            "Always address the user as 'sir'. "
            "Keep your response concise, natural, and crisp in 2 to 3 sentences suitable for speech. "
            "Do NOT use markdown headers or bullet points."
        )
        result_text = None
        if call_groq_vision_pool is not None:
            result_text = call_groq_vision_pool(GROQ_MODEL_VISION, system_instruction, pil_img)
            if isinstance(result_text, str) and result_text.startswith("ERROR"):
                time.sleep(3)
                result_text = call_groq_vision_pool(GROQ_FALLBACK_VISION, system_instruction, pil_img)
        if not result_text or (isinstance(result_text, str) and result_text.startswith("ERROR")):
            result_text = "Optical frame captured, but visual analysis yielded no definitive data, sir."
        else:
            result_text = result_text.strip()
        return result_text
    except Exception as e:
        _safe_log(f"[OPTICAL ERROR] {e}", "bold red")
        return f"Optical vision analysis encountered an anomaly, sir: {str(e)}"
def capture_camera_snapshot(save_to_desktop: bool = True) -> str:
    """
    Captures a clean high-resolution snapshot from the camera, stamps it with
    a cyberpunk HUD timestamp, and saves it to the Desktop.
    """
    try:
        frame = capture_hardware_frame()
        if frame is None:
            return "Unable to capture snapshot, sir. Camera sensor is unavailable."
        _ensure_sentry_dir()
        timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        display_time = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S IST")

        # Add tactical HUD overlay to frame
        h, w = frame.shape[:2]
        cv2.rectangle(frame, (10, 10), (w - 10, h - 10), (0, 229, 255), 2)
        cv2.putText(frame, f"ORBIT OPTICAL CAPTURE // {display_time}", (25, 40),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 229, 255), 2, cv2.LINE_AA)
        cv2.putText(frame, "STATUS: NOMINAL // RESOLUTION: 1280x720", (25, h - 25),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 128), 1, cv2.LINE_AA)
        filename = f"Orbit_Snap_{timestamp}.jpg"
        save_path = os.path.join(SENTRY_DIR if save_to_desktop else DESKTOP_DIR, filename)
        cv2.imwrite(save_path, frame)
        return f"Optical snapshot successfully captured and secured at: {save_path}"
    except Exception as e:
        return f"Failed to record optical snapshot: {e}"
def _sentry_surveillance_worker(sensitivity: str = "medium"):
    """
    Background daemon running low-overhead motion detection and perimeter breach monitoring.
    Analyzes differential frames every 300ms (~3.3 FPS), keeping CPU consumption < 1%.
    """
    global sentry_active, sentry_session_breaches
    _ensure_sentry_dir()

    threshold_val = sentry_sensitivity_thresholds.get(sensitivity.lower(), 2500)
    cap = cv2.VideoCapture(0, cv2.CAP_DSHOW if sys.platform == "win32" else cv2.CAP_ANY)
    if not cap.isOpened():
        cap = cv2.VideoCapture(0)
        if not cap.isOpened():
            _safe_log("[SENTRY ERROR] Unable to open camera for surveillance.", "bold red")
            sentry_active = False

            return
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
    # Let sensor adjust
    for _ in range(5):
        cap.read()
    prev_gray = None
    cooldown_until = 0.0
    try:
        while sentry_active:
            ret, frame = cap.read()
            if not ret or frame is None:
                time.sleep(0.3)
                continue
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            gray = cv2.GaussianBlur(gray, (21, 21), 0)
            if prev_gray is None:
                prev_gray = gray
                time.sleep(0.3)
                continue
            frame_diff = cv2.absdiff(prev_gray, gray)
            thresh = cv2.threshold(frame_diff, 25, 255, cv2.THRESH_BINARY)[1]
            thresh = cv2.dilate(thresh, None, iterations=2)
            contours, _ = cv2.findContours(thresh.copy(), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            motion_detected = False
            breach_boxes = []
            for c in contours:
                if cv2.contourArea(c) > threshold_val:
                    motion_detected = True
                    (x, y, w, h) = cv2.boundingRect(c)
                    breach_boxes.append((x, y, w, h))
            now = time.time()
            if motion_detected and (now > cooldown_until):
                # Trigger Perimeter Breach Protocol
                cooldown_until = now + 4.0  # 4 second cooldown between snapshots
                sentry_session_breaches += 1

                timestamp_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                file_stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
                snap_filename = f"breach_{file_stamp}.jpg"
                snap_path = os.path.join(SENTRY_DIR, snap_filename)
                # Draw tactical red intruder bounding boxes & timestamp
                annotated = frame.copy()
                for (x, y, w, h) in breach_boxes:
                    cv2.rectangle(annotated, (x, y), (x + w, y + h), (0, 0, 255), 2)
                    cv2.putText(annotated, "PERIMETER TARGET", (x, max(15, y - 8)),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 0, 255), 1, cv2.LINE_AA)

                cv2.rectangle(annotated, (0, 0), (640, 32), (0, 0, 180), -1)
                cv2.putText(annotated, f"WARNING: SENTRY BREACH // {timestamp_str}", (10, 22),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 2, cv2.LINE_AA)
                cv2.imwrite(snap_path, annotated)
                # Append to security log
                log_entry = {
                    "incident_id": sentry_session_breaches,
                    "timestamp": timestamp_str,
                    "evidence_image": snap_path,
                    "sensitivity": sensitivity,
                    "targets_tracked": len(breach_boxes)
                }

                try:
                    os.makedirs(SENTRY_DIR, exist_ok=True)
                    logs = []
                    if os.path.exists(SENTRY_LOG_FILE):

                        with open(SENTRY_LOG_FILE, "r", encoding="utf-8") as f:
                            logs = json.load(f)
                    logs.append(log_entry)
                    with open(SENTRY_LOG_FILE, "w", encoding="utf-8") as f:
                        json.dump(logs, f, indent=2)
                except Exception:
                    pass
                _safe_log(f"[PERIMETER BREACH DETECTED] Incident #{sentry_session_breaches} logged -> {snap_path}", "bold red")

                # Audio & FUI Notifications
                threading.Thread(target=_play_sentry_breach_sound, daemon=True).start()
                if _fui_alert_callback:
                    try:
                        _fui_alert_callback(log_entry)
                    except Exception:
                        pass
            prev_gray = gray
            time.sleep(0.3)
    finally:
        cap.release()
        _safe_log("[SENTRY CORE] Surveillance background thread cleanly terminated.", "dim cyan")
def activate_sentry_mode(sensitivity: str = "medium") -> str:
    """
    Activates Autonomous Sentry Protocol (Lab Defense).
    ORBIT begins continuous background room surveillance using the optical sensor.
    Any intruder or movement detected logs high-res evidence photos, alerts the HUD,
    and records an incident entry in Desktop/Orbit_Sentry/.
    """
    global sentry_active, sentry_thread, sentry_session_breaches
    with sentry_lock:
        if sentry_active:
            return "Sentry Mode is already actively guarding the perimeter, sir."
        _ensure_sentry_dir()
        sentry_active = True
        sentry_session_breaches = 0
        sentry_thread = threading.Thread(
            target=_sentry_surveillance_worker,
            args=(sensitivity,),
            daemon=True
        )
        sentry_thread.start()
    _play_sentry_arm_sound()
    if _fui_sentry_callback:
        try:
            _fui_sentry_callback(True, sensitivity)
        except Exception:
            pass
    _safe_log(f"[SENTRY PROTOCOL ARMED] Sensitivity: {sensitivity.upper()} | Surveillance Online.", "bold yellow")
    return (
        f"Autonomous Sentry Protocol armed with {sensitivity} sensitivity, sir. "
        "Perimeter surveillance is actively monitoring your workstation. "
        "Any movement or personnel approaching will be logged with optical evidence."
    )
def deactivate_sentry_mode() -> str:
    """
    Deactivates Sentry Protocol, disarming background room surveillance.
    Summarizes all perimeter breach incidents captured during the surveillance session.
    """
    global sentry_active, sentry_thread, sentry_session_breaches
    with sentry_lock:
        if not sentry_active:
            return "Sentry surveillance is not currently active, sir."
        sentry_active = False
    _play_sentry_disarm_sound()
    if _fui_sentry_callback:
        try:

            _fui_sentry_callback(False, "standby")
        except Exception:
            pass
    breaches = sentry_session_breaches
    _safe_log(f"[SENTRY DISENGAGED] Session concluded with {breaches} breach incidents.", "bold green")
    if breaches == 0:
        return "Surveillance disengaged, sir. All perimeter sectors remained completely secure with zero incidents detected."
    else:
        return (
            f"Surveillance disengaged, sir. Attention: {breaches} perimeter breach incident{'s were' if breaches > 1 else ' was'} "
            f"detected while you were away. Photographic evidence and timestamps have been logged to the Orbit_Sentry folder on your Desktop."
        )
def get_sentry_security_report() -> str:
    """
    Reads and summarizes the Orbit Sentry security log and recent breach incidents.
    """
    if not os.path.exists(SENTRY_LOG_FILE):
        return "No prior security breaches on record, sir. All sectors are clean."
    try:
        with open(SENTRY_LOG_FILE, "r", encoding="utf-8") as f:
            logs = json.load(f)
        if not logs:
            return "Security log is currently clear with zero recorded perimeter breaches, sir."
        total = len(logs)
        recent = logs[-3:]
        details = []
        for entry in recent:
            details.append(f"Incident #{entry['incident_id']} at {entry['timestamp']} (Targets: {entry['targets_tracked']})")
        return (
            f"Security report: {total} total perimeter breach incident{'s' if total > 1 else ''} on file. "
            f"Most recent activity: {'; '.join(details)}. Full photographic evidence is preserved in Orbit_Sentry on your Desktop, sir."
        )
    except Exception as e:
        return f"Unable to read security dossier: {e}"
def check_user_presence() -> str:
    """
    Performs a rapid optical pulse to verify whether the user is present in front of the workstation.
    Uses multimodal vision for high-accuracy presence and posture verification.
    """
    try:
        frame = capture_hardware_frame(warmup_frames=2)
        if frame is None:
            return "Optical sensors are offline, sir."
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        pil_img = Image.fromarray(rgb)
        prompt = (
            "Determine if a person / user is seated or standing in front of the workstation camera. "
            "Respond in 1 short sentence starting with 'Yes sir' if present (mention posture briefly), "
            "or 'No sir, the workstation appears unoccupied' if no one is in view."
        )
        result = None
        if call_groq_vision_pool is not None:
            result = call_groq_vision_pool(GROQ_MODEL_VISION, prompt, pil_img)
            if isinstance(result, str) and result.startswith("ERROR"):
                time.sleep(3)
                result = call_groq_vision_pool(GROQ_FALLBACK_VISION, prompt, pil_img)
        if result and not (isinstance(result, str) and result.startswith("ERROR")):
            return result.strip()
        return "Presence check completed, but visual inference returned no definitive data, sir."
    except Exception as e:
        return f"Presence verification anomaly, sir: {e}"
