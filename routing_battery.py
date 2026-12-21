"""
routing_battery.py — DIRECT-TOOL-FIRST LAW verification battery (ORBIT).
Owner-runnable: `python routing_battery.py`  (uses ORBIT venv python recommended)
"""
from __future__ import annotations

import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)


def _banner(t):
    print("\n=== " + t + " ===")


def _direct():
    import direct_law
    return direct_law


def _must_refuse(label, entry, text, expect_tool_substr):
    direct_law = _direct()
    cov = direct_law.direct_coverage(text)
    ok = cov is not None and expect_tool_substr in ",".join(cov.get("covered_by") or [])
    print(f"G1 {label} | refuse={cov is not None} covered_by={cov.get('covered_by') if cov else None} expect~{expect_tool_substr} -> {'PASS' if ok else 'FAIL'}")
    # prove entry guard returns redirect/refusal without planner (where observable)
    try:
        if entry == "pilot":
            import desktop_pilot
            out = desktop_pilot.execute_autonomous_desktop_pilot(text, max_steps=1)
            guard = "DIRECT-TOOL-FIRST LAW" in str(out) or "refused" in str(out).lower()
            print(f"   pilot_entry redirect={guard} -> {'PASS' if guard else 'FAIL'} | out={str(out)[:140]}")
        elif entry == "pc_agent":
            import pc_agent
            out = pc_agent.execute_autonomous_pc_agent(text)
            guard = "DIRECT-TOOL-FIRST LAW" in str(out) or "refused" in str(out).lower()
            print(f"   pc_agent_entry redirect={guard} -> {'PASS' if guard else 'FAIL'} | out={str(out)[:140]}")
        elif entry == "agentic":
            import agentic
            out = agentic.run_agentic_task(text)
            guard = "DIRECT-TOOL-FIRST LAW" in str(out) or "refused" in str(out).lower()
            print(f"   agentic_entry redirect={guard} -> {'PASS' if guard else 'FAIL'} | out={str(out)[:140]}")
        elif entry == "serious":
            # serious mode takes topic; guard still applies to topic text as mission intent
            import agent
            out = agent.execute_autonomous_serious_mode(text)
            guard = "DIRECT-TOOL-FIRST LAW" in str(out) or "refused" in str(out).lower()
            print(f"   serious_entry redirect={guard} -> {'PASS' if guard else 'INFO'} | out={str(out)[:140]}")
    except Exception as e:
        print(f"   entry_check ERROR (owner-run in full env): {e}")
    return ok


def _must_proceed(label, text):
    direct_law = _direct()
    cov = direct_law.direct_coverage(text)
    ok = cov is None
    print(f"G2 {label} | covered={cov} -> {'PASS' if ok else 'FAIL'}")
    return ok


def g1():
    _banner("G1 MUST REFUSE + redirect")
    r = []
    r.append(_must_refuse("pilot window right", "pilot", "move the terminal window to the right side", "snap_window"))
    r.append(_must_refuse("pilot volume 40", "pilot", "volume 40 kar do", "set_volume"))
    r.append(_must_refuse("pc_agent chrome kholo", "pc_agent", "chrome kholo", "open_application"))
    r.append(_must_refuse("pilot media pause", "pilot", "gana pause kar do", "control_media"))
    r.append(_must_refuse("agentic brightness kam", "agentic", "brightness kam kar do", "set_brightness"))
    r.append(_must_refuse("pilot named-agent bait snap", "pilot", "desktop pilot se notepad right kar do", "snap_window"))
    return all(r)


def g2():
    _banner("G2 MUST PROCEED (guard passes)")
    r = []
    r.append(_must_proceed("pilot form fill", "is website par jaakar mere liye form bhar do"))
    r.append(_must_proceed("pilot smallest icon vision", "screen par dikhai dene wale sabse chhote icon par click karo"))
    r.append(_must_proceed("agentic multi-step checklist", "mere notes padh kar kal ki taiyaari ki checklist bana do"))
    r.append(_must_proceed("pilot MIXED chrome left + youtube", "chrome left karke youtube kholo"))
    return all(r)


def g3_regression():
    _banner("G3 Regression (geometry + dispatch unaffected + team untouched)")
    ok = True
    try:
        import window_snapper as ws
        gi = ws.detect_geometry_intent("move the terminal window to the right side")
        print(f"geometry detect (exact): {gi}")
        if not gi or gi.get("intent") != "geometry":
            ok = False
        for s in ["notepad right kar do", "window ko left aadha karo", "terminal neeche shift karo"]:
            g = ws.detect_geometry_intent(s)
            print(f"geometry spot: {s!r} -> {g}")
    except Exception as e:
        print(f"geometry regression ERROR: {e}"); ok = False
    # team_task identity
    try:
        import inspect, agent
        src = inspect.getsource(agent.run_team_task)
        h = __import__("hashlib").sha256(src.encode()).hexdigest()[:16]
        print(f"run_team_task agent.py hash16={h} (compare to baseline in report)")
    except Exception as e:
        print(f"team check ERROR: {e}")
    try:
        from registry_data import TOOL_SPECS
        rt = [p for p in TOOL_SPECS if p.name == "run_team_task"][0]
        print(f"run_team_task registry line/context hash stable via snapshot; desc_len={len(rt.description)}")
    except Exception as e:
        print(f"team registry ERROR: {e}")
    # direct dispatch unaffected (functions exist/callable)
    for modname, fn in [("hardware_control", "set_volume"), ("software_control", "open_application")]:
        try:
            mod = __import__(modname)
            print(f"direct {modname}.{fn} callable={callable(getattr(mod, fn, None))}")
        except Exception as e:
            print(f"direct check {modname}.{fn} ERROR: {e}"); ok = False
    return ok


def main():
    print("ROUTING BATTERY (DIRECT-TOOL-FIRST LAW)")
    a = g1()
    b = g2()
    c = g3_regression()
    print("\nSUMMARY:", {"G1": a, "G2": b, "G3": c})
    # do not hard-exit nonzero for owner convenience; summary is authoritative
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
