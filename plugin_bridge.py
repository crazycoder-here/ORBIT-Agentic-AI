"""Plugin bridge for ORBIT.

Routes every plg_* tool call to an isolated plugin_runner.py subprocess
(one warm runner per plugin). Plugin code is never imported here; this module
only speaks newline-delimited JSON over stdio to the runner.

Exposes a callable for any plg_* name via PEP 562 __getattr__, so
core/dispatch.py resolves plg_* specs (bridge_module='plugin_bridge') with no
per-plugin bridge module and no changes to the dispatcher.
"""
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

from plugins import PLUGINS_ROOT, load_manifest, load_yaml_text, built_env, read_fragment, tools_hash

RUNNER = Path(__file__).resolve().parent / "plugin_runner.py"
_IDLE_SECS = 600  # warm runner exits after 10 minutes idle
_TRUNCATE = 8000

_RUNNERS = {}  # plugin_id -> {"proc": Popen, "lock": Lock, "last": float, "timer": Timer|None}
_SEQ = 0
_SEQ_LOCK = threading.Lock()


def _next_id():
    global _SEQ
    with _SEQ_LOCK:
        _SEQ += 1
        return _SEQ


def _cancel_timer(entry):
    t = entry.get("timer")
    if t is not None:
        try:
            t.cancel()
        except Exception:
            pass
    entry["timer"] = None


def _schedule_idle(plugin_id, entry):
    _cancel_timer(entry)

    def expire():
        e = _RUNNERS.get(plugin_id)
        if e is None:
            return
        now = time.time()
        if now - e.get("last", now) >= _IDLE_SECS:
            proc = e.get("proc")
            if proc is not None and proc.poll() is None:
                try:
                    proc.terminate()
                    proc.wait(timeout=5)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass
            _RUNNERS.pop(plugin_id, None)

    entry["timer"] = threading.Timer(_IDLE_SECS, expire)
    entry["timer"].daemon = True
    entry["timer"].start()


def _start_runner(plugin_id):
    manifest = load_manifest(plugin_id)
    pdir = PLUGINS_ROOT / plugin_id
    env = built_env(list((manifest.get("permissions") or {}).get("env") or []))
    proc = subprocess.Popen(
        [sys.executable, str(RUNNER), str(pdir)],
        cwd=str(pdir),
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        bufsize=1,
    )
    entry = {"proc": proc, "lock": threading.Lock(), "last": time.time(), "timer": None, "reader": None, "queue": None}
    _RUNNERS[plugin_id] = entry
    _schedule_idle(plugin_id, entry)
    return entry


def _get_runner(plugin_id):
    entry = _RUNNERS.get(plugin_id)
    if entry is not None:
        proc = entry["proc"]
        if proc.poll() is None:
            entry["last"] = time.time()
            _schedule_idle(plugin_id, entry)
            return entry
        # crashed: drop and restart
        _RUNNERS.pop(plugin_id, None)
    return _start_runner(plugin_id)


def _spec_for(tool_name):
    for pdir in PLUGINS_ROOT.iterdir():
        if not pdir.is_dir():
            continue
        frag = read_fragment(pdir.name)
        if not frag:
            continue
        for t in frag:
            if t.get("name") == tool_name:
                return pdir.name, t
    return None


def _read_response(entry, timeout):
    proc = entry["proc"]
    if entry.get("reader") is None:
        q = []
        cond = threading.Condition()

        def pump():
            for line in proc.stdout:
                if not line:
                    continue
                line = line.strip()
                if not line:
                    continue
                with cond:
                    q.append(line)
                    cond.notify()

        entry["reader"] = threading.Thread(target=pump, daemon=True)
        entry["reader"].start()
        entry["queue"] = q
        entry["cond"] = cond

    q = entry["queue"]
    cond = entry["cond"]
    with cond:
        end = time.time() + timeout
        while not q:
            remaining = end - time.time()
            if remaining <= 0:
                raise TimeoutError("plugin runner did not respond in time")
            cond.wait(remaining)
        line = q.pop(0)
    return json.loads(line)


def run_plugin(tool_name, args):
    """Execute a plg_* tool in its plugin's isolated runner. Returns result or raises."""
    spec = _spec_for(tool_name)
    if spec is None:
        raise ToolUnavailable(f"unknown plugin tool: {tool_name}")
    plugin_id, tspec = spec
    entry = _get_runner(plugin_id)
    timeout = int(tspec.get("timeout_s", 120))
    native = tspec.get("native") or tool_name
    req = {"id": _next_id(), "tool": native, "args": args or {}}
    with entry["lock"]:
        try:
            entry["proc"].stdin.write(json.dumps(req) + "\n")
            entry["proc"].stdin.flush()
            resp = _read_response(entry, timeout)
        except Exception:
            # runner may have crashed; mark for restart
            try:
                entry["proc"].kill()
            except Exception:
                pass
            _RUNNERS.pop(plugin_id, None)
            raise
    entry["last"] = time.time()
    _schedule_idle(plugin_id, entry)
    if not resp.get("ok", False):
        raise RuntimeError(resp.get("error", "plugin tool failed"))
    result = resp.get("result")
    if isinstance(result, str) and len(result) > _TRUNCATE:
        result = result[:_TRUNCATE] + f"\n[... output truncated at {_TRUNCATE} chars ...]"
    return result


def __getattr__(name):
    if name.startswith("plg_"):
        def _caller(**kwargs):
            return run_plugin(name, kwargs or {})
        return _caller
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


class ToolUnavailable(Exception):
    pass
