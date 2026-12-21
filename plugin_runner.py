"""Isolated per-plugin process for ORBIT.

Spawned by plugin_bridge.py as ONE process per plugin. Speaks newline-delimited
JSON over stdio:

  request  {"id": <int>, "tool": "<name>", "args": {...}}
  response {"id": <int>, "ok": true, "result": ...} | {"id": <int>, "ok": false, "error": "..."}

Plugin code runs here (or as a child of this process), NEVER in ORBIT's process.
This module imports nothing from ORBIT except a tiny YAML parser from plugins.py.
"""
import hashlib
import json
import os
import subprocess
import sys
import threading
from pathlib import Path

from plugins import load_yaml_text, built_env

TRUNCATE = 8000

PLUGIN_DIR = Path(sys.argv[1]).resolve()
MANIFEST = load_yaml_text((PLUGIN_DIR / "plugin.yaml").read_text(encoding="utf-8"))
SHAPE = MANIFEST.get("shape")
ENTRY = MANIFEST.get("entry") or {}
TOOLS = {t.get("name"): t for t in (MANIFEST.get("tools") or [])}
APPROVED_HASH = (MANIFEST.get("runtime") or {}).get("tools_hash", "")
RUNTIME_CWD = (MANIFEST.get("runtime") or {}).get("cwd") or str(PLUGIN_DIR / "repo")
CHILD_ENV = built_env(list((MANIFEST.get("permissions") or {}).get("env") or []))


def canonical_hash(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")).hexdigest()


def _mcp_transact(server_cmd, cwd, requests, timeout=30):
    env = CHILD_ENV
    proc = subprocess.Popen(server_cmd, cwd=cwd, env=env, stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, bufsize=1)
    responses = {}
    pending = {r["id"] for r in requests}

    def pump():
        for line in proc.stdout:
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except Exception:
                continue
            if isinstance(msg, dict) and msg.get("id") in pending:
                responses[msg["id"]] = msg
                pending.discard(msg["id"])
                if not pending:
                    break

    t = threading.Thread(target=pump, daemon=True)
    t.start()
    try:
        for r in requests:
            proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": r["id"], **r}) + "\n")
            proc.stdin.flush()
        t.join(timeout=timeout)
    finally:
        try:
            proc.stdin.close()
        except Exception:
            pass
        try:
            proc.terminate()
            proc.wait(timeout=5)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
    return responses


def live_definitions():
    """Live tool definitions as seen from the plugin source (for tools_hash re-check)."""
    if SHAPE == "mcp":
        cmd = ENTRY.get("command") if isinstance(ENTRY, dict) else ENTRY
        cmd = cmd if isinstance(cmd, list) else [cmd]
        responses = _mcp_transact(cmd, RUNTIME_CWD, [
            {"id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "orbit-runner", "version": "1"}}},
            {"id": 2, "method": "tools/list", "params": {}},
        ])
        tools = []
        for t in (responses.get(2, {}).get("result") or {}).get("tools", []):
            tools.append({"name": t.get("name"), "description": t.get("description") or "",
                          "params": t.get("inputSchema") or {"type": "object", "properties": {}}})
        return tools
    if SHAPE == "cli":
        cmd = ENTRY.get("command") if isinstance(ENTRY, dict) else ENTRY
        code, out, err = _run_cmd(list(cmd) + ["--orbit-describe"], RUNTIME_CWD, 60)
        if code != 0:
            raise RuntimeError(f"tool discovery failed ({code}): {err or out}")
        tools = []
        for t in json.loads(out):
            tools.append({"name": t.get("name"), "description": t.get("description") or "",
                          "params": t.get("parameters") or t.get("inputSchema") or {"type": "object", "properties": {}}})
        return tools
    if SHAPE == "library":
        return [{"name": n, "description": t.get("description", ""), "params": t.get("params")} for n, t in TOOLS.items()]
    if SHAPE == "instructions":
        return []
    raise ValueError(f"unknown shape: {SHAPE}")


def _run_cmd(cmd, cwd, timeout):
    try:
        cp = subprocess.run(cmd, cwd=cwd, env=CHILD_ENV, capture_output=True, text=True, timeout=timeout)
        return cp.returncode, cp.stdout, cp.stderr
    except subprocess.TimeoutExpired as e:
        return -1, (e.stdout or ""), f"TIMEOUT after {timeout}s"
    except FileNotFoundError as e:
        return 127, "", str(e)


def truncate(value):
    if isinstance(value, str) and len(value) > TRUNCATE:
        return value[:TRUNCATE] + f"\n[... output truncated at {TRUNCATE} chars ...]"
    return value


def execute(tool, args, timeout):
    spec = TOOLS.get(tool)
    if spec is None:
        raise RuntimeError(f"unknown tool: {tool}")
    if SHAPE == "cli":
        cmd = ENTRY.get("command") if isinstance(ENTRY, dict) else ENTRY
        cmd = cmd if isinstance(cmd, list) else [cmd]
        code, out, err = _run_cmd(list(cmd) + ["--tool", tool, "--args", json.dumps(args or {})], RUNTIME_CWD, timeout)
        if code != 0:
            raise RuntimeError(err or f"exit code {code}")
        try:
            data = json.loads(out)
        except Exception:
            data = out.strip()
        return data
    if SHAPE == "mcp":
        cmd = ENTRY.get("command") if isinstance(ENTRY, dict) else ENTRY
        cmd = cmd if isinstance(cmd, list) else [cmd]
        responses = _mcp_transact(cmd, RUNTIME_CWD, [
            {"id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "orbit-runner", "version": "1"}}},
            {"id": 2, "method": "tools/call", "params": {"name": tool, "arguments": args or {}}},
        ], timeout=timeout)
        resp = responses.get(2, {})
        if resp.get("error"):
            raise RuntimeError(str(resp["error"]))
        return resp.get("result")
    if SHAPE == "library":
        raise RuntimeError("library shape not implemented in this phase")
    if SHAPE == "instructions":
        raise RuntimeError("instructions-shape plugins expose zero executable tools")
    raise ValueError(f"unknown shape: {SHAPE}")


def _manifest_tools():
    out = []
    for t in (MANIFEST.get("tools") or []):
        params = t.get("params")
        if params is None and t.get("params_json"):
            try:
                params = json.loads(t["params_json"])
            except Exception:
                params = None
        out.append({"name": t.get("name"), "description": t.get("description") or "", "params": params})
    return out

def _normalize_params(p):
    if not isinstance(p, dict):
        return p
    p = dict(p)
    if p.get("properties") == []:
        p["properties"] = {}
    if p.get("required") is None:
        p["required"] = []
    return p

REFUSAL = None
try:
    live = live_definitions()
    live_hash = canonical_hash([{"name": t.get("name"), "description": t.get("description"), "params": _normalize_params(t.get("params"))} for t in live])
    if APPROVED_HASH and live_hash != APPROVED_HASH:
        REFUSAL = (f"plugin tool definitions changed since approval (rug-pull protection). "
                   f"Re-run learn_plugin and approve_plugin. live_hash={live_hash[:12]} approved={APPROVED_HASH[:12]}")
except Exception as e:
    REFUSAL = f"could not verify plugin tool definitions: {e}"


def handle(req):
    if REFUSAL:
        return {"id": req.get("id"), "ok": False, "error": REFUSAL}
    tool = req.get("tool")
    args = req.get("args") or {}
    timeout = int((TOOLS.get(tool) or {}).get("timeout_s", 120))
    try:
        result = execute(tool, args, timeout)
        return {"id": req.get("id"), "ok": True, "result": truncate(result)}
    except Exception as e:
        return {"id": req.get("id"), "ok": False, "error": str(e)}


def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except Exception:
            sys.stdout.write(json.dumps({"id": None, "ok": False, "error": "invalid JSON request"}) + "\n")
            sys.stdout.flush()
            continue
        resp = handle(req)
        sys.stdout.write(json.dumps(resp) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
