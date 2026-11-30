"""Gate classification: decide whether a shell command or a file write reaches a
decision that only the owner makes.

The classifier is a guard rail, not a sandbox. It recognises the common shapes of
outward-facing, destructive, paid and frozen-artifact actions; a command built to
evade it will evade it. Its job is to make the honest path stop at the owner.
"""
from __future__ import annotations

import fnmatch
import os
import re
import shlex
import subprocess

GATES = ("FREEZE", "SPEND", "PUBLIC", "RIGHTS", "CONTACT", "DESTRUCTIVE", "OWNER")

GATE_TITLES = {
    "FREEZE": "touching a frozen artifact",
    "SPEND": "spending money or paid compute",
    "PUBLIC": "something leaving this machine",
    "RIGHTS": "reusing material whose ownership is not established",
    "CONTACT": "contacting people or institutions",
    "DESTRUCTIVE": "deleting or overwriting work",
    "OWNER": "changing the mandate's own controls",
}

WRAPPERS = {"sudo", "command", "env", "time", "nohup", "exec", "builtin", "do", "then",
            "else", "elif", "{", "!", "if", "nice", "caffeinate"}
LOOP_WORDS = {"for", "while", "until", "xargs", "parallel"}
TRIVIAL = {"cd", "echo", "true", ":", "pwd", "printf", "export", "set", "pushd", "popd",
           "done", "fi", "esac", "}"}
SHELLS = {"bash", "sh", "zsh", "dash", "ksh"}
RUNNERS = {"npx", "bunx", "pnpx", "uvx", "pipx"}
READ_ONLY = {
    "cat", "head", "tail", "less", "more", "bat", "grep", "rg", "egrep", "fgrep", "ag",
    "wc", "ls", "ll", "tree", "diff", "cmp", "sha256sum", "shasum", "md5", "md5sum",
    "cksum", "file", "stat", "du", "jq", "sort", "uniq", "cut", "echo", "printf", "test",
    "[", "open", "code", "cd", "pwd", "which", "type", "git", "mandatum", "json.tool",
}
# Commands that may share a line with a push: they cannot move the branch or the tree.
PASSIVE = (READ_ONLY | TRIVIAL | {"sleep", "date", "tr", "sed", "awk"}) - {"git", "open", "code",
                                                                          "mandatum"}
GIT_PASSIVE = {"status", "log", "rev-parse", "diff", "show", "ls-remote", "describe",
               "rev-list", "ls-files", "cat-file"}
INTERPRETERS = {"python", "python3", "node", "ruby", "perl", "deno", "bun", "php"}
INLINE_PUSH = re.compile(r"\bgit\b['\", ]+push\b")
INLINE_DELETE = re.compile(r"\brmtree\b|\brm\s+-[a-zA-Z]*[rR]|recursive\s*:\s*true")
KILL_BY_LOOKUP = re.compile(
    r"\bkill\b[^;&|]*(?:\$\(|`)\s*(?:pgrep|pidof|lsof)\b"
    r"|\b(?:pgrep|pidof|lsof)\b[^;&]*\|\s*xargs\s+(?:-\S+\s+)*kill\b")
SSH_ARG_FLAGS = set("bcDEeFIiJLlmOopQRSWw")
WRITERS = {"rm", "mv", "cp", "tee", "truncate", "touch", "chmod", "chown", "ln", "dd",
           "rsync", "install", "shred", "unlink"}
# Directory names `rm -r` may remove without asking: dependency and cache trees that a
# command rebuilds. Build outputs that can hold results (build, out, coverage) are not
# here; a project adds them with the `safe_delete` config key, which replaces this list.
SAFE_DELETE_NAMES = (
    "node_modules", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".cache",
    ".turbo", ".parcel-cache", ".next", ".nuxt", ".svelte-kit", ".wrangler", ".venv", "venv",
    ".tox", ".nox", "dist", "target", "htmlcov", ".coverage", ".DS_Store",
)
TEMP_ROOTS = ("/tmp/", "/private/tmp/", "/var/folders/", "/private/var/folders/")
LOCAL_HOSTS = ("localhost", "127.0.0.1", "0.0.0.0", "[::1]", "::1", "host.docker.internal")
DEFAULT_SPEND = [
    r"\bterraform\s+apply\b",
    r"\bpulumi\s+up\b",
    r"\baws\s+ec2\s+run-instances\b",
    r"\bgcloud\s+compute\s+instances\s+create\b",
    r"\bmodal\s+(run|deploy)\b",
    r"\bsbatch\b",
]
HEREDOC = re.compile(r"<<-?\s*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\1[^\n]*\n.*?\n[ \t]*\2[ \t]*(?=\n|$)",
                     re.DOTALL)
SQL_DROP = re.compile(r"\b(drop\s+(table|database|schema|index|view)|truncate\s+table|"
                      r"delete\s+from|dropDatabase\s*\(|flush(all|db))\b", re.IGNORECASE)
# `host:path` as scp and rsync read it: a colon before any slash. A single letter before
# the colon is a Windows drive, and `scheme://` is a URL, so neither counts.
REMOTE_PATH = re.compile(r"^(?:[\w.-]+@)?[\w.-]{2,}:(?!//)")
REMOTE_URL = re.compile(r"^(?:rsync|scp|sftp|ssh)://", re.I)
URL = re.compile(r"https?://([^/\s:'\"]+)")
REDIRECT_OUT = (">", ">>", "&>", "&>>", ">|", ">&")
REDIRECTS = REDIRECT_OUT + ("<&",)
OUTPUT_FLAGS = ("-o", "--output", "--out", "--outfile", "--out-file", "--output-file",
                "--output-document")
SENDS = ("POST", "PUT", "PATCH", "DELETE")
CURL_VALUED = "AbcCdDeEFHKmoPQrtTuUwxXyYz"   # curl short flags that take a value
WGET_VALUED = "aABDeiIlOoPQRtTUwX"           # the same for wget
HTTPIE_VALUED = {
    "-a", "--auth", "-A", "--auth-type", "-o", "--output", "-p", "--print", "-s", "--style",
    "--proxy", "--verify", "--cert", "--cert-key", "--timeout", "--session",
    "--session-read-only", "--pretty", "--format-options", "--max-redirects", "--max-headers",
    "--response-charset", "--response-mime", "--boundary", "--ssl", "--ciphers", "--raw",
    "--default-scheme",
}
HTTPIE_ITEM = re.compile(r"^[^:=@]*(:=|==|=|:|@)")
HTTP_METHODS = ("GET", "HEAD", "OPTIONS") + SENDS
GLOB = re.compile(r"[*?\[]")
SED_IN_PLACE = re.compile(r"^-(?:-in-place(?:=.*)?$|[A-Za-dghjkm-z]*i)")
PERL_IN_PLACE = re.compile(r"^-[0-9acnplswWXtTuUS]*i")


class Finding:
    def __init__(self, gate, rule, reason, verdict="ask"):
        self.gate = gate
        self.rule = rule
        self.reason = reason
        self.verdict = verdict  # "ask" or "deny"

    def as_dict(self):
        return {"gate": self.gate, "rule": self.rule, "reason": self.reason,
                "verdict": self.verdict}


def heredoc_bodies(command):
    """The text between each heredoc's opening line and its terminator."""
    out = []
    for m in HEREDOC.finditer(command):
        body = m.group(0).split("\n", 1)[1]
        out.append(body.rsplit("\n", 1)[0] if "\n" in body else "")
    return out


def _tokens(command):
    command = HEREDOC.sub("", command)
    command = command.replace("\\\n", " ").replace("\n", " ; ")
    try:
        lex = shlex.shlex(command, posix=True, punctuation_chars=True)
        lex.whitespace_split = True
        lex.commenters = ""
        return list(lex)
    except ValueError:
        crude = re.sub(r"(&&|\|\||[;|()])", r" \1 ", command)
        return crude.split()


def _is_operator(tok):
    return bool(tok) and all(c in ";&|()<>" for c in tok)


def _is_control(tok):
    """Control operators end a segment; redirections stay inside it."""
    return _is_operator(tok) and not set(tok) <= set("<>") and tok not in REDIRECTS


def _split(command):
    """(separator, tokens) pairs: each segment with the control operators before it."""
    parts, cur, sep = [], [], ""
    for tok in _tokens(command):
        if _is_control(tok):
            if cur:
                parts.append((sep, cur))
                cur, sep = [], ""
            sep += tok
        else:
            cur.append(tok)
    if cur:
        parts.append((sep, cur))
    return parts


def split_segments(command):
    """Return a list of segments, each a list of tokens. Redirection operators stay
    inside their segment; control operators end it."""
    return [seg for _, seg in _split(command)]


def _strip_version(name):
    name = os.path.basename(name)
    if "@" in name[1:]:
        name = name[: name.index("@", 1)]
    return name


def normalise(seg):
    """Strip env assignments, wrappers and package runners. Returns (cmd, args, looped)."""
    out = [t for t in seg]
    looped = False
    while out:
        t = out[0]
        if re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", t) or t in WRAPPERS:
            out.pop(0)
        elif t in LOOP_WORDS:
            looped = True
            out.pop(0)
            if t in ("xargs", "parallel"):
                while out and out[0].startswith("-"):
                    flag = out.pop(0)
                    if flag in ("-I", "-n", "-P", "-L", "-d", "-j") and out:
                        out.pop(0)
            else:
                return "", [], True  # "for x in ..." header: the body is another segment
        else:
            break
    if not out:
        return "", [], looped
    if out[0] in RUNNERS:
        out.pop(0)
        while out and out[0].startswith("-"):
            flag = out.pop(0)
            if flag in ("-p", "--package", "--from") and out:
                out.pop(0)
    elif out[:2] in (["pnpm", "dlx"], ["yarn", "dlx"], ["npm", "exec"], ["pnpm", "exec"],
                     ["bun", "x"], ["python", "-m"], ["python3", "-m"], ["uv", "run"]):
        out = out[2:]
        while out and out[0] in ("--", "-y", "--yes"):
            out.pop(0)
    if not out:
        return "", [], looped
    if out[0] in INTERPRETERS | SHELLS and len(out) > 1 and os.path.basename(out[1]) == "mandatum":
        out.pop(0)
    return _strip_version(out[0]), out[1:], looped


def _git_out(base, *args):
    """Output of a read-only git command, or None. Never fetches, never takes a lock."""
    env = dict(os.environ, GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0", LC_ALL="C")
    try:
        run = subprocess.run(["git", "-C", base] + list(args), capture_output=True, text=True,
                             timeout=2, env=env)
    except Exception:  # no git, no subprocess (the browser playground), or too slow
        return None
    return run.stdout.strip() if run.returncode == 0 else None


def _subject(text, width=60):
    return text if len(text) <= width else text[:width - 3].rstrip() + "..."


def push_detail(base, remote, refspecs, forced=False):
    """What a single named push would publish, read from the local repository: the commit
    each source names, where it goes, and the commits the remote does not have as of the
    last fetch. Shown in the owner's question so the approval covers what will actually
    happen. Empty when it cannot be worked out; nothing is ever fetched."""
    if not refspecs or _git_out(base, "rev-parse", "--is-inside-work-tree") != "true":
        return ""
    parts = []
    for spec in refspecs[:3]:
        src, _, dst = spec.lstrip("+").partition(":")
        dst = dst or src
        if not src:
            continue
        head = _git_out(base, "log", "-1", "--format=%h %s", src + "^{commit}", "--")
        if not head:
            continue
        sha, _, subj = head.partition(" ")
        short = dst[len("refs/heads/"):] if dst.startswith("refs/heads/") else dst
        line = "`%s` at %s (\"%s\") to `%s/%s`" % (src, sha, _subject(subj), remote, short)
        if dst.startswith("refs/tags/") or _git_out(base, "show-ref", "--verify", "-q",
                                                     "refs/tags/" + src) is not None:
            tag = dst[len("refs/tags/"):] if dst.startswith("refs/tags/") else dst
            parts.append("tag `%s` at %s (\"%s\") to `%s`" % (tag, sha, _subject(subj), remote))
            continue
        tracking = "refs/remotes/%s/%s" % (remote, short)
        if _git_out(base, "rev-parse", "--verify", "-q", tracking) is None:
            total = _git_out(base, "rev-list", "--count", src)
            line += ", a branch this clone has not seen on `%s`%s" % (
                remote, " (%s commits in its history)" % total if total else "")
        else:
            new = _git_out(base, "log", "--format=%h %s", "-n", "6", tracking + ".." + src, "--")
            count = _git_out(base, "rev-list", "--count", tracking + ".." + src)
            if new is None or count is None:
                parts.append(line)
                continue
            if count == "0":
                line += ", nothing `%s/%s` does not already have as of the last fetch" % (
                    remote, short)
            else:
                shown = new.splitlines()[:5]
                line += ", %s commit%s not on `%s/%s` as of the last fetch: %s" % (
                    count, "" if count == "1" else "s", remote, short,
                    "; ".join(_subject(c, 50) for c in shown))
                if int(count) > len(shown):
                    line += "; and %d more" % (int(count) - len(shown))
            if _git_out(base, "merge-base", "--is-ancestor", tracking, src) is None:
                line += ". It does not contain `%s/%s` as last fetched, so %s" % (
                    remote, short, "the force push overwrites commits on the remote" if forced
                    else "the remote will refuse it unless it is forced")
        parts.append(line)
    if not parts:
        return ""
    current = _git_out(base, "symbolic-ref", "--short", "-q", "HEAD")
    return "Would publish: %s. Checked-out branch: %s" % (
        "; ".join(parts), "`%s`" % current if current else "none (detached HEAD)")


def _git_sub(args):
    i = 0
    while i < len(args):
        a = args[i]
        if a in ("-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path"):
            i += 2
        elif a.startswith("-"):
            i += 1
        else:
            return a, args[i + 1:]
    return None, []


def _positional(args):
    return [a for a in args if not a.startswith("-") and not _is_operator(a)]


def _check_git(args, cfg, ctx):
    sub, rest = _git_sub(args)
    found = []
    if sub == "push":
        flags = [a for a in rest if a.startswith("-")]
        pos = _positional(rest)
        refspecs = pos[1:]
        if ctx["looped"]:
            found.append(Finding("PUBLIC", "push-in-loop",
                                 "a push inside a loop: push one repository per command so each "
                                 "one is seen and approved on its own", "deny"))
        if ctx["others"]:
            found.append(Finding("PUBLIC", "push-in-chain",
                                 "a push chained after other commands: if an earlier step fails "
                                 "or changes the branch, the push publishes something else. Run "
                                 "the push as its own command", "deny"))
        bulk = any(f in ("--all", "--tags", "--mirror", "--follow-tags") for f in flags)
        if cfg.get("push", {}).get("named_refs_only", True) and not bulk:
            if not refspecs or any(r.lstrip("+").split(":")[0] in ("HEAD", "@") for r in refspecs):
                found.append(Finding("PUBLIC", "push-unnamed-ref",
                                     "a push that does not name its ref: name the remote and "
                                     "both sides (for example `git push origin main:main`) so "
                                     "the published commit does not depend on which branch "
                                     "happens to be checked out", "deny"))
        if any(f == "-f" or f.startswith("--force") or f == "--mirror" for f in flags) \
                or any(r.startswith("+") for r in refspecs):
            found.append(Finding("DESTRUCTIVE", "force-push",
                                 "a force push overwrites history on the remote"))
        if "--delete" in flags or "-d" in flags or any(r.startswith(":") for r in refspecs):
            found.append(Finding("DESTRUCTIVE", "remote-ref-delete", "deletes a ref on the remote"))
        reason = "pushes commits to a remote"
        if not any(f.verdict == "deny" for f in found) and not bulk and len(pos) >= 2:
            forced = any(f.rule == "force-push" for f in found)
            detail = push_detail(_git_base(args, ctx.get("here") or "."), pos[0], refspecs, forced)
            if detail:
                reason += ". " + detail
        found.append(Finding("PUBLIC", "git-push", reason))
    elif sub == "reset" and "--hard" in rest:
        found.append(Finding("DESTRUCTIVE", "git-reset-hard", "discards uncommitted work"))
    elif sub == "clean" and any(a.startswith("-") and "f" in a for a in rest):
        found.append(Finding("DESTRUCTIVE", "git-clean", "deletes untracked files"))
    elif sub == "checkout" and ("--" in rest or "." in rest):
        found.append(Finding("DESTRUCTIVE", "git-checkout-paths", "overwrites working-tree files"))
    elif sub in ("checkout", "switch") and any(
            a in ("-f", "--force", "--discard-changes") for a in rest):
        found.append(Finding("DESTRUCTIVE", "git-discard", "discards uncommitted work"))
    elif (sub == "reflog" and rest[:1] in (["expire"], ["delete"])) or (
            sub == "gc" and any(a.startswith("--prune") for a in rest)) or (
            sub == "update-ref" and "-d" in rest):
        found.append(Finding("DESTRUCTIVE", "git-prune",
                             "removes the records that make lost commits recoverable"))
    elif sub == "worktree" and rest[:1] == ["remove"] and any(
            a in ("-f", "--force") for a in rest):
        found.append(Finding("DESTRUCTIVE", "git-worktree-remove",
                             "deletes a worktree with uncommitted work"))
    elif sub == "restore" and "--staged" not in rest:
        found.append(Finding("DESTRUCTIVE", "git-restore", "overwrites working-tree files"))
    elif sub == "stash" and rest[:1] and rest[0] in ("drop", "clear"):
        found.append(Finding("DESTRUCTIVE", "git-stash-drop", "deletes stashed work"))
    elif sub == "branch" and "-D" in rest:
        found.append(Finding("DESTRUCTIVE", "git-branch-delete", "force-deletes a branch"))
    elif sub in ("filter-branch", "filter-repo"):
        found.append(Finding("DESTRUCTIVE", "git-history-rewrite", "rewrites history"))
    return found


GH_WRITE = {
    "repo": {"create", "edit", "rename", "fork", "sync", "archive", "unarchive", "delete"},
    "release": {"create", "upload", "edit", "delete"},
    "pr": {"create", "merge", "close", "comment", "review", "ready", "edit", "reopen"},
    "issue": {"create", "comment", "close", "edit", "reopen", "delete"},
    "gist": {"create", "edit", "delete"},
    "workflow": {"run", "enable", "disable"},
    "secret": {"set", "delete"},
    "variable": {"set", "delete"},
}


def _gh_args(args):
    """Arguments without the repository flag, which may come before the subcommand."""
    out, i = [], 0
    while i < len(args):
        a = args[i]
        if a in ("-R", "--repo"):
            i += 2
        elif a.startswith("--repo=") or (a.startswith("-R") and len(a) > 2):
            i += 1
        else:
            out.append(a)
            i += 1
    return out


def _check_gh(args):
    args = _gh_args(args)
    pos = _positional(args)
    if len(pos) >= 2 and pos[1] in GH_WRITE.get(pos[0], ()):
        gate = "DESTRUCTIVE" if pos[1] == "delete" else "PUBLIC"
        return [Finding(gate, "gh-%s-%s" % (pos[0], pos[1]),
                        "changes something on GitHub (`gh %s %s`)" % (pos[0], pos[1]))]
    if pos[:1] == ["api"]:
        if "graphql" in pos and not re.search(r"\bmutation\b", " ".join(args)):
            return []
        method = "GET"
        writes = False
        for i, a in enumerate(args):
            if a in ("-X", "--method") and i + 1 < len(args):
                method = args[i + 1].upper()
            elif a.startswith("-X") and len(a) > 2:
                method = a[2:].upper()
            elif a.startswith("--method="):
                method = a.split("=", 1)[1].upper()
            elif a in ("-f", "-F", "--field", "--raw-field", "--input"):
                writes = True
        if method != "GET" or (writes and method == "GET" and "-X" not in args
                               and "--method" not in args):
            return [Finding("PUBLIC", "gh-api-write", "writes to the GitHub API")]
    return []


def _flags(args, valued, pairs=False):
    """Each option of a command line as (flag, value). Short flags may be clustered
    (`-sSLo file`, `-XPOST`); `valued` lists the short letters that take a value. A long
    option is paired with the next word, which the caller uses only if it takes one."""
    i = 0
    while i < len(args):
        a = args[i]
        i += 1
        if a.startswith("--"):
            if "=" in a:
                name, val = a.split("=", 1)
                yield name, val
            else:
                yield a, (args[i] if i < len(args) else None)
        elif a.startswith("-") and len(a) > 1:
            j = 1
            while j < len(a):
                c = a[j]
                if pairs and c == "n" and j + 1 < len(a):  # wget's -nc, -nv, -np
                    j += 2
                    continue
                if c in valued:
                    if j + 1 < len(a):
                        yield "-" + c, a[j + 1:]
                    else:
                        yield "-" + c, (args[i] if i < len(args) else None)
                        i += 1
                    break
                yield "-" + c, None
                j += 1


def _local(host):
    return host in LOCAL_HOSTS or host.endswith(".local") or host.endswith(".localhost")


def _command_words(args):
    """The arguments up to the first redirection."""
    for i, a in enumerate(args):
        if _is_operator(a):
            return args[:i - 1] if i and args[i - 1].isdigit() else args[:i]
    return args


def _check_fetch(cmd, args):
    """curl and wget: a request that sends a body or changes something."""
    args = _command_words(args)
    sends = False
    for flag, val in _flags(args, CURL_VALUED if cmd == "curl" else WGET_VALUED, cmd == "wget"):
        if cmd == "curl":
            if flag in ("-d", "-F", "-T", "--upload-file", "--json") or flag.startswith(
                    ("--data", "--form")):
                sends = True
            elif flag in ("-X", "--request") and (val or "").upper() in SENDS:
                sends = True
        elif flag.startswith(("--post-", "--body-")) or (
                flag == "--method" and (val or "").upper() in SENDS):
            sends = True
    if not sends:
        return []
    hosts = URL.findall(" ".join(args))
    if hosts and all(_local(h) for h in hosts):
        return []
    return [Finding("PUBLIC", "http-send",
                    "sends data to an external service, or changes something there")]


def _check_httpie(args):
    """httpie and xh: `http [METHOD] URL [item ...]`."""
    args = _command_words(args)
    pos, raw, i = [], False, 0
    while i < len(args):
        a = args[i]
        i += 1
        raw = raw or a == "--raw" or a.startswith("--raw=")
        if a in HTTPIE_VALUED:
            i += 1
        elif not a.startswith("-"):
            pos.append(a)
    method = pos.pop(0).upper() if pos and pos[0].upper() in HTTP_METHODS else None
    if not pos:
        return []
    url, items = pos[0], pos[1:]
    data = raw or any(m and m.group(1) in (":=", "=", "@")
                      for m in (HTTPIE_ITEM.match(it) for it in items))
    if not (method in SENDS or (method is None and data)):
        return []
    host = re.sub(r"^[a-z]+://", "", url, flags=re.I).split("/")[0]
    name = host if host.endswith("]") else host.rsplit(":", 1)[0] if ":" in host else host
    if host.startswith(":") or _local(name):
        return []
    return [Finding("PUBLIC", "http-send",
                    "sends data to an external service, or changes something there")]


def _fetch_outputs(cmd, args):
    """The files a curl or wget call writes, as paths relative to where it runs."""
    args = _command_words(args)
    urls = [a for a in args if re.match(r"^(?:https?|ftp)://", a)]
    named, logs, prefix, by_url = [], [], "", cmd == "wget"
    for flag, val in _flags(args, CURL_VALUED if cmd == "curl" else WGET_VALUED, cmd == "wget"):
        if cmd == "curl":
            if flag in ("-o", "--output") and val:
                named.append(val)
            elif flag in ("-D", "--dump-header", "-c", "--cookie-jar") and val:
                logs.append(val)
            elif flag == "--output-dir" and val:
                prefix = val
            elif flag in ("-O", "--remote-name", "--remote-name-all"):
                by_url = True
        elif flag in ("-O", "--output-document") and val:
            logs.append(val)
            by_url = False
        elif flag in ("-o", "--output-file", "-a", "--append-output") and val:
            logs.append(val)
        elif flag in ("-P", "--directory-prefix") and val:
            prefix = val
    out = [os.path.join(prefix, n) for n in named] + logs
    if by_url:
        for u in urls:
            base = os.path.basename(re.sub(r"^\w+://[^/]*", "", u).split("?")[0].split("#")[0])
            if base or cmd == "wget":
                out.append(os.path.join(prefix, base or "index.html"))
        if prefix:
            out.append(prefix)
    return [o for o in out if o != "-"]


def _check_publish(cmd, args):
    pos = _positional(args)
    first = pos[0] if pos else ""
    if cmd == "gh":
        return _check_gh(args)
    if cmd in ("curl", "wget"):
        return _check_fetch(cmd, args)
    if cmd in ("http", "https", "xh"):
        return _check_httpie(args)
    hit = None
    if cmd in ("npm", "pnpm", "yarn", "bun") and first in ("publish", "unpublish", "deprecate"):
        hit = "publishes a package"
    elif cmd == "yarn" and any(pos[i:i + 2] == ["npm", "publish"] for i in range(len(pos))):
        first, hit = "publish", "publishes a package"
    elif cmd in ("poetry", "uv", "hatch", "flit", "pdm") and first == "publish":
        hit = "publishes a package"
    elif cmd == "twine" and first == "upload":
        hit = "uploads a package"
    elif cmd == "cargo" and first in ("publish", "yank"):
        hit = "publishes a crate"
    elif cmd == "gem" and first == "push":
        hit = "publishes a gem"
    elif cmd == "docker" and (first == "push" or "--push" in args):
        hit = "pushes an image"
    elif cmd == "wrangler" and any(p in ("deploy", "publish") for p in pos[:3]):
        hit = "deploys to Cloudflare"
    elif cmd == "vercel" and (not pos or first in ("deploy", "promote", "alias") or "--prod" in args):
        hit = "deploys to Vercel"
    elif cmd in ("netlify", "firebase", "fly", "flyctl", "railway") and "deploy" in pos[:2]:
        hit = "deploys a site or service"
    elif cmd == "gcloud" and "deploy" in pos:
        hit = "deploys to Google Cloud"
    elif cmd == "aws" and pos[:1] == ["s3"] and len(pos) > 1 and pos[1] in ("cp", "sync", "mv") \
            and pos[-1].startswith("s3://"):
        hit = "uploads to S3"
    elif cmd == "kubectl" and first in ("apply", "delete", "rollout", "scale", "replace"):
        hit = "changes a cluster"
    elif cmd == "helm" and first in ("install", "upgrade", "uninstall", "rollback"):
        hit = "changes a cluster"
    elif cmd in ("scp", "rsync", "sftp") and any(
            REMOTE_PATH.match(p) or REMOTE_URL.match(p) for p in pos):
        return [Finding("PUBLIC", "remote-copy",
                        "copies files between this machine and another one")]
    if hit:
        return [Finding("PUBLIC", "%s-%s" % (cmd, first or "run"), hit)]
    if cmd in ("mail", "sendmail", "mutt", "msmtp", "swaks", "mailx"):
        return [Finding("CONTACT", "send-mail", "sends e-mail")]
    return []


def _full(path, here):
    return os.path.normpath(os.path.join(here, os.path.expanduser(path)))


def _safe_delete_target(path, names, here, root):
    """A tree that `rm -r` may remove without asking: a dependency or cache directory by
    name, or anything under the system temp directory that is not the project itself."""
    p = path.rstrip("/")
    if os.path.basename(p) in names:
        return True
    full, top = _full(p, here), root.rstrip("/")
    if (full + "/").startswith(top + "/") or (top + "/").startswith(full.rstrip("/") + "/"):
        return False
    tmp = os.environ.get("TMPDIR", "").rstrip("/")
    return any(full.startswith(r) for r in TEMP_ROOTS + ((tmp + "/",) if tmp else ()))


def _recursive(flags):
    return any(re.match(r"^-[a-zA-Z]*[rR]", f) or f == "--recursive" for f in flags)


def _check_destructive(cmd, args, raw, cfg, here, root):
    pos = _positional(args)
    flags = [a for a in args if a.startswith("-")]
    if cmd == "rm":
        names = cfg.get("safe_delete")
        if not isinstance(names, (list, tuple)):
            names = SAFE_DELETE_NAMES
        recursive = _recursive(flags)
        globbed = any(("*" in p or "?" in p) for p in pos)
        if (recursive or globbed) and pos and not all(
                _safe_delete_target(p, names, here, root) for p in pos):
            why = "deletes by pattern" if globbed else "deletes a directory tree"
            return [Finding("DESTRUCTIVE", "rm-broad",
                            why + ": delete only files listed by name, after looking at them")]
    elif cmd == "find" and ("-delete" in args or ("-exec" in args and "rm" in args)):
        return [Finding("DESTRUCTIVE", "find-delete", "deletes every file a search matches")]
    elif cmd in ("pkill", "killall"):
        return [Finding("DESTRUCTIVE", "kill-by-name",
                        "kills processes by name, which can hit ones this session did not start")]
    elif cmd in ("truncate", "shred", "mkfs", "dd") and (cmd != "dd" or any(
            a.startswith("of=") for a in args)):
        return [Finding("DESTRUCTIVE", cmd, "overwrites data in place")]
    elif cmd == "terraform" and pos[:1] == ["destroy"]:
        return [Finding("DESTRUCTIVE", "terraform-destroy", "destroys infrastructure")]
    elif cmd == "aws" and pos[:1] == ["s3"] and pos[1:2] in (["rm"], ["rb"]):
        return [Finding("DESTRUCTIVE", "aws-s3-delete", "deletes objects in a bucket")]
    elif cmd == "rsync" and any(f.startswith("--delete") for f in flags):
        return [Finding("DESTRUCTIVE", "rsync-delete",
                        "deletes files in the destination that the source does not have")]
    elif cmd == "docker" and (pos[:2] == ["system", "prune"] or pos[:1] == ["volume"]
                              and pos[1:2] in (["rm"], ["prune"])
                              or "down" in pos and any(f in ("-v", "--volumes") for f in flags)):
        return [Finding("DESTRUCTIVE", "docker-prune", "deletes containers' data volumes")]
    elif cmd == "dropdb":
        return [Finding("DESTRUCTIVE", "sql-drop", "drops a database")]
    if cmd not in READ_ONLY and SQL_DROP.search(raw):
        return [Finding("DESTRUCTIVE", "sql-drop", "drops or truncates database objects")]
    return []


def _rel(path, cwd, root):
    full = _full(path, cwd or root)
    try:
        return os.path.relpath(full, root)
    except ValueError:
        return full


def _matches_any(rel, globs):
    """The frozen entry a path falls under, compared without regard to case."""
    low = rel.casefold()
    for g in globs:
        ent = g.casefold()
        if ent.endswith("/") and (low + "/").startswith(ent):
            return g
        if fnmatch.fnmatchcase(low, ent):
            return g
    return None


def _overlap(a, b):
    """Could one name match both wildcard patterns? Judged by their fixed heads and tails."""
    ha, hb = GLOB.split(a, 1)[0], GLOB.split(b, 1)[0]
    ta, tb = re.split(r"[*?\]]", a)[-1], re.split(r"[*?\]]", b)[-1]
    return (ha.startswith(hb) or hb.startswith(ha)) and (ta.endswith(tb) or tb.endswith(ta))


def _same(tp, ep):
    """Whether one path component of a command word can be that component of an entry."""
    tg, eg = GLOB.search(tp), GLOB.search(ep)
    if tg and ep.startswith(".") and not tp.startswith("."):
        return False  # a shell wildcard does not match a dot name
    if tg and eg:
        return _overlap(tp, ep)
    if tg:
        return fnmatch.fnmatchcase(ep, tp)
    if eg:
        return fnmatch.fnmatchcase(tp, ep)
    return tp == ep


def _covers(rel, entry):
    """How a path inside the project relates to one protected entry: "hit" (it is the
    entry or lies inside it), "above" (a directory that holds it), "ifdir" (holds it if
    the path is a directory) or None. The path may carry shell wildcards."""
    low, ent = rel.casefold(), entry.casefold()
    if ent.startswith("./"):
        ent = ent[2:]
    if (ent.endswith("/") and (low + "/").startswith(ent)) or fnmatch.fnmatchcase(low, ent):
        return "hit"
    tparts, eparts = low.split("/"), ent.rstrip("/").split("/")
    star = next((i for i, part in enumerate(eparts) if GLOB.search(part)), None)
    fixed = len(eparts) if star is None else star
    if not all(_same(t, e) for t, e in zip(tparts[:fixed], eparts[:fixed])):
        return None
    if len(tparts) < fixed:
        return "above"
    if star is None:
        if len(tparts) == fixed:
            return "hit"
        return "hit" if ent.endswith("/") else None
    if len(tparts) == fixed:
        return "above"
    # The entry's wildcard part matches across directories, as fnmatch does.
    rest_t, rest_e = "/".join(tparts[fixed:]), "/".join(eparts[fixed:])
    if GLOB.search(rest_t):
        return "hit" if _overlap(rest_t, rest_e) else None
    return "ifdir"


def _holds(full, root, entry, cap=5000):
    """Whether the directory `full` has a file under it that a wildcard entry matches.
    The walk is bounded; a tree too large to finish counts as holding one."""
    if not os.path.isdir(full):
        return False
    seen = 0
    for base, dirs, files in os.walk(full):
        dirs[:] = [d for d in dirs if d != ".git"]
        for name in files:
            seen += 1
            if seen > cap:
                return True
            if _matches_any(os.path.relpath(os.path.join(base, name), root), [entry]):
                return True
    return False


def _relation(full, root, entries):
    """(how, entry, rel) for an absolute path against a list of protected entries."""
    try:
        rel = os.path.relpath(full, root)
    except ValueError:
        return None, None, full
    if not entries:
        return None, None, rel
    if rel in (".", "..") or rel.startswith("../"):
        f, r = full.casefold().rstrip("/"), root.casefold().rstrip("/")
        # the project root, or a directory above it, holds everything
        return ("above", entries[0], rel) if f == r or r.startswith(f + "/") else (None, None, rel)
    above = None
    for g in entries:
        how = _covers(rel, g)
        if how == "ifdir":
            how = "above" if _holds(full, root, g) else None
        if how == "hit":
            return "hit", g, rel
        if how == "above" and above is None:
            above = g
    return ("above" if above else None), above, rel


CONTROL_FILES = (".mandatum/grants.json", ".mandatum/config.json")
CONTROL_MENTION = re.compile(r"\.mandatum/(?:grants|config)\.json", re.I)
CHARTER = ".mandatum/CHARTER.md"


def charter_approved(root):
    try:
        with open(os.path.join(root, CHARTER), encoding="utf-8") as fh:
            return re.search(r"^Status:\s*approved", fh.read(4000), re.M | re.I) is not None
    except OSError:
        return False


def protected_paths(root):
    """Control files that only the owner changes, relative to the project root."""
    return list(CONTROL_FILES) + ([CHARTER] if charter_approved(root) else [])


def classify_write(path, root, cfg, cwd=None):
    """Findings for a file write (Write, Edit, NotebookEdit)."""
    rel = _rel(path, cwd or root, root)
    low = rel.casefold()
    found = []
    g = _matches_any(rel, cfg.get("frozen", []))
    if g:
        found.append(Finding("FREEZE", "frozen-write",
                             "`%s` is frozen (matches `%s`). Changing a frozen artifact starts "
                             "a new study or version" % (rel, g)))
    for name in CONTROL_FILES:
        if low == name.casefold() and os.path.exists(os.path.join(root, name)):
            found.append(Finding("OWNER", "control-file",
                                 "`%s` controls the gates themselves" % name))
    if low == CHARTER.casefold() and charter_approved(root):
        found.append(Finding("OWNER", "charter-edit",
                             "the charter is approved. It changes only by a dated amendment "
                             "the owner accepts"))
    return found


def _edits_in_place(cmd, args):
    """True for `sed -i`, `perl -pi`, `ruby -pi`, `gawk -i inplace` and their spellings."""
    if cmd in ("sed", "gsed"):
        return any(SED_IN_PLACE.match(a) for a in args)
    if cmd in ("awk", "gawk"):
        return any(a in ("-iinplace", "--include=inplace")
                   or (a in ("-i", "--include") and args[i + 1:i + 2] == ["inplace"])
                   for i, a in enumerate(args))
    if cmd in ("perl", "ruby"):
        i = 0
        while i < len(args) and args[i].startswith("-"):  # switches come before the script
            if PERL_IN_PLACE.match(args[i]):
                return True
            i += 2 if args[i][-1] in "eE" and not args[i].startswith("--") else 1
    return False


def _git_base(args, here):
    """The directory `git -C <dir>` runs in."""
    base, i = here, 0
    while i < len(args) - 1:
        a = args[i]
        if a == "-C":
            base = _full(args[i + 1], base)
            i += 2
        elif a in ("-c", "--git-dir", "--work-tree", "--namespace", "--exec-path"):
            i += 2
        elif a.startswith("-"):
            i += 1
        else:
            break
    return base


def _git_targets(args):
    """(pathspec, kind) for the git subcommands that rewrite named working-tree paths."""
    sub, rest = _git_sub(args)
    rest = _command_words(rest)
    flags = [a for a in rest if a.startswith("-") and a != "--"]
    words = [a for a in rest if not a.startswith("-")]
    if sub == "rm":
        return [(p, "move" if _recursive(flags) else "write") for p in words]
    if sub == "mv":
        return [(p, "move") for p in words[:-1]] + [(p, "write") for p in words[-1:]]
    if sub == "checkout":
        if any(f in ("-b", "-B", "--orphan", "--detach", "-t", "--track") for f in flags):
            return []
        if "--" in rest:
            return [(p, "move") for p in rest[rest.index("--") + 1:]]
        # The first word may be a branch, so it counts as a directory only if it is one.
        return [(p, "move" if i else "maybe") for i, p in enumerate(words)]
    if sub == "restore":
        staged = any(f == "--staged" or re.match(r"^-[A-Za-z]*S", f) for f in flags)
        worktree = any(f == "--worktree" or re.match(r"^-[A-Za-z]*W", f) for f in flags)
        if staged and not worktree:
            return []
        out, skip = [], False
        for a in rest:
            if skip:
                skip = False
            elif a in ("-s", "--source"):
                skip = True
            elif not a.startswith("-"):
                out.append((a, "move"))
        return out
    return []


def _extract_dirs(cmd, args):
    """The directories `tar -x ... -C <dir>` or `unzip ... -d <dir>` unpack into. Creating
    or listing an archive names no such directory."""
    if cmd == "tar":
        short = [a for a in args if a.startswith("-") and not a.startswith("--")] + args[:1]
        if not (any("x" in a for a in short) or "--extract" in args or "--get" in args):
            return []
        dirs = [args[i + 1] for i, a in enumerate(args[:-1]) if a in ("-C", "--directory")]
        return dirs + [a.split("=", 1)[1] for a in args if a.startswith("--directory=")]
    if cmd == "unzip":
        if any(a in ("-l", "-t", "-v", "-Z", "-p", "-c") for a in args):
            return []
        return [args[i + 1] for i, a in enumerate(args[:-1]) if a == "-d"]
    return []


def _targets(seg, cmd, args, here, in_place):
    """Every path a segment names, as (path, kind, base). The kind is "write" (the file
    is written), "move" (the path and, for a directory, all it holds is moved, deleted
    or overwritten), "into" (an archive is unpacked into the directory), "maybe" (git
    may read the word as a branch) or "name"."""
    off = len(seg) - len(args)
    out, taken = [], set()
    for i in range(1, len(seg)):
        if seg[i - 1] in REDIRECT_OUT and not _is_operator(seg[i]):
            taken.add(i)
            if not seg[i].isdigit() and seg[i] != "-":
                out.append((seg[i], "write", here))
        if seg[i] in REDIRECTS + ("<", "<<<") and seg[i - 1].isdigit():
            taken.add(i - 1)  # a file-descriptor number, not a path
    if cmd == "git":
        base = _git_base(args, here)
        return out + [(p, kind, base) for p, kind in _git_targets(args)]
    words = [a for i, a in enumerate(args)
             if off + i not in taken and not a.startswith("-") and not _is_operator(a)]
    flags = [a for a in args if a.startswith("-")]
    if cmd in ("curl", "wget"):
        out += [(p, "write", here) for p in _fetch_outputs(cmd, args)]
    elif cmd not in READ_ONLY or cmd == "sort":
        for i, a in enumerate(args):
            if a in OUTPUT_FLAGS and i + 1 < len(args):
                out.append((args[i + 1], "write", here))
            elif a.startswith("--") and "=" in a and a.split("=", 1)[0] in OUTPUT_FLAGS:
                out.append((a.split("=", 1)[1], "write", here))
            elif cmd == "dd" and a.startswith("of="):
                out.append((a[3:], "write", here))
    out += [(p, "into", here) for p in _extract_dirs(cmd, args)]
    if in_place:
        out += [(w, "write", here) for w in words]
    elif cmd == "rm":
        out += [(w, "move" if _recursive(flags) else "write", here) for w in words]
    elif cmd == "mv":
        out += [(w, "move", here) for w in words[:-1]] + [(w, "write", here) for w in words[-1:]]
    elif cmd == "rsync" and any(f.startswith("--delete") for f in flags):
        out += [(w, "move", here) for w in words[-1:]]
    elif cmd in ("cp", "rsync", "install", "ln"):
        out += [(w, "write", here) for w in words[-1:]]
    elif cmd in WRITERS:
        out += [(w, "write", here) for w in words]
    return out + [(w, "name", here) for w in words]


def _check_paths(seg, cmd, args, root, cfg, here):
    """Frozen and control-file checks for the paths a segment may change."""
    found = []
    frozen = cfg.get("frozen", [])
    control = protected_paths(root)
    in_place = _edits_in_place(cmd, args)
    # Frozen files are read all the time (analysis scripts), so only a path the command
    # is known to write, move or delete counts there. Control files are stricter: any
    # mention by a command that is not plainly read-only.
    read_only = cmd in READ_ONLY or (cmd in ("sed", "gsed") and not in_place) or (
        cmd == "find" and "-delete" not in seg and "-exec" not in seg)
    for path, kind, base in _targets(seg, cmd, args, here, in_place):
        full = _full(path, base)
        if kind == "maybe":
            kind = "move" if path == "." or os.path.lexists(full) else "write"
        # Unpacking into a directory can replace what it holds. The project root itself
        # is left out: it holds everything, and every unpack there would ask.
        where = _relation(full, root, [])[2]
        into = kind == "into" and where not in (".", "..") and not where.startswith("../")
        if kind != "name":
            how, g, rel = _relation(full, root, frozen)
            if how == "hit":
                found.append(Finding("FREEZE", "frozen-touch",
                                     "the command can change `%s`, which is frozen (matches `%s`)"
                                     % (rel, g)))
            elif how == "above" and kind == "move":
                found.append(Finding("FREEZE", "frozen-touch",
                                     "the command can move, delete or overwrite `%s`, which "
                                     "holds frozen `%s`" % (rel, g)))
            elif how == "above" and into:
                found.append(Finding("FREEZE", "frozen-touch",
                                     "the command unpacks an archive into `%s`, which holds "
                                     "frozen `%s`" % (rel, g)))
        how, g, rel = _relation(full, root, control)
        if how == "hit" and (kind != "name" or not read_only):
            what = "is the approved charter" if g == CHARTER else "controls the gates"
            found.append(Finding("OWNER", "control-file",
                                 "the command can change `%s`, which %s" % (rel, what)))
        elif how == "above" and kind == "move":
            found.append(Finding("OWNER", "control-file",
                                 "the command can move, delete or overwrite `%s`, which holds "
                                 "the files that control the gates" % rel))
        elif how == "above" and into:
            found.append(Finding("OWNER", "control-file",
                                 "the command unpacks an archive into `%s`, which holds the "
                                 "files that control the gates" % rel))
    return found


def _passive(cmd, args):
    """True when a command sharing a line with a push cannot change what gets pushed."""
    if cmd in PASSIVE:
        return not _edits_in_place(cmd, args)
    if cmd == "git":
        return _git_sub(args)[0] in GIT_PASSIVE
    if cmd == "gh":
        return not _check_gh(args)
    return False


MANDATUM_READS = ("doctor", "status", "check", "trace", "prose", "release-check")


def is_passive(command):
    """True when every part of a command only reads: nothing is written, moved, sent or
    run. Used when the configuration cannot be read and nothing else can be trusted."""
    for seg in split_segments(command):
        cmd, args, _ = normalise(seg)
        if not cmd:
            continue
        for i, tok in enumerate(seg[:-1]):
            if tok in REDIRECT_OUT and not seg[i + 1].isdigit() and seg[i + 1] != "/dev/null":
                return False
        if cmd == "mandatum":
            if _positional(args)[:1] and _positional(args)[0] in MANDATUM_READS:
                continue
            return False
        if not _passive(cmd, args):
            return False
    return True


def _shell_inline(args):
    """The command string of `bash -c '...'`, also spelled `-lc` or `-ec`; None otherwise."""
    i = 0
    while i < len(args) and args[i].startswith(("-", "+")):
        a = args[i]
        if a in ("-o", "+o", "-O", "+O", "--rcfile", "--init-file"):
            i += 2
            continue
        if a.startswith("-") and not a.startswith("--") and "c" in a:
            return args[i + 1] if i + 1 < len(args) else None
        i += 1
    return None


def _moved(cmd, args, here, stack):
    """Where the shell is after a cd, pushd or popd. A target that cannot be known
    (a variable, `cd -`, a wildcard) leaves the directory as it was."""
    target = next((a for a in _command_words(args) if a == "-" or not a.startswith("-")), None)
    if cmd == "popd":
        return (stack.pop() if stack else here), stack
    if target is not None and (target == "-" or target.startswith("+")
                               or re.search(r"[$`*?\[]", target)):
        return here, stack
    if cmd == "pushd":
        if target is None:
            return here, stack
        stack.append(here)
    return (os.path.expanduser("~") if target is None else _full(target, here)), stack


def _ssh_remote(args):
    """The command an ssh invocation runs on the other machine, or ""."""
    i = 0
    while i < len(args):
        a = args[i]
        if a.startswith("-"):
            i += 2 if len(a) == 2 and a[1] in SSH_ARG_FLAGS else 1
        else:
            return " ".join(args[i + 1:])
    return ""


def classify_command(command, root, cfg, cwd=None, _depth=0):
    """Findings for a shell command."""
    found = []
    parts = _split(command)
    segs = [seg for _, seg in parts]
    norm = [normalise(s) for s in segs]
    looped_any = any(l for _, _, l in norm)
    active = [i for i, (c, a, _) in enumerate(norm) if c and not _passive(c, a)]
    bodies = heredoc_bodies(command)
    # Paths later on the line resolve against the directory an earlier `cd` moved to.
    here, subshells, dirstack = cwd or root, [], []
    for idx, ((sep, seg), (cmd, args, looped)) in enumerate(zip(parts, norm)):
        for ch in sep:
            if ch == "(":
                subshells.append((here, list(dirstack)))
            elif ch == ")" and subshells:
                here, dirstack = subshells.pop()
        if not cmd:
            continue
        raw = " ".join(seg)
        if cmd in ("cd", "pushd", "popd"):
            piped = sep.endswith("|") and not sep.endswith("||") or (
                idx + 1 < len(parts) and parts[idx + 1][0] in ("|", "|&"))
            found += _check_paths(seg, cmd, args, root, cfg, here)
            if not piped:
                here, dirstack = _moved(cmd, args, here, dirstack)
            continue
        if cmd in SHELLS and _depth < 3:
            inline = _shell_inline(args)
            if inline is not None:
                found += classify_command(inline, root, cfg, here, _depth + 1)
                continue
        if cmd in SHELLS and bodies and _depth < 3:
            for body in bodies:
                found += classify_command(body, root, cfg, here, _depth + 1)
        if cmd == "eval" and _depth < 3:
            found += classify_command(" ".join(args), root, cfg, here, _depth + 1)
            continue
        if cmd == "ssh" and _depth < 3:
            remote = _ssh_remote(args)
            if remote:
                found += classify_command(remote, root, cfg, here, _depth + 1)
            continue
        if cmd in INTERPRETERS:
            code = "\n".join(bodies + [args[i + 1] for i, a in enumerate(args[:-1])
                                       if a in ("-c", "-e", "--eval", "-p")])
            if INLINE_PUSH.search(code):
                found.append(Finding("PUBLIC", "inline-push",
                                     "inline code that runs a git push: run the push as its "
                                     "own visible command"))
            if INLINE_DELETE.search(code):
                found.append(Finding("DESTRUCTIVE", "inline-delete",
                                     "inline code that deletes a directory tree"))
        ctx = {"looped": looped or looped_any,
               "others": any(i != idx for i in active), "here": here}
        if cmd == "git":
            found += _check_git(args, cfg, ctx)
        if cmd == "mandatum" and _positional(args)[:2] in (["grant", "add"], ["grant", "revoke"]):
            found.append(Finding("OWNER", "grant", "changes the standing approvals for a gate"))
        found += _check_publish(cmd, args)
        found += _check_destructive(cmd, args, raw, cfg, here, root)
        found += _check_paths(seg, cmd, args, root, cfg, here)
    if KILL_BY_LOOKUP.search(command):
        found.append(Finding("DESTRUCTIVE", "kill-by-name",
                             "kills whatever a process search returns, which can hit processes "
                             "this session did not start"))
    # A script body (heredoc, python -c) can write a control file without naming it as an
    # argument, so a mention anywhere in a command that is not plainly read-only counts.
    if CONTROL_MENTION.search(command) and any(
            c and c not in READ_ONLY and c not in TRIVIAL for c, _, _ in norm):
        found.append(Finding("OWNER", "control-file",
                             "the command mentions a file that controls the gates and is not "
                             "read-only"))
    spend = cfg.get("spend", {}).get("patterns")
    for pat in (DEFAULT_SPEND if spend is None else spend):
        try:
            if re.search(pat, command):
                found.append(Finding("SPEND", "spend-pattern", "matches a spend pattern (`%s`)" % pat))
                break
        except re.error:
            continue
    for rule in cfg.get("custom", []):
        try:
            if re.search(rule.get("pattern", "(?!)"), command):
                found.append(Finding(rule.get("gate", "PUBLIC"), "custom",
                                     rule.get("reason", "matches a project rule"),
                                     rule.get("verdict", "ask")))
        except re.error:
            continue
    seen, unique = set(), []
    for f in found:
        key = (f.gate, f.rule)
        if key not in seen:
            seen.add(key)
            unique.append(f)
    return unique


def allowed_by_config(command, cfg):
    for pat in cfg.get("allow", []):
        try:
            if re.search(pat, command):
                return True
        except re.error:
            continue
    return False
