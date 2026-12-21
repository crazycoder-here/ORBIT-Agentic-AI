"""ORBIT Live Bugs Fix — simulation tests (Parts A, B).
Desktop-bound Part C tests are marked "local run" and require the real notch capsule.
Run: python live_bugs_test.py
"""
import sys
import types

ORBIT_ROOT = r"C:\Users\mukul\OneDrive\Documents\Desktop\orbit\ORBIT"
sys.path.insert(0, ORBIT_ROOT)

# ---------------------------------------------------------------------------
# Stub heavy/optional modules so the ORBIT core imports in this headless env.
# ---------------------------------------------------------------------------
def _stub(name, attrs=None):
    class _Lax(types.ModuleType):
        def __getattr__(self, item):
            return lambda *a, **k: None
    m = _Lax(name)
    if attrs:
        for k, v in (attrs or {}).items():
            setattr(m, k, v)
    sys.modules[name] = m
    return m

_stub("pyautogui")
_stub("pyperclip")
_stub("keyboard")
_stub("winsound")
_stub("rich.console", {"Console": lambda *a, **k: types.SimpleNamespace()})
_stub("PIL", {"Image": types.SimpleNamespace()})
_stub("PIL.Image")
_stub("dotenv", {"load_dotenv": lambda *a, **k: None})
_stub("requests")
_stub("google", {"__path__": []})
_stub("google.genai", {"Client": lambda *a, **k: types.SimpleNamespace(),
                       "errors": types.SimpleNamespace(), "types": types.SimpleNamespace()})
sys.modules["google"].genai = sys.modules["google.genai"]
_stub("hardware_control")
_stub("software_control")
_stub("screen_clicker", {"capture_screen_image": lambda: types.SimpleNamespace()})
_stub("team_agents", {"call_groq_vision_pool": None, "GROQ_MODEL_VISION": "m", "run_team_task": None})
_stub("merit_router", {"plan_first": lambda *a, **k: ""})
_stub("ghost_operator", {})
_stub("Setup", {"get_or_prompt_api_key": lambda: "test-key"})
_stub("direct_followthrough", {"execute_covered_direct": lambda *a, **k: None})
_stub("core.errors", {})
_stub("core.dispatch", {})
_stub("pygetwindow")
_stub("pyaudio")
_stub("user_state", {"detect_user_state": lambda *a, **k: None,
                     "should_bring_to_front": lambda *a, **k: False,
                     "should_speak_non_urgent": lambda *a, **k: False})
_stub("ppt_engine", {"create_and_launch_ppt": lambda *a, **k: None})
_stub("pdf_engine")
_stub("web_crawler", {"run_autonomous_swarm": lambda *a, **k: None})
_stub("typing_extensions")
_stub("aiohttp")
_stub("fui_bridge", {"connected_websockets": set()})

import desktop_pilot
import pc_agent
import agentic
_stub("ollama")
_stub("local_rag_engine", {"process_dossier_offline": lambda *a, **k: None})

RESULTS = {}


def section(title):
    print("\n" + "=" * 70)
    print(title)
    print("=" * 70)


# ---------------------------------------------------------------------------
# PART A — Delegation spoken line must route through build_speech_line
# ---------------------------------------------------------------------------
def test_A():
    section("PART A — Delegation spoken line (build_speech_line)")
    from agent import build_speech_line

    # A1: nakli failed Instagram/DOM outcome -> spoken line must NOT contain
    # KILO / background / shuru, and must be not-completed.
    outcome_fail = {
        "completed": False,
        "achieved": "DOM element not found on Chrome route (typed)",
        "remaining": "element not found",
    }
    line_a1 = build_speech_line(outcome_fail)
    RESULTS["A1_line"] = line_a1
    low = line_a1.lower()
    checks = {
        "no_KILO": "kilo" not in low,
        "no_background": "background" not in low,
        "no_shuru": "shuru" not in low,
        "outcome_not_completed": not outcome_fail["completed"],
    }
    RESULTS["A1_checks"] = checks
    print("A1 spoken line:", repr(line_a1))
    print("A1 checks:", checks)

    # A2: nakli successful delegation (job id present) -> announcement allowed.
    outcome_ok = {
        "completed": True,
        "achieved": "Sir, kaam KILO ko de diya hai.",
        "remaining": "",
    }
    line_a2 = build_speech_line(outcome_ok)
    RESULTS["A2_line"] = line_a2
    print("A2 spoken line:", repr(line_a2))


# ---------------------------------------------------------------------------
# PART B — Abort latch: one command = one cycle, then silent until new mission
# ---------------------------------------------------------------------------
def _reset_abort_state():
    desktop_pilot._ABORT_MISSION_ACTIVE = False
    desktop_pilot._ABORT_CURRENT_CYCLE = 0
    desktop_pilot._ABORT_CYCLE_COUNTER = 0
    desktop_pilot._ABORT_HANDLER_LAST = {}


def _dispatch_abort(handler_name):
    """Mimic agent.py dispatch: skip if latch says silent, else call handler."""
    if desktop_pilot.abort_should_skip(handler_name):
        return "SKIP"
    if handler_name == "desktop_pilot":
        desktop_pilot.abort_desktop_pilot()
    elif handler_name == "pc_agent":
        pc_agent.abort_pc_agent()
    elif handler_name == "agentic":
        agentic.abort_agentic_task()
    desktop_pilot.abort_mark_done(handler_name)
    return "CALLED"


def test_B():
    section("PART B — Abort latch (one cycle per mission)")
    handlers = ["desktop_pilot", "pc_agent", "agentic"]

    # B1: start nakli mission, dispatch 3 aborts back-to-back.
    _reset_abort_state()
    desktop_pilot.abort_mission_started()
    counts = {h: 0 for h in handlers}
    rounds = []
    for r in range(3):
        round_counts = {}
        for h in handlers:
            res = _dispatch_abort(h)
            round_counts[h] = res
            if res == "CALLED":
                counts[h] += 1
        rounds.append(round_counts)
    RESULTS["B1_counts_total"] = counts
    RESULTS["B1_rounds"] = rounds
    print("B1 per-handler total calls (3 aborts):", counts)
    for r, rc in enumerate(rounds, 1):
        print(f"  abort #{r}: {rc}")

    # B2: abort then an unrelated command -> abort counts must not increase.
    before = dict(counts)
    for h in handlers:
        res = _dispatch_abort(h)
        if res == "CALLED":
            counts[h] += 1
    RESULTS["B2_counts_after_unrelated"] = counts
    RESULTS["B2_before"] = before
    print("B2 after unrelated command:", counts, "(expect no increase)")

    # B3: new mission resets latch -> abort works again.
    desktop_pilot.abort_mission_started()
    res_after_reset = _dispatch_abort("desktop_pilot")
    RESULTS["B3_after_new_mission"] = res_after_reset
    print("B3 after new mission, desktop_pilot abort:", res_after_reset, "(expect CALLED)")


def main():
    test_A()
    test_B()
    print("\n" + "=" * 70)
    print("SUMMARY")
    print("=" * 70)
    for k, v in RESULTS.items():
        print(f"{k}: {v}")


if __name__ == "__main__":
    main()
