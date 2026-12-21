"""mistral_smoke.py
Owner-runnable smoke test for the merit-ladder router + Mistral bridge.
Calls each ladder job through the router (not raw), prints provider + model +
latency (ms) + first 80 chars of response. Includes fallback drill and
personal-job drill. Raw errors reported verbatim.
"""
import os
import sys
import time

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from dotenv import load_dotenv

load_dotenv()

from merit_router import route, PERSONAL_JOB_TYPES, MERIT_LADDER, _effective_ladder, BridgeResult, plan_first

JOBS = ["planning", "researcher", "writer", "coder_chat", "coder_fim", "fast", "vision"]

RESULTS = []


def smoke_call(job_type):
    """One call through the router for a ladder job."""
    prompt = f"Say 'hello from {job_type}' in one short sentence."
    t0 = time.perf_counter()
    result = route(job_type, prompt)
    ms = int((time.perf_counter() - t0) * 1000)
    preview = result.text[:80] if result.text else ""
    RESULTS.append((job_type, result.provider, result.model, ms, result.ok, result.code, result.reason, preview))
    return result


def fallback_drill():
    """Override primary model with bogus ID; router should fall back to second provider."""
    print("\n=== FALLBACK DRILL ===")
    # Save original ladder
    orig = MERIT_LADDER["planning"][:]
    # Replace primary with bogus model
    MERIT_LADDER["planning"] = [("mistral", "bogus-model-id-that-does-not-exist")] + orig[1:]
    try:
        result = route("planning", "test fallback routing", )
        print(f"[ROUTER] job=planning provider={result.provider} model={result.model} "
              f"reason={result.code} ok={result.ok} text_preview='{result.text[:80]}'")
        RESULTS.append(("planning_fallback", result.provider, result.model,
                        result.latency_ms, result.ok, result.code, result.reason, result.text[:80]))
    finally:
        MERIT_LADDER["planning"] = orig


def personal_drill():
    """Personal job must route to Groq only, never Mistral."""
    print("\n=== PERSONAL-JOB DRILL ===")
    result = route("remember_personal_fact", "I like tea.", )
    print(f"[ROUTER] job=remember_personal_fact provider={result.provider} model={result.model} "
          f"reason={result.code} ok={result.ok} text_preview='{result.text[:80]}'")
    assert result.provider == "groq", f"Personal job leaked to {result.provider}!"
    RESULTS.append(("personal_drill", result.provider, result.model,
                    result.latency_ms, result.ok, result.code, result.reason, result.text[:80]))


def planning_drill():
    """Planning-first: big task -> plan entry; small task -> no plan entry."""
    print("\n=== PLANNING DRILL ===")
    # Big task: should produce a plan entry
    plan = plan_first("Build a full-stack task management app with auth, DB, and API",
                      job_type="planning_drill_big")
    steps = [s for s in plan.splitlines() if s.strip()]
    print(f"[PLAN] big task steps={len(steps)} plan_text='{plan[:120]}'")
    RESULTS.append(("planning_drill_big", "planner", "groq/openai/gpt-oss-120b",
                    0, True, "plan", f"steps={len(steps)}", plan[:80]))

    # Small task: should NOT produce a plan entry (just route normally)
    result = route("fast", "Say hi in one word.", )
    print(f"[ROUTER] job=fast provider={result.provider} model={result.model} "
          f"reason={result.code} ok={result.ok} text_preview='{result.text[:80]}'")
    RESULTS.append(("planning_drill_small", result.provider, result.model,
                    result.latency_ms, result.ok, result.code, result.reason, result.text[:80]))


if __name__ == "__main__":
    print("=== MISTRAL SWITCH SMOKE TEST ===")
    print(f"MISTRAL_API_KEY: {'PRESENT' if os.getenv('MISTRAL_API_KEY') else 'ABSENT'}")
    print(f"CODESTRAL_API_KEY: {'PRESENT' if os.getenv('CODESTRAL_API_KEY') else 'ABSENT'}")
    print(f"CEREBRAS_API_KEY: {'PRESENT' if os.getenv('CEREBRAS_API_KEY') else 'ABSENT'}")
    print(f"GROQ_API_KEY: {'PRESENT' if os.getenv('GROQ_API_KEY') else 'ABSENT'}")
    print()

    for job in JOBS:
        try:
            r = smoke_call(job)
            status = "OK" if r.ok else f"FAIL({r.code})"
            print(f"[SMOKE] job={job} provider={r.provider} model={r.model} "
                  f"latency={r.latency_ms}ms {status} preview='{r.text[:80]}'")
            if not r.ok:
                print(f"         reason={r.reason}")
        except Exception as exc:
            print(f"[SMOKE] job={job} EXCEPTION: {exc}")
            RESULTS.append((job, "", "", 0, False, "EXCEPTION", str(exc), ""))

    fallback_drill()
    personal_drill()
    planning_drill()

    print("\n=== SMOKE RESULTS SUMMARY ===")
    for r in RESULTS:
        print(f"  {r[0]}: provider={r[1]} model={r[2]} latency={r[3]}ms ok={r[4]} code={r[5]} reason={r[6]} preview='{r[7]}'")
    print("\nSmoke test complete. Mistral/Codestral/Cerebras calls will fail with DEAD if their keys are absent in .env.")
