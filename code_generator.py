"""code_generator.py — Autonomous application and tool compiler for ORBIT.

Rebuild v2 (sandbox + approval): generated code no longer runs with ORBIT's
full privileges. It is (1) compile-checked and repaired as before, (2)
statically scanned (AST) for dangerous capabilities, (3) run inside a
sandbox folder with a scrubbed environment (no API keys are inherited), and
(4) if the scan flags it, saved but NOT run until the owner approves via
approve_and_run_generated(). Every generation also gets a unique filename
(the original overwrote one fixed dynamic_gui_tool.py every time).
Generation goes through model_router ("coder") instead of team_agents.
"""

import ast
import os
import re
import subprocess
import sys
import time

try:
    from dotenv import load_dotenv
    load_dotenv()
except Exception:
    pass

from core.paths import GENERATED_TOOLS_DIR

try:
    from skill_synthesizer import gen_tools_dir as _gen_tools_dir
    TOOLS_DIR = str(_gen_tools_dir())
except Exception:
    TOOLS_DIR = str(GENERATED_TOOLS_DIR)

os.makedirs(TOOLS_DIR, exist_ok=True)
SANDBOX_DIR = os.path.join(TOOLS_DIR, "_sandbox")
os.makedirs(SANDBOX_DIR, exist_ok=True)

RUN_TIMEOUT = 30

_PENDING = {"path": None, "flags": []}

_BAD_MODULES = {"os", "sys", "subprocess", "socket", "shutil", "pathlib", "urllib",
                "requests", "http", "ctypes", "importlib", "pkgutil", "webbrowser",
                "winreg", "pty", "signal"}
_BAD_BARE = {"eval", "exec", "__import__", "compile", "input", "globals", "locals",
             "vars", "breakpoint"}
# Dangerous on ANY object base:
_BAD_ATTRS_ANY = {"system", "popen", "Popen"}
# Dangerous only when rooted at a bad module (os.remove, subprocess.run, ...);
# the same names on ordinary objects (list.remove, str.replace) stay clean:
_BAD_ATTRS_ROOTED = {"run", "call", "remove", "unlink", "rmdir", "rename", "replace",
                     "move", "copy", "chmod", "kill", "terminate"}
_DRIVE_RE = re.compile(r"^[A-Za-z]:[\\/]")
_DOTDOT_RE = re.compile(r"(^|[\\/])\.\.([\\/]|$)")


def _generate(prompt_text):
    try:
        import model_router
        result = model_router.route("coder_chat", prompt_text)
    except Exception:
        return "ERROR: model router unavailable."
    if result.ok:
        return result.text
    return f"ERROR: {result.reason or 'model unavailable'}"


def _strip_fences(text):
    text = (text or "").strip()
    m = re.search(r"```(?:python)?\n(.*?)\n```", text, re.S)
    if m:
        return m.group(1)
    if text.startswith("```"):
        lines = text.split("\n")[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        return "\n".join(lines).strip()
    return text


def _compile_error(code):
    try:
        ast.parse(code)
        return None
    except SyntaxError as e:
        return f"SyntaxError: {e.msg} (line {e.lineno})"


def _fix_dims(code):
    return re.sub(r"(\d+)\s+x\s+(\d+)", r"\1x\2", code)


def _root_name(node):
    while isinstance(node, ast.Attribute):
        node = node.value
    return node.id if isinstance(node, ast.Name) else None


def _scan_code(code):
    flags = set()
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return ["unparseable code"]
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                root = a.name.split(".")[0]
                if root in _BAD_MODULES:
                    flags.add(f"import {root}")
        elif isinstance(node, ast.ImportFrom):
            root = (node.module or "").split(".")[0]
            if root in _BAD_MODULES:
                flags.add(f"import {root}")
        elif isinstance(node, ast.Call):
            fn = node.func
            if isinstance(fn, ast.Name) and fn.id in _BAD_BARE:
                flags.add(f"call {fn.id}")
            elif isinstance(fn, ast.Attribute):
                if fn.attr in _BAD_ATTRS_ANY:
                    flags.add(f"call .{fn.attr}")
                elif fn.attr in _BAD_ATTRS_ROOTED and _root_name(fn.value) in _BAD_MODULES:
                    flags.add(f"call .{fn.attr}")
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            s = node.value
            if _DRIVE_RE.match(s) or s.startswith(("/", "~")) or _DOTDOT_RE.search(s):
                flags.add("absolute/escaping path literal")
    return sorted(flags)


def _run_sandboxed(file_path):
    env = {
        "PATH": os.environ.get("PATH", ""),
        "SYSTEMROOT": os.environ.get("SYSTEMROOT", ""),
        "TEMP": SANDBOX_DIR,
        "TMP": SANDBOX_DIR,
        "PYTHONIOENCODING": "utf-8",
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    try:
        proc = subprocess.run([sys.executable, file_path], capture_output=True, text=True,
                              timeout=RUN_TIMEOUT, cwd=SANDBOX_DIR, env=env)
    except subprocess.TimeoutExpired:
        return "Generated code timed out during execution, sir."
    except Exception as e:
        return f"Failed to execute generated code, sir: {e}"
    stdout = (proc.stdout or "").strip()
    stderr = (proc.stderr or "").strip()
    if proc.returncode != 0:
        return f"Execution failed (exit {proc.returncode}), sir: {stderr or stdout}"
    if not stdout:
        return "Generated code executed successfully but produced no stdout, sir."
    return f"Output:\n{stdout}"


def _validate_and_repair(prompt, max_repairs=2):
    system_prompt = (f"User request: '{prompt}'. Write a complete, runnable Python script that fulfills "
                     "the request. Print the final result to stdout. Return ONLY valid Python code "
                     "enclosed in ```python and ``` with no extra text.")
    code_text = _generate(system_prompt) or ""
    if code_text.startswith("ERROR"):
        return None, code_text
    if not code_text.strip():
        return None, "Failed to receive generated code from the model, sir."
    code = _fix_dims(_strip_fences(code_text))
    for attempt in range(max_repairs + 1):
        err = _compile_error(code)
        if err is None:
            return code, None
        if attempt >= max_repairs:
            return None, err
        repair_prompt = ("Fix this Python code so it compiles and runs. Return ONLY the corrected code.\n\n"
                         f"{code}\n\nError: {err}")
        repaired = _generate(repair_prompt) or ""
        if repaired.startswith("ERROR"):
            return None, repaired
        if not repaired.strip():
            return None, "Repair attempt returned no code."
        code = _fix_dims(_strip_fences(repaired))
    return None, "Failed to validate generated code."


def _save_unique(code):
    stamp = time.strftime("gen_%Y%m%d_%H%M%S")
    n = 1
    while True:
        fname = f"{stamp}.py" if n == 1 else f"{stamp}_{n}.py"
        path = os.path.join(TOOLS_DIR, fname)
        try:
            with open(path, "x", encoding="utf-8") as f:
                f.write(code)
            return fname, path
        except FileExistsError:
            n += 1


def generate_and_run_code(prompt: str):
    code, err = _validate_and_repair(str(prompt))
    if code is None:
        return f"Failed to generate valid code, sir: {err}"
    try:
        fname, path = _save_unique(code)
    except OSError as e:
        return f"Failed to save generated code, sir: {e}"
    flags = _scan_code(code)
    if flags:
        _PENDING["path"] = path
        _PENDING["flags"] = flags
        return (f"Generated '{fname}', sir, but it needs things I do not run without your approval: "
                f"{', '.join(flags)}. It is saved, not run. Say the word and I will run it in the sandbox.")
    return _run_sandboxed(path)


def approve_and_run_generated():
    path = _PENDING.get("path")
    if not path or not os.path.isfile(path):
        _PENDING["path"] = None
        _PENDING["flags"] = []
        return "Nothing is waiting for approval, sir."
    result = _run_sandboxed(path)
    _PENDING["path"] = None
    _PENDING["flags"] = []
    return f"Approved and ran '{os.path.basename(path)}', sir.\n{result}"


def open_generated_tool(tool_name: str =""):
    if not os.path.isdir(TOOLS_DIR):
        return "The generated tools folder does not exist yet, sir."
    available = sorted(
        n for n in os.listdir(TOOLS_DIR)
        if n.endswith(".py") and not n.startswith("__") and os.path.isfile(os.path.join(TOOLS_DIR, n))
    )
    name = (tool_name or "").strip()
    if not name:
        if not available:
            return "No generated tools yet, sir. Ask me to build one and I will compile it."
        return "Generated tools available:\n" + "\n".join(f"  - {n}" for n in available)
    target = name if name.endswith(".py") else name + ".py"
    if target not in available:
        return f"I could not find a generated tool called '{tool_name}', sir."
    path = os.path.join(TOOLS_DIR, target)
    try:
        with open(path, "r", encoding="utf-8") as f:
            src = f.read()
    except Exception as e:
        return f"Failed to read '{target}', sir: {e}"
    err = _compile_error(src)
    if err:
        return f"Generated tool '{target}' failed compile check, sir: {err}"
    try:
        subprocess.Popen([sys.executable, path])
    except Exception as exc:
        return f"Failed to open '{target}', sir: {exc}"
    return f"Opening generated tool '{target}', sir."


__all__ = ["generate_and_run_code", "approve_and_run_generated", "open_generated_tool"]
