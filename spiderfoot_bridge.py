"""
spiderfoot_bridge.py
Thin on-demand bridge between ORBIT and a local SpiderFoot instance.
SpiderFoot lives in C:\Users\YourName\\spiderfoot (its own venv). This module
only starts/stops the server and collects results.
"""
import os
import subprocess
import json
import time
import requests
from pathlib import Path
from core.jobs import upsert_job, get_job, _manager
from core.paths import SPIDERFOOT_JOBS_PATH
from dotenv import load_dotenv

load_dotenv()

SF_DIR = Path(r"C:\Users\mukul\spiderfoot")
SF_PYTHON = SF_DIR / "venv" / "Scripts" / "python.exe"
SF_SCRIPT = SF_DIR / "sf.py"
SERVER_URL = "http://127.0.0.1:5001"
REPORT_DIR = Path(os.path.expanduser("~")) / "Desktop" / "ORBIT OSINT Reports"
REPORT_DIR.mkdir(parents=True, exist_ok=True)

_server_proc = None
_scan_targets = {}


def _server_alive():
    try:
        r = requests.get(SERVER_URL + "/", timeout=3)
        return r.status_code in (200, 302, 303, 500)
    except Exception:
        return False


def _ensure_server():
    global _server_proc
    if _server_alive():
        return True
    if not SF_PYTHON.exists() or not SF_SCRIPT.exists():
        return False
    try:
        _server_proc = subprocess.Popen(
            [str(SF_PYTHON), str(SF_SCRIPT), "-l", "127.0.0.1:5001"],
            cwd=str(SF_DIR),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except Exception:
        return False
    for _ in range(30):
        time.sleep(1)
        if _server_alive():
            return True
    return False


def _running_scans():
    try:
        r = requests.post(SERVER_URL + "/scanlist", headers={"Accept": "application/json"}, timeout=10)
        if r.status_code != 200:
            return []
        out = []
        for row in r.json():
            if len(row) > 6 and row[6] == "RUNNING":
                out.append(row[0])
        return out
    except Exception:
        return []


def _stop_server_if_idle():
    global _server_proc
    if _running_scans():
        return
    if _server_proc is not None:
        try:
            _server_proc.terminate()
            _server_proc.wait(timeout=10)
        except Exception:
            try:
                _server_proc.kill()
            except Exception:
                pass
        _server_proc = None



def _load_sf_jobs():
    try:
        out = {}
        for j in _manager.list():
            if j and j.get("bridge") == "spiderfoot":
                r = j.get("result")
                if isinstance(r, dict):
                    rec = dict(r)
                    rec.setdefault("scan_id", j.get("id"))
                    rec.setdefault("status", j.get("status", "running").upper())
                    out[j.get("id")] = rec
                else:
                    out[j.get("id")] = {"scan_id": j.get("id"), "status": (j.get("status") or "running").upper()}
        if out:
            return out
    except Exception:
        pass
    # legacy fallback
    try:
        if SPIDERFOOT_JOBS_PATH.exists():
            data = json.loads(SPIDERFOOT_JOBS_PATH.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except Exception:
        pass
    return {}


def _save_sf_jobs(data):
    try:
        for sid, rec in (data or {}).items():
            st = str((rec or {}).get("status", "running")).lower()
            core_st = {"completed": "completed", "done": "completed", "failed": "failed"}.get(st, "running")
            upsert_job(sid, bridge="spiderfoot", status=core_st, result=rec)
    except Exception:
        pass
    # keep legacy json
    try:
        SPIDERFOOT_JOBS_PATH.parent.mkdir(parents=True, exist_ok=True)
        SPIDERFOOT_JOBS_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


def start_osint_scan(target: str) -> str:
    target = (target or "").strip()
    if not target:
        return "No target provided, sir."
    if not _ensure_server():
        return "SpiderFoot server could not be started, sir."
    scan_name = "osint_" + str(int(time.time()))
    try:
        r = requests.post(
            SERVER_URL + "/startscan",
            data={
                "scanname": scan_name,
                "scantarget": target,
                "modulelist": "",
                "typelist": "",
                "usecase": "Footprint",
            },
            headers={"Accept": "application/json"},
            timeout=30,
        )
        data = r.json()
    except Exception as e:
        return f"Failed to start scan, sir: {e}"
    if not isinstance(data, list) or len(data) < 2 or data[0] != "SUCCESS":
        return f"Scan start failed, sir: {data}"
    scan_id = data[1]
    _scan_targets[scan_id] = target
    jobs = _load_sf_jobs()
    jobs[scan_id] = {"scan_id": scan_id, "target": target, "status": "RUNNING", "announced": False, "total": 0}
    _save_sf_jobs(jobs)
    return f"OSINT scan started (ID: {scan_id}) for {target}, sir."


def get_osint_report(scan_id: str = "") -> str:
    scan_id = (scan_id or "").strip()
    if not scan_id or scan_id.lower() in ("latest", "last"):
        try:
            r = requests.post(SERVER_URL + "/scanlist", headers={"Accept": "application/json"}, timeout=10)
            rows = r.json() if r.status_code == 200 else []
            if rows:
                scan_id = rows[0][0]
            else:
                return "No scans found, sir."
        except Exception as e:
            return f"Could not list scans, sir: {e}"
    target = _scan_targets.get(scan_id, scan_id)

    # status
    try:
        r = requests.post(SERVER_URL + "/scanstatus", data={"id": scan_id}, headers={"Accept": "application/json"}, timeout=10)
        status_row = r.json() if r.status_code == 200 else []
    except Exception as e:
        return f"Could not get scan status, sir: {e}"
    if not status_row:
        return f"Scan {scan_id} not found, sir."
    status = status_row[5] if len(status_row) > 5 else "UNKNOWN"
    counts = status_row[6] if len(status_row) > 6 else {}
    total_results = sum(counts.values()) if isinstance(counts, dict) else 0

    if status == "RUNNING":
        return f"Scan {scan_id} is still RUNNING for {target}. Results so far: {total_results}. Counts: {counts}, sir."

    # finished/aborted: build report
    # fetch events
    try:
        r = requests.post(SERVER_URL + "/scaneventresults", data={"id": scan_id}, headers={"Accept": "application/json"}, timeout=60)
        events = r.json() if r.status_code == 200 else []
    except Exception:
        events = []

    from collections import Counter, OrderedDict
    type_counts = Counter(e[10] for e in events if isinstance(e, list) and len(e) > 10)
    samples = OrderedDict()
    for e in events:
        if not isinstance(e, list) or len(e) < 11:
            continue
        t = e[10]
        val = str(e[1]).strip().replace("\r", " ").replace("\n", " ")[:100]
        if t not in samples:
            samples[t] = set()
        if len(samples[t]) < 4:
            samples[t].add(val)
    condensed_lines = []
    for t, c in type_counts.most_common(25):
        smp = ", ".join(list(samples.get(t, []))[:3])
        condensed_lines.append(f"{t} ({c}): {smp}")
    condensed = "\n".join(condensed_lines)

    # Groq summary
    summary = ""
    try:
        from team_agents import call_groq_pool, GROQ_MODEL_FAST
        prompt = (
            "You are ORBIT. Summarize these OSINT findings for a target into 5-7 short spoken lines. "
            "Only state facts present in the data. Mention subdomains, emails, accounts, breaches if present. "
            "No file paths, no markdown.\n\n"
            f"Target: {target}\nData:\n{condensed[:6000]}"
        )
        raw = call_groq_pool(GROQ_MODEL_FAST, prompt)
        if isinstance(raw, str) and not raw.startswith("ERROR"):
            summary = raw.strip()
    except Exception:
        summary = ""
    if not summary:
        summary = f"Scan finished for {target}. Found {len(events)} data points across {len(type_counts)} categories, sir."

    # write CSV report
    report_path = ""
    try:
        r = requests.post(
            SERVER_URL + "/scaneventresultexport",
            data={"id": scan_id, "type": "ALL", "filetype": "csv"},
            headers={"Accept": "text/csv"},
            timeout=120,
        )
        if r.status_code == 200 and r.text:
            safe = "".join(c for c in target if c.isalnum() or c in (".", "-", "_"))[:60]
            date = time.strftime("%Y%m%d_%H%M%S")
            fpath = REPORT_DIR / f"{safe}_{date}.csv"
            with open(fpath, "w", encoding="utf-8", newline="") as f:
                f.write(r.text)
            report_path = str(fpath)
    except Exception:
        pass

    _stop_server_if_idle()

    out = f"OSINT scan finished for {target}. {summary}"
    if report_path:
        out += f" Full report saved to {report_path}, sir."
    return out



def list_unannounced_terminal_jobs():
    if not _server_alive():
        return []
    jobs = _load_sf_jobs()
    out = []
    changed = False
    for sid, rec in list(jobs.items()):
        if rec.get("announced"):
            continue
        try:
            r = requests.post(SERVER_URL + "/scanstatus", data={"id": sid}, headers={"Accept": "application/json"}, timeout=10)
            row = r.json() if r.status_code == 200 else []
        except Exception:
            row = []
        status = row[5] if isinstance(row, list) and len(row) > 5 else rec.get("status", "RUNNING")
        rec["status"] = status
        changed = True
        if status == "RUNNING":
            continue
        if status == "FINISHED":
            counts = row[6] if isinstance(row, list) and len(row) > 6 else {}
            total = sum(counts.values()) if isinstance(counts, dict) else 0
            rec["total"] = total
            out.append(dict(rec))
        elif status in ("ERROR",):
            out.append(dict(rec))
    if changed:
        _save_sf_jobs(jobs)
    return out


def mark_job_announced(scan_id):
    jobs = _load_sf_jobs()
    if scan_id in jobs:
        jobs[scan_id]["announced"] = True
        _save_sf_jobs(jobs)
    return {"status": "ok", "id": scan_id}



__all__ = ["start_osint_scan", "get_osint_report", "list_unannounced_terminal_jobs", "mark_job_announced"]
