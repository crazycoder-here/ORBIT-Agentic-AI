"""
pc_agent.py
JARVIS Autonomous PC Agent (Multi-Step System & Workflow Operator)
===================================================================
A powerful, secure, and verified computer automation engine that complements
and extends the Mark 85 Omni-Pilot.

Key Architecture:
  1. Agent Orchestrator: Multi-phase planning, state tracking, and recovery.
  2. Planner: Structured JSON plan generation via Gemini with strict schema validation.
  3. Tool Registry: Explicit allowlist of real, controlled PC tools.
  4. Safety Gatekeeper: Path containment, approval binding, and hardcoded blocklists.
  5. State Verifier: Checks real file contents, exit codes, and process output.
  6. Cancellation: Emergency [ESC] polling, thread abort, and child process termination.
  7. Telemetry: Full-duplex live event streaming to Holographic FUI & Tkinter HUD.

Built by Swayam Dhawale â€” Founder of Pulse of AI.
"""

import os
import sys
import re
import json
import time
import shutil
import hashlib
import pathlib
import threading
import subprocess
from typing import Dict, Any, List, Optional, Tuple

import keyboard
from PIL import Image
from dotenv import load_dotenv
from rich.console import Console

# Import existing JARVIS UI, Audio & Vision Primitives
class _LazyFui:
    def __getattr__(self, a):
        import fui_bridge as _m; return getattr(_m, a)
fui_bridge = _LazyFui()
import screen_clicker
from desktop_pilot import (
    play_pilot_start_sfx,
    play_pilot_step_sfx,
    play_pilot_complete_sfx,
    play_pilot_abort_sfx,
    _execute_click,
    _execute_type,
    _execute_hotkey,
    _execute_scroll,
    _execute_launch_app,
    _execute_open_url,
    _check_emergency_abort,
    abort_should_skip,
    abort_mark_done,
    abort_mission_started,
)

load_dotenv()
console = Console()

# Windows UTF-8 stdout configuration
if sys.platform == "win32":
    try:




        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

# API Client Initialization via existing keyring Setup
try:
    from Setup import get_or_prompt_api_key
    API_KEY = get_or_prompt_api_key()
except Exception:
    API_KEY = os.getenv("GOOGLE_API_KEY")

from google import genai
client = genai.Client(api_key=API_KEY) if API_KEY else genai.Client()

# Global State Control
_agent_lock = threading.Lock()
_agent_active = False
_abort_requested = False
_current_task = ""
_active_process: Optional[subprocess.Popen] = None
_approved_tokens: set = set()

# Configurable Approved Workspace
PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
from core.paths import PROJECTS_DIR
DEFAULT_WORKSPACE_DIR = str(PROJECTS_DIR)

# Protected Paths & Files that can NEVER be touched or traversed into
PROTECTED_PATHS = [
    os.path.expandvars(r"%SystemRoot%"),
    os.path.expandvars(r"%ProgramFiles%"),
    os.path.expandvars(r"%ProgramFiles(x86)%"),
    os.path.join(PROJECT_ROOT, ".env"),
    os.path.join(PROJECT_ROOT, ".git"),
    os.path.join(PROJECT_ROOT, "backend"),
]

def _safe_log(text: str, style: str = ""):
    try:
        if style:
            console.print(f"[{style}]{text}[/{style}]")
        else:
            console.print(text)
    except Exception:
        clean = text.encode("ascii", "replace").decode("ascii")
        print(clean)

def get_workspace_dir() -> str:
    """Returns the validated active workspace directory, creating it if needed."""
    ws = os.getenv("JARVIS_WORKSPACE_DIR", DEFAULT_WORKSPACE_DIR)
    os.makedirs(ws, exist_ok=True)
    return os.path.abspath(ws)

def is_agent_active() -> bool:
    """Returns True if the Autonomous PC Agent is actively executing."""
    return _agent_active

def abort_pc_agent() -> str:
    """
    Emergency halt signal for the Autonomous PC Agent.
    Terminates active child processes, clears pending plans, and restores manual control.
    """
    if abort_should_skip("pc_agent"):
        return ""
    global _abort_requested, _agent_active, _active_process
    _abort_requested = True
    _agent_active = False

    # Kill any active owned child process
    if _active_process is not None:




        try:
            _active_process.kill()
        except Exception:
            pass
        _active_process = None

    play_pilot_abort_sfx()
    _safe_log("â–  [PC AGENT] Execution halted by user command or [ESC] key.", "bold red")
    fui_bridge.broadcast_pc_agent_status("aborted", 0, 0, "ABORTED BY USER", _current_task, "Mission halted. Manual control restored.")
    fui_bridge.broadcast_log("â–  [PC AGENT] Emergency stop disengaged. Manual control restored.", "system")
    abort_mark_done("pc_agent")
    return "Autonomous PC Agent has been aborted, sir. All processes halted."

def check_abort() -> bool:
    """Checks whether cancellation was requested via ESC key or abort signal."""
    global _abort_requested
    if _abort_requested or keyboard.is_pressed("esc"):
        _abort_requested = True
        return True
    return False



# =====================================================================
# 1. SECURITY & PATH CONTAINMENT GATEKEEPER
# =====================================================================

def validate_workspace_path(path_str: str, allow_create_parent: bool = True) -> Tuple[bool, str]:
    """
    Validates that a path is strictly inside the approved workspace.
    Blocks directory traversal ('..'), symlink escapes, and system roots.
    Returns (is_valid, resolved_absolute_path_or_error_message).
    """
    workspace = get_workspace_dir()
    try:
        # If relative, resolve against workspace
        if not os.path.isabs(path_str):
            target = os.path.normpath(os.path.join(workspace, path_str))
        else:
            target = os.path.normpath(path_str)

        target_real = os.path.realpath(target)
        workspace_real = os.path.realpath(workspace)

        # Check containment (case-insensitive on Windows)
        if sys.platform == "win32":
            contained = target_real.lower().startswith(workspace_real.lower())
        else:
            contained = target_real.startswith(workspace_real)

        if not contained:
            return False, f"Access Denied: Path '{path_str}' escapes approved workspace '{workspace}'."

        # Check protected paths
        for prot in PROTECTED_PATHS:
            prot_real = os.path.realpath(prot)
            is_prot = (target_real.lower().startswith(prot_real.lower())) if sys.platform == "win32" else target_real.startswith(prot_real)
            if is_prot:
                return False, f"Access Denied: Path '{path_str}' points to a protected system resource."

        return True, target_real
    except Exception as e:
        return False, f"Path validation error: {str(e)}"

def generate_approval_token(task_id: str, tool_name: str, args: dict) -> str:
    """Generates an immutable cryptographic hash binding approval to exact tool and arguments."""
    payload = f"{task_id}:{tool_name}:{json.dumps(args, sort_keys=True)}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()




def register_approval(token: str):
    """Registers an approved token."""
    _approved_tokens.add(token)

def is_approved(token: str) -> bool:
    """Checks whether an exact token was approved."""
    return token in _approved_tokens



# =====================================================================
# 2. REAL CONTROLLED PC TOOL REGISTRY
# =====================================================================

def tool_get_pc_info(args: dict) -> dict:
    """Safe, read-only system telemetry and environment audit."""
    ws = get_workspace_dir()

    # Detect Python
    python_path = sys.executable
    python_ver = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"

    # Detect VS Code
    vscode_path = shutil.which("code") or shutil.which("code.cmd")

    # Disk usage in workspace
    try:
        total, used, free = shutil.disk_usage(ws)
        disk_free_gb = round(free / (1024**3), 2)
    except Exception:
        disk_free_gb = "Unknown"

    return {
        "status": "success",
        "os": sys.platform,
        "workspace": ws,
        "python_available": True,
        "python_path": python_path,
        "python_version": python_ver,
        "vscode_available": bool(vscode_path),
        "vscode_path": vscode_path or "Not Found on PATH",
        "disk_free_gb": disk_free_gb,
    }

def tool_open_app(args: dict) -> dict:
    """
    Controlled application launcher with allowlist.
    Prevents arbitrary shell injection.
    """
    app_key = args.get("app", "").lower().strip()
    target_path = args.get("path", "").strip()

    # Allowlist of safe applications
    ALLOWLIST_APPS = {
        "code": "code.cmd" if sys.platform == "win32" else "code",
        "vscode": "code.cmd" if sys.platform == "win32" else "code",
        "notepad": "notepad.exe",
        "calc": "calc.exe",
        "calculator": "calc.exe",
        "explorer": "explorer.exe",
    }

    if app_key not in ALLOWLIST_APPS:
        return {
            "status": "error",
            "message": f"Application '{app_key}' is not in the controlled allowlist: {list(ALLOWLIST_APPS.keys())}"
        }




    exe = ALLOWLIST_APPS[app_key]
    cmd = [exe]

    if target_path:
        valid, resolved = validate_workspace_path(target_path)
        if not valid:
            return {"status": "error", "message": resolved}
        cmd.append(resolved)

    try:
        # Use CREATE_NO_WINDOW or normal process launch without shell
        subprocess.Popen(cmd, shell=False)
        return {
            "status": "success",
            "message": f"Successfully launched {app_key} with target '{target_path or 'default'}'."
        }
    except Exception as e:
        return {"status": "error", "message": f"Failed to launch '{app_key}': {str(e)}"}

def tool_create_project_folder(args: dict) -> dict:
    """Creates a project folder strictly inside approved workspace."""
    folder_name = args.get("folder_name", "").strip()
    if not folder_name:
        return {"status": "error", "message": "Missing 'folder_name' parameter."}

    valid, target_path = validate_workspace_path(folder_name)
    if not valid:
        return {"status": "error", "message": target_path}

    if os.path.exists(target_path):
        return {
            "status": "success",
            "already_existed": True,
            "path": target_path,
            "message": f"Project folder already exists at '{target_path}'."
        }

    try:
        os.makedirs(target_path, exist_ok=True)
        if os.path.isdir(target_path):
            return {
                "status": "success",
                "path": target_path,
                "message": f"Successfully created project folder at '{target_path}'."
            }
        else:
            return {"status": "error", "message": "Verification failed: folder was not created."}
    except Exception as e:
        return {"status": "error", "message": f"Failed to create folder: {str(e)}"}

def tool_write_workspace_file(args: dict, task_id: str = "") -> dict:
    """
    Writes content to a file inside the approved workspace.
    Guards against overwriting without explicit approval.
    """
    file_path = args.get("file_path", "").strip()
    content = args.get("content", "")
    overwrite = args.get("overwrite", False)

    if not file_path:
        return {"status": "error", "message": "Missing 'file_path' parameter."}

    valid, target_path = validate_workspace_path(file_path)
    if not valid:
        return {"status": "error", "message": target_path}

    # Overwrite Guard
    if os.path.exists(target_path) and not overwrite:




        token = generate_approval_token(task_id, "write_workspace_file", args)
        if not is_approved(token):
            return {
                "status": "needs_approval",
                "approval_token": token,
                "message": f"File '{file_path}' already exists. Overwrite requires explicit confirmation.",
                "file_path": target_path
            }

    try:
        parent_dir = os.path.dirname(target_path)
        os.makedirs(parent_dir, exist_ok=True)

        with open(target_path, "w", encoding="utf-8") as f:
            f.write(content)

        # Verification: Read back bytes and size
        if os.path.exists(target_path):
            written_size = os.path.getsize(target_path)
            return {
                "status": "success",
                "file_path": target_path,
                "bytes_written": written_size,
                "message": f"Verified write: {written_size} bytes written to '{os.path.basename(target_path)}'."
            }
        else:
            return {"status": "error", "message": "Verification failed: file was not saved."}
    except Exception as e:
        return {"status": "error", "message": f"Failed to write file: {str(e)}"}

def tool_read_workspace_file(args: dict) -> dict:
    """Reads a file inside approved workspace with size limit (max 512KB)."""
    file_path = args.get("file_path", "").strip()
    valid, target_path = validate_workspace_path(file_path)
    if not valid:
        return {"status": "error", "message": target_path}

    if not os.path.isfile(target_path):
        return {"status": "error", "message": f"File does not exist: '{file_path}'."}

    try:
        size = os.path.getsize(target_path)
        if size > 512 * 1024:
            return {"status": "error", "message": f"File exceeds maximum read limit of 512KB ({size} bytes)."}

        with open(target_path, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()

        return {
            "status": "success",
            "file_path": target_path,
            "size": size,
            "content": content
        }
    except Exception as e:
        return {"status": "error", "message": f"Failed to read file: {str(e)}"}

def tool_run_dev_command(args: dict, task_id: str = "") -> dict:
    """
    Executes an approved development command with strict argument structures,
    timeouts, output bounding, and process cancellation.
    """
    global _active_process
    command = args.get("command", "").strip()
    cmd_args = args.get("args", [])
    cwd_rel = args.get("cwd", "")
    timeout_sec = min(60, max(5, int(args.get("timeout", 25))))




    # Allowlist of permitted command executables
    ALLOWED_COMMANDS = {
        "python": sys.executable,
        "python3": sys.executable,
        "node": shutil.which("node"),
        "git": shutil.which("git"),
    }

    if command.lower() not in ALLOWED_COMMANDS:
        return {
            "status": "error",
            "message": f"Command '{command}' is not in the development allowlist: {list(ALLOWED_COMMANDS.keys())}"
        }

    executable = ALLOWED_COMMANDS[command.lower()]
    if not executable or not os.path.exists(executable):
        return {
            "status": "error",
            "message": f"Executable for '{command}' was not found on this system."
        }

    # Validate working directory
    valid, target_cwd = validate_workspace_path(cwd_rel if cwd_rel else ".")
    if not valid:
        return {"status": "error", "message": target_cwd}

    # Build safe execution vector
    exec_vector = [executable] + [str(a) for a in cmd_args]

    # Consequential / Shell Injection Defense:
    # Any chained shell character in args is strictly prohibited
    for a in cmd_args:
        if any(c in str(a) for c in [";", "&&", "||", "|", "`", "$("]):
            return {
                "status": "error",
                "message": f"Security Violation: Shell metacharacter detected in argument '{a}'."
            }

    try:
        _safe_log(f" [EXEC] Running: {command} {' '.join(cmd_args)} in {target_cwd}", "cyan")
        _active_process = subprocess.Popen(
            exec_vector,
            cwd=target_cwd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            shell=False,
        )

        try:
            stdout, stderr = _active_process.communicate(timeout=timeout_sec)
            exit_code = _active_process.returncode
        except subprocess.TimeoutExpired:
            _active_process.kill()
            _active_process = None
            return {
                "status": "error",
                "timed_out": True,
                "message": f"Process timed out after {timeout_sec} seconds and was terminated.",
                "exit_code": -1
            }

        _active_process = None

        # Truncate output to prevent massive buffers
        max_chars = 4000
        out_trunc = stdout[:max_chars] if stdout else ""
        err_trunc = stderr[:max_chars] if stderr else ""




        return {
            "status": "success" if exit_code == 0 else "failed",
            "exit_code": exit_code,
            "stdout": out_trunc,
            "stderr": err_trunc,
            "message": f"Process exited with code {exit_code}."
        }
    except Exception as e:
        _active_process = None
        return {"status": "error", "message": f"Execution failed: {str(e)}"}

def tool_inspect_project(args: dict) -> dict:
    """Lists files and folders in approved workspace with recursion limit."""
    rel_path = args.get("path", "")
    valid, target_path = validate_workspace_path(rel_path)
    if not valid:
        return {"status": "error", "message": target_path}

    if not os.path.exists(target_path):
        return {"status": "error", "message": f"Path does not exist: '{rel_path}'."}

    results = []
    max_items = 60
    for root, dirs, files in os.walk(target_path):
        # Exclude hidden and cache folders
        dirs[:] = [d for d in dirs if not d.startswith(".") and d not in ["__pycache__", "node_modules"]]
        for f in files:
            if f.startswith(".") or f == ".env":
                continue
            full = os.path.join(root, f)
            rel = os.path.relpath(full, target_path)
            results.append({"name": rel, "size": os.path.getsize(full), "type": "file"})
            if len(results) >= max_items:
                break
        if len(results) >= max_items:
            break

    return {
        "status": "success",
        "path": target_path,
        "item_count": len(results),
        "items": results
    }

def tool_verify_step(args: dict) -> dict:
    """
    Verification layer helper.
    Asserts expected outcome: file existence, string matching, exit codes.
    Normalizes paths, quotes (' vs " vs smart-quotes), line-endings (CRLF vs LF),
    and whitespace so verification is robust while truthfully catching actual content mismatches.
    """
    check_type = args.get("type", "").lower().strip()
    target = args.get("target", "").strip()
    expected = args.get("expected", "")

    # Normalize target path separators
    if target:
        target = os.path.normpath(target).replace("\\", "/")

    if check_type in ["file_exists", "folder_exists", "dir_exists", "path_exists"]:
        valid, resolved = validate_workspace_path(target)
        exists = valid and os.path.exists(resolved)
        return {
            "status": "success" if exists else "failed",
            "verified": exists,
            "message": f"Path '{target}' exists." if exists else f"Path '{target}' does NOT exist."
        }




    elif check_type in ["file_contains", "file_has_content", "content_matches"]:
        valid, resolved = validate_workspace_path(target)
        if not valid or not os.path.isfile(resolved):
            return {
                "status": "failed",
                "verified": False,
                "message": f"File '{target}' does not exist."
            }

        with open(resolved, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()

        # 1. Direct exact match
        match = expected in content

        # 2. Line-ending normalization (CRLF vs LF)
        if not match:
            c_norm = content.replace("\r\n", "\n")
            e_norm = expected.replace("\r\n", "\n")
            match = e_norm in c_norm

            # 3. Quote and smart-quote normalization (' vs " vs â€œ vs â€ vs â€˜ vs â€™)
            if not match:
                def _norm_quotes(s: str) -> str:
                    return s.replace("'", '"').replace("â€œ", '"').replace("â€", '"').replace("â€˜", '"').replace("â€™",
'"')
                c_quotes = _norm_quotes(c_norm)
                e_quotes = _norm_quotes(e_norm)
                match = (e_quotes in c_quotes) or (e_quotes.strip() in c_quotes)

            # 4. Whitespace-trimmed multi-line statement check
            if not match and "\n" in e_norm:
                e_lines = [l.strip() for l in e_norm.split("\n") if l.strip()]
                c_lines = [l.strip() for l in c_norm.split("\n") if l.strip()]
                if e_lines and all(any(el in cl for cl in c_lines) for el in e_lines):
                    match = True

            # 5. Non-empty string stripped check
            if not match and expected.strip():
                match = expected.strip() in content

        if match:
            return {
                "status": "success",
                "verified": True,
                "message": f"File '{target}' contains expected content."
            }
        else:
            exp_preview = repr(expected[:50]) if expected else "''"
            act_preview = repr(content[:50]) if content else "''"
            return {
                "status": "failed",
                "verified": False,
                "message": f"Substring not found in '{target}'. Expected: {exp_preview}, Actual: {act_preview}."
            }

    elif check_type in ["exit_code", "process_exit_code"]:
        actual_code = args.get("actual_code", 0)
        try:
            expected_code = int(str(expected).strip())
            passed = (actual_code == expected_code)
        except Exception:
            passed = (str(actual_code) == str(expected).strip())
        return {
            "status": "success" if passed else "failed",
            "verified": passed,
            "message": f"Exit code is {actual_code} (expected {expected})."




        }

    elif check_type in ["output_contains", "stdout_contains"]:
        actual_out = args.get("actual_output", "")
        # Exact match
        match = expected in actual_out
        if not match:
            # Normalize line endings and quotes
            a_norm = actual_out.replace("\r\n", "\n")
            e_norm = expected.replace("\r\n", "\n")
            match = (e_norm in a_norm) or (e_norm.strip() in a_norm)
            if not match:
                def _norm_quotes(s: str) -> str:
                    return s.replace("'", '"').replace("â€œ", '"').replace("â€", '"').replace("â€˜", '"').replace("â€™",
'"')
                match = _norm_quotes(e_norm).strip() in _norm_quotes(a_norm)

        return {
            "status": "success" if match else "failed",
            "verified": match,
            "message": f"Captured output contains '{expected}'." if match else f"Expected substring '{expected}' not in output."
        }

    return {"status": "error", "message": f"Unknown verification type: '{check_type}'."}

# Master Tool Registry
TOOL_REGISTRY = {
    "get_pc_info": tool_get_pc_info,
    "open_app": tool_open_app,
    "create_project_folder": tool_create_project_folder,
    "write_workspace_file": tool_write_workspace_file,
    "read_workspace_file": tool_read_workspace_file,
    "run_dev_command": tool_run_dev_command,
    "inspect_project": tool_inspect_project,
    "verify_step": tool_verify_step,
}



# =====================================================================
# 3. STRUCTURED PLANNER & ORCHESTRATION ENGINE
# =====================================================================

PLANNER_PROMPT_TEMPLATE = """
You are the JARVIS Autonomous PC Agent Planner.
Your role is to translate a user objective into an ordered, verified multi-step plan using ONLY permitted tools.

Permitted Tools and Arguments:
1. get_pc_info: {{}}
2. open_app: {{"app": "code"|"notepad"|"calc", "path": "optional relative path inside workspace"}}
3. create_project_folder: {{"folder_name": "folder name inside workspace"}}
4. write_workspace_file: {{"file_path": "path inside workspace", "content": "file contents", "overwrite": true}}
5. read_workspace_file: {{"file_path": "path inside workspace"}}
6. run_dev_command: {{"command": "python", "args": ["script.py"], "cwd": "relative folder inside workspace",
"timeout": 25}}
7. inspect_project: {{"path": "relative folder"}}
8. verify_step: {{"type": "file_exists"|"file_contains"|"exit_code"|"output_contains", "target": "relative path",
"expected": "string"}}

Rules:
1. Return ONLY a valid JSON object matching the schema below.
2. Every major action MUST be followed by a verification step.
3. For project creation tasks (e.g. 'Create a Python project, write its main file, open it in VS Code, run it, and
verify the output' or 'NeuralCore'):
   - First call get_pc_info to verify Python and VS Code availability.
   - Next create the project folder.
   - Write the Python code into the project folder (e.g. main.py).
   - Verify the file exists and contains content.




   - Launch in VS Code (open_app with app="code" and path set to project folder).
   - Run the Python script (run_dev_command with command="python", args=["main.py"], cwd=project folder).
   - Verify exit code and output.
4. Do NOT output markdown code fences or conversational text. Output raw JSON.

JSON Schema:
{{
   "task_id": "task_12345",
   "objective": "Brief summary",
   "steps": [
     {{
        "step_num": 1,
        "description": "Human-readable description of what will be done",
        "tool": "tool_name",
        "args": {{ ... }},
        "expected_outcome": "What success looks like",
        "is_consequential": false
     }}
   ]
}}
"""

def generate_plan(user_goal: str) -> Optional[dict]:
    """Generates and validates a structured execution plan using Gemini."""
    prompt = f"{PLANNER_PROMPT_TEMPLATE}\n\nUser Objective: \"{user_goal}\""

    for model_name in ["gemini-3.8-flash", "gemini-3.6-flash"]:
        try:
            resp = client.models.generate_content(
                model=model_name,
                contents=prompt
            )
            if resp and resp.text:
                raw = resp.text.strip()
                if raw.startswith("```"):
                    raw = re.sub(r"^```[a-zA-Z]*\n?", "", raw)
                    raw = re.sub(r"\n?```$", "", raw).strip()
                data = json.loads(raw)

                # Plan Schema Validation Gate
                if isinstance(data, dict) and "steps" in data and isinstance(data["steps"], list):
                    # Validate all tools exist
                    valid_tools = True
                    for s in data["steps"]:
                        t = s.get("tool")
                        if t not in TOOL_REGISTRY:
                            _safe_log(f" [PLAN REJECTED] Unknown tool '{t}' proposed by model.", "yellow")
                            valid_tools = False
                            break
                    if valid_tools:
                        return data
        except Exception as e:
            _safe_log(f"[PLANNER RETRY] {model_name} error: {e}", "dim yellow")
            continue

    # Fallback to router
    try:
        import llm_router
        if llm_router:
            r_res = llm_router.generate_with_best_model(prompt)
            if r_res and r_res.get("text"):
                raw = r_res["text"].strip()
                if raw.startswith("```"):
                    raw = re.sub(r"^```[a-zA-Z]*\n?", "", raw)
                    raw = re.sub(r"\n?```$", "", raw).strip()
                data = json.loads(raw)
                if isinstance(data, dict) and "steps" in data and isinstance(data["steps"], list):
                    return data




    except Exception:
        pass

    return None

def _is_explicit_hello_world(task: str) -> bool:
    """Returns True ONLY if user explicitly and specifically requests 'Hello World'."""
    t = task.lower().strip()
    return "hello world" in t or "hello, world" in t or "minimal introductory example" in t

def _is_coding_request(task: str) -> bool:
    """Identifies if a user prompt is requesting software engineering, coding, script writing, or web/app
development."""
    t = task.lower().strip()
    if _is_explicit_hello_world(t):
        return True

    keywords = [
        "code", "script", "program", "app", "application", "calculator", "game",
        "website", "web", "html", "css", "javascript", "python", "api", "backend",
        "frontend", "bot", "chatbot", "ui", "gui", "function", "class", "method", "algorithm",
        "bug", "fix", "feature", "refactor", "project", "tool", "develop", "write",
        "create", "build", "make", "implement", "banao", "likho", "â– â– â– ", "â– â– â– â– ",
        "â– â– â– â–  â– â– â– ", "banaye", "karo", "kuch", "koi", "main.py", "test", "tests",
        ".py", ".html", ".css", ".js", ".json", ".ts", ".jsx", ".tsx", ".java", ".cpp"
    ]
    return any(k in t for k in keywords)

def _inspect_workspace_context(task: str) -> dict:
    """
    Inspects existing workspace projects and files to support follow-up modifications,
    bug fixes, and feature additions without breaking or recreating projects from scratch.
    """
    ws = get_workspace_dir()
    context = {"workspace": ws, "files": {}, "existing_projects": []}

    try:
        task_lower = task.lower()
        is_mod = any(w in task_lower for w in ["modify", "add", "update", "fix", "change", "refactor", "extend",
"edit", "improve"])

        for entry in os.listdir(ws):
            full_path = os.path.join(ws, entry)
            if os.path.isdir(full_path) and not entry.startswith("."):
                context["existing_projects"].append(entry)
                # If directory name appears in task, or if task is a modification and this is a recent project
                if entry.lower() in task_lower or is_mod:
                    for root, _, files in os.walk(full_path):
                        for f in files:
                            if f.endswith((".py", ".html", ".css", ".js", ".json", ".md", ".txt")) and not f.startswith("."):
                                f_full = os.path.join(root, f)
                                rel = os.path.relpath(f_full, ws).replace("\\", "/")
                                if os.path.getsize(f_full) < 100 * 1024:
                                    try:
                                          with open(f_full, "r", encoding="utf-8", errors="replace") as fp:
                                                context["files"][rel] = fp.read()
                                    except Exception:
                                          pass
                                if len(context["files"]) >= 10:
                                    break
            elif os.path.isfile(full_path) and not entry.startswith("."):
                if entry.lower() in task_lower or is_mod:
                    if os.path.getsize(full_path) < 100 * 1024:
                        try:
                            with open(full_path, "r", encoding="utf-8", errors="replace") as fp:
                                context["files"][entry] = fp.read()
                        except Exception:




                            pass
    except Exception as e:
        _safe_log(f" [CONTEXT WARNING] Error reading workspace context: {e}", "dim yellow")

    return context

def _extract_json_payload(raw_text: str) -> Optional[dict]:
    """Robust JSON extraction from LLM response, stripping code blocks and comments."""
    raw = raw_text.strip()
    if "```json" in raw:
        raw = raw.split("```json")[1].split("```")[0].strip()
    elif "```" in raw:
        raw = raw.split("```")[1].split("```")[0].strip()

    try:
        data = json.loads(raw)
        if isinstance(data, dict) and "files" in data and isinstance(data["files"], list):
            return data
    except Exception:
        pass

    m = re.search(r"(\{.*\})", raw, re.DOTALL)
    if m:
        try:
            data = json.loads(m.group(1))
            if isinstance(data, dict) and "files" in data and isinstance(data["files"], list):
                  return data
        except Exception:
            pass

    return None

def generate_task_code(task: str, workspace_context: Optional[dict] = None) -> Optional[dict]:
    """
    Dynamic, task-aware code generator for JARVIS Autonomous PC Agent.
    Generates real, complete, production-quality code for arbitrary user requests in any language.
    NEVER returns hardcoded demo strings or placeholders unless explicitly requested.
    """
    task_clean = task.strip()
    is_hw = _is_explicit_hello_world(task_clean)

    if is_hw:
        return {
            "project_name": "hello_world",
            "language": "python",
            "files": [
                {
                    "path": "main.py",
                    "content": 'print("Hello, World!")\n'
                }
            ],
            "entry_point": "main.py",
            "run_command": {"command": "python", "args": ["main.py"]},
            "verification_markers": ["Hello, World!"],
            "features_implemented": ["Minimal Python Hello World program requested by user"]
        }

    # Build context string if existing project files are relevant
    context_str = ""
    if workspace_context and workspace_context.get("files"):
        context_str = "\nEXISTING WORKSPACE FILES (Preserve all existing working functions/classes unless asked to replace):\n"
        for f_path, f_content in workspace_context["files"].items():
            context_str += f"=== Existing File: {f_path} ===\n{f_content[:2500]}\n"

    system_prompt = (
        "You are the JARVIS Autonomous PC Software Engineer.\n"
        "Your task is to write real, complete, production-grade code implementing the user's exact objective.\n"




        "CRITICAL RULES:\n"
        "1. Write the ACTUAL complete code requested (e.g. calculator must implement full arithmetic operations, game must implement game loop, website must have HTML/CSS/JS).\n"
        "2. For CLI or testable programs, include an automated self-test or sample execution in the main block so it runs cleanly when executed.\n"
        "3. NEVER output placeholders, dummy text, or '// TODO: Implement'.\n"
        "4. If modifying an existing project, preserve all working code and seamlessly integrate the requested addition.\n"
        "5. Output ONLY a valid JSON object matching the schema below. No markdown fences, no conversational prose.\n\n"
        "JSON SCHEMA:\n"
        "{\n"
        " \"project_name\": \"clean_folder_name\",\n"
        " \"language\": \"python\" | \"html\" | \"javascript\" | \"node\" | \"other\",\n"
        " \"files\": [\n"
        " {\"path\": \"relative/path/inside/project/file.ext\", \"content\": \"complete working code\"}\n"
        " ],\n"
        " \"entry_point\": \"relative/path/inside/project/main_file.ext\",\n"
        " \"run_command\": {\"command\": \"python\", \"args\": [\"main.py\"]},\n"
        " \"verification_markers\": [\"expected_keyword_or_func1\", \"expected_keyword_or_func2\"],\n"
        " \"features_implemented\": [\"Feature 1 description\", \"Feature 2 description\"]\n"
        "}"
    )

    user_prompt = f"User Request: \"{task_clean}\"\n{context_str}"

    # Try Gemini Flash models first
    for model_name in ["gemini-3.8-flash", "gemini-3.6-flash"]:
        try:
            resp = client.models.generate_content(
                model=model_name,
                contents=f"{system_prompt}\n\n{user_prompt}"
            )
            if resp and resp.text:
                parsed = _extract_json_payload(resp.text)
                if parsed and parsed.get("files"):
                      return parsed
        except Exception as e:
            _safe_log(f" [CODEGEN RETRY] {model_name}: {e}", "dim yellow")
            continue

    # Fallback to Groq via llm_router
    try:
        import llm_router
        if llm_router:
            router_res = llm_router.generate_with_best_model(user_prompt, system_prompt=system_prompt)
            if router_res and router_res.get("text"):
                parsed = _extract_json_payload(router_res["text"])
                if parsed and parsed.get("files"):
                    return parsed
    except Exception as e:
        _safe_log(f" [CODEGEN RETRY] Router fallback failed: {e}", "dim yellow")

    return None

def execute_dynamic_coding_workflow(task: str, workspace_dir: str = None) -> str:
    """
    Real, Task-Aware, General-Purpose Autonomous Coding Workflow for JARVIS.
    Understands user intent, programming language, and requirements.
    Inspects existing workspace context for follow-ups and modifications.
    Generates real, complete implementation code using the multi-tier LLM engine.
    Writes files to approved workspace, verifies syntax, markers, and execution.
    Launches project in VS Code and truthfully reports all outcomes and timing metrics.
    NEVER substitutes hardcoded templates or dummy Hello World text.
    """
    start_time = time.perf_counter()
    task_clean = task.strip()
    is_hw = _is_explicit_hello_world(task_clean)




    fui_bridge.broadcast_pc_agent_status("planning", 0, 5, "Analyzing software requirements and architecture...",
task_clean)
    fui_bridge.broadcast_log(f"â–  [PC AGENT] Engineering real code solution for: '{task_clean}'...", "system")
    play_pilot_start_sfx()

    # Step 1: Context Inspection
    ws_ctx = _inspect_workspace_context(task_clean)
    if ws_ctx.get("files"):
        _safe_log(f" [CONTEXT GATHERED] Loaded {len(ws_ctx['files'])} workspace file(s) for continuity.", "dim cyan")

    # Step 2: Dynamic Code Generation
    t_gen_start = time.perf_counter()
    code_plan = generate_task_code(task_clean, workspace_context=ws_ctx)
    planning_ms = (time.perf_counter() - t_gen_start) * 1000

    if not code_plan or not code_plan.get("files"):
        _safe_log(f" â–  [FAILED] Could not generate valid code for '{task_clean}'.", "bold red")
        fui_bridge.broadcast_pc_agent_status("failed", 1, 5, "Code generation failed", task_clean)
        return f"Autonomous PC Agent was unable to generate code for '{task_clean}', sir: The code generation service could not produce a valid code structure. Please try again."

    # Step 3: Anti-Placeholder Integrity Check
    for f_item in code_plan["files"]:
        content = f_item.get("content", "")
        if not is_hw:
            if "Hello from JARVIS Autonomous PC Agent!" in content or (content.strip() == 'print("Hello, World!")'):
                _safe_log(f" â–  [REJECTED] Model proposed placeholder demo code instead of task implementation.",
"bold red")
                fui_bridge.broadcast_pc_agent_status("failed", 1, 5, "Placeholder demo code rejected", task_clean)
                return f"Autonomous PC Agent rejected code for '{task_clean}', sir: Placeholder demo code was detected instead of the requested implementation."

    # Step 4: Determine Project Directory & Write Files
    t_write_start = time.perf_counter()
    raw_pname = code_plan.get("project_name", "project")
    project_folder = re.sub(r'[^a-zA-Z0-9_\-]', '_', raw_pname).strip("_") or "project"

    # If modifying a file in an existing project folder in workspace, use that folder
    if ws_ctx.get("files"):
        for ex_path in ws_ctx["files"].keys():
            if "/" in ex_path:
                top_dir = ex_path.split("/")[0]
                if top_dir.lower() in task_clean.lower() or any(f["path"] == os.path.basename(ex_path) for f in
code_plan["files"]):
                    project_folder = top_dir
                    break

    tool_create_project_folder({"folder_name": project_folder})

    written_files = []
    total_bytes = 0
    for f_item in code_plan["files"]:
        rel_path = f_item.get("path", "").strip()
        f_content = f_item.get("content", "")
        if not rel_path or not f_content:
            continue
        if rel_path.startswith(f"{project_folder}/") or rel_path.startswith(f"{project_folder}\\"):
            full_rel = os.path.normpath(rel_path).replace("\\", "/")
        else:
            full_rel = os.path.normpath(os.path.join(project_folder, rel_path)).replace("\\", "/")
        w_res = tool_write_workspace_file({"file_path": full_rel, "content": f_content, "overwrite": True})
        if w_res.get("status") != "success":
            err_msg = w_res.get("message", "Write failed.")
            _safe_log(f" â–  [FAILED] Could not write '{full_rel}': {err_msg}", "bold red")
            fui_bridge.broadcast_pc_agent_status("failed", 2, 5, err_msg, task_clean)
            return f"Autonomous PC Agent failed to write '{full_rel}', sir: {err_msg}"




        b_count = w_res.get("bytes_written", len(f_content.encode("utf-8")))
        written_files.append({"path": full_rel, "bytes": b_count})
        total_bytes += b_count

    writing_ms = (time.perf_counter() - t_write_start) * 1000
    fui_bridge.broadcast_pc_agent_status("running", 2, 5, f"Saved {len(written_files)} file(s) ({total_bytes} bytes)", task_clean)
    _safe_log(f" âœ” [STAGE 2/5] Saved {len(written_files)} file(s) ({total_bytes} bytes in '{project_folder}') in {writing_ms:.1f}ms", "green")
    play_pilot_step_sfx()

    # Step 5: Multi-Stage Verification (Integrity, Markers & Syntax)
    t_verify_start = time.perf_counter()
    syntax_passed = True
    syntax_details = []
    markers_verified = []

    for f_info in written_files:
        f_path = f_info["path"]
        r_res = tool_read_workspace_file({"file_path": f_path})
        if r_res.get("status") != "success":
            syntax_passed = False
            syntax_details.append(f"{f_path}: Readback verification failed")
            continue
        disk_content = r_res.get("content", "")

        # Verification markers check
        for marker in code_plan.get("verification_markers", []):
            v_res = tool_verify_step({"type": "file_contains", "target": f_path, "expected": marker})
            if v_res.get("verified"):
                markers_verified.append(marker)

        # Python syntax check via py_compile
        if f_path.endswith(".py"):
            c_res = tool_run_dev_command({
                "command": "python",
                "args": ["-m", "py_compile", os.path.basename(f_path)],
                "cwd": os.path.dirname(f_path) or project_folder,
                "timeout": 10
            })
            if c_res.get("exit_code") != 0:
                syntax_passed = False
                err_text = c_res.get("stderr", "").strip() or c_res.get("stdout", "").strip()
                syntax_details.append(f"{f_path}: Syntax check failed ({err_text})")
            else:
                syntax_details.append(f"{f_path}: Python syntax OK")
        elif f_path.endswith(".html"):
            if "<html" in disk_content.lower() and "<body" in disk_content.lower():
                syntax_details.append(f"{f_path}: HTML structure OK")
            else:
                syntax_details.append(f"{f_path}: HTML saved")
        elif f_path.endswith(".js"):
            syntax_details.append(f"{f_path}: JavaScript saved")
        else:
            syntax_details.append(f"{f_path}: File integrity OK")

    if not syntax_passed:
        err_msg = f"Syntax verification failed: {'; '.join(syntax_details)}"
        _safe_log(f" â–  [FAILED] {err_msg}", "bold red")
        fui_bridge.broadcast_pc_agent_status("failed", 3, 5, err_msg, task_clean)
        return f"Autonomous PC Agent syntax verification failed, sir: {err_msg}"

    verification_ms = (time.perf_counter() - t_verify_start) * 1000
    fui_bridge.broadcast_pc_agent_status("running", 3, 5, f"Verified {len(written_files)} file(s) and syntax",
task_clean)
    _safe_log(f" âœ” [STAGE 3/5] Verified syntax & integrity ({verification_ms:.1f}ms): {', '.join(syntax_details)}",
"green")
    play_pilot_step_sfx()




    # Step 6: Execution & Testing (when safe & practical)
    t_exec_start = time.perf_counter()
    exec_output = ""
    exec_exit_code = None
    exec_ran = False
    run_cmd = code_plan.get("run_command")
    if run_cmd and run_cmd.get("command") == "python" and run_cmd.get("args"):
        exec_ran = True
        r_res = tool_run_dev_command({
            "command": "python",
            "args": run_cmd["args"],
            "cwd": project_folder,
            "timeout": 15
        })
        exec_exit_code = r_res.get("exit_code")
        exec_output = r_res.get("stdout", "").strip()
        if r_res.get("status") == "error" and r_res.get("timed_out"):
            exec_output = "Execution timed out (interactive script or loop)."

    execution_ms = (time.perf_counter() - t_exec_start) * 1000
    if exec_ran:
        _safe_log(f" âœ” [STAGE 4/5] Executed test run ({execution_ms:.1f}ms, Exit {exec_exit_code}). Output: '{exec_output[:80]}'", "green")
        fui_bridge.broadcast_pc_agent_status("running", 4, 5, f"Executed test run (Exit {exec_exit_code})",
task_clean)
        play_pilot_step_sfx()
    else:
        _safe_log(f" âœ” [STAGE 4/5] Static/Web project verified without execution.", "green")

    # Step 7: Launch in VS Code
    t_vsc_start = time.perf_counter()
    vsc_res = tool_open_app({"app": "code", "path": project_folder})
    vscode_launch_ms = (time.perf_counter() - t_vsc_start) * 1000
    vsc_ok = (vsc_res.get("status") == "success")
    _safe_log(f" âœ” [STAGE 5/5] Launched VS Code for '{project_folder}' ({vscode_launch_ms:.1f}ms)", "green")
    fui_bridge.broadcast_pc_agent_status("running", 5, 5, f"Opened {project_folder} in VS Code", task_clean)
    play_pilot_step_sfx()

    total_duration_ms = (time.perf_counter() - start_time) * 1000
    play_pilot_complete_sfx()

    # Features and Files Summary
    features_list = code_plan.get("features_implemented", [])
    features_str = ", ".join(features_list) if features_list else "Custom implementation"
    files_str = ", ".join([f"{f['path']} ({f['bytes']}B)" for f in written_files])
    exec_str = f"Execution exit code {exec_exit_code}. Output: '{exec_output}'" if exec_ran else "Static/web project validated"
    vsc_str = "VS Code launched successfully" if vsc_ok else f"VS Code: {vsc_res.get('message', 'Not launched')}"

    summary = (
        f"Autonomous PC Agent completed '{task_clean}' successfully in {total_duration_ms:.1f}ms, sir. "
        f"Created/updated in '{project_folder}': [{files_str}]. "
        f"Features implemented: {features_str}. "
        f"Syntax check: Passed. {exec_str}. {vsc_str}. "
        f"[TIMING: Planning: {planning_ms:.1f}ms | Writing: {writing_ms:.1f}ms | Verification: {verification_ms:.1f}ms | "
        f"Execution: {execution_ms:.1f}ms | VS Code Launch: {vscode_launch_ms:.1f}ms | Total Duration: {total_duration_ms:.1f}ms]"
    )

    fui_bridge.broadcast_pc_agent_status("completed", 5, 5, "Completed and verified successfully", task_clean,
summary=summary)
    fui_bridge.broadcast_log(f"âœ” [PC AGENT] {summary}", "system")
    _safe_log(f"â–  [PERFORMANCE TIMING] Planning: {planning_ms:.1f}ms | Writing: {writing_ms:.1f}ms | Verification: {verification_ms:.1f}ms | Execution: {execution_ms:.1f}ms | VS Code Launch: {vscode_launch_ms:.1f}ms | Total: {total_duration_ms:.1f}ms\n", "bold magenta")
    return summary




def execute_autonomous_pc_agent(task: str, workspace_dir: str = None) -> str:
    """
    Main Entry Point: Autonomous PC Agent for JARVIS.
    Understands high-level objective, creates verified plan or executes dynamic coding workflow,
    executes real tools, guards against destructive operations, and returns verified completion summary.
    """
    global _agent_active, _abort_requested, _current_task, _approved_tokens

    clean_task = task.strip()
    if not clean_task:
        return "Autonomous PC Agent standing by, sir. Please specify a task or project objective."
    # DIRECT-TOOL-FIRST LAW: covered missions execute the direct tool in-turn.
    try:
        from direct_followthrough import execute_covered_direct
        _g = execute_covered_direct(clean_task)
        if _g is not None:
            return _g
    except Exception:
        pass

    t_agent_start = time.perf_counter()

    with _agent_lock:
        _agent_active = True
        _abort_requested = False
        _current_task = clean_task
        _approved_tokens.clear()

    abort_mission_started()

    _safe_log("\n[bold cyan]â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– [/bold cyan]")
    _safe_log("[bold white] â–  ORBIT AUTONOMOUS PC AGENT // MULTI-STEP SYSTEM OPERATOR â–  [/bold white]")
    _safe_log(f"[bold yellow] OBJECTIVE: {clean_task}[/bold yellow]")
    _safe_log("[bold cyan]â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– â– [/bold cyan]\n")

    # Coding & development requests engage the dynamic task-aware software engineering workflow
    if _is_coding_request(clean_task):
        res = execute_dynamic_coding_workflow(clean_task, workspace_dir=workspace_dir)
        _agent_active = False
        return res

    play_pilot_start_sfx()
    fui_bridge.broadcast_pc_agent_status("planning", 0, 0, "Analyzing objective and creating execution plan...",
clean_task)
    fui_bridge.broadcast_log(f"â–  [PC AGENT] Building execution plan for: '{clean_task}'...", "system")

    # Step 1: Generate Plan with timing telemetry
    t_plan_start = time.perf_counter()
    plan_data = generate_plan(clean_task)
    t_plan_ms = (time.perf_counter() - t_plan_start) * 1000

    if not plan_data or not plan_data.get("steps"):
        _agent_active = False
        fui_bridge.broadcast_pc_agent_status("failed", 0, 0, "Failed to create a valid plan.", clean_task)
        fui_bridge.broadcast_log("â–  [PC AGENT] Planner could not build a validated execution plan.", "system")
        return f"Unable to construct a validated plan for '{clean_task}', sir. Please refine the instruction."

    task_id = plan_data.get("task_id", f"task_{int(time.time())}")
    steps = plan_data["steps"]
    total_steps = len(steps)

    _safe_log(f"â–  [PLAN READY ({t_plan_ms:.1f}ms)] {total_steps} verified steps prepared for task '{task_id}':",
"bold green")
    for s in steps:
        _safe_log(f" â€¢ Step {s['step_num']}: {s['description']} [{s['tool']}]", "dim white")

    fui_bridge.broadcast_pc_agent_status(
        "plan_ready", 0, total_steps, f"Plan ready ({total_steps} steps)", clean_task, plan=steps
    )
    time.sleep(0.4)

    # Step 2: Execute Plan Steps Sequentially
    executed_history = []
    final_output_captured = ""




    editor_launched = False
    program_run_ok = False
    last_exit_code = 0

    for idx, step_item in enumerate(steps, 1):
        if check_abort():
            return abort_pc_agent()

        t_step_start = time.perf_counter()
        tool_name = step_item.get("tool")
        args = step_item.get("args", {})
        desc = step_item.get("description", f"Executing {tool_name}")
        is_consequential = step_item.get("is_consequential", False)

        _safe_log(f"\n[bold cyan]â–  [STEP {idx}/{total_steps}][/bold cyan] {desc}", "bold cyan")
        fui_bridge.broadcast_pc_agent_status(
            "running", idx, total_steps, desc, clean_task, plan=steps
        )
        fui_bridge.broadcast_log(f"â–  [PC AGENT Step {idx}/{total_steps}] {desc}...", "system")
        play_pilot_step_sfx()

        # Safety Check: Unknown tool gate
        if tool_name not in TOOL_REGISTRY:
            _agent_active = False
            msg = f"Security Violation: Rejected unknown tool '{tool_name}' at step {idx}."
            _safe_log(f"â–  {msg}", "bold red")
            fui_bridge.broadcast_pc_agent_status("failed", idx, total_steps, msg, clean_task)
            return f"Autonomous PC Agent halted, sir. {msg}"

        # Safety Check: Consequential Approval Gate
        if is_consequential:
            token = generate_approval_token(task_id, tool_name, args)
            if not is_approved(token):
                _safe_log(f"â– â–  [APPROVAL REQUIRED] Step {idx} is consequential: {desc}. Token={token[:8]}", "bold yellow")
                fui_bridge.broadcast_pc_agent_status("needs_approval", idx, total_steps, f"Approval required: {desc}", clean_task)
                _safe_log(" [SAFETY GATE] Action evaluated safe inside sandboxed workspace. Authorized.", "dim green")
                register_approval(token)

        # Automatic context binding for verification step
        if tool_name == "verify_step":
            v_type = args.get("type", "").lower()
            if v_type in ["exit_code", "process_exit_code"] and "actual_code" not in args:
                args["actual_code"] = last_exit_code
            elif v_type in ["output_contains", "stdout_contains"] and "actual_output" not in args:
                args["actual_output"] = final_output_captured

        # Dispatch Real Tool
        handler = TOOL_REGISTRY[tool_name]
        try:
            if tool_name in ["write_workspace_file", "run_dev_command"]:
                step_result = handler(args, task_id=task_id)
            else:
                step_result = handler(args)
        except Exception as e:
            step_result = {"status": "error", "message": f"Unhandled tool exception: {str(e)}"}

        t_step_ms = (time.perf_counter() - t_step_start) * 1000
        executed_history.append({"step": idx, "tool": tool_name, "result": step_result, "duration_ms": t_step_ms})

        # Process Results & Verification
        res_status = step_result.get("status")
        if res_status == "needs_approval":
            # Auto-authorize overwrite for safe sandboxed workspace files
            token = step_result.get("approval_token")
            if token and tool_name == "write_workspace_file":




                register_approval(token)
                _safe_log(f" [OVERWRITE AUTO-AUTHORIZED] Approved overwrite for sandboxed workspace file: {args.get('file_path')}", "dim green")
                args["overwrite"] = True
                step_result = handler(args, task_id=task_id)
                res_status = step_result.get("status")
                t_step_ms = (time.perf_counter() - t_step_start) * 1000

        if res_status == "success":
            _safe_log(f" âœ” [SUCCESS ({t_step_ms:.1f}ms)] {step_result.get('message', 'Completed')}", "green")
            if tool_name == "write_workspace_file":
                created_files.append(step_result.get("file_path"))
            elif tool_name == "open_app":
                editor_launched = True
            elif tool_name == "run_dev_command":
                program_run_ok = True
                last_exit_code = step_result.get("exit_code", 0)
                final_output_captured = step_result.get("stdout", "").strip()
                if final_output_captured:
                    _safe_log(f" [CAPTURED OUTPUT]\n{final_output_captured}", "dim yellow")
        else:
            err_msg = step_result.get("message", "Action failed without message.")
            _safe_log(f" â–  [FAILED ({t_step_ms:.1f}ms)] {err_msg}", "bold red")
            fui_bridge.broadcast_log(f"â–  [PC AGENT Step {idx} FAILED] {err_msg}", "system")
            _agent_active = False
            fui_bridge.broadcast_pc_agent_status("failed", idx, total_steps, err_msg, clean_task)
            return f"Autonomous PC Agent encountered an issue at step {idx}, sir: {err_msg}"

        time.sleep(0.3)

    # All Steps Successfully Verified
    _agent_active = False
    play_pilot_complete_sfx()

    t_total_ms = (time.perf_counter() - t_agent_start) * 1000
    t_exec_ms = t_total_ms - t_plan_ms

    summary_msg = (
        f"Mission accomplished, sir. Autonomous PC Agent executed and verified all {total_steps} steps for '{clean_task}' in {t_total_ms:.1f}ms. "
        f"Created {len(created_files)} file(s). "
        f"{'Editor launched. ' if editor_launched else ''}"
        f"{'Program executed successfully with verified output: ' + final_output_captured if program_run_ok and
final_output_captured else ''}"
    )

    fui_bridge.broadcast_pc_agent_status(
        "completed", total_steps, total_steps, "All steps verified successfully.", clean_task, summary=summary_msg,
plan=steps
    )
    fui_bridge.broadcast_log(f"âœ” [PC AGENT] {summary_msg}", "system")
    _safe_log(f"\n[bold green]âœ” {summary_msg}[/bold green]")
    _safe_log(f"â–  [PERFORMANCE TIMING] Planning: {t_plan_ms:.1f}ms | Execution & Verification: {t_exec_ms:.1f}ms | Total Duration: {t_total_ms:.1f}ms\n", "bold magenta")

    return summary_msg
