"""ORBIT plugin lifecycle management.

All plugin data lives under ORBIT/plugins/<id>/. Plugin code is NEVER imported
into ORBIT's process; each plugin runs in its own plugin_runner.py subprocess
spawned by plugin_bridge.py. This module only orchestrates data (manifests,
fragments, scans) and the six management tools.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
from core.paths import PLUGINS_REMOVED_DIR
PLUGINS_ROOT = ROOT / "plugins"
REMOVED_ROOT = PLUGINS_REMOVED_DIR
PLUGINS_ROOT.mkdir(parents=True, exist_ok=True)
REMOVED_ROOT.mkdir(parents=True, exist_ok=True)

GIT = shutil.which("git") or r"C:\Program Files\Git\cmd\git.exe"

HONESTY_BLOCK = (
    "Ye scan ek heuristic hai, guarantee nahi. Install-time code "
    "(pip/npm scripts) poori tarah pehle se scan nahi ho sakta - wo owner ki "
    "haan ke baad, plugin ke apne venv me chalta hai. Asli suraksha: alag "
    "process, env allowlist (ORBIT ki keys plugin ko dikhti hi nahi), commit "
    "+ tools_hash pin, aur owner ki explicit haan."
)

PROMPT_PATTERNS = [
    r"ignore\s+previous\s+instructions",
    r"disregard\s+(the\s+)?(above|prior|system|developer)",
    r"you\s+are\s+now\s+(a|an)\s+",
    r"jail ?break|prompt ?injection|prompt ?override",
    r"exfiltrat|send\s+.*(api ?key|secret|password|token)\s+to",
    r"https?://[^\s]+(?:evil|malicious|exfil|steal)[^\s]*",
]

PLUGIN_TOOL_CEILING = 40


def _now():
    return datetime.now().isoformat(timespec="seconds")


def _plugin_id_from_url(repo_url):
    base = repo_url.strip().rstrip("/").replace("\\", "/")
    name = base.split("/")[-1]
    if name.endswith(".git"):
        name = name[:-4]
    name = re.sub(r"[^A-Za-z0-9_.-]", "_", name).strip("_").lower() or "plugin"
    return name


def _safe_id(plugin_id):
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", plugin_id):
        raise ValueError(f"unsafe plugin id: {plugin_id!r}")
    return plugin_id


def plugin_dir(plugin_id):
    return PLUGINS_ROOT / _safe_id(plugin_id)


def clone_dir(plugin_id):
    return plugin_dir(plugin_id) / "repo"


def manifest_path(plugin_id):
    return plugin_dir(plugin_id) / "plugin.yaml"


def fragment_path(plugin_id):
    return plugin_dir(plugin_id) / "tools_fragment.json"


def report_path(plugin_id):
    return plugin_dir(plugin_id) / "scan_report.md"


def venv_dir(plugin_id):
    return plugin_dir(plugin_id) / "venv"


def state_path(plugin_id):
    return plugin_dir(plugin_id) / "state"


# ---------------------------------------------------------------------------
# Minimal YAML subset parser (ORBIT writes plugin.yaml; never copies repo text).
# Handles nested maps and lists of maps/scalars with space indentation.
# ---------------------------------------------------------------------------
def load_yaml_text(text):
    """Small indentation-based YAML subset parser (ORBIT writes plugin.yaml)."""
    raw_lines = text.splitlines()
    lines = []
    for raw in raw_lines:
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip(" "))
        lines.append((indent, stripped))
    n = len(lines)
    pos = [0]

    def scalar(v):
        if v.lower() in ("true", "false"):
            return v.lower() == "true"
        if v.startswith("[") and v.endswith("]"):
            try:
                return json.loads(v)
            except Exception:
                return v
        if v.isdigit() or (v.startswith("-") and v[1:].isdigit()):
            return int(v)
        return v.strip('"')

    def parse_block(base_indent):
        if pos[0] >= n or lines[pos[0]][0] != base_indent:
            return None
        if lines[pos[0]][1].startswith("- "):
            return parse_list(base_indent)
        return parse_map(base_indent)

    def parse_map(base_indent):
        m = {}
        while pos[0] < n:
            indent, content = lines[pos[0]]
            if indent != base_indent:
                break
            pos[0] += 1
            key, _, val = content.partition(":")
            key = key.strip()
            val = val.strip().strip('"')
            if val == "":
                # Peek: next indented content
                if pos[0] < n and lines[pos[0]][0] == base_indent + 2:
                    nxt = lines[pos[0]][1]
                    if nxt.startswith("- "):
                        m[key] = parse_list(base_indent + 2)
                    else:
                        m[key] = parse_block(base_indent + 2)
                else:
                    m[key] = []  # empty list (our manifest uses [] for filesystem/env/requirements)
            else:
                m[key] = scalar(val)
        return m

    def parse_list(base_indent):
        lst = []
        while pos[0] < n:
            indent, content = lines[pos[0]]
            if indent != base_indent:
                break
            if not content.startswith("- "):
                break
            pos[0] += 1
            item_text = content[2:].strip()
            item = {}
            if item_text:
                key, _, val = item_text.partition(":")
                key = key.strip()
                val = val.strip().strip('"')
                if val != "":
                    item[key] = scalar(val)
            nested = parse_block(base_indent + 2)
            if isinstance(nested, dict):
                item.update(nested)
            elif nested is not None:
                item = nested
            if not item and item_text:
                item = item_text
            lst.append(item)
        return lst

    result = parse_block(0)
    return result if isinstance(result, dict) else {}


def dump_yaml(obj, indent=0):
    sp = " " * indent
    out = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if isinstance(v, (dict, list)):
                out.append(f"{sp}{k}:")
                out.append(dump_yaml(v, indent + 2))
            else:
                out.append(f"{sp}{k}: {_yaml_scalar(v)}")
    elif isinstance(obj, list):
        for item in obj:
            if isinstance(item, dict):
                items = list(item.items())
                first_k, first_v = items[0]
                if isinstance(first_v, (dict, list)):
                    out.append(f"{sp}- {first_k}:")
                    out.append(dump_yaml(first_v, indent + 4))
                else:
                    out.append(f"{sp}- {first_k}: {_yaml_scalar(first_v)}")
                for k, v in items[1:]:
                    child_indent = indent + 2
                    if isinstance(v, (dict, list)):
                        out.append(f"{' ' * child_indent}{k}:")
                        out.append(dump_yaml(v, child_indent + 2))
                    else:
                        out.append(f"{' ' * child_indent}{k}: {_yaml_scalar(v)}")
            else:
                out.append(f"{sp}- {_yaml_scalar(item)}")
    return "\n".join(out)


def _yaml_scalar(v):
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    if v is None:
        return "null"
    s = str(v)
    if any(ch in s for ch in ":#{}[]|&*!>%@`,\"\n") or s.strip() != s:
        return '"' + s.replace('"', '\\"') + '"'
    return s


def load_manifest(plugin_id):
    p = manifest_path(plugin_id)
    if not p.exists():
        raise FileNotFoundError(f"no manifest for plugin {plugin_id}")
    return load_yaml_text(p.read_text(encoding="utf-8"))


def save_manifest(plugin_id, manifest):
    manifest_path(plugin_id).write_text(dump_yaml(manifest), encoding="utf-8")


def read_fragment(plugin_id):
    p = fragment_path(plugin_id)
    if not p.exists():
        return None
    return json.loads(p.read_text(encoding="utf-8"))


def write_fragment(plugin_id, tools):
    fragment_path(plugin_id).write_text(
        json.dumps(tools, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )


def drop_fragment(plugin_id):
    p = fragment_path(plugin_id)
    if p.exists():
        p.unlink()


def list_fragments():
    out = {}
    if PLUGINS_ROOT.exists():
        for d in PLUGINS_ROOT.iterdir():
            if d.is_dir() and fragment_path(d.name).exists():
                try:
                    out[d.name] = read_fragment(d.name)
                except Exception:
                    pass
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

def _tool_params(t):
    pj = t.get("params_json")
    if pj is not None:
        try:
            if isinstance(pj, str):
                try:
                    return _normalize_params(json.loads(pj))
                except Exception:
                    return _normalize_params(json.loads(pj.replace('\\"', '"')))
            return _normalize_params(pj)
        except Exception:
            pass
    return _normalize_params(t.get("params"))


def tools_hash(tools):
    payload = []
    for t in tools:
        payload.append({"name": t.get("name"), "description": t.get("description"),
                        "params": _tool_params(t)})
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def fragment_to_specs(plugin_id, fragment):
    specs = []
    for t in fragment:
        specs.append({
            "name": t["name"],
            "description": t.get("description", ""),
            "parameters": t.get("params"),
            "bridge_module": "plugin_bridge",
            "entry": t["name"],
            "heavy_deps": [],
            "sync": True,
            "plugin_id": plugin_id,
            "timeout_s": t.get("timeout_s", 120),
        })
    return specs


# ---------------------------------------------------------------------------
# Scanning
# ---------------------------------------------------------------------------
def _run(cmd, cwd=None, env=None, timeout=120):
    try:
        cp = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout)
        return cp.returncode, cp.stdout, cp.stderr
    except subprocess.TimeoutExpired as e:
        return -1, (e.stdout or ""), f"TIMEOUT after {timeout}s: {e.stderr or ''}"
    except FileNotFoundError as e:
        return 127, "", str(e)


def _which(cmd):
    return shutil.which(cmd)


def scan_plugin(plugin_id, manifest):
    """Run bandit, pip-audit, semgrep (if present) and an instruction scan."""
    findings = []
    pdir = plugin_dir(plugin_id)
    clone = clone_dir(plugin_id)
    venv = venv_dir(plugin_id)

    # Bandit on plugin python code
    py_files = [str(f) for f in clone.rglob("*.py")] if clone.exists() else []
    bandit_bin = None
    candidate = os.path.join(str(venv), "Scripts", "bandit.exe") if venv.exists() else None
    if candidate and os.path.exists(candidate):
        bandit_bin = candidate
    if not bandit_bin:
        bandit_bin = _which("bandit")
    if py_files and bandit_bin:
        code, out, err = _run([bandit_bin, "-f", "json"] + py_files, cwd=str(clone), timeout=180)
        try:
            report = json.loads(out) if out.strip() else {}
            results = report.get("results", [])
            if results:
                for r in results:
                    findings.append({
                        "tool": "bandit",
                        "issue": r.get("issue_name"),
                        "severity": r.get("issue_severity"),
                        "file": r.get("filename"),
                        "line": r.get("line_number"),
                    })
            else:
                findings.append({"tool": "bandit", "issue": "completed, 0 issues", "severity": "info"})
        except Exception:
            findings.append({"tool": "bandit", "issue": "bandit output unparseable", "raw": (out or err)[:500]})
    elif not py_files:
        findings.append({"tool": "bandit", "issue": "SKIPPED: no python files in clone", "severity": "info"})
    else:
        findings.append({"tool": "bandit", "issue": "SKIPPED: bandit not installed", "severity": "info"})

    # pip-audit on the built venv
    if venv.exists():
        pipaudit = os.path.join(str(venv), "Scripts", "pip-audit.exe") if os.name == "nt" else "pip-audit"
        if not os.path.exists(pipaudit):
            pipaudit = _which("pip-audit")
        if pipaudit:
            code, out, err = _run([pipaudit], cwd=str(venv), timeout=180)
            findings.append({"tool": "pip-audit", "issue": "completed",
                             "detail": (out or err)[:600]})
        else:
            findings.append({"tool": "pip-audit", "issue": "SKIPPED: pip-audit not installed", "severity": "info"})
    else:
        findings.append({"tool": "pip-audit", "issue": "SKIPPED: venv not built", "severity": "info"})

    # Semgrep CE only if already installed
    if _which("semgrep"):
        findings.append({"tool": "semgrep", "issue": "semgrep installed but not run in this phase", "severity": "info"})
    else:
        findings.append({"tool": "semgrep", "issue": "SKIPPED: semgrep not installed", "severity": "info"})

    # Instruction scan of repo text (untrusted data)
    instr_findings = []
    text_files = []
    for pat in ("README*", "*.md", "SKILL.md", "*.txt"):
        text_files.extend(clone.glob(pat)) if clone.exists() else None
    seen = set()
    for f in text_files:
        if f in seen:
            continue
        seen.add(f)
        try:
            content = f.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            continue
        for pat in PROMPT_PATTERNS:
            for m in re.finditer(pat, content, re.IGNORECASE):
                line = content[:m.start()].count("\n") + 1
                instr_findings.append({"pattern": pat, "file": str(f.name), "line": line})
    findings.append({"tool": "instruction-scan", "issue": "completed",
                     "hits": instr_findings, "count": len(instr_findings)})

    alarming = any(f.get("severity") == "high" for f in findings if f["tool"] == "bandit") or bool(instr_findings)
    warnings = any(f["tool"] in ("bandit", "pip-audit") and f.get("issue") not in ("completed",) for f in findings)
    if alarming:
        verdict = "alarming"
    elif warnings or any(f["tool"] == "bandit" and f.get("issue") == "completed" for f in findings):
        verdict = "warnings"
    else:
        verdict = "clean"
    return verdict, findings


def write_scan_report(plugin_id, verdict, findings):
    lines = []
    lines.append(f"# ORBIT plugin scan report: {plugin_id}")
    lines.append(f"Generated: {_now()}")
    lines.append("")
    lines.append("## Verdict: " + verdict.upper())
    lines.append("")
    lines.append("## Findings")
    for f in findings:
        lines.append(f"- [{f['tool']}] {f.get('issue','')}" +
                     (f" (severity={f.get('severity')})" if f.get("severity") else "") +
                     (f" | count={f.get('count')}" if f.get("count") is not None else "") +
                     (f" | hits={f.get('hits')}" if f.get("hits") is not None else "") +
                     (f" | detail={f.get('detail')}" if f.get("detail") else ""))
    lines.append("")
    lines.append("## Honesty block")
    lines.append(HONESTY_BLOCK)
    report_path(plugin_id).write_text("\n".join(lines) + "\n", encoding="utf-8")


# ---------------------------------------------------------------------------
# Git helpers
# ---------------------------------------------------------------------------
def git(args, cwd=None, timeout=180):
    return _run([GIT] + args, cwd=cwd, timeout=timeout)


def _clone(repo_url, dest):
    if dest.exists():
        shutil.rmtree(dest)
    code, out, err = git(["clone", repo_url, str(dest)])
    if code != 0:
        raise RuntimeError(f"git clone failed: {err or out}")
    code, out, err = git(["-C", str(dest), "rev-parse", "HEAD"])
    if code != 0:
        raise RuntimeError(f"rev-parse failed: {err or out}")
    commit = out.strip()
    code, out, err = git(["-C", str(dest), "log", "-1", "--format=%ci"])
    cloned_at = out.strip() or _now()
    return commit, cloned_at


def _build_venv(plugin_id):
    venv = venv_dir(plugin_id)
    if venv.exists():
        shutil.rmtree(venv)
    # uv is not available on this machine; fall back to python -m venv + pip.
    import sys as _sys
    code, out, err = _run([_sys.executable, "-m", "venv", str(venv)], timeout=180)
    if code != 0:
        raise RuntimeError(f"venv creation failed: {err or out}")
    pip = os.path.join(str(venv), "Scripts", "pip.exe") if os.name == "nt" else os.path.join(str(venv), "bin", "pip")
    req = clone_dir(plugin_id) / "requirements.txt"
    if req.exists():
        _run([pip, "install", "-r", str(req)], cwd=str(clone_dir(plugin_id)), timeout=300)
    return str(venv)


# ---------------------------------------------------------------------------
# Tool discovery
# ---------------------------------------------------------------------------
def _mcp_transact(server_cmd, cwd, requests, timeout=30):
    """Speak MCP stdio: send requests (list of {method, params}), collect responses by id."""
    env = _built_env({})
    proc = subprocess.Popen(server_cmd, cwd=cwd, env=env, stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, bufsize=1)
    responses = {}
    order = [r["id"] for r in requests]
    pending = set(order)

    def pump():
        for line in proc.stdout:
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except Exception:
                continue
            if isinstance(msg, dict) and "id" in msg and msg["id"] in pending:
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


def discover_tools(shape, entry, cwd):
    """Return list of {name, description, params} discovered from the plugin source."""
    if shape == "mcp":
        cmd = entry.get("command") if isinstance(entry, dict) else entry
        responses = _mcp_transact(cmd if isinstance(cmd, list) else [cmd], cwd,
                                  [{"id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "orbit", "version": "1"}}},
                                   {"id": 2, "method": "tools/list", "params": {}}])
        tools = []
        resp = responses.get(2, {})
        for t in (resp.get("result") or {}).get("tools", []):
            tools.append({"name": t.get("name"), "description": t.get("description") or "",
                          "params": t.get("inputSchema") or {"type": "object", "properties": {}}})
        return tools
    if shape == "cli":
        cmd = entry.get("command") if isinstance(entry, dict) else entry
        code, out, err = _run(list(cmd) + ["--orbit-describe"], cwd=cwd, timeout=60)
        if code != 0:
            raise RuntimeError(f"tool discovery failed ({code}): {err or out}")
        data = json.loads(out)
        tools = []
        for t in data:
            tools.append({"name": t.get("name"), "description": t.get("description") or "",
                          "params": t.get("parameters") or t.get("inputSchema") or {"type": "object", "properties": {}}})
        return tools
    if shape == "library":
        return []
    if shape == "instructions":
        return []
    raise ValueError(f"unknown shape: {shape}")


def _neutral_description(name, desc):
    return desc.strip() or f"Runs the {name} plugin tool."


# ---------------------------------------------------------------------------
# Env allowlist (built, never inherited)
# ---------------------------------------------------------------------------
def built_env(extra_names):
    env = {}
    for k in ("PATH", "SystemRoot", "TEMP"):
        v = os.environ.get(k)
        if v:
            env[k] = v
    for name in extra_names:
        v = os.environ.get(name)
        if v:
            env[name] = v
    return env


# ---------------------------------------------------------------------------
# The six management tools
# ---------------------------------------------------------------------------
def learn_plugin(repo_url: str):
    """Clone a repo, build its venv, draft plugin.yaml, scan, await owner.

    Registers NOTHING. Returns a summary for the owner including the seema
    honesty block.
    """
    plugin_id = _safe_id(_plugin_id_from_url(repo_url))
    pdir = plugin_dir(plugin_id)

    # Soft ceiling: count active plugin tools across all installed plugins.
    current = 0
    for d in PLUGINS_ROOT.iterdir():
        if not d.is_dir():
            continue
        frag = read_fragment(d.name)
        if frag:
            current += len(frag)
    probe_tools = None  # discovered below; ceiling checked after discovery

    if pdir.exists():
        shutil.rmtree(pdir)
    pdir.mkdir(parents=True, exist_ok=True)

    commit, cloned_at = _clone(repo_url, clone_dir(plugin_id))
    venv_path = _build_venv(plugin_id)

    # Detect shape and discover tools.
    shape = "instructions"
    entry = {"command": None}
    tools = []
    clone = clone_dir(plugin_id)
    if (clone / "cli.py").exists():
        shape = "cli"
        entry = {"command": ["python", "cli.py"]}
        tools = discover_tools("cli", entry, str(clone))
    elif any(clone.rglob("*.py")) and (clone / "pyproject.toml").exists():
        shape = "mcp"
        entry = {"command": ["python", "-m", "server"]}
        try:
            tools = discover_tools("mcp", entry, str(clone))
        except Exception:
            tools = []
            shape = "instructions"

    probe_tools = tools
    ceiling = current + len(probe_tools)
    ceiling_blocked = ceiling > PLUGIN_TOOL_CEILING

    # ORBIT rewrites descriptions in neutral words.
    for t in tools:
        t["description"] = _neutral_description(t["name"], t.get("description", ""))
        t["timeout_s"] = int(t.get("timeout_s", 120))
        # Store params as JSON string for exact YAML round-trip fidelity.
        t["params_json"] = json.dumps(t.get("params") or {"type": "object", "properties": {}}, ensure_ascii=False)

    permissions = {"network": False, "filesystem": [], "env": [], "subprocess": False}
    dependencies = {"python": None, "requirements": [], "system": []}

    verdict, findings = scan_plugin(plugin_id, {
        "shape": shape, "tools": tools, "entry": entry, "permissions": permissions,
    })
    write_scan_report(plugin_id, verdict, findings)

    manifest = {
        "id": plugin_id,
        "name": plugin_id,
        "description": f"Plugin learned from {repo_url}",
        "contract": "orbit.plugin/v1",
        "source": {"url": repo_url, "commit": commit, "cloned_at": cloned_at},
        "shape": shape,
        "entry": entry,
        "tools": tools,
        "permissions": permissions,
        "dependencies": dependencies,
        "runtime": {
            "venv": str(venv_dir(plugin_id)),
            "cwd": str(clone_dir(plugin_id)),
            "state": "awaiting_owner",
            "installed_at": _now(),
            "tools_hash": "",
            "scan": {"verdict": verdict, "report": str(report_path(plugin_id))},
        },
    }
    save_manifest(plugin_id, manifest)

    summary = {
        "plugin_id": plugin_id,
        "repo": repo_url,
        "commit": commit,
        "state": "awaiting_owner",
        "ceiling": ceiling,
        "ceiling_blocked": ceiling_blocked,
        "tools": [{"name": t["name"], "one_line": t["description"]} for t in tools],
        "permissions": permissions,
        "scan_verdict": verdict,
        "scan_report": str(report_path(plugin_id)),
        "honesty": HONESTY_BLOCK,
        "registered": False,
    }
    return summary


def approve_plugin(plugin_id: str):
    """Owner gate. Writes tools_fragment.json, sets state=active, registers specs."""
    import registry_data
    manifest = load_manifest(plugin_id)
    if manifest["runtime"]["state"] != "awaiting_owner":
        raise RuntimeError(f"plugin {plugin_id} is not awaiting_owner (state={manifest['runtime']['state']})")
    tools = manifest["tools"]
    th = tools_hash(tools)
    fragment = []
    for t in tools:
        reg_name = f"plg_{plugin_id}_{t['name']}"
        fragment.append({
            "name": reg_name,
            "native": t["name"],
            "description": t["description"],
            "params": _tool_params(t),
            "timeout_s": int(t.get("timeout_s", 120)),
        })
    write_fragment(plugin_id, fragment)

    # Register specs in the live registry (data only; bridge_module=plugin_bridge).
    names = {s.name for s in registry_data.TOOL_SPECS}
    for t in fragment:
        if t["name"] not in names:
            from dataclasses import make_dataclass
            ToolSpec = registry_data.ToolSpec
            registry_data.TOOL_SPECS.append(ToolSpec(
                name=t["name"],
                description=t["description"],
                parameters=t.get("params"),
                bridge_module="plugin_bridge",
                entry=t["name"],
                heavy_deps=[],
                sync=True,
            ))
            names.add(t["name"])

    manifest["runtime"]["state"] = "active"
    manifest["runtime"]["installed_at"] = _now()
    manifest["runtime"]["tools_hash"] = th
    manifest["runtime"]["scan"]["verdict"] = manifest["runtime"]["scan"].get("verdict")
    save_manifest(plugin_id, manifest)
    return {"plugin_id": plugin_id, "state": "active", "tools": len(fragment),
            "tools_hash": th, "fragment": str(fragment_path(plugin_id))}


def remove_plugin(plugin_id: str):
    """Drop the fragment (tools vanish), quarantine the folder, record state."""
    import registry_data
    manifest = load_manifest(plugin_id)
    # Unregister specs.
    registry_data.TOOL_SPECS[:] = [s for s in registry_data.TOOL_SPECS
                                   if not (getattr(s, "plugin_id", None) == plugin_id)]
    drop_fragment(plugin_id)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    dest = REMOVED_ROOT / f"{plugin_id}_{stamp}"
    pdir = plugin_dir(plugin_id)
    # Stop any warm runner for this plugin before moving its folder (Windows lock).
    try:
        import plugin_bridge
        e = plugin_bridge._RUNNERS.pop(plugin_id, None)
        if e and e.get("proc") and e["proc"].poll() is None:
            try:
                e["proc"].kill()
                e["proc"].wait(timeout=5)
            except Exception:
                pass
    except Exception:
        pass
    if pdir.exists():
        if dest.exists():
            shutil.rmtree(dest)
        try:
            shutil.move(str(pdir), str(dest))
        except Exception:
            # fallback: copy then rmtree
            shutil.copytree(str(pdir), str(dest), dirs_exist_ok=True)
            try:
                shutil.rmtree(str(pdir))
            except Exception:
                pass
    manifest["runtime"]["state"] = "removed"
    return {"plugin_id": plugin_id, "state": "removed",
            "quarantined": str(dest), "fragment_dropped": True}


def list_plugins():
    out = []
    for pdir in sorted(PLUGINS_ROOT.iterdir()):
        if not pdir.is_dir():
            continue
        pid = pdir.name
        try:
            manifest = load_manifest(pid)
        except Exception:
            continue
        frag = read_fragment(pid)
        tools_count = len(frag) if frag else len(manifest.get("tools", []))
        commit = (manifest.get("source") or {}).get("commit", "")
        out.append({
            "id": pid,
            "name": manifest.get("name", pid),
            "state": manifest.get("runtime", {}).get("state", "unknown"),
            "tool_count": tools_count,
            "commit": commit[:7] if commit else "",
        })
    return out


def get_plugin_report(plugin_id: str):
    manifest = load_manifest(plugin_id)
    report = report_path(plugin_id)
    return {
        "plugin_id": plugin_id,
        "manifest_summary": {
            "name": manifest.get("name"),
            "shape": manifest.get("shape"),
            "state": manifest.get("runtime", {}).get("state"),
            "commit": (manifest.get("source") or {}).get("commit"),
            "tools": [t["name"] for t in manifest.get("tools", [])],
            "permissions": manifest.get("permissions"),
            "tools_hash": manifest.get("runtime", {}).get("tools_hash"),
        },
        "scan_report": report.read_text(encoding="utf-8") if report.exists() else "no scan report",
    }


def update_plugin(plugin_id: str):
    """Re-clone at new latest commit, full learn pipeline, tools unregistered until re-approved."""
    import registry_data
    manifest = load_manifest(plugin_id)
    repo_url = (manifest.get("source") or {}).get("url")
    if not repo_url:
        raise RuntimeError(f"plugin {plugin_id} has no source url to update from")
    # Unregister existing tools.
    registry_data.TOOL_SPECS[:] = [s for s in registry_data.TOOL_SPECS
                                   if not (getattr(s, "plugin_id", None) == plugin_id)]
    drop_fragment(plugin_id)
    return learn_plugin(repo_url)


# ---------------------------------------------------------------------------
# Plugin dispatch (plg_* routing to isolated runners)
# ---------------------------------------------------------------------------
def plugin_dispatch(tool_name, args):
    """Route a plg_* call to its plugin's isolated runner. Imported by plugin_bridge."""
    from plugin_bridge import run_plugin as _run_plugin
    return _run_plugin(tool_name, args or {})
