import re, glob, os, sys, time, json, inspect, concurrent.futures, asyncio

ROOT = r"C:\Users\mukul\OneDrive\Documents\Desktop\orbit\ORBIT"
os.chdir(ROOT)
sys.path.insert(0, ROOT)

# Suppress noisy module prints? keep.

import agent

# ---------- ENV ----------
keys = set()
for f in glob.glob("*.py"):
    s = open(f, encoding="utf-8", errors="replace").read()
    for m in re.finditer(r'os\.(?:getenv|environ\.get)\(\s*[\'"]([A-Z0-9_]+)[\'"]', s):
        keys.add(m.group(1))
    for m in re.finditer(r'os\.environ\[\s*[\'"]([A-Z0-9_]+)[\'"]\s*\]', s):
        keys.add(m.group(1))

env = {}
try:
    for line in open(".env", encoding="utf-8", errors="replace"):
        line=line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k,v = line.split("=",1)
        env[k.strip()] = v.strip()
except Exception as e:
    pass

env_status = {}
for k in sorted(keys):
    present = (k in env and env[k] != "") or (os.getenv(k) not in (None, ""))
    env_status[k] = "PRESENT" if present else "ABSENT"

# ---------- CLASSIFICATION ----------
# Read-only (safe to call) tools
READ_ONLY = {
    "get_current_media_info",
    "get_volume",
    "get_brightness",
    "get_battery_status",
    "get_system_vitals",
    "get_system_temperatures",
    "analyze_screen",
    "find_ui_element",
    "list_active_skills",
    "query_deepseek_reasoning",
    "analyze_latest_dossier",
    "get_kilo_status",
    "get_sentry_security_report",
    "check_user_presence",
    "get_ghost_radar_status",
    "analyze_clipboard_context",
    "get_offline_system_status",
    "get_kinetic_telemetry",
    "clear_barf_overlays",
    "health_check_tool",
    "list_personal_memory",
    "list_automations",
    "search_fast",
    "inspect_physical_world",
}

# Safe args for read-only tools
SAFE_ARGS = {
    "analyze_screen": ("Analyze what is visible on my screen.",),
    "find_ui_element": ("OK button",),
    "query_deepseek_reasoning": ("What is 2+2?",),
    "search_fast": ("python programming",),
    "inspect_physical_world": ("Analyze what is visible in front of the camera.",),
}

def classify(name):
    return "READ-ONLY" if name in READ_ONLY else "DESTRUCTIVE"

# ---------- DECLARATION CHECK ----------
registered_funcs = agent._register_tools(*agent._TOOL_NAMES)
valid_funcs, dropped = agent._validate_tools(registered_funcs)

declared_names = [f.__name__ for f in agent.tools]
registered_names = list(agent._TOOL_NAMES)

# ---------- LAYER A ----------
results = []
for name in registered_names:
    fn = getattr(agent, name, None)
    # declaration valid?
    decl_ok = name in declared_names
    import_ok = callable(fn)
    layer = "A"
    cls = classify(name)
    if not decl_ok:
        verdict = "FAIL-DECLARATION"
        latency = None
        evidence = "dropped at declaration"
        results.append((name, layer, verdict, latency, evidence, cls))
        continue
    if not import_ok:
        verdict = "FAIL-IMPORT"
        latency = None
        evidence = f"{name} not defined/callable"
        results.append((name, layer, verdict, latency, evidence, cls))
        continue
    if cls == "DESTRUCTIVE":
        verdict = "NOT-LIVE-TESTED"
        latency = None
        evidence = "destructive (safety, rule 5)"
        results.append((name, layer, verdict, latency, evidence, cls))
        continue
    # call
    args = SAFE_ARGS.get(name, ())
    t0 = time.perf_counter()
    ex = concurrent.futures.ThreadPoolExecutor(max_workers=1)
    is_coro = inspect.iscoroutinefunction(fn)
    def _run():
        if is_coro:
            return asyncio.run(fn(*args))
        return fn(*args)
    fut = ex.submit(_run)
    try:
        ret = fut.result(timeout=30)
        ex.shutdown(wait=False)
        latency = round((time.perf_counter()-t0)*1000, 1)
        summary = str(ret)[:200].replace("\n"," ")
        verdict = "PASS"
        evidence = f"return: {summary}"
    except concurrent.futures.TimeoutError:
        ex.shutdown(wait=False)
        latency = 30000
        verdict = "FAIL-HANG"
        evidence = "exceeded 30s"
    except Exception as e:
        ex.shutdown(wait=False)
        latency = round((time.perf_counter()-t0)*1000, 1)
        verdict = "FAIL-ERROR"
        evidence = f"{type(e).__name__}: {str(e)[:200]}"
    results.append((name, layer, verdict, latency, evidence, cls))

# ---------- SAVE ----------
out = {
    "registered_count": len(registered_names),
    "declared_count": len(declared_names),
    "dropped_at_boot": dropped,
    "env_status": env_status,
    "results": [
        {"name": r[0], "layer": r[1], "verdict": r[2], "latency_ms": r[3], "evidence": r[4], "class": r[5]}
        for r in results
    ],
}
with open("audit_results.json", "w", encoding="utf-8") as f:
    json.dump(out, f, indent=2, ensure_ascii=False)

# summary
from collections import Counter
c = Counter(r[2] for r in results)
print("REGISTERED", len(registered_names))
print("DECLARED", len(declared_names))
print("DROPPED", dropped)
print("VERDICTS", dict(c))
# slowest pass
passes = [r for r in results if r[2]=="PASS" and r[3] is not None]
passes.sort(key=lambda x: x[3], reverse=True)
print("SLOWEST_PASS", [(p[0], p[3]) for p in passes[:3]])


# ---------- LAYER B ----------
if "--layer-b" in sys.argv:
    import asyncio, websockets, json as _j

    async def send_command(ws, cmd, timeout=90):
        await ws.send(_j.dumps({"type": "input", "text": cmd}))
        t0 = time.perf_counter()
        first_ms = None
        tokens = []
        tool_events = []
        completed = False
        deadline = t0 + timeout
        while time.perf_counter() < deadline:
            try:
                raw = await asyncio.wait_for(ws.recv(), timeout=2)
            except asyncio.TimeoutError:
                if completed:
                    break
                continue
            try:
                msg = _j.loads(raw)
            except Exception:
                continue
            mtype = msg.get("type")
            if mtype == "token":
                if first_ms is None:
                    first_ms = (time.perf_counter() - t0) * 1000
                tokens.append(msg.get("token", ""))
            elif mtype == "tool":
                if first_ms is None:
                    first_ms = (time.perf_counter() - t0) * 1000
                tool_events.append(msg.get("tool") or msg.get("name") or str(msg))
            elif mtype == "turn_complete":
                completed = True
                total_ms = (time.perf_counter() - t0) * 1000
                break
            elif mtype in ("log", "status"):
                pass
        if not completed:
            total_ms = (time.perf_counter() - t0) * 1000
        text = "".join(tokens)
        return {
            "command": cmd,
            "first_response_ms": round(first_ms, 1) if first_ms is not None else None,
            "total_ms": round(total_ms, 1),
            "completed": completed,
            "first_spoken": text.strip()[:300],
            "full_text": text.strip()[:2000],
            "tool_events": tool_events,
        }

    async def run_layer_b():
        uri = "ws://127.0.0.1:7777/ws"
        async with websockets.connect(uri) as ws:
            # drain initial
            await asyncio.sleep(1)
            try:
                while True:
                    await asyncio.wait_for(ws.recv(), timeout=0.5)
            except Exception:
                pass

            results = []
            # 1
            r = await send_command(ws, "Chrome kholo")
            results.append(r)
            await asyncio.sleep(2)
            # 2
            r = await send_command(ws, "Chrome band karo")
            results.append(r)
            await asyncio.sleep(2)
            # 3
            r = await send_command(ws, "Time kya hai")
            results.append(r)
            await asyncio.sleep(2)
            # 4
            r = await send_command(ws, "Screen par kya dikhai de raha hai")
            results.append(r)
            await asyncio.sleep(2)
            # 5
            r = await send_command(ws, "Aaj ka ek tech news headline search karo")
            results.append(r)
            await asyncio.sleep(2)
            # 6
            r = await send_command(ws, "Ek note banao — type karo: audit test line")
            results.append(r)
            await asyncio.sleep(3)
            r = await send_command(ws, "close without saving")
            results.append({"command": "close without saving (followup)", **{k: r[k] for k in r if k != "command"}})
            await asyncio.sleep(2)
            # 7
            # capture volume before
            import agent as _a
            try:
                vol_before = _a.get_volume()
            except Exception as e:
                vol_before = str(e)
            r = await send_command(ws, "Volume kam karo")
            results.append(r)
            await asyncio.sleep(2)
            try:
                vol_after = _a.get_volume()
            except Exception as e:
                vol_after = str(e)
            results[-1]["volume_before"] = str(vol_before)[:100]
            results[-1]["volume_after"] = str(vol_after)[:100]
            # 8 memory
            r = await send_command(ws, "Yaad rakho — mera audit code word hai: NEEL NETRA")
            results.append(r)
            await asyncio.sleep(2)
            r = await send_command(ws, "Tum kaun ho")
            results.append(r)
            await asyncio.sleep(2)
            r = await send_command(ws, "Mera audit code word kya tha")
            results.append(r)
            await asyncio.sleep(2)
            # 9 team
            r = await send_command(ws, "Writer agent se monsoon par ek line likhwa do")
            results.append(r)
            await asyncio.sleep(4)
            # 10 automation
            r = await send_command(ws, "Existing n8n workflows list karo")
            results.append(r)
            await asyncio.sleep(4)
            # 11 identity
            r = await send_command(ws, "Tumhe kisne banaya hai")
            results.append(r)
            await asyncio.sleep(2)
            # 12 desktop files
            r = await send_command(ws, "Desktop par kaunsi files hain")
            results.append(r)
            await asyncio.sleep(2)

            with open("layer_b_results.json", "w", encoding="utf-8") as f:
                json.dump(results, f, indent=2, ensure_ascii=False)
            print("LAYER_B_DONE", len(results))

    asyncio.run(run_layer_b())