"""
kilo_bridge.py
KILO heavy builder bridge for ORBIT.

Exposes one manager tool: build_with_kilo(task: str, mode: str)
where mode is 'build' (new project) or 'debug' (existing file).

Runs Kilo Code's CLI headless in the background (auto-approve inside the sandbox
only), streams output to a log file, and never blocks the voice session.
Sandbox: full control only inside ORBIT_Projects/ (created if missing).
Deletes inside the playground go to ORBIT_Projects/_trash/ (timestamped).
Debug mode: automatic backup (<name>.bak_<timestamp>) before any change.
Debug flow: run file -> capture error -> fix -> re-run and verify -> report.
"""
import os
import re
import time
import shutil
import subprocess
import threading
from pathlib import Path
from datetime import datetime
from core.paths import PROJECTS_DIR, BUILD_LOG_PATH

try:
    from memory_engine import create_job as _me_create_job, update_job as _me_update_job, get_job as _me_get_job, list_jobs as _me_list_jobs, list_open_jobs as _me_list_open_jobs, append_session_now as _me_append_session_now, _conn as _me_conn
except Exception:
    _me_create_job = None
    _me_update_job = None
    _me_get_job = None
    _me_list_jobs = None
    _me_list_open_jobs = None
    _me_append_session_now = None

BASE_DIR = Path(__file__).parent
TRASH_DIR = PROJECTS_DIR / "_trash"

PROJECTS_DIR.mkdir(parents=True, exist_ok=True)
TRASH_DIR.mkdir(exist_ok=True)

KILO_MODEL = os.getenv("KILO_MODEL", "kilo/kilo-auto/free")
KILO_EXE_CANDIDATES = [
    os.getenv("KILO_EXE_PATH", ""),
    shutil.which("kilo") or "",
    r"C:\Users\mukul\.vscode\extensions\kilocode.kilo-code-7.8.17-win32-x64\bin\kilo.exe",
]


def _log_build_step(step: str):
    timestamp = time.strftime("%Y-%m-%d %H:%M:%S")
    entry = f"\n### {timestamp}\n- {step}\n"
    try:
        BUILD_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with open(BUILD_LOG_PATH, "a", encoding="utf-8") as f:
            f.write(entry)
    except Exception:
        pass


def get_kilo_exe() -> str | None:
    for c in KILO_EXE_CANDIDATES:
        if c and Path(c).exists():
            return c
    return None


def _safe_inside_projects(path: Path) -> bool:
    try:
        path.resolve().relative_to(PROJECTS_DIR.resolve())
        return True
    except Exception:
        return False


def _coerce_inside_projects(path: Path) -> Path:
    if _safe_inside_projects(path):
        return path
    return PROJECTS_DIR


def _slugify(text: str, max_len: int = 30) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", text.strip()).strip("_")
    if not slug:
        slug = "kilo_task"
    return slug[:max_len]


def _timestamp() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def safe_delete(target: Path) -> dict:
    """Move a file/folder inside the playground to _trash/ (timestamped), never permanent."""
    target = Path(target)
    if not target.exists():
        return {"status": "error", "error": "target does not exist"}
    if not _safe_inside_projects(target):
        return {"status": "error", "error": "refusing to delete outside ORBIT_Projects"}
    dest = TRASH_DIR / f"{target.name}_{_timestamp()}"
    try:
        if target.is_dir():
            shutil.move(str(target), str(dest))
        else:
            shutil.move(str(target), str(dest))
        _log_build_step(f"KILO: moved to trash {target} -> {dest}")
        return {"status": "ok", "trashed_to": str(dest)}
    except Exception as e:
        return {"status": "error", "error": str(e)}


def _backup_file(target: Path) -> Path | None:
    if not target.exists() or not target.is_file():
        return None
    if not _safe_inside_projects(target):
        return None
    backup = target.with_name(f"{target.name}.bak_{_timestamp()}")
    try:
        shutil.copy2(target, backup)
        _log_build_step(f"KILO: backup created {backup}")
        return backup
    except Exception as e:
        _log_build_step(f"KILO: backup failed {target}: {e}")
        return None


def _extract_paths(text: str) -> list:
    # Find path-like tokens
    paths = []
    for token in re.findall(r"[A-Za-z]:\\[^\s\"'`]+", text):
        p = Path(token.strip("\"'`"))
        if p.exists():
            paths.append(p)
    for token in re.findall(r"(?:[\w./-]+\.py|[\w./-]+\.txt|[\w./-]+\.js|[\w./-]+\.html|[\w./-]+\.css)", text):
        p = Path(token)
        if p.exists():
            paths.append(p)
    # de-dup
    seen = set()
    out = []
    for p in paths:
        if str(p) not in seen:
            seen.add(str(p))
            out.append(p)
    return out


# --- Job queue / batching ---

_jobs = {}          # id -> dict
_job_order = []     # ids in order
_queue_lock = threading.Lock()
_pending = []       # list of job ids queued
_worker_started = False
_worker_thread = None
BATCH_WINDOW_SECONDS = 4.0
def _pid_alive(pid):
    if not pid:
        return False
    try:
        if os.name == "nt":
            import subprocess as _sp
            r = _sp.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True, timeout=5)
            return str(pid) in r.stdout
        else:
            os.kill(pid, 0)
            return True
    except Exception:
        return False


def _hydrate_jobs_from_db():
    global _job_order
    if _me_list_jobs is None:
        return
    try:
        for j in _me_list_jobs(limit=200):
            if j["id"] not in _jobs:
                _jobs[j["id"]] = dict(j)
            if j["id"] not in _job_order:
                _job_order.append(j["id"])
    except Exception:
        pass


_hydrate_jobs_from_db()


def _new_job_id() -> str:
    return f"kilo_{int(time.time()*1000)}"


def _ensure_worker():
    global _worker_started, _worker_thread
    if _worker_started:
        return
    _worker_started = True
    _worker_thread = threading.Thread(target=_worker_loop, daemon=True)
    _worker_thread.start()


def _worker_loop():
    _log_build_step("KILO worker started")
    while True:
        # Wait for pending jobs
        while True:
            with _queue_lock:
                if _pending:
                    break
            time.sleep(0.5)
        # Batch window: collect jobs
        time.sleep(BATCH_WINDOW_SECONDS)
        with _queue_lock:
            batch_ids = list(_pending)
            _pending.clear()
        if not batch_ids:
            continue
        # Group by project_dir
        groups = {}
        for jid in batch_ids:
            job = _jobs.get(jid)
            if not job:
                continue
            groups.setdefault(job["project_dir"], []).append(jid)
        for proj_dir, jids in groups.items():
            _run_batch(proj_dir, jids)


def _run_batch(project_dir: str, job_ids: list):
    exe = get_kilo_exe()
    if not exe:
        _log_build_step("KILO: CLI not found; cannot run")
        for jid in job_ids:
            _jobs[jid]["status"] = "error"
            _jobs[jid]["error"] = "Kilo CLI not found"
        return

    proj = Path(project_dir)
    proj.mkdir(parents=True, exist_ok=True)
    if not _safe_inside_projects(proj):
        proj = PROJECTS_DIR
        proj.mkdir(exist_ok=True)

    # Build combined prompt
    jobs = [_jobs[jid] for jid in job_ids]
    if len(jobs) == 1:
        prompt = jobs[0]["task"]
        mode = jobs[0]["mode"]
    else:
        prompt = "Complete the following tasks in order, each in its own subfolder if needed:\n" + "\n".join(
            f"{i+1}. {j['task']}" for i, j in enumerate(jobs)
        )
        mode = "build"

    # Debug backup + verify handling for single debug job
    target_files = []
    pre_run_error = ""
    if len(jobs) == 1 and jobs[0]["mode"] == "debug":
        target_files = [p.resolve() for p in _extract_paths(jobs[0]["task"])]
        for tf in target_files:
            if _safe_inside_projects(tf):
                _backup_file(tf)
        # Pre-run to capture the actual error for the fix prompt
        for tf in target_files:
            if tf.suffix == ".py" and tf.exists():
                try:
                    r = subprocess.run(["python", str(tf)], capture_output=True, text=True, timeout=60, cwd=str(tf.parent))
                    if r.returncode != 0:
                        pre_run_error = (r.stderr or r.stdout or "non-zero exit")[:1000]
                        _log_build_step(f"KILO: pre-run captured error for {tf}: {pre_run_error[:120]}")
                except Exception as e:
                    pre_run_error = str(e)
                break

    log_path = proj / "kilo_output.log"
    report_path = proj / "KILO_REPORT.md"

    _log_build_step(f"KILO: starting batch of {len(jobs)} job(s) in {proj}")

    for jid in job_ids:
        _jobs[jid]["status"] = "running"
        _jobs[jid]["log_path"] = str(log_path)
        if _me_update_job is not None:
            try:
                _me_update_job(jid, status="running", progress=50, log_path=str(log_path))
            except Exception:
                pass

    # Run with retries for debug verify loop
    max_attempts = 3 if (len(jobs) == 1 and jobs[0]["mode"] == "debug") else 1
    verified = False
    last_error = ""
    for attempt in range(max_attempts):
        # Append error context on retry
        run_prompt = prompt
        if attempt == 0 and pre_run_error:
            run_prompt = prompt + f"\n\nThe file currently fails with this error:\n{pre_run_error}\nFix it and ensure a successful re-run."
        if attempt > 0 and last_error:
            run_prompt = run_prompt + f"\n\nPrevious run error:\n{last_error}\nFix and re-run to verify."
        run_prompt = f"Work only inside the directory {proj}. Do not read or modify anything outside it.\n\n{run_prompt}"

        cmd = [exe, "run", run_prompt, "--auto", "--dir", str(proj), "--format", "json", "-m", KILO_MODEL]
        creationflags = 0
        if os.name == "nt":
            creationflags = subprocess.CREATE_NEW_PROCESS_GROUP | getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
        try:
            with open(log_path, "a", encoding="utf-8") as lf:
                lf.write(f"\n===== ATTEMPT {attempt+1} =====\n")
                lf.flush()
                proc = subprocess.Popen(cmd, stdout=lf, stderr=subprocess.STDOUT, cwd=str(proj), creationflags=creationflags)
                for jid in job_ids:
                    _jobs[jid]["pid"] = proc.pid
                    if _me_update_job is not None:
                        try:
                            _me_update_job(jid, pid=proc.pid, status="running", progress=50)
                        except Exception:
                            pass
                try:
                    proc.wait(timeout=300)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
                    _log_build_step(f"KILO: timeout on attempt {attempt+1}")
                    last_error = "Timeout after 300s"
                    continue
        except Exception as e:
            _log_build_step(f"KILO: subprocess error: {e}")
            last_error = str(e)
            continue

        # For debug mode, verify by running target .py file
        if len(jobs) == 1 and jobs[0]["mode"] == "debug":
            py_targets = [tf for tf in target_files if tf.suffix == ".py" and tf.exists()]
            if py_targets:
                tf = py_targets[0].resolve()
                try:
                    r = subprocess.run(["python", str(tf)], capture_output=True, text=True, timeout=60, cwd=str(tf.parent))
                    if r.returncode == 0:
                        verified = True
                        last_error = ""
                        _log_build_step(f"KILO: verify passed {tf}")
                    else:
                        verified = False
                        last_error = (r.stderr or r.stdout or "non-zero exit")[:1000]
                        _log_build_step(f"KILO: verify failed {tf}: {last_error[:120]}")
                except Exception as e:
                    verified = False
                    last_error = str(e)
            else:
                verified = True
        else:
            verified = True

        if verified:
            break

    # Write report
    status = "completed" if (verified or len(jobs) > 1) else "failed"
    # For single debug, require verified
    if len(jobs) == 1 and jobs[0]["mode"] == "debug":
        status = "completed" if verified else "failed"

    report_lines = [
        "# KILO Report",
        "",
        f"## Mode: {mode}",
        f"## Status: {status}",
        f"## Project folder: {proj}",
        f"## Timestamp: {datetime.now().isoformat()}",
        "",
        "## Tasks",
    ]
    for j in jobs:
        report_lines.append(f"- {j['task']}")
    report_lines += ["", f"## Output log: {log_path}", ""]
    if last_error:
        report_lines.append(f"## Last error: {last_error}")
    if target_files:
        report_lines.append("## Backups created:")
        for tf in target_files:
            baks = list(tf.parent.glob(f"{tf.name}.bak_*"))
            for b in baks:
                report_lines.append(f"- {b}")
    try:
        report_path.write_text("\n".join(report_lines), encoding="utf-8")
    except Exception as e:
        _log_build_step(f"KILO: failed to write report: {e}")

    _log_build_step(f"KILO: batch finished status={status} proj={proj}")

    for jid in job_ids:
        _jobs[jid]["status"] = status
        _jobs[jid]["project_dir"] = str(proj)
        _jobs[jid]["report_path"] = str(report_path)
        _jobs[jid]["log_path"] = str(log_path)
        _jobs[jid]["error"] = last_error
        _jobs[jid]["verified"] = verified
        _jobs[jid]["progress"] = 100 if status == "completed" else (_jobs[jid].get("progress") or 50)
        if _me_update_job is not None:
            try:
                _me_update_job(jid, status=status, progress=_jobs[jid]["progress"], project_dir=str(proj),
                               report_path=str(report_path), log_path=str(log_path), error=last_error)
            except Exception:
                pass
    try:
        if _me_append_session_now is not None:
            _me_append_session_now(f"Kilo job finished: {job_ids} status={status}")
    except Exception:
        pass


def build_with_kilo(task: str, mode: str = "build", project_dir: str = None) -> dict:
    """Manager tool: queue a KILO heavy-build job. Returns immediately (non-blocking)."""
    if mode not in ("build", "debug"):
        mode = "build"

    exe = get_kilo_exe()
    if not exe:
        _log_build_step("KILO: CLI not found; queuing anyway (health check should have caught this)")

    # Determine project dir
    if project_dir:
        project_dir = str(_coerce_inside_projects(Path(project_dir)).resolve())
    elif mode == "debug":
        paths = _extract_paths(task)
        inside = [p for p in paths if _safe_inside_projects(p)]
        if inside:
            project_dir = str(inside[0].parent.resolve())
        else:
            project_dir = str(PROJECTS_DIR.resolve())
    else:
        project_dir = str((PROJECTS_DIR / f"{_slugify(task)}_{_timestamp()}").resolve())

    # Ensure inside playground
    project_dir = str(_coerce_inside_projects(Path(project_dir)).resolve())

    job_id = _new_job_id()
    job = {
        "id": job_id,
        "task": task,
        "mode": mode,
        "project_dir": project_dir,
        "status": "queued",
        "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "log_path": None,
        "report_path": None,
        "error": "",
        "verified": False,
        "pid": None,
        "progress": 0,
    }
    with _queue_lock:
        _jobs[job_id] = job
        _job_order.append(job_id)
        _pending.append(job_id)
    if _me_create_job is not None:
        try:
            _me_create_job(job_id, task, mode, project_dir, status="queued", pid=None)
        except Exception:
            pass
    _ensure_worker()
    _log_build_step(f"KILO: queued job {job_id} mode={mode} proj={project_dir}")
    try:
        if _me_append_session_now is not None:
            _me_append_session_now(f"Kilo job queued: {job_id} ({mode}) - {str(task)[:120]}")
    except Exception:
        pass

    return {
        "status": "started",
        "job_id": job_id,
        "mode": mode,
        "project_dir": project_dir,
    }


def get_kilo_job_status(job_id: str = None) -> dict:
    """Return status of a job (latest if job_id None)."""
    _hydrate_jobs_from_db()
    with _queue_lock:
        if job_id is None:
            if not _job_order:
                # fallback to db
                if _me_list_jobs is not None:
                    try:
                        jobs = _me_list_jobs(limit=1)
                        if jobs:
                            return dict(jobs[0])
                    except Exception:
                        pass
                return {"status": "none", "message": "No KILO jobs yet."}
            job_id = _job_order[-1]
        job = _jobs.get(job_id)
        if not job and _me_get_job is not None:
            try:
                job = _me_get_job(job_id)
            except Exception:
                job = None
        if not job:
            return {"status": "not_found", "job_id": job_id}
        return dict(job)


def get_kilo_report() -> str:
    """Return the latest KILO_REPORT.md content (if any)."""
    _hydrate_jobs_from_db()
    with _queue_lock:
        if not _job_order:
            # fallback db
            if _me_list_jobs is not None:
                try:
                    jobs = _me_list_jobs(limit=1)
                    if jobs:
                        job = jobs[0]
                        rp = job.get("report_path")
                        if rp and Path(rp).exists():
                            try:
                                return Path(rp).read_text(encoding="utf-8")
                            except Exception as e:
                                return f"Failed to read report: {e}"
                        return f"Job {job['id']} status={job['status']}; report not ready yet."
                except Exception:
                    pass
            return "No KILO jobs yet."
        job = _jobs.get(_job_order[-1])
    if not job and _me_get_job is not None:
        try:
            job = _me_get_job(_job_order[-1])
        except Exception:
            job = None
    if not job:
        return "No KILO job found."
    rp = job.get("report_path")
    if rp and Path(rp).exists():
        try:
            return Path(rp).read_text(encoding="utf-8")
        except Exception as e:
            return f"Failed to read report: {e}"
    # fallback: search
    reports = list(PROJECTS_DIR.rglob("KILO_REPORT.md"))
    if reports:
        try:
            return reports[-1].read_text(encoding="utf-8")
        except Exception as e:
            return f"Failed to read report: {e}"
    return f"Job {job['id']} status={job['status']}; report not ready yet."


def resume_kilo_job(job_id: str) -> dict:
    job = None
    if _me_get_job is not None:
        try:
            job = _me_get_job(job_id)
        except Exception:
            job = None
    if job is None:
        with _queue_lock:
            job = _jobs.get(job_id)
    if not job:
        return {"status": "not_found", "job_id": job_id}
    if _me_update_job is not None:
        try:
            _me_update_job(job_id, status="resumed")
        except Exception:
            pass
    # relaunch
    res = build_with_kilo(task=job["task"], mode=job.get("mode") or "build", project_dir=job.get("project_dir"))
    try:
        if _me_append_session_now is not None:
            _me_append_session_now(f"Resumed job {job_id} -> {res.get('job_id')}")
    except Exception:
        pass
    return res


def stop_kilo_job(job_id: str) -> dict:
    job = None
    if _me_get_job is not None:
        try:
            job = _me_get_job(job_id)
        except Exception:
            job = None
    if job is None:
        with _queue_lock:
            job = _jobs.get(job_id)
    if not job:
        return {"status": "not_found", "job_id": job_id}
    pid = job.get("pid")
    killed = False
    if pid and _pid_alive(pid):
        try:
            if os.name == "nt":
                subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, timeout=10)
            else:
                os.kill(pid, 9)
            killed = True
        except Exception:
            pass
    if _me_update_job is not None:
        try:
            _me_update_job(job_id, status="cancelled", progress=job.get("progress", 0))
        except Exception:
            pass
    with _queue_lock:
        if job_id in _jobs:
            _jobs[job_id]["status"] = "cancelled"
    try:
        if _me_append_session_now is not None:
            _me_append_session_now(f"Stopped job {job_id}")
    except Exception:
        pass
    return {"status": "cancelled", "job_id": job_id, "killed": killed}


def recover_kilo_jobs() -> list:
    _hydrate_jobs_from_db()
    open_jobs = []
    try:
        if _me_list_open_jobs is not None:
            open_jobs = _me_list_open_jobs()
    except Exception:
        open_jobs = []
    results = []
    for j in open_jobs:
        jid = j["id"]
        pid = j.get("pid")
        if pid and _pid_alive(pid):
            if _me_update_job is not None:
                try:
                    _me_update_job(jid, status="running", progress=max(j.get("progress", 0), 50))
                except Exception:
                    pass
            with _queue_lock:
                if jid in _jobs:
                    _jobs[jid]["status"] = "running"
            results.append({"id": jid, "state": "running"})
        else:
            rp = j.get("report_path")
            if rp:
                try:
                    from pathlib import Path as _P
                    if _P(rp).exists():
                        txt = _P(rp).read_text(encoding="utf-8", errors="ignore")
                        if "Status: completed" in txt:
                            if _me_update_job is not None:
                                _me_update_job(jid, status="completed", progress=100)
                            results.append({"id": jid, "state": "completed"})
                            continue
                        if "Status: failed" in txt:
                            if _me_update_job is not None:
                                _me_update_job(jid, status="failed", progress=j.get("progress", 50))
                            results.append({"id": jid, "state": "failed"})
                            continue
                except Exception:
                    pass
            if _me_update_job is not None:
                try:
                    _me_update_job(jid, status="interrupted", progress=j.get("progress", 50))
                except Exception:
                    pass
            results.append({"id": jid, "state": "interrupted"})
    return results


__all__ = [
    "build_with_kilo",
    "get_kilo_job_status",
    "get_kilo_report",
    "get_kilo_exe",
    "safe_delete",
    "resume_kilo_job",
    "stop_kilo_job",
    "recover_kilo_jobs",
    "PROJECTS_DIR",
    "TRASH_DIR",
]
