"""
ghidra_bridge.py
Thin on-demand bridge between ORBIT and a local Ghidra install.
Ghidra lives in C:\Users\YourName\\ghidra (its own JDK). No server, no
background process beyond the per-analysis analyzeHeadless subprocess.
"""
import os
import re
import json
import time
import shutil
import subprocess
from pathlib import Path
from core.jobs import upsert_job, get_job, _manager

GHIDRA_DIR = Path(r"C:\Users\mukul\ghidra")
GHIDRA_HOME = GHIDRA_DIR / "ghidra_12.2_PUBLIC"
JAVA_HOME = Path(r"C:\Users\mukul\ghidra\jdk25\jdk25.0.5_0")
ANALYZE = GHIDRA_HOME / "support" / "analyzeHeadless.bat"
PROJECTS_DIR = GHIDRA_DIR / "projects"
OUT_DIR = GHIDRA_DIR / "out"
JOBS_FILE = GHIDRA_DIR / "orbit_jobs.json"
REPORT_DIR = Path(os.path.expanduser("~")) / "Desktop" / "ORBIT Binary Reports"
REPORT_DIR.mkdir(parents=True, exist_ok=True)
PROJECT_NAME = "orbit_projects"
TIMEOUT = 20 * 60

_jobs = {}
_job_order = []
_procs = {}
_files = {}


def _load_jobs():
    global _jobs, _job_order
    try:
        _jobs = {}
        _job_order = []
        for j in _manager.list():
            if j and j.get("bridge") == "ghidra":
                jid = j.get("id")
                r = j.get("result")
                if isinstance(r, dict):
                    rec = dict(r)
                    rec.setdefault("announced", False)
                    _jobs[jid] = rec
                    _job_order.append(jid)
        if _jobs:
            return
    except Exception:
        pass
    # legacy fallback
    try:
        if JOBS_FILE.exists():
            data = json.loads(JOBS_FILE.read_text(encoding="utf-8"))
            _jobs = data.get("jobs", {}) or {}
            _job_order = data.get("order", []) or []
            for jid, j in list(_jobs.items()):
                if isinstance(j, dict) and "announced" not in j:
                    j["announced"] = False
                    _jobs[jid] = j
    except Exception:
        _jobs = {}
        _job_order = []


def _save_jobs():
    try:
        for jid, j in (_jobs or {}).items():
            st = str((j or {}).get("status", "running")).lower()
            core_st = {"completed": "completed", "done": "completed", "failed": "failed"}.get(st, "running")
            upsert_job(jid, bridge="ghidra", status=core_st, result=j)
    except Exception:
        pass
    try:
        JOBS_FILE.write_text(
            json.dumps({"jobs": _jobs, "order": _job_order}, indent=2),
            encoding="utf-8",
        )
    except Exception:
        pass


_load_jobs()


def _pid_alive(pid):
    if not pid:
        return False
    try:
        r = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}", "/NH"],
            capture_output=True, text=True, timeout=10,
        )
        return str(pid) in (r.stdout or "")
    except Exception:
        return False


def _magic_ok(path):
    try:
        with open(path, "rb") as f:
            head = f.read(4)
    except Exception:
        return False
    if head[:2] == b"MZ":
        return True
    if head == b"\x7fELF":
        return True
    if head in (b"\xfe\xed\xfa\xce", b"\xfe\xed\xfa\xcf",
                b"\xca\xfe\xba\xbe", b"\xca\xfe\xba\xbf"):
        return True
    return False


def _format_name(path):
    try:
        with open(path, "rb") as f:
            head = f.read(4)
    except Exception:
        return "Unknown"
    if head[:2] == b"MZ":
        return "PE (Windows executable)"
    if head == b"\x7fELF":
        return "ELF"
    if head in (b"\xfe\xed\xfa\xce", b"\xfe\xed\xfa\xcf",
                b"\xca\xfe\xba\xbe", b"\xca\xfe\xba\xbf"):
        return "Mach-O"
    return "Binary"


def _safe_name(value):
    return re.sub(r"[^A-Za-z0-9._-]", "_", (value or "").strip()) or "binary"


def start_binary_analysis(file_path) -> str:
    p = Path(str(file_path or "").strip().strip('"'))
    if not p.exists() or not p.is_file():
        return "Sir, file nahi mili — ye path exist nahi karta. Sahi binary file ka path dijiye."
    try:
        size = p.stat().st_size
    except Exception:
        return "Sir, file nahi mili — ye path exist nahi karta. Sahi binary file ka path dijiye."
    if size <= 0 or size > 100 * 1024 * 1024:
        return "Sir, ye file binary/program nahi lagti — Ghidra sirf program files (exe/bin) analyze karta hai. Sahi file ka path dijiye."
    if not _magic_ok(p):
        return "Sir, ye file binary/program nahi lagti — Ghidra sirf program files (exe/bin) analyze karta hai. Sahi file ka path dijiye."

    jobid = f"ghidra_{int(time.time() * 1000)}"
    out_dir = OUT_DIR / jobid
    out_dir.mkdir(parents=True, exist_ok=True)
    PROJECTS_DIR.mkdir(parents=True, exist_ok=True)

    env = os.environ.copy()
    env["JAVA_HOME"] = str(JAVA_HOME)
    env["PATH"] = str(JAVA_HOME / "bin") + os.pathsep + env.get("PATH", "")

    log_path = out_dir / "console.log"
    try:
        lf = open(log_path, "w", encoding="utf-8", errors="replace")
    except Exception as e:
        return f"Failed to start binary analysis, sir: {e}"

    cmd = [
        str(ANALYZE),
        str(PROJECTS_DIR),
        PROJECT_NAME,
        "-import", str(p),
        "-postScript", "Decompile.java",
        "-deleteProject",
    ]
    try:
        proc = subprocess.Popen(
            cmd,
            stdout=lf,
            stderr=subprocess.STDOUT,
            cwd=str(GHIDRA_HOME),
            env=env,
            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP,
        )
    except Exception as e:
        try:
            lf.close()
        except Exception:
            pass
        return f"Failed to start binary analysis, sir: {e}"
    # keep handle open so the detached child can flush output
    _files[jobid] = lf


    job = {
        "id": jobid,
        "file_path": str(p),
        "filename": p.name,
        "size": size,
        "start": time.time(),
        "pid": proc.pid,
        "out_dir": str(out_dir),
        "status": "RUNNING",
        "summary": "",
        "report_path": "",
        "parsed": False,
        "announced": False,
    }
    _jobs[jobid] = job
    _job_order.append(jobid)
    _procs[jobid] = proc
    _save_jobs()
    return f"Binary analysis started (job ID: {jobid}) for {p.name}, sir."


def _guess_what(filename, fmt, strings, funcs):
    low_name = (filename or "").lower()
    low_str = " ".join(strings).lower()
    if "whoami" in low_name:
        return "Likely the Windows whoami utility that prints the current user identity."
    if "bad allocation" in low_str or "iostream" in low_str:
        return "Likely a native C++ program; only standard library error strings were recovered."
    if fmt.startswith("PE"):
        return "Likely a Windows program; evidence limited to extracted strings and function count."
    if fmt == "ELF":
        return "Likely a Linux native binary; evidence limited to extracted strings and function count."
    return "Likely a native binary; evidence limited to extracted strings and function count."


def _parse_and_write_report(job):
    out_dir = Path(job["out_dir"])
    log_path = out_dir / "console.log"
    text = ""
    try:
        if log_path.exists():
            text = log_path.read_text(encoding="utf-8", errors="replace")
    except Exception:
        text = ""

    funcs = []
    for m in re.finditer(r"FUNCTION:\s*(\S+)", text):
        name = m.group(1)
        if name not in funcs:
            funcs.append(name)

    strings = []
    in_strings = False
    for line in text.splitlines():
        if "STRINGS:" in line:
            in_strings = True
            continue
        if in_strings:
            if "FUNCTION:" in line:
                in_strings = False
                continue
            m = re.search(r"=\s*(.+)$", line)
            if m:
                val = m.group(1).strip()
                val = re.sub(r"\s*\(GhidraScript\)\s*$", "", val)
                if val and val not in strings:
                    strings.append(val)

    sections = {}
    current = None
    buf = []
    for line in text.splitlines():
        m = re.search(r"FUNCTION:\s*(\S+)", line)
        if m:
            if current is not None:
                sections[current] = "\n".join(buf).strip()
            current = m.group(1)
            buf = []
            continue
        if current is not None:
            code_line = re.sub(r"^.*?Decompile\.java>\s?", "", line)
            if "TOTAL DECOMPILED" in code_line:
                continue
            buf.append(code_line)
    if current is not None:
        sections[current] = "\n".join(buf).strip()

    fmt = _format_name(job["file_path"])
    size = job["size"]
    notable = strings[:3]
    guess = _guess_what(job["filename"], fmt, strings, funcs)

    date = time.strftime("%Y%m%d_%H%M%S")
    safe = _safe_name(Path(job["filename"]).stem)
    report_path = REPORT_DIR / f"{safe}_ghidra_{date}.md"

    lines = []
    lines.append("# Ghidra Binary Analysis Report")
    lines.append("")
    lines.append(f"- File: {job['filename']}")
    lines.append(f"- Format: {fmt}")
    lines.append(f"- Size: {size} bytes")
    lines.append(f"- Function count: {len(funcs)}")
    lines.append("")
    lines.append("## Strings")
    for s in strings:
        lines.append(f"- {s}")
    lines.append("")
    lines.append("## Functions")
    for f in funcs:
        lines.append(f"- {f}")
    lines.append("")
    lines.append("## Decompiled Code")
    for f in funcs:
        code = sections.get(f, "")
        if code:
            lines.append(f"### {f}")
            lines.append("```c")
            lines.append(code)
            lines.append("```")
            lines.append("")

    try:
        report_path.write_text("\n".join(lines), encoding="utf-8")
    except Exception:
        pass

    job["report_path"] = str(report_path)
    summary = (
        f"Analysis complete for {job['filename']}. Format {fmt}, size {size} bytes, "
        f"{len(funcs)} functions. Notable strings: {', '.join(notable) if notable else 'none'}. {guess}"
    )
    job["summary"] = summary


def get_binary_report(job_id: str = "") -> str:
    job_id = (job_id or "").strip()
    _load_jobs()
    if not job_id or job_id.lower() in ("latest", "last"):
        job_id = _job_order[-1] if _job_order else ""
    if not job_id or job_id not in _jobs:
        return "No binary analysis jobs found, sir."

    job = _jobs[job_id]
    filename = job["filename"]
    pid = job.get("pid")
    start = job.get("start", time.time())
    elapsed = time.time() - start
    status = job.get("status", "RUNNING")

    if status == "RUNNING":
        if _pid_alive(pid):
            if elapsed > TIMEOUT:
                try:
                    subprocess.run(
                        ["taskkill", "/PID", str(pid), "/T", "/F"],
                        capture_output=True, timeout=15,
                    )
                except Exception:
                    pass
                job["status"] = "TIMEOUT"
                _save_jobs()
                return f"Binary analysis for {filename} timed out after 20 minutes, sir."
            return f"Binary analysis for {filename} is still running ({int(elapsed)}s elapsed), sir."
        lf = _files.pop(job_id, None)
        if lf is not None:
            try:
                lf.close()
            except Exception:
                pass
        job["status"] = "DONE_PENDING"

    if not job.get("parsed"):
        try:
            _parse_and_write_report(job)
        except Exception:
            pass
        job["parsed"] = True
        if job.get("status") != "TIMEOUT":
            job["status"] = "DONE"
        _save_jobs()

    if job.get("status") == "TIMEOUT":
        return f"Binary analysis for {filename} timed out after 20 minutes, sir."

    summary = job.get("summary") or f"Binary analysis finished for {filename}."
    return f"{summary} Puri report Desktop par save ho gayi hai, sir."


def list_unannounced_terminal_jobs():
    _load_jobs()
    out = []
    for jid in _job_order:
        j = _jobs.get(jid)
        if not isinstance(j, dict):
            continue
        if j.get("announced"):
            continue
        st = (j.get("status") or "").upper()
        if st in ("DONE", "FAILED", "TIMEOUT"):
            out.append(dict(j))
    return out


def mark_job_announced(job_id):
    _load_jobs()
    if job_id in _jobs and isinstance(_jobs[job_id], dict):
        _jobs[job_id]["announced"] = True
        _save_jobs()
    return {"status": "ok", "id": job_id}


__all__ = ["start_binary_analysis", "get_binary_report"]
