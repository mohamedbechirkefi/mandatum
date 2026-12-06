"""The push lock: a git `pre-push` hook that refuses a push from Claude Code unless
Mandatum's gate cleared that exact push.

The gate hook reads a command's text, so a push made from inside a script, or assembled
at run time, can get past it. Git runs `pre-push` for every push, however it was started.
When the gate allows a push or puts it to the owner, it writes a ticket naming the
command, the remote, the full destination ref, the object sent and whether the push may
force. A ticket lives for one tool call: the next tool call, whatever it is, removes it,
so a push the owner declined cannot be run later from a script. The git hook lets a push
from a Claude Code shell (where `CLAUDECODE` is set) through only when every ref it sends
matches a ticket, and any push run removes that remote's tickets, whether it passed or
not. Pushes from the owner's own terminal are never stopped.

Tickets live in the repository's git directory, never in the working tree, so they are
never committed.
"""
import json
import os
import subprocess
import tempfile
import time

from . import gates

MARK = "# mandatum push lock"
ZERO = "0" * 40
TTL = 600  # seconds; an upper bound only: the next tool call removes a ticket first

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


def registry():
    return os.path.join(tempfile.gettempdir(), "mandatum-push-ticket-files-%s.json"
                        % (os.getuid() if hasattr(os, "getuid") else "user"))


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
    if not items:
        try:
            os.remove(path)
        except OSError:
            pass
        return
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(items, fh)
    os.replace(tmp, path)


def _full_ref(base, src, dst):
    """The ref the remote will update, in full (refs/heads/x or refs/tags/x)."""
    if dst.startswith("refs/"):
        return dst
    if _git(base, "rev-parse", "--verify", "-q", "refs/tags/" + src) is not None and \
            _git(base, "rev-parse", "--verify", "-q", "refs/heads/" + src) is None:
        return "refs/tags/" + dst
    return "refs/heads/" + dst


def pushes_in(command, cwd):
    """(base, remote, forced, [(ref, object)]) for each `git push` in a command. A ref
    ending in `/*` stands for a bulk push of that namespace; object "delete" is a delete."""
    out = []
    for _, seg in gates._split(command):
        cmd, args, _ = gates.normalise(seg)
        if cmd != "git":
            continue
        sub, rest = gates._git_sub(args)
        if sub != "push":
            continue
        base = gates._git_base(args, cwd)
        pos = gates.push_positional(rest)
        flags = gates.short_flags([a for a in rest if a.startswith("-")])
        forced = any(f in ("-f", "--force", "--mirror") or f.startswith("--force") for f in flags)
        deleting = "--delete" in flags or "-d" in flags
        remote = pos[0] if pos else (_git(base, "config", "branch.%s.remote" % (
            _git(base, "symbolic-ref", "--short", "-q", "HEAD") or "")) or "origin")
        refs = []
        for spec in pos[1:]:
            forced = forced or spec.startswith("+")
            src, _, dst = spec.lstrip("+").partition(":")
            dst = dst or src
            if deleting or not src:
                refs.append((_full_ref(base, dst, dst), "delete"))
                continue
            obj = _git(base, "rev-parse", "--verify", "-q", src) or "*"
            refs.append((_full_ref(base, src, dst), obj))
        if "--mirror" in flags or _git(base, "config", "--bool",
                                        "remote.%s.mirror" % remote) == "true":
            refs.append(("*", "*"))
        if _git(base, "config", "--bool", "push.followTags") == "true":
            refs.append(("refs/tags/*", "*"))
        if "--all" in flags or "--branches" in flags or not pos[1:] and not refs:
            refs.append(("refs/heads/*", "*"))
        if "--tags" in flags or "--follow-tags" in flags:
            refs.append(("refs/tags/*", "*"))
        out.append((base, remote, forced, refs))
    return out


def on_tool_call(command, cwd, verdict, now=None):
    """Called by the gate hook for every tool call: removes the tickets of earlier calls,
    then records tickets for the pushes in this command if the gate allowed it or asked
    the owner about it."""
    now = time.time() if now is None else now
    # Every ticket file written for an earlier call is listed in one place for this user,
    # so a ticket in another repository (`git -C other push`), or one left before a call
    # made outside any project, is removed too.
    reg = registry()
    try:
        with open(reg, encoding="utf-8") as fh:
            earlier = json.load(fh)
    except (OSError, ValueError, TypeError):
        earlier = []
    for p in set(earlier + [_tickets_file(cwd) or ""]):
        if p and os.path.exists(p):
            _save(p, [])
    written = []
    if command and verdict in ("allow", "ask"):
        for base, remote, forced, refs in pushes_in(command, cwd):
            p = _tickets_file(base)
            if p is None or not remote:
                continue
            items = _load(p, now)
            for ref, obj in refs:
                items.append({"command": command, "remote": remote, "ref": ref, "object": obj,
                              "forced": forced, "verdict": verdict, "expires": now + TTL})
            _save(p, items)
            written.append(p)
    if reg and (written or earlier):
        if written:
            with open(reg, "w", encoding="utf-8") as fh:
                json.dump(sorted(set(written)), fh)
        else:
            try:
                os.remove(reg)
            except OSError:
                pass


def _matches(t, ref, want):
    pat = t.get("ref", "")
    if pat == "*":
        return True  # --mirror: every ref, deletes included, and the owner was asked
    if pat.endswith("/*"):
        return ref.startswith(pat[:-1]) and want != "delete"
    return pat == ref and t.get("object") in ("*", want)


def check(base, remote_name, remote_url, lines, now=None):
    """The pre-push decision. `lines` are git's stdin lines
    (`<local ref> <local sha> <remote ref> <remote sha>`). Returns (ok, message)."""
    now = time.time() if now is None else now
    path = _tickets_file(base)
    items = _load(path, now) if path else []
    names = {remote_name, remote_url}
    mine = [t for t in items if t.get("remote") in names]
    missing = []
    for line in lines:
        parts = line.split()
        if len(parts) < 4:
            continue
        _, local_sha, remote_ref, remote_sha = parts[:4]
        want = "delete" if local_sha == ZERO else local_sha
        hit = next((t for t in mine if _matches(t, remote_ref, want)), None)
        if hit is not None and want != "delete" and remote_sha != ZERO and not hit.get("forced"):
            # A ticket for an ordinary push does not cover overwriting the remote's history.
            ancestor = subprocess.run(["git", "-C", base, "merge-base", "--is-ancestor",
                                       remote_sha, local_sha], capture_output=True).returncode
            if ancestor != 0:
                hit = None
        if hit is None:
            missing.append("%s at %s" % (remote_ref, local_sha[:7]))
    # One push run uses up this remote's tickets, whether it passed or not.
    if path:
        _save(path, [t for t in items if t not in mine])
    if missing:
        return False, ("Mandatum push lock: this push from Claude Code was not cleared by the "
                       "gate (%s to %s). Run the push as its own visible command so the owner "
                       "sees it, or push from your own terminal." % (", ".join(missing),
                                                                      remote_name))
    return True, ""
