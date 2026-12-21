"""
repo_code.py
Repo-se-Code: fetch a public GitHub repo (read-only understanding) and,
after owner confirmation, build a project from it via kilo_bridge.

Built by Mukul Yadav.
"""
import hashlib
import os
import re
import shutil
import subprocess
import zipfile
from pathlib import Path
from urllib.parse import urlparse

import requests
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")
from core.paths import BUILD_LOG_PATH, PROJECTS_DIR

REPOS_DIR = PROJECTS_DIR / "_repos"
MAX_BYTES = 500 * 1024 * 1024
README_LINES = 200


def _log(step):
    ts = __import__("time").strftime("%Y-%m-%d %H:%M:%S")
    try:
        BUILD_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with open(BUILD_LOG_PATH, "a", encoding="utf-8") as f:
            f.write(f"\n### {ts}\n- {step}\n")
    except Exception:
        pass


def _resolve_repo(repo):
    repo = (repo or "").strip()
    if not repo:
        return None, "No repository provided."
    owner = name = None
    if "github.com" in repo.lower():
        path = urlparse(repo).path.strip("/")
        parts = [p for p in path.split("/") if p]
        if len(parts) >= 2:
            owner, name = parts[0], parts[1]
    else:
        parts = repo.split("/")
        if len(parts) == 2:
            owner, name = parts[0], parts[1]
    if not owner or not name:
        return None, "Please give a GitHub URL or an owner/name pair (e.g. octocat/Hello-World)."
    name = name.removesuffix(".git")
    if not re.fullmatch(r"[A-Za-z0-9._-]+", owner) or not re.fullmatch(r"[A-Za-z0-9._-]+", name):
        return None, "Invalid repository name."
    return (owner, name), None


def _dir_size(path):
    total = 0
    for p in Path(path).rglob("*"):
        if p.is_file():
            try:
                total += p.stat().st_size
            except OSError:
                pass
    return total


def _detect_stack(repo_dir):
    markers = {
        "requirements.txt": "Python", "pyproject.toml": "Python", "setup.py": "Python",
        "Pipfile": "Python", "package.json": "Node/JavaScript", "pubspec.yaml": "Flutter/Dart",
        "go.mod": "Go", "Cargo.toml": "Rust", "pom.xml": "Java", "build.gradle": "Java",
        "Gemfile": "Ruby", "composer.json": "PHP",
    }
    found = []
    for f, stack in markers.items():
        if (repo_dir / f).exists() and stack not in found:
            found.append(stack)
    for p in repo_dir.glob("*.csproj"):
        if ".NET/C#" not in found:
            found.append(".NET/C#")
    for p in repo_dir.glob("*.sln"):
        if ".NET/C#" not in found:
            found.append(".NET/C#")
    return ", ".join(found) if found else "unknown"


def _read_readme(repo_dir):
    for cand in ("README.md", "README.rst", "README.txt", "README"):
        p = repo_dir / cand
        if p.exists() and p.is_file():
            try:
                lines = p.read_text(encoding="utf-8", errors="ignore").splitlines()[:README_LINES]
                text = "\n".join(lines)
                # first paragraph
                para = ""
                for line in lines:
                    s = line.strip()
                    if not s:
                        if para:
                            break
                        continue
                    if s.startswith("#"):
                        continue
                    para += (" " if para else "") + s
                gist = para[:260].strip()
                return gist or "No README summary available.", text
            except Exception:
                return "README unreadable.", ""
    return "No README found.", ""


def _detect_license(repo_dir):
    for cand in ("LICENSE", "LICENSE.md", "LICENSE.txt", "LICENCE", "LICENCE.md"):
        p = repo_dir / cand
        if p.exists() and p.is_file():
            try:
                content = p.read_text(encoding="utf-8", errors="ignore")
            except Exception:
                return "license file unreadable"
            low = content.lower()
            if "mit license" in low or low.startswith("mit"):
                return "MIT"
            if "apache license" in low:
                return "Apache-2.0"
            if "gnu general public license" in low:
                if "version 3" in low:
                    return "GPL-3.0"
                if "version 2" in low:
                    return "GPL-2.0"
                return "GPL"
            if "bsd" in low:
                return "BSD"
            first = content.strip().splitlines()[0] if content.strip() else ""
            return first[:80] if first else "license file present (unidentified)"
    return "no license file found — treat as personal use only"


def _top_level_tree(repo_dir):
    items = []
    try:
        for p in sorted(repo_dir.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower())):
            if p.name == ".git":
                continue
            items.append(p.name + ("/" if p.is_dir() else ""))
            if len(items) >= 40:
                break
    except Exception:
        pass
    return ", ".join(items)


def _github_size_kb(owner, name):
    try:
        r = requests.get(f"https://api.github.com/repos/{owner}/{name}", timeout=15)
        if r.status_code == 200:
            return r.json().get("size")
    except Exception:
        pass
    return None


def _download_zip(owner, name, repo_dir):
    # try default branch via archive HEAD
    urls = [
        f"https://github.com/{owner}/{name}/archive/HEAD.zip",
        f"https://codeload.github.com/{owner}/{name}/zip/refs/heads/main",
        f"https://codeload.github.com/{owner}/{name}/zip/refs/heads/master",
    ]
    last_err = None
    for url in urls:
        try:
            r = requests.get(url, stream=True, timeout=60, allow_redirects=True)
            if r.status_code != 200:
                last_err = f"HTTP {r.status_code}"
                continue
            cl = r.headers.get("content-length")
            if cl and int(cl) > MAX_BYTES:
                return False, "download exceeds 500 MB limit"
            # stream to temp zip
            tmp_zip = repo_dir.parent / f"{owner}__{name}.zip"
            with open(tmp_zip, "wb") as f:
                total = 0
                for chunk in r.iter_content(chunk_size=65536):
                    if not chunk:
                        continue
                    total += len(chunk)
                    if total > MAX_BYTES:
                        tmp_zip.unlink(missing_ok=True)
                        return False, "download exceeds 500 MB limit"
                    f.write(chunk)
            # extract
            with zipfile.ZipFile(tmp_zip) as z:
                z.extractall(repo_dir.parent, filter="data" if hasattr(zipfile, "ZipFile") else None)
            tmp_zip.unlink(missing_ok=True)
            # move extracted top-level folder contents into repo_dir
            extracted = None
            for p in repo_dir.parent.iterdir():
                if p.is_dir() and p.name.startswith(name + "-") and p != repo_dir:
                    extracted = p
                    break
            if extracted is None:
                # maybe already extracted directly
                if not repo_dir.exists():
                    return False, "zip extraction layout unexpected"
            else:
                repo_dir.mkdir(parents=True, exist_ok=True)
                for child in extracted.iterdir():
                    dest = repo_dir / child.name
                    if child.is_dir():
                        if dest.exists():
                            shutil.rmtree(dest)
                        shutil.move(str(child), str(dest))
                    else:
                        shutil.move(str(child), str(dest))
                shutil.rmtree(extracted, ignore_errors=True)
            return True, None
        except Exception as e:
            last_err = str(e)
            try:
                tmp_zip.unlink(missing_ok=True)
            except Exception:
                pass
            continue
    return False, (last_err or "download failed")


def fetch_repo(repo: str):
    resolved, err = _resolve_repo(repo)
    if err:
        return err
    owner, name = resolved
    repo_dir = REPOS_DIR / f"{owner}__{name}"
    REPOS_DIR.mkdir(parents=True, exist_ok=True)
    reused = False
    pull_note = ""
    git = shutil.which("git")

    size_kb = _github_size_kb(owner, name)
    if size_kb is not None and size_kb * 1024 > MAX_BYTES:
        return f"Repository {owner}/{name} is about {size_kb // 1024} MB, exceeding the 500 MB limit. Aborted."

    if repo_dir.exists() and (repo_dir / ".git").exists():
        reused = True
        if git:
            try:
                subprocess.run(["git", "-C", str(repo_dir), "pull", "--ff-only"],
                               capture_output=True, text=True, timeout=120, check=True)
            except Exception as e:
                pull_note = f" (pull failed, kept local copy: {str(e)[:80]})"
        else:
            pull_note = " (git unavailable, kept local copy)"
    else:
        # fresh download
        repo_dir.mkdir(parents=True, exist_ok=True)
        cloned = False
        if git:
            try:
                # clean empty dir
                if not any(repo_dir.iterdir()):
                    subprocess.run(["git", "clone", "--depth", "1",
                                    f"https://github.com/{owner}/{name}.git", str(repo_dir)],
                                   capture_output=True, text=True, timeout=300, check=True)
                    cloned = True
            except Exception:
                cloned = False
        if not cloned:
            # remove partial
            shutil.rmtree(repo_dir, ignore_errors=True)
            repo_dir.mkdir(parents=True, exist_ok=True)
            ok, derr = _download_zip(owner, name, repo_dir)
            if not ok:
                shutil.rmtree(repo_dir, ignore_errors=True)
                return f"Failed to fetch {owner}/{name}: {derr}"
        # size guard after download
        if _dir_size(repo_dir) > MAX_BYTES:
            shutil.rmtree(repo_dir, ignore_errors=True)
            return f"Repository {owner}/{name} exceeds 500 MB after download. Aborted."

    # understand (read-only)
    gist, _ = _read_readme(repo_dir)
    stack = _detect_stack(repo_dir)
    license_note = _detect_license(repo_dir)
    size = _dir_size(repo_dir)
    tree = _top_level_tree(repo_dir)
    status = "REUSED" if reused else "CLONED"
    if reused and pull_note:
        status = "REUSED" + pull_note
    summary = (
        f"{owner}/{name}: {gist} Stack: {stack}. License: {license_note}. "
        f"{status}. Size ~{size // (1024*1024)} MB. Top-level: {tree}."
    )
    _log(f"repo_code fetch_repo {owner}/{name} -> {status}")
    return summary


def build_from_repo(repo: str, task: str, project_name: str):
    resolved, err = _resolve_repo(repo)
    if err:
        return err
    owner, name = resolved
    # validate project_name
    pn = (project_name or "").strip()
    if not pn or "/" in pn or "\\" in pn or ".." in pn:
        return "Invalid project_name: must be a plain folder name (no separators or '..')."
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", pn):
        return "Invalid project_name: use letters, numbers, dots, dashes, underscores only."
    repo_dir = REPOS_DIR / f"{owner}__{name}"
    if not repo_dir.exists():
        fr = fetch_repo(f"{owner}/{name}")
        if fr.startswith("Failed") or fr.startswith("Repository"):
            return fr
    if not repo_dir.exists():
        return f"Library repo {owner}/{name} not available."
    target = PROJECTS_DIR / pn
    if target.exists():
        return f"Project '{pn}' already exists at {target}. Choose another name."
    # copy without .git
    def _ignore(dirpath, names):
        return [n for n in names if n == ".git"]
    try:
        shutil.copytree(repo_dir, target, ignore=_ignore)
    except Exception as e:
        return f"Copy failed: {e}"
    # fetch summary for context
    gist, _ = _read_readme(repo_dir)
    stack = _detect_stack(repo_dir)
    license_note = _detect_license(repo_dir)
    tree = _top_level_tree(repo_dir)
    task_text = (
        f"Work in project directory: {target}\n"
        f"Source repo: {owner}/{name}\n"
        f"Stack: {stack}\n"
        f"License: {license_note}\n"
        f"Top-level: {tree}\n"
        f"README gist: {gist}\n"
        f"Task: {task}\n"
    )
    try:
        from kilo_bridge import build_with_kilo
        res = build_with_kilo(task=task_text, mode="build", project_dir=str(target))
    except Exception as e:
        return f"Kilo bridge unavailable: {e}"
    report_path = target / "KILO_REPORT.md"
    _log(f"repo_code build_from_repo {owner}/{name} -> {pn} job={res.get('job_id')}")
    return (
        f"Building '{pn}' from {owner}/{name} via KILO (job {res.get('job_id')}). "
        f"Project: {target}. Report: {report_path}."
    )


__all__ = ["fetch_repo", "build_from_repo"]
