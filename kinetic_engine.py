"""
kinetic_engine.py
Project KINETIC - zero-touch 3D air gestures for ORBIT.

Uses OpenCV + MediaPipe HandLandmarker (Tasks API) on the webcam to drive the
holographic subsystems (globe, schematic, neural web) without touching the mouse.

Built by Mukul Yadav.
"""
import os
import threading
import time
import traceback

_state_lock = threading.Lock()
_state = {
    "active": False,
    "preview": True,
    "hand_count": 0,
    "fps": 0.0,
    "gesture": "none",
    "pinch_strength": 0.0,
    "started_at": 0.0,
    "last_frame_at": 0.0,
    "landmarks_seen": False,
    "rotation_events": 0,
}

_HAND_CONNECTIONS = [
    (0, 1), (1, 2), (2, 3), (3, 4),
    (0, 5), (5, 6), (6, 7), (7, 8),
    (5, 9), (9, 10), (10, 11), (11, 12),
    (9, 13), (13, 14), (14, 15), (15, 16),
    (13, 17), (17, 18), (18, 19), (19, 20),
    (0, 17),
]
_tracker_ready = threading.Event()
_landmarks_ready = threading.Event()
_tracker_error = {}
_kinetic_available = True
_failure_logged = False

# Consumer / smoothing state
_smoothed_x = None
_smoothed_y = None
_prev_centroid = None
_last_pinch_click = 0.0
_SMOOTH_ALPHA = 0.25
_DEADZONE = 0.01


def _log_failure_once(msg):
    global _failure_logged
    if _failure_logged:
        return
    _failure_logged = True
    print(msg)


def _classify_gesture(landmarks):
    """Very small heuristic gesture classifier (open palm / fist / pinch / swipe)."""
    try:
        tips = [8, 12, 16, 20]
        fingers_up = 0
        for tip in tips:
            if landmarks[tip].y < landmarks[tip - 2].y:
                fingers_up += 1

        thumb_tip = landmarks[4]
        index_tip = landmarks[8]
        distance = ((thumb_tip.x - index_tip.x) ** 2 + (thumb_tip.y - index_tip.y) ** 2) ** 0.5
        pinch = distance < 0.05

        if pinch:
            return "pinch", distance
        if fingers_up >= 4:
            return "open_palm", distance
        if fingers_up == 0:
            return "fist", distance
        return "point", distance
    except Exception:
        return "none", 1.0


def _model_path():
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "hand_landmarker.task")


def _smooth_value(new_val, prev_val):
    """Light exponential smoothing with a small dead-zone."""
    if prev_val is None:
        return new_val
    if abs(new_val - prev_val) <= _DEADZONE:
        return prev_val
    return prev_val + _SMOOTH_ALPHA * (new_val - prev_val)


def _dispatch_action(gesture, sx, sy, distance):
    """Real consumer: turn a classified gesture into a real action."""
    global _last_pinch_click
    try:
        import pyautogui
        pyautogui.FAILSAFE = False
        if gesture == "point":
            try:
                w, h = pyautogui.size()
            except Exception:
                w, h = 1920, 1080
            tx = int(max(0.0, min(1.0, sx)) * w)
            ty = int(max(0.0, min(1.0, sy)) * h)
            pyautogui.moveTo(tx, ty)
            print(f"[GESTURE] consumer: point -> cursor ({tx},{ty})")
        elif gesture == "pinch":
            now = time.time()
            if now - _last_pinch_click >= 0.5:
                _last_pinch_click = now
                pyautogui.click()
                print("[GESTURE] consumer: pinch -> click")
        elif gesture == "open_palm":
            print("[GESTURE] consumer: palm -> hold/stop")
        else:
            print(f"[GESTURE] consumer: {gesture}")
    except Exception:
        print("[GESTURE] error in action path:")
        traceback.print_exc()


def _rotate_globe(delta):
    """Best-effort globe rotation via the local globe HUD server."""
    try:
        print(f"[GESTURE] consumer: globe rotate delta {delta:.3f}")
        try:
            import requests
            requests.post("http://127.0.0.1:9292/api/rotate", json={"delta": float(delta)}, timeout=0.2)
        except Exception as _e:
            print(f"[GESTURE] cleanup error: {_e}")
    except Exception:
        print("[GESTURE] error in action path:")
        traceback.print_exc()


def process_landmarks(hand_landmarks_list):
    """Process one frame's landmarks: update state, emit events, run consumer.

    Exposed for tests/synthetic streams. Returns the current gesture string.
    """
    global _smoothed_x, _smoothed_y, _prev_centroid

    hands = [h for h in (hand_landmarks_list or []) if len(h) == 21]
    hand_count = len(hands)

    # landmarks-verified online gate
    if hand_count > 0 and not _landmarks_ready.is_set():
        _landmarks_ready.set()
        global _kinetic_available
        _kinetic_available = True
        print("[KINETIC] online: real 21-landmark hand detected")

    gesture = "none"
    if hand_count > 0:
        hand0 = hands[0]
        cx = sum(lm.x for lm in hand0) / len(hand0)
        cy = sum(lm.y for lm in hand0) / len(hand0)

        _smoothed_x = _smooth_value(cx, _smoothed_x)
        _smoothed_y = _smooth_value(cy, _smoothed_y)

        # rotation event only when landmarks actually change
        if _prev_centroid is not None and abs(cx - _prev_centroid) > 0.05:
            with _state_lock:
                _state["rotation_events"] = _state.get("rotation_events", 0) + 1
            print(f"[KINETIC] rotation event: centroid {_prev_centroid:.3f} -> {cx:.3f}")
            _rotate_globe(cx - _prev_centroid)
        _prev_centroid = cx

        gesture, distance = _classify_gesture(hand0)
        _dispatch_action(gesture, _smoothed_x, _smoothed_y, distance)
    else:
        _prev_centroid = None

    now = time.time()
    with _state_lock:
        _state["hand_count"] = hand_count
        started = _state.get("started_at") or now
        elapsed = now - started if started else 0.001
        # fps approximated by caller; keep previous if not set
        _state["gesture"] = gesture if hand_count > 0 else "none"
        _state["last_frame_at"] = now
        _state["landmarks_seen"] = _landmarks_ready.is_set()

    return gesture


def _tracking_loop(preview: bool, ready_event: threading.Event):
    global _tracker
    capture = None
    landmarker = None
    last_ts = 0
    frames = 0
    window_name = "ORBIT :: PROJECT KINETIC"
    start_time = time.time()
    try:
        import cv2
        import mediapipe as mp
        from mediapipe.tasks import python as mp_python
        from mediapipe.tasks.python import vision
    except Exception as exc:
        _log_failure_once(f"[KINETIC] OpenCV/MediaPipe unavailable: {exc}")
        global _kinetic_available
        _kinetic_available = False
        with _state_lock:
            _state["active"] = False
        ready_event.set()
        _tracker_error["error"] = str(exc)
        return

    # Initialise tracker (must succeed before announcing online).
    try:
        model = _model_path()
        if not os.path.exists(model):
            raise FileNotFoundError(f"hand_landmarker.task not found at {model}")
        base_options = mp_python.BaseOptions(model_asset_path=model)
        options = vision.HandLandmarkerOptions(
            base_options=base_options,
            running_mode=vision.RunningMode.VIDEO,
            num_hands=2,
            min_hand_detection_confidence=0.6,
            min_hand_presence_confidence=0.5,
            min_tracking_confidence=0.5,
        )
        landmarker = vision.HandLandmarker.create_from_options(options)
        capture = cv2.VideoCapture(0)
        if not capture.isOpened():
            raise RuntimeError("webcam not available")
        ok, _ = capture.read()
        if not ok:
            raise RuntimeError("webcam read failed")
    except Exception as exc:
        _log_failure_once(f"[KINETIC] tracker init failed: {exc}")
        _kinetic_available = False
        try:
            if capture is not None:
                capture.release()
        except Exception as _e:
            print(f"[GESTURE] cleanup error: {_e}")
        try:
            if landmarker is not None:
                landmarker.close()
        except Exception as _e:
            print(f"[GESTURE] cleanup error: {_e}")
        with _state_lock:
            _state["active"] = False
        ready_event.set()
        _tracker_error["error"] = str(exc)
        return

    ready_event.set()

    try:
        while True:
            with _state_lock:
                if not _state["active"]:
                    break
            ok, frame = capture.read()
            if not ok:
                break

            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            frames += 1
            ts = int((time.time() - start_time) * 1000)
            if ts <= last_ts:
                ts = last_ts + 1
            last_ts = ts
            mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
            result = landmarker.detect_for_video(mp_image, ts)

            hand_landmarks_list = getattr(result, "hand_landmarks", None) or []
            hand_landmarks_list = [h for h in hand_landmarks_list if len(h) == 21]

            process_landmarks(hand_landmarks_list)

            now = time.time()
            with _state_lock:
                _state["hand_count"] = len(hand_landmarks_list)
                started = _state.get("started_at") or start_time
                elapsed = now - started if started else 0.001
                _state["fps"] = frames / elapsed if elapsed > 0 else 0.0
                _state["last_frame_at"] = now

            if preview:
                h, w = frame.shape[:2]
                if len(hand_landmarks_list) > 0:
                    for hand in hand_landmarks_list:
                        pts = [(int(lm.x * w), int(lm.y * h)) for lm in hand]
                        for a, b in _HAND_CONNECTIONS:
                            cv2.line(frame, pts[a], pts[b], (0, 255, 255), 2)
                        for pt in pts:
                            cv2.circle(frame, pt, 3, (0, 255, 255), -1)
                cv2.putText(frame, f"ORBIT KINETIC | hands: {len(hand_landmarks_list)} | {_state.get('gesture','none')}",
                            (20, 40), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 255), 2)
                try:
                    cv2.imshow(window_name, frame)
                    if cv2.waitKey(1) & 0xFF == 27:
                        break
                except Exception as exc:
                    print(f"[GESTURE] error in preview path: {exc}")
                    traceback.print_exc()
            else:
                time.sleep(0.01)
    finally:
        try:
            capture.release()
        except Exception as _e:
            print(f"[GESTURE] cleanup error: {_e}")
        try:
            cv2.destroyAllWindows()
        except Exception as _e:
            print(f"[GESTURE] cleanup error: {_e}")
        try:
            landmarker.close()
        except Exception as _e:
            print(f"[GESTURE] cleanup error: {_e}")
        with _state_lock:
            _state["active"] = False
            _state["hand_count"] = 0
            _state["gesture"] = "none"


def start_kinetic(preview: bool = True) -> str:
    """Engage the webcam air-gesture controller."""
    global _tracker, _kinetic_available, _smoothed_x, _smoothed_y, _prev_centroid
    with _state_lock:
        if _state["active"]:
            return "Project KINETIC is already online, sir."
        _state["active"] = True
        _state["preview"] = bool(preview)
        _state["started_at"] = time.time()
        _state["rotation_events"] = 0

    _smoothed_x = None
    _smoothed_y = None
    _prev_centroid = None
    _tracker_ready.clear()
    _landmarks_ready.clear()
    _tracker_error.clear()
    _tracker = threading.Thread(target=_tracking_loop, args=(bool(preview), _tracker_ready), daemon=True)
    _tracker.start()
    # Wait for init result.
    _tracker_ready.wait(timeout=8)
    if _tracker_error.get("error"):
        _kinetic_available = False
        return "gestures abhi uplabdh nahi hain"
    if not _tracker.is_alive():
        _kinetic_available = False
        return "gestures abhi uplabdh nahi hain"
    # Wait for real landmarks (online gate).
    _landmarks_ready.wait(timeout=8)
    if _landmarks_ready.is_set():
        _kinetic_available = True
        return "Project KINETIC air gestures online, sir. Optical tracking engaged."
    _kinetic_available = False
    return "gestures abhi uplabdh nahi hain"


def stop_kinetic() -> str:
    """Release the webcam and stop the gesture controller."""
    with _state_lock:
        _state["active"] = False
    _landmarks_ready.clear()
    return "Project KINETIC air gestures deactivated, sir."


def get_kinetic_status() -> dict:
    """Return the live gesture telemetry."""
    with _state_lock:
        return dict(_state)


def kinetic_available() -> bool:
    return bool(_kinetic_available)


# Smoothing helper exposed for tests
def smooth_series(values, alpha=_SMOOTH_ALPHA, deadzone=_DEADZONE):
    out = []
    prev = None
    for v in values:
        if prev is None:
            prev = v
            out.append(v)
            continue
        if abs(v - prev) <= deadzone:
            out.append(prev)
            continue
        prev = prev + alpha * (v - prev)
        out.append(prev)
    return out


__all__ = [
    "start_kinetic", "stop_kinetic", "get_kinetic_status", "kinetic_available",
    "process_landmarks", "smooth_series",
]
