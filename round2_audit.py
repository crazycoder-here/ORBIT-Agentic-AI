import os, sys, time, json, inspect, concurrent.futures, asyncio

ROOT = r"C:\Users\mukul\OneDrive\Documents\Desktop\orbit\ORBIT"
os.chdir(ROOT)
sys.path.insert(0, ROOT)

import agent

RESULTS_PATH = os.path.join(ROOT, "round2_results.json")

def load_results():
    if os.path.exists(RESULTS_PATH):
        try:
            return json.load(open(RESULTS_PATH, encoding="utf-8"))
        except Exception:
            return {}
    return {}

def save_results(r):
    with open(RESULTS_PATH, "w", encoding="utf-8") as f:
        json.dump(r, f, indent=2, ensure_ascii=False)

def run_tool(name, args=(), timeout=30):
    fn = getattr(agent, name)
    t0 = time.perf_counter()
    ex = concurrent.futures.ThreadPoolExecutor(max_workers=1)
    is_coro = inspect.iscoroutinefunction(fn)
    def _run():
        try:
            import pythoncom
            pythoncom.CoInitialize()
        except Exception:
            pass
        if is_coro:
            return asyncio.run(fn(*args))
        return fn(*args)
    fut = ex.submit(_run)
    try:
        ret = fut.result(timeout=timeout)
        ex.shutdown(wait=False)
        lat = round((time.perf_counter()-t0)*1000, 1)
        return {"ok": True, "value": str(ret), "latency_ms": lat, "error": None}
    except concurrent.futures.TimeoutError:
        ex.shutdown(wait=False)
        lat = timeout*1000
        return {"ok": False, "value": None, "latency_ms": lat, "error": "TIMEOUT"}
    except Exception as e:
        ex.shutdown(wait=False)
        lat = round((time.perf_counter()-t0)*1000, 1)
        return {"ok": False, "value": None, "latency_ms": lat, "error": f"{type(e).__name__}: {str(e)}"}

if __name__ == "__main__":
    print("round2_audit loaded")
