#!/usr/bin/env python3
"""Stop hook: do not let real work end with a stale STATUS.md.

It blocks stopping at most once per reminder window, and only when several project files
are newer than STATUS.md. In a git repository those are the files git reports as modified
or untracked plus the files named in commits made since STATUS.md was written; elsewhere,
a bounded scan of file dates. Question-and-answer turns pass untouched.

It never takes the session down: every path exits 0, and any failure in here means no
reminder, never a trapped session.
"""
import json
import os
import subprocess
import sys
import time

LIB = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "lib")
# Never counted as work: version control, the record itself, dependencies and caches.
SKIP_DIRS = {".git", ".hg", ".svn", ".mandatum", ".idea", ".vscode", "node_modules",
             "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".cache", ".turbo",
             ".parcel-cache", ".next", ".nuxt", ".svelte-kit", ".wrangler", ".venv", "venv",
             ".tox", ".nox", "dist", "target", "htmlcov"}
MAX_COMMITS = 200     # how far back the commit log is read
MAX_VISITS = 20000    # how many files the scan outside git may look at


def _git(root, *args):
    try:
        out = subprocess.run(["git", "-C", root, "-c", "core.quotepath=off"] + list(args),
                             capture_output=True, text=True, timeout=15)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    return out.stdout if out.returncode == 0 else None


def changed_in_git(root, stamp):
    """Project files git knows were touched and that are newer than `stamp`, as paths
    relative to `root`. None when `root` is not inside a git repository."""
    top = _git(root, "rev-parse", "--show-toplevel")
    status = _git(root, "status", "--porcelain", "-z", "--untracked-files=all")
    if not top or not top.strip("\n") or status is None:
        return None
    top = top.strip("\n")
    names = []
    skip = False
    for entry in status.split("\0"):
        if skip:  # the second path of a rename or copy record
            skip = False
            continue
        skip = entry[:1] in ("R", "C")
        if len(entry) > 3:
            names.append(entry[3:])
    # Work that was committed is still work: read the paths of recent commits and keep
    # those made after STATUS.md was written.
    log = _git(root, "log", "-n", str(MAX_COMMITS), "--name-only", "--format=%x01%ct") or ""
    for chunk in log.split("\x01")[1:]:
        lines = chunk.split("\n")
        try:
            when = int(lines[0])
        except ValueError:
            continue
        if when >= int(stamp):
            names += [line for line in lines[1:] if line]
    base = os.path.realpath(root)
    newer = []
    for name in names:   # git gives paths from the top of the repository
        full = os.path.join(top, name)
        rel = os.path.relpath(full, base)
        if rel.startswith("..") or rel in newer or rel.split(os.sep)[0] == ".mandatum":
            continue
        try:
            if os.path.getmtime(full) > stamp:
                newer.append(rel)
        except OSError:
            continue   # deleted since
    return newer


def changed_on_disk(root, stamp):
    """The same question without git: files under `root` newer than `stamp`, skipping
    dependency and cache directories, and giving up after MAX_VISITS files."""
    newer, visits = [], 0
    for base, dirs, names in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        for name in sorted(names):
            visits += 1
            if visits > MAX_VISITS:
                return newer
            full = os.path.join(base, name)
            try:
                if os.path.getmtime(full) > stamp:
                    newer.append(os.path.relpath(full, root))
            except OSError:
                continue
    return newer


def changed_after(root, stamp):
    found = changed_in_git(root, stamp)
    return changed_on_disk(root, stamp) if found is None else found


def main():
    try:
        event = json.load(sys.stdin)
    except Exception:
        return
    if not isinstance(event, dict) or event.get("stop_hook_active"):
        return
    sys.path.insert(0, LIB)
    from mandatum_lib import state

    cwd = event.get("cwd")
    root = state.find_root(cwd if isinstance(cwd, str) and cwd else os.getcwd())
    if root is None:
        return
    cfg, _ = state.load_config(root)
    rule = cfg.get("closeout", {})
    if rule.get("mode", "block") != "block":
        return
    status = state.path(root, "STATUS.md")
    if not os.path.exists(status):
        return
    newer = changed_after(root, os.path.getmtime(status))
    if len(newer) < int(rule.get("min_files", 3)):
        return
    runtime = state.path(root, ".runtime")
    os.makedirs(runtime, exist_ok=True)
    session = "".join(c for c in str(event.get("session_id", "s")) if c.isalnum() or c in "-_")
    marker = os.path.join(runtime, "closeout-%s" % (session or "s"))
    window = float(rule.get("remind_minutes", 45)) * 60
    if os.path.exists(marker) and time.time() - os.path.getmtime(marker) < window:
        return
    with open(marker, "w", encoding="utf-8") as fh:
        fh.write(str(time.time()))
    print(json.dumps({"decision": "block", "reason": (
        "Mandatum closeout: %d files changed since .mandatum/STATUS.md was last updated (for "
        "example %s). Before stopping, close the loop (/mandatum:closeout): journal what was "
        "measured or found, record decisions, update the phase table, the gate ledger and the "
        "handoff in STATUS.md, and say plainly what was verified and what was not. If you are "
        "only pausing to ask the owner something, add one line to the handoff saying where the "
        "work stands, then stop." % (len(newer), ", ".join(newer[:3])))}))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass   # a reminder is not worth trapping the session
    sys.exit(0)
