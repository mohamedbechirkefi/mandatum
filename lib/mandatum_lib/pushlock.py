"""The push lock: a git `pre-push` hook that refuses a push from Claude Code unless
Mandatum's gate cleared that exact push.

The gate hook reads a command's text, so a push made from inside a script, or assembled
at run time, can get past it. Git runs `pre-push` for every push, however it was started.
When the gate allows a push or puts it to the owner, it writes a ticket naming the remote,
the destination ref and the commit; the git hook lets a push from a Claude Code shell
(where `CLAUDECODE` is set) through only when every ref it sends matches a ticket, and
uses the tickets up. Pushes from the owner's own terminal are never stopped.

Tickets live in the repository's git directory, never in the working tree, so they are
never committed.
"""
import json
import os
import subprocess
import time

from . import gates

MARK = "# mandatum push lock"
ZERO = "0" * 40
TTL_ALLOW = 120   # seconds: the push runs right after the gate allows it
TTL_ASK = 300     # seconds: the owner may take a moment to answer the question

HOOK = """#!/bin/sh
%s (installed by `mandatum init` or `mandatum lock install`; delete this file to remove it)
# A push from Claude Code (CLAUDECODE is set) goes through only if Mandatum's gate cleared
# that exact push. A push from your own terminal is never stopped.
[ -n "$CLAUDECODE" ] || exit 0
if command -v mandatum >/dev/null 2>&1; then exec mandatum prepush "$@"; fi
M=%s
if [ -f "$M" ]; then exec python3 "$M" prepush "$@"; fi
echo "Mandatum push lock: this push comes from Claude Code and mandatum cannot be found to check it. Push from your own terminal, or reinstall with: mandatum lock install" >&2
exit 1
"""


def _git(base, *args):
    try:
        run = subprocess.run(["git", "-C", base] + list(args), capture_output=True, text=True,
                             timeout=5, env=dict(os.environ, GIT_OPTIONAL_LOCKS="0", LC_ALL="C"))
    except Exception:
        return None
    return run.stdout.strip() if run.returncode == 0 else None


def _git_path(base, name):
    p = _git(base, "rev-parse", "--git-path", name)
    if not p:
        return None
    return p if os.path.isabs(p) else os.path.join(base, p)


def hook_path(root):
    return _git_path(root, "hooks/pre-push")


def status(root):
    """'installed', 'foreign' (another pre-push hook is there), 'absent' or 'no-git'."""
    p = hook_path(root)
    if p is None:
        return "no-git"
    if not os.path.exists(p):
        return "absent"
    try:
        with open(p, encoding="utf-8", errors="replace") as fh:
            return "installed" if MARK in fh.read() else "foreign"
    except OSError:
        return "foreign"


def install(root, bin_path):
    """Write the hook unless another pre-push hook is already there. Returns (ok, message)."""
    p = hook_path(root)
    if p is None:
        return False, "not a git repository: the push lock needs git"
    if status(root) == "foreign":
        return False, ("%s already exists and is not Mandatum's. Add this line to it to chain "
                       "the lock: [ -z \"$CLAUDECODE\" ] || mandatum prepush \"$@\" || exit 1" % p)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    quoted = "'" + bin_path.replace("'", "'\\''") + "'"
    with open(p, "w", encoding="utf-8") as fh:
        fh.write(HOOK % (MARK, quoted))
    os.chmod(p, 0o755)
    return True, "push lock installed at %s" % p


def _short(ref):
    for pre in ("refs/heads/", "refs/tags/"):
        if ref.startswith(pre):
            return ref[len(pre):]
    return ref


def _tickets_file(base):
    return _git_path(base, "mandatum-push-tickets.json")


def _load(path, now):
    try:
        with open(path, encoding="utf-8") as fh:
            items = json.load(fh)
    except (OSError, ValueError):
        return []
    return [t for t in items if isinstance(t, dict) and t.get("expires", 0) > now]


def _save(path, items):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(items, fh)
    os.replace(tmp, path)


def pushes_in(command, cwd):
    """(base, remote, [(dst, sha)]) for each `git push` in a command. A bulk push
    (`--tags`, `--all`, `--mirror`) or a refspec that cannot be resolved gives ("*", "*")."""
    out = []
    for _, seg in gates._split(command):
        cmd, args, _ = gates.normalise(seg)
        if cmd != "git":
            continue
        sub, rest = gates._git_sub(args)
        if sub != "push":
            continue
        base = gates._git_base(args, cwd)
        pos = gates._positional(rest)
        remote = pos[0] if pos else ""
        bulk = any(a in ("--all", "--tags", "--mirror", "--follow-tags") for a in rest)
        refs = []
        for spec in pos[1:]:
            src, _, dst = spec.lstrip("+").partition(":")
            dst = dst or src
            if not src:
                refs.append((_short(dst), "delete"))
                continue
            sha = _git(base, "rev-parse", src + "^{}") or _git(base, "rev-parse", src)
            refs.append((_short(dst), sha or "*"))
        if bulk or not refs:
            refs.append(("*", "*"))
        out.append((base, remote, refs))
    return out


def issue(command, cwd, verdict, now=None):
    """Record tickets for the pushes in a command the gate allowed or put to the owner."""
    now = time.time() if now is None else now
    ttl = TTL_ALLOW if verdict == "allow" else TTL_ASK
    for base, remote, refs in pushes_in(command, cwd):
        path = _tickets_file(base)
        if path is None or not remote:
            continue
        items = _load(path, now)
        for dst, sha in refs:
            items.append({"remote": remote, "dst": dst, "sha": sha, "verdict": verdict,
                          "expires": now + ttl})
        _save(path, items)


def check(base, remote_name, remote_url, lines, now=None):
    """The pre-push decision. `lines` are git's stdin lines
    (`<local ref> <local sha> <remote ref> <remote sha>`). Returns (ok, message)."""
    now = time.time() if now is None else now
    path = _tickets_file(base)
    items = _load(path, now) if path else []
    names = {remote_name, remote_url}
    used, missing = set(), []
    for line in lines:
        parts = line.split()
        if len(parts) < 4:
            continue
        _, local_sha, remote_ref, _ = parts[:4]
        dst = _short(remote_ref)
        want = "delete" if local_sha == ZERO else local_sha
        hit = None
        for i, t in enumerate(items):
            if i in used or t.get("remote") not in names:
                continue
            if t.get("dst") in ("*", dst) and t.get("sha") in ("*", want):
                hit = i
                break
        if hit is None:
            missing.append("%s at %s" % (dst, local_sha[:7]))
        else:
            used.add(hit)
    if missing:
        return False, ("Mandatum push lock: this push from Claude Code was not cleared by the "
                       "gate (%s to %s). Run the push as its own visible command so the owner "
                       "sees it, or push from your own terminal." % (", ".join(missing),
                                                                      remote_name))
    if path and used:
        _save(path, [t for i, t in enumerate(items) if i not in used])
    return True, ""
