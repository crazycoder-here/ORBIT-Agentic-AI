"""
osintgram_bridge.py
Thin on-demand bridge between ORBIT and a local Osintgram install.
"""
import json
import os
import re
import subprocess
import time
from pathlib import Path
from core.jobs import upsert_job, _manager
from core.paths import OSINTGRAM_JOBS_PATH

OSINT_DIR = Path(r"C:\Users\mukul\osintgram")
VENV_PY = OSINT_DIR / ".venv" / "Scripts" / "python.exe"
RUNNER = OSINT_DIR / "orbit_runner.py"
DOSSIER_DIR = OSINT_DIR / "dossier"
REPORT_DIR = Path(os.path.expanduser("~")) / "Desktop" / "ORBIT OSINT Reports"
INDEX_PATH = OSINTGRAM_JOBS_PATH
REPORT_DIR.mkdir(parents=True, exist_ok=True)
DOSSIER_DIR.mkdir(parents=True, exist_ok=True)

_checks = {}
_check_order = []


def _new_check_id():
    return f"osintgram_{int(time.time() * 1000)}"


def _latest_check_id():
    return _check_order[-1] if _check_order else ""


def _safe_name(value):
    return re.sub(r"[^A-Za-z0-9._-]", "_", (value or "").strip()) or "user"


def _backend_available():
    if not VENV_PY.exists():
        return False
    try:
        probe = subprocess.run(
            [str(VENV_PY), "-c",
             "import sys; sys.path.insert(0, r'" + str(OSINT_DIR) + r"'); "
             "from src.osint_service import resolve_hiker_token; "
             "import src.instagrapi_backend as b; "
             "print('1' if (resolve_hiker_token() or b.session_exists()) else '0')"],
            cwd=str(OSINT_DIR),
            capture_output=True,
            text=True,
            timeout=30,
        )
        return (probe.stdout or "").strip() == "1"
    except Exception:
        return False


def _kill(proc):
    try:
        proc.kill()
    except Exception:
        pass
    try:
        proc.wait(timeout=5)
    except Exception:
        pass


def _load_index():
    try:
        out = []
        for j in _manager.list():
            if j and j.get("bridge") == "osintgram":
                r = j.get("result")
                if isinstance(r, dict):
                    rec = dict(r)
                    rec.setdefault("job_id", j.get("id"))
                    out.append(rec)
                else:
                    out.append({"job_id": j.get("id"), "status": j.get("status"), "timestamp": j.get("updated_at", 0)})
        if out:
            return out
    except Exception:
        pass
    # legacy fallback
    try:
        if INDEX_PATH.exists():
            data = json.loads(INDEX_PATH.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return data
            if isinstance(data, dict):
                return data.get("jobs", [])
    except Exception:
        pass
    return []


def _save_index(records):
    try:
        INDEX_PATH.parent.mkdir(parents=True, exist_ok=True)
        INDEX_PATH.write_text(json.dumps({"jobs": records}, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


def _index_upsert(record):
    if not str(record.get("job_id", "")).startswith("osintgram_"):
        return
    try:
        jid = record.get("job_id")
        st = str(record.get("status", "running")).lower()
        core_st = {"done": "completed", "failed": "failed", "timeout": "completed",
                   "blocked-owner-setup": "failed"}.get(st, "running")
        upsert_job(jid, bridge="osintgram", status=core_st, result=record)
    except Exception:
        pass
    # keep legacy JSON index as read fallback
    try:
        records = [r for r in _load_index() if r.get("job_id") != record.get("job_id")]
        # avoid re-reading core into legacy; use INDEX file directly
    except Exception:
        pass
    try:
        # append to legacy json file
        legacy = []
        if INDEX_PATH.exists():
            data = json.loads(INDEX_PATH.read_text(encoding="utf-8"))
            legacy = data.get("jobs", []) if isinstance(data, dict) else (data if isinstance(data, list) else [])
        legacy = [r for r in legacy if r.get("job_id") != record.get("job_id")]
        legacy.append(record)
        INDEX_PATH.parent.mkdir(parents=True, exist_ok=True)
        INDEX_PATH.write_text(json.dumps({"jobs": legacy}, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


def _read_raw(c):
    try:
        if c["raw_path"].exists():
            return json.loads(c["raw_path"].read_text(encoding="utf-8"))
    except Exception:
        return None
    return None


def _read_raw_path(path):
    try:
        p = Path(path)
        if p.exists():
            return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None
    return None


def _scan_dossier(username=""):
    if username:
        p = DOSSIER_DIR / f"{username}_osintgram_raw.json"
        if p.exists():
            return p, username
        return None, username
    candidates = list(DOSSIER_DIR.glob("*_osintgram_raw.json"))
    if not candidates:
        return None, ""
    newest = max(candidates, key=lambda p: p.stat().st_mtime)
    uname = newest.name
    if uname.endswith("_osintgram_raw.json"):
        uname = uname[: -len("_osintgram_raw.json")]
    return newest, uname


def _build_report(username, raw):
    info = raw.get("user_info") if isinstance(raw.get("user_info"), dict) else {}
    about = raw.get("account_about") if isinstance(raw.get("account_about"), dict) else {}
    full_name = info.get("full_name")
    followers = info.get("follower_count")
    following = info.get("following_count")
    posts = info.get("media_count")
    country = about.get("country")
    joined = about.get("date_joined")
    former = about.get("former_usernames_count")

    report_path = ""
    try:
        date = time.strftime("%Y%m%d")
        dst = REPORT_DIR / f"{_safe_name(username)}_osintgram_{date}.md"
        lines = [f"# Osintgram report: {username}", "", f"Generated: {time.strftime('%Y-%m-%d %H:%M:%S')}", ""]
        lines.append("## Profile")
        lines.append(f"- Username: {username}")
        if full_name:
            lines.append(f"- Full name: {full_name}")
        if info.get("biography"):
            lines.append(f"- Biography: {info.get('biography')}")
        if followers is not None:
            lines.append(f"- Followers: {followers}")
        if following is not None:
            lines.append(f"- Following: {following}")
        if posts is not None:
            lines.append(f"- Posts: {posts}")
        if info.get("is_private") is not None:
            lines.append(f"- Private: {info.get('is_private')}")
        if info.get("is_verified") is not None:
            lines.append(f"- Verified: {info.get('is_verified')}")
        if country or joined:
            lines.append("")
            lines.append("## About this account")
            if country:
                lines.append(f"- Country: {country}")
            if joined:
                lines.append(f"- Date joined: {joined}")
            if former is not None:
                lines.append(f"- Former usernames count: {former}")
        lines.append("")
        lines.append("## Raw JSON")
        lines.append("```json")
        lines.append(json.dumps(raw, ensure_ascii=False, indent=2))
        lines.append("```")
        dst.write_text("\n".join(lines), encoding="utf-8")
        report_path = str(dst)
    except Exception:
        report_path = ""

    parts = [f"Instagram check finished for {username}."]
    if full_name:
        parts.append(f"Full name: {full_name}.")
    if followers is not None:
        parts.append(f"Followers: {followers}.")
    if following is not None:
        parts.append(f"Following: {following}.")
    if posts is not None:
        parts.append(f"Posts: {posts}.")
    if country:
        parts.append(f"Country: {country}.")
    if joined:
        parts.append(f"Joined: {joined}.")
    if former is not None:
        parts.append(f"Username changes: {former}.")
    summary = " ".join(parts)
    return summary, report_path


def start_instagram_check(username: str) -> str:
    username = (username or "").strip()
    if username.startswith("@"):
        username = username[1:].strip()
    if (not username or " " in username or re.search(r"\s", username)
            or not re.fullmatch(r"[A-Za-z0-9._]{1,30}", username)):
        return "Exact username needed, sir. Please provide the exact Instagram username (no spaces) so I can run the check."

    if not _backend_available():
        cid = _new_check_id()
        _checks[cid] = {
            "id": cid, "username": username, "proc": None, "start": time.time(),
            "raw_path": DOSSIER_DIR / f"{username}_osintgram_raw.json",
            "done": True, "blocked": True, "status": "BLOCKED-OWNER-SETUP",
            "summary": "",
        }
        _check_order.append(cid)
        _index_upsert({
            "job_id": cid, "username": username,
            "raw_json_path": str(DOSSIER_DIR / f"{username}_osintgram_raw.json"),
            "status": "BLOCKED-OWNER-SETUP", "announced": False, "timestamp": time.time(),
        })
        return ("Osintgram data setup is still pending, sir. No backend credential is configured in "
                r"C:\Users\mukul\osintgram\config\credentials.ini; please fill it in and retry.")

    cid = _new_check_id()
    raw_path = DOSSIER_DIR / f"{username}_osintgram_raw.json"
    try:
        raw_path.parent.mkdir(parents=True, exist_ok=True)
    except Exception:
        pass
    stdout = open(DOSSIER_DIR / f"{cid}.log", "w", encoding="utf-8", errors="replace")
    try:
        proc = subprocess.Popen(
            [str(VENV_PY), str(RUNNER), username],
            cwd=str(OSINT_DIR),
            stdout=stdout,
            stderr=subprocess.STDOUT,
        )
    except Exception as e:
        try:
            stdout.close()
        except Exception:
            pass
        return f"Failed to start Instagram check, sir: {e}"
    _checks[cid] = {
        "id": cid, "username": username, "proc": proc, "stdout": stdout,
        "start": time.time(), "raw_path": raw_path, "done": False,
        "blocked": False, "status": "RUNNING", "summary": "",
    }
    _check_order.append(cid)
    _index_upsert({
        "job_id": cid, "username": username, "raw_json_path": str(raw_path),
        "status": "RUNNING", "announced": False, "timestamp": time.time(),
    })
    return f"Instagram check started (job ID: {cid}) for {username}, sir."


def get_instagram_report(job_id: str = "") -> str:
    query = (job_id or "").strip()

    job_query = ""
    user_query = ""
    if not query or query.lower() in ("latest", "last"):
        job_query = _latest_check_id()
    elif query.startswith("osintgram_"):
        job_query = query
    else:
        user_query = query

    checked = []
    source = None
    username = user_query
    resolved_job = job_query
    raw_path = None
    c = None

    checked.append("memory")
    if job_query and job_query in _checks:
        c = _checks[job_query]
        username = c["username"]
        resolved_job = job_query
        raw_path = c["raw_path"]
        source = "memory"
    elif user_query:
        for cid in reversed(_check_order):
            if _checks.get(cid, {}).get("username") == user_query:
                c = _checks[cid]
                resolved_job = cid
                username = user_query
                raw_path = c["raw_path"]
                source = "memory"
                break

    if source is None:
        checked.append("index")
        records = _load_index()
        rec = None
        if job_query:
            for r in records:
                if r.get("job_id") == job_query:
                    rec = r
                    break
        elif user_query:
            matches = [r for r in records if r.get("username") == user_query]
            if matches:
                rec = max(matches, key=lambda r: r.get("timestamp", 0))
        else:
            if records:
                rec = max(records, key=lambda r: r.get("timestamp", 0))
        if rec is not None:
            username = rec.get("username") or username or user_query
            resolved_job = rec.get("job_id") or resolved_job
            rp = rec.get("raw_json_path")
            raw_path = Path(rp) if rp else (DOSSIER_DIR / f"{username}_osintgram_raw.json")
            if not raw_path.exists() and username:
                cand, _ = _scan_dossier(username)
                if cand is not None:
                    raw_path = cand
                    source = "dossier"
                    checked.append("dossier")
                else:
                    source = "index"
            else:
                source = "index"
        else:
            source = None

    if source is None or raw_path is None:
        if "dossier" not in checked:
            checked.append("dossier")
        cand = None
        uname = username
        if username and user_query:
            cand, uname = _scan_dossier(username)
        elif username:
            cand, uname = _scan_dossier(username)
            if cand is None:
                cand, uname = _scan_dossier("")
        else:
            cand, uname = _scan_dossier("")
        if cand is not None:
            raw_path = cand
            username = uname or username
            source = "dossier"

    if source == "dossier" and "dossier" not in checked:
        checked.append("dossier")
    if source is None and "dossier" not in checked:
        checked.append("dossier")

    print(f"[OSINTGRAM] query={query!r} username={username!r} job_id={resolved_job!r} source={source or 'none'} path={raw_path} checked={','.join(checked)}", flush=True)

    if source is None or raw_path is None or not Path(raw_path).exists():
        return "No Instagram checks found, sir."

    if source == "memory":
        if c is not None and c.get("blocked"):
            c["status"] = "BLOCKED-OWNER-SETUP"
            _index_upsert({
                "job_id": resolved_job, "username": username,
                "raw_json_path": str(raw_path), "status": "BLOCKED-OWNER-SETUP",
                "announced": False, "timestamp": time.time(),
            })
            return ("Osintgram data setup is still pending, sir. No backend credential is configured in "
                    r"C:\Users\mukul\osintgram\config\credentials.ini; please fill it in and retry.")

        proc = c["proc"] if c is not None else None
        if c is not None:
            elapsed = int(time.time() - c["start"])
            if proc is not None and proc.poll() is None:
                if elapsed > 600:
                    _kill(proc)
                    try:
                        c["stdout"].close()
                    except Exception:
                        pass
                    c["done"] = True
                    c["status"] = "TIMEOUT"
                    _index_upsert({
                        "job_id": resolved_job, "username": username,
                        "raw_json_path": str(raw_path), "status": "TIMEOUT",
                        "announced": False, "timestamp": time.time(),
                    })
                    return f"Instagram check {resolved_job} for {username} timed out after 10 minutes, sir."
                return f"Instagram check {resolved_job} for {username} is still running ({elapsed}s elapsed), sir."

            if proc is not None:
                try:
                    c["stdout"].close()
                except Exception:
                    pass

        raw = _read_raw(c) if c is not None else _read_raw_path(raw_path)
        if not isinstance(raw, dict):
            if c is not None:
                c["done"] = True
                c["status"] = "FAILED"
            _index_upsert({
                "job_id": resolved_job, "username": username,
                "raw_json_path": str(raw_path), "status": "FAILED",
                "announced": False, "timestamp": time.time(),
            })
            return f"Instagram check {resolved_job} for {username} finished but produced no readable result, sir."

        if raw.get("status") == "error" or "error" in raw:
            err = raw.get("error") or raw.get("status")
            if c is not None:
                c["done"] = True
                c["status"] = "FAILED"
            _index_upsert({
                "job_id": resolved_job, "username": username,
                "raw_json_path": str(raw_path), "status": "FAILED",
                "announced": False, "timestamp": time.time(),
            })
            return f"Instagram check {resolved_job} for {username} failed: {err}, sir."

        summary, report_path = _build_report(username, raw)
        if c is not None:
            c["done"] = True
            c["status"] = "DONE"
            c["summary"] = summary
        _index_upsert({
            "job_id": resolved_job, "username": username,
            "raw_json_path": str(raw_path), "status": "DONE",
            "announced": False, "timestamp": time.time(),
        })
        out = summary
        if report_path:
            out += f" Full report saved to {report_path}, sir."
        return out

    raw = _read_raw_path(raw_path)
    if not isinstance(raw, dict):
        _index_upsert({
            "job_id": resolved_job, "username": username,
            "raw_json_path": str(raw_path), "status": "FAILED",
            "announced": False, "timestamp": time.time(),
        })
        return f"Instagram check {resolved_job} for {username} finished but produced no readable result, sir."

    if raw.get("status") == "error" or "error" in raw:
        err = raw.get("error") or raw.get("status")
        _index_upsert({
            "job_id": resolved_job, "username": username,
            "raw_json_path": str(raw_path), "status": "FAILED",
            "announced": False, "timestamp": time.time(),
        })
        return f"Instagram check {resolved_job} for {username} failed: {err}, sir."

    summary, report_path = _build_report(username, raw)
    _index_upsert({
        "job_id": resolved_job, "username": username,
        "raw_json_path": str(raw_path), "status": "DONE",
        "announced": False, "timestamp": time.time(),
    })
    out = summary
    if report_path:
        out += f" Full report saved to {report_path}, sir."
    return out


def list_unannounced_terminal_jobs():
    out = []
    for r in _load_index():
        if r.get("announced"):
            continue
        if r.get("status") in ("DONE", "FAILED", "TIMEOUT", "BLOCKED-OWNER-SETUP"):
            out.append(dict(r))
    return out


def mark_job_announced(job_id):
    records = _load_index()
    for r in records:
        if r.get("job_id") == job_id:
            r["announced"] = True
    _save_index(records)
    return {"status": "ok", "id": job_id}


__all__ = ["start_instagram_check", "get_instagram_report", "INDEX_PATH", "list_unannounced_terminal_jobs", "mark_job_announced"]
