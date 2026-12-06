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

WRAPPERS = {"sudo", "doas", "command", "env", "time", "nohup", "exec", "builtin", "do", "then",
            "else", "elif", "{", "!", "if", "nice", "caffeinate", "timeout", "gtimeout",
            "stdbuf", "arch", "ionice", "chrt", "taskset", "unbuffer", "flock"}
# Options of a wrapper that take a value, so the value is not read as the command. The
# first word after `timeout`, `chrt`, `taskset` and `flock` is theirs too (a duration, a
# priority, a CPU mask, a lock file).
WRAPPER_VALUED = {
    "sudo": {"-u", "-g", "-h", "-p", "-C", "-D", "-r", "-t", "-U", "-T", "--user", "--group",
             "--host", "--prompt", "--chdir", "--role", "--type", "--other-user"},
    "doas": {"-u", "-C"},
    "env": {"-u", "--unset", "-C", "--chdir", "-S", "--split-string"},
    "nice": {"-n", "--adjustment"},
    "timeout": {"-s", "--signal", "-k", "--kill-after"},
    "gtimeout": {"-s", "--signal", "-k", "--kill-after"},
    "stdbuf": {"-i", "-o", "-e"},
    "ionice": {"-c", "-n", "-p", "--class", "--classdata"},
    "flock": {"-w", "--wait", "--timeout", "-E", "--conflict-exit-code"},
    "caffeinate": {"-t", "-w"},
}
WRAPPER_FIRST_ARG = {"timeout", "gtimeout", "chrt", "taskset", "flock"}
# Tools that run another command after `--`: secret injectors and the like.
DASH_RUNNERS = {"op", "doppler", "dotenv", "dotenvx", "infisical", "aws-vault", "envchain",
                "with-contenv", "teller", "chamber", "sops"}
# `<tool> run|exec <command>`: environment managers that run a command in their environment.
ENV_RUNNERS = {("poetry", "run"), ("pipenv", "run"), ("hatch", "run"), ("pdm", "run"),
               ("rye", "run"), ("bundle", "exec"), ("conda", "run"), ("mamba", "run"),
               ("micromamba", "run"), ("pixi", "run"), ("direnv", "exec"), ("nix", "develop"),
               ("devbox", "run"), ("mise", "exec"), ("asdf", "exec")}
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
               "rev-list", "ls-files", "cat-file", "fetch"}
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
    r"\b(tofu|terragrunt)\s+(run-all\s+)?apply\b",
    r"\bsky\s+(launch|jobs\s+launch|serve\s+up)\b",
    r"\brunpodctl\s+create\b",
    r"\bvastai\s+create\s+instance\b",
    r"\breplicate\s+(run|deployments\s+create)\b",
    r"\baz\s+vm\s+create\b",
]
HEREDOC_OPEN = re.compile(r"<<-?\s*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\1")
SQL_DROP = re.compile(r"\b(drop\s+(table|database|schema|index|view)|truncate\s+table|"
                      r"delete\s+from|dropDatabase\s*\(|flush(all|db))\b", re.IGNORECASE)
# `host:path` as scp and rsync read it: a colon before any slash. A single letter before
# the colon is a Windows drive, and `scheme://` is a URL, so neither counts.
REMOTE_PATH = re.compile(r"^(?:[\w.-]+@)?[\w.-]{2,}:(?!//)")
REMOTE_URL = re.compile(r"^(?:rsync|scp|sftp|ssh)://", re.I)
URL = re.compile(r"https?://(\[[^\]\s]*\]|[^/\s:'\"]+)")
LOCAL_BARE = re.compile(r"^(localhost|127\.0\.0\.1|0\.0\.0\.0|\[::1\])(:\d+)?(/\S*)?$", re.I)
HOSTISH = re.compile(r"^[\w.\-\[\]:]+(/\S*)?$")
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


def _lock_off(seg, cmd, args):
    """True when a part of a command switches off the git push lock: it drops the variable
    Claude Code sets (`unset`, `env -i`, `env -u`, `export -n`, an empty assignment) or
    points git at another hooks directory. Judged on the words of the part, so a message
    that only mentions these does not count."""
    toks = list(seg)
    for t in toks:
        if t == "CLAUDECODE=" or (t.upper().startswith("GIT_CONFIG") and
                                  "hookspath" in t.casefold()):
            return True
        # Another git config file can set core.hooksPath where the gate does not look.
        if re.match(r"^(?:GIT_CONFIG_GLOBAL|GIT_CONFIG_SYSTEM|GIT_CONFIG|HOME|XDG_CONFIG_HOME)=",
                    t):
            return True
    for i, t in enumerate(toks):
        if os.path.basename(t) != "env" or not (i == 0 or toks[i - 1] in WRAPPERS or
                                                re.match(r"^[A-Za-z_]\w*=", toks[i - 1])):
            continue
        rest = toks[i + 1:]
        for j, a in enumerate(rest):
            if a in ("-i", "--ignore-environment", "-") or a in ("-uCLAUDECODE",
                                                                 "--unset=CLAUDECODE"):
                return True
            if a in ("-u", "--unset") and j + 1 < len(rest) and rest[j + 1] == "CLAUDECODE":
                return True
            if not a.startswith("-") and "=" not in a and (j == 0 or rest[j - 1] not in
                                                           ("-u", "--unset", "-C", "-S")):
                break
    if cmd == "unset" and "CLAUDECODE" in args:
        return True
    if cmd == "export" and "-n" in args and "CLAUDECODE" in args:
        return True
    if cmd in ("export", "declare", "typeset") and any(
            re.match(r"^(?:GIT_CONFIG_GLOBAL|GIT_CONFIG_SYSTEM|GIT_CONFIG|HOME|XDG_CONFIG_HOME)=",
                     a) for a in args):
        return True
    if cmd == "git":
        for i, a in enumerate(args[:-1]):
            if a == "-c" and args[i + 1].casefold().split("=")[0] == "core.hookspath":
                return True
        sub, rest = _git_sub(args)
        if sub == "config" and any(a.casefold().split("=")[0] == "core.hookspath" or
                                   re.match(r"^include(?:if\..*)?\.path$", a.casefold())
                                   for a in rest) and not any(
                f in rest for f in ("--get", "--get-all", "--get-regexp", "-l", "--list",
                                    "--unset", "--unset-all", "--show-origin")):
            return True
    return False

_HEREDOC_CACHE = {}


def _heredocs(command):
    """(start, end, body) for each heredoc: from `<<WORD` to the end of its terminator
    line. The terminator is the first later line that holds WORD alone, with at least one
    line of body before it. Linear in the length of the command: each line's text is
    indexed once, so many `<<` (shift operators in inline code) stay cheap."""
    hit = _HEREDOC_CACHE.get(command)
    if hit is not None:
        return hit
    starts, pos = [], 0
    for line in command.split("\n"):
        starts.append(pos)
        pos += len(line) + 1
    lines = command.split("\n")
    index = {}
    for n, line in enumerate(lines):
        key = line.strip(" \t")
        if key and re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", key):
            index.setdefault(key, []).append(n)
    import bisect
    out, after = [], 0
    for m in HEREDOC_OPEN.finditer(command):
        if m.start() < after:
            continue
        word = m.group(2)
        cands = index.get(word)
        if not cands:
            continue
        open_line = bisect.bisect_right(starts, m.start()) - 1
        k = bisect.bisect_left(cands, open_line + 2)
        if k == len(cands):
            continue
        term = cands[k]
        end = starts[term] + len(lines[term])
        out.append((m.start(), end, "\n".join(lines[open_line + 1:term])))
        after = end
    if len(_HEREDOC_CACHE) > 64:
        _HEREDOC_CACHE.clear()
    _HEREDOC_CACHE[command] = out
    return out


def heredoc_bodies(command):
    """The text between each heredoc's opening line and its terminator."""
    return [body for _, _, body in _heredocs(command)]


def heredoc_owners(command):
    """(owner, body) for each heredoc, where owner is the command that receives it
    (`python3` in `python3 - <<EOF`), or None when it cannot be read. The text before the
    `<<` is cut at the last separator; wrappers and assignments are skipped as for any
    command."""
    out = []
    for start, _, body in _heredocs(command):
        before = _without_heredocs(command[:start]).replace("\\\n", " ").replace("\n", " ; ")
        owner = None
        try:
            lex = shlex.shlex(before, posix=True, punctuation_chars=True)
            lex.whitespace_split = True
            lex.commenters = ""
            toks = list(lex)
            # The command that receives the heredoc starts after the last separator word.
            seps = [i for i, t in enumerate(toks) if t in ("{", "}", "!") or
                    (t and set(t) <= set(";&|()"))]
            tail = toks[seps[-1] + 1:] if seps else toks
            if tail:
                owner = normalise(tail)[0] or None
        except (ValueError, IndexError):
            owner = None
        out.append((owner, body))
    return out


_OPEN_CALL = re.compile(r"\bopen\s*\(")
_READ_MODES = {"r", "rb", "rt", "br", "tr"}
_STRING = re.compile(r"'(?:\\.|[^'\\\n])*'|\"(?:\\.|[^\"\\\n])*\"")
# Every word in inline code that only reads must be one of these, or a variable the code
# assigns at the start of a statement. Anything else (os, Path, mode=, file=, write,
# appendFileSync, a module import) means the code is not known to only read.
_READ_WORDS = {
    "import", "json", "print", "open", "load", "loads", "read", "readlines", "get", "len",
    "sorted", "list", "dict", "str", "int", "float", "keys", "items", "values", "encoding",
    "for", "in", "if", "else", "and", "or", "not", "is", "None", "True", "False",
    "console", "log", "require", "readFileSync", "JSON", "parse", "stringify",
}


def code_only_reads(code):
    """True only when inline code (a `python -c` string, a script fed by heredoc) is made
    of plain reads: every word is a known read (`open`, `json.load`, `.read()`, `print`,
    `readFileSync`, ...) or a variable it assigns, and every open() takes at most a literal
    read mode and an encoding. This is an allowlist: anything it does not know asks."""
    if re.search(r"[`<>|&@\\$]", _STRING.sub("S", code)):
        return False
    for m in _OPEN_CALL.finditer(code):
        depth, i, args = 1, m.end(), []
        start = i
        while i < len(code) and depth:
            ch = code[i]
            if ch in "([{":
                depth += 1
            elif ch in ")]}":
                depth -= 1
            elif ch == "," and depth == 1:
                args.append(code[start:i])
                start = i + 1
            i += 1
        if depth:
            return False
        args.append(code[start:i - 1])
        for n, a in enumerate(a.strip() for a in args[1:] if a.strip()):
            lit = a[1:-1] if len(a) >= 2 and a[0] == a[-1] and a[0] in "'\"" else None
            if n == 0 and lit in _READ_MODES:
                continue
            if re.match(r"^encoding\s*=\s*(['\"])[\w-]+\1$", a):
                continue
            return False
    bare = _STRING.sub(" S ", code)
    # An import can rebind a name the code assigned (`os=0;import os`): only `import json`.
    if re.search(r"\bfrom\b|\b__\w+__\b", bare) or any(
            m.strip() != "json" for m in re.findall(r"\bimport\s+([^;\n]+)", bare)):
        return False
    assigned = set(re.findall(r"(?:^|[;\n])\s*([A-Za-z_]\w*)\s*=(?!=)", bare))
    assigned |= set(re.findall(r"\bfor\s+([A-Za-z_]\w*)\s+in\b", bare))
    for word in re.findall(r"[A-Za-z_]\w*", bare):
        if word != "S" and word not in _READ_WORDS and word not in assigned:
            return False
    return True


def _without_heredocs(command):
    """The command with each heredoc's `<<WORD` and its body lines removed. The rest of
    the opening line stays: in `cat <<EOF | sh` the `| sh` is part of the command."""
    out, last = [], 0
    for start, end, _ in _heredocs(command):
        m = HEREDOC_OPEN.match(command, start)
        opener_end = m.end() if m else start
        line_end = command.find("\n", opener_end)
        if line_end < 0 or line_end > end:
            line_end = end
        out.append(command[last:start])
        out.append(command[opener_end:line_end])
        last = end
    out.append(command[last:])
    return "".join(out)


_TOKEN_CACHE = {}
MAX_COMMAND = 200_000   # characters; a longer command is put to the owner unread


def _tokens(command):
    hit = _TOKEN_CACHE.get(command)
    if hit is None:
        hit = _tokenise(command)
        if len(_TOKEN_CACHE) > 64:
            _TOKEN_CACHE.clear()
        _TOKEN_CACHE[command] = hit
    return list(hit)


def _tokenise(command):
    command = _without_heredocs(command)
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


def _strip_wrapper(out):
    """Remove one wrapper word with its own options. Returns False when out[0] is not one."""
    w = out[0]
    if w not in WRAPPERS:
        return False
    out.pop(0)
    valued = WRAPPER_VALUED.get(w, set())
    while out and out[0].startswith("-") and out[0] != "--":
        flag = out.pop(0)
        if w == "env" and flag in ("-S", "--split-string") and out:
            try:
                out[:1] = shlex.split(out[0])
            except ValueError:
                out.pop(0)
            continue
        if flag in valued and out:
            out.pop(0)
        elif w == "nice" and re.match(r"^-\d+$", flag):
            continue
    if out and out[0] == "--":
        out.pop(0)
    if w in WRAPPER_FIRST_ARG and out:
        out.pop(0)
    if w == "env":
        while out and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", out[0]):
            out.pop(0)
    return True


def normalise(seg):
    """Strip env assignments, wrappers and package runners. Returns (cmd, args, looped)."""
    out = [t for t in seg]
    looped = False
    while out:
        t = out[0]
        if re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", t):
            out.pop(0)
        elif t in WRAPPERS:
            _strip_wrapper(out)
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
        elif os.path.basename(t) in DASH_RUNNERS and "--" in out[1:]:
            out = out[out.index("--", 1) + 1:]
        elif len(out) > 1 and (os.path.basename(t), out[1]) in ENV_RUNNERS:
            out = out[2:]
            while out and out[0].startswith("-") and out[0] != "--":
                out.pop(0)
            if out and out[0] == "--":
                out.pop(0)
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
    name = _strip_version(out[0])
    if name in ("mandatum_lib.cli", "mandatum_lib"):
        name = "mandatum"
    return name, out[1:], looped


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


def short_flags(flags):
    """Flags with bundled short ones expanded: `-fu` gives `-fu`, `-f` and `-u`."""
    out = list(flags)
    for f in flags:
        if re.match(r"^-[A-Za-z]{2,}$", f):
            out += ["-" + c for c in f[1:]]
    return out


# `git push` options that take a value in the next word: the value is not the remote.
PUSH_VALUED = {"-o", "--push-option", "--repo", "--receive-pack", "--exec"}


def push_positional(rest):
    """The remote and refspecs of a `git push`, skipping the values of options that take
    one (`-o ci.skip`). `--repo=x` or `--repo x` names the remote."""
    out, repo, i = [], None, 0
    while i < len(rest):
        a = rest[i]
        if a in PUSH_VALUED:
            if a == "--repo" and i + 1 < len(rest):
                repo = rest[i + 1]
            i += 2
            continue
        if a.startswith("--repo="):
            repo = a.split("=", 1)[1]
        elif not a.startswith("-") and not _is_operator(a):
            out.append(a)
        i += 1
    if repo is not None:
        out.insert(0, repo)
    return out


def _check_git(args, cfg, ctx):
    sub, rest = _git_sub(args)
    found = []
    if sub == "push":
        flags = short_flags([a for a in rest if a.startswith("-")])
        pos = push_positional(rest)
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
        if "--no-verify" in flags:
            found.append(Finding("OWNER", "push-no-verify",
                                 "`--no-verify` skips the git push lock that checks every push "
                                 "against the gate"))
        if "--delete" in flags or "-d" in flags or any(r.startswith(":") for r in refspecs):
            found.append(Finding("DESTRUCTIVE", "remote-ref-delete", "deletes a ref on the remote"))
        reason = "pushes commits to a remote"
        if not any(f.verdict == "deny" for f in found) and not bulk and len(pos) >= 2:
            forced = any(f.rule == "force-push" for f in found)
            detail = push_detail(_git_base(args, ctx.get("here") or "."), pos[0], refspecs, forced)
            if detail:
                reason += ". " + detail
        found.append(Finding("PUBLIC", "git-push", reason))
    elif sub in ("lfs", "subtree") and _positional(rest)[:1] == ["push"]:
        found.append(Finding("PUBLIC", "git-%s-push" % sub, "pushes to a remote"))
    elif sub == "annex" and _positional(rest)[:1] in (["copy"], ["move"], ["sync"]) and (
            "--to" in rest or any(a.startswith("--to=") for a in rest) or
            _positional(rest)[:1] == ["sync"]):
        found.append(Finding("PUBLIC", "git-annex-send", "sends annexed content to a remote"))
    elif sub == "send-email":
        found.append(Finding("CONTACT", "git-send-email", "sends e-mail"))
    elif sub == "reset" and "--hard" in rest:
        found.append(Finding("DESTRUCTIVE", "git-reset-hard", "discards uncommitted work"))
    elif sub == "clean" and any(a.startswith("-") and "f" in a for a in rest):
        found.append(Finding("DESTRUCTIVE", "git-clean", "deletes untracked files"))
    elif sub == "checkout" and ("--" in rest or "." in rest or _checkout_names_paths(
            rest, _git_base(args, ctx.get("here") or "."))):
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
    elif sub == "branch" and _branch_flags(rest):
        found.append(Finding("DESTRUCTIVE", "git-branch-delete", _branch_flags(rest)))
    elif sub == "tag" and any(a in ("-d", "--delete") or re.match(r"^-[a-zA-Z]*d", a) and
                              not a.startswith("--") for a in rest):
        found.append(Finding("DESTRUCTIVE", "git-tag-delete", "deletes a tag"))
    elif sub == "tag" and any(a in ("-f", "--force") or re.match(r"^-[a-zA-Z]*f", a) and
                              not a.startswith("--") for a in rest):
        found.append(Finding("DESTRUCTIVE", "git-tag-force", "moves an existing tag"))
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
    "run": {"cancel", "rerun", "delete"},
    "label": {"create", "edit", "delete", "clone"},
    "cache": {"delete"},
    "ssh-key": {"add", "delete"},
    "gpg-key": {"add", "delete"},
    "project": {"create", "edit", "delete", "close", "copy", "item-add", "item-create",
                "item-delete", "item-edit", "item-archive", "link", "unlink"},
}
GH_WRITE["issue"] |= {"transfer", "pin", "unpin", "lock", "unlock", "develop"}
GH_WRITE["pr"] |= {"lock", "unlock"}
GH_WRITE["release"] |= {"delete-asset"}


def _short_letters(args):
    return set("".join(a[1:] for a in args if a.startswith("-") and not a.startswith("--")))


def _branch_flags(rest):
    """Why a `git branch` call loses work, or "": a forced delete, or a forced rename or
    copy over a branch that may exist."""
    letters, longs = _short_letters(rest), set(a for a in rest if a.startswith("--"))
    force = "f" in letters or "--force" in longs
    if "D" in letters or (("d" in letters or "--delete" in longs) and force):
        return "force-deletes a branch"
    if "M" in letters or "C" in letters or (
            ("m" in letters or "--move" in longs or "c" in letters or "--copy" in longs) and force):
        return "renames or copies over a branch, replacing it if it exists"
    return ""


def _checkout_names_paths(rest, base):
    """True when `git checkout` is given names that are files on disk and not refs: it
    then overwrites their uncommitted changes, with or without `--`."""
    if any(a in ("-b", "-B", "--orphan", "--detach", "-t", "--track") for a in rest):
        return False
    words = [a for a in _command_words(rest) if not a.startswith("-")]
    for i, w in enumerate(words):
        if not os.path.lexists(_full(w, base)):
            continue
        if i == 0 and _git_out(base, "rev-parse", "--verify", "-q", w + "^{commit}"):
            continue  # a branch or commit that is also a file name: git takes the ref
        return True
    return False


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
    if pos[:2] == ["repo", "deploy-key"] and pos[2:3] in (["add"], ["delete"]):
        return [Finding("DESTRUCTIVE" if pos[2] == "delete" else "PUBLIC", "gh-repo-deploy-key",
                        "changes something on GitHub (`gh repo deploy-key %s`)" % pos[2])]
    if len(pos) >= 2 and pos[1] in GH_WRITE.get(pos[0], ()):
        gate = "DESTRUCTIVE" if pos[1].startswith("delete") or pos[1] == "item-delete" \
            else "PUBLIC"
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
    if not hosts:
        # A URL written without a scheme: `curl -d x localhost:3000/api`.
        cands = [w for w in _positional(args) if HOSTISH.match(w) and (
            "." in w.split("/")[0] or ":" in w.split("/")[0] or
            w.split("/")[0].lower() == "localhost")]
        if cands and all(LOCAL_BARE.match(w) for w in cands):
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


CLOUD_DELETE = re.compile(r"^(delete|terminate|destroy|remove|deregister|purge|reset|"
                          r"disable-|detach-|revoke|cancel|rm$|rb$|undelete)")
CLOUD_WRITE = re.compile(r"^(put|create|update|deploy|publish|upload|import|invoke|start|run-|"
                         r"modify|attach|associate|register|tag-|untag|enable|copy|restore|"
                         r"set-|add-|replace|reboot|stop|send|batch-write|execute|apply|push|"
                         r"release|rollback|scale|restart|swap|submit|sync|mv$|cp$|set$|add$|"
                         r"patch$|resize|promote|failover)")
CLOUD_SAFE_GROUPS = {"configure", "config", "login", "logout", "auth", "account", "sts",
                     "help", "version", "init", "components", "info", "feedback", "survey",
                     "interactive", "find", "extension", "upgrade", "bicep"}
SEND_OPS = {("ses", "send-email"), ("ses", "send-raw-email"), ("ses", "send-templated-email"),
            ("sesv2", "send-email"), ("sesv2", "send-bulk-email"), ("sns", "publish"),
            ("pinpoint", "send-messages")}


def _check_cloud(cmd, pos):
    """aws, gcloud, az, gsutil: judged by the operation's verb, so that any service is
    covered. Reads (describe, list, get, show, ls) pass."""
    if not pos or pos[0] in CLOUD_SAFE_GROUPS:
        return []
    if cmd == "aws":
        if len(pos) < 2:
            return []
        if (pos[0], pos[1]) in SEND_OPS:
            return [Finding("CONTACT", "aws-%s-%s" % (pos[0], pos[1]),
                            "sends e-mail or notifications to people")]
        if pos[0] == "s3":
            return []   # handled with its own rules
        verbs = [pos[1]]
    elif cmd == "gsutil":
        if pos[0] in ("rm", "rb") or pos[0] == "rsync" and any(p == "-d" for p in pos):
            return [Finding("DESTRUCTIVE", "gsutil-%s" % pos[0], "deletes objects in a bucket")]
        if pos[0] in ("cp", "mv", "rsync") and pos[-1].startswith("gs://"):
            return [Finding("PUBLIC", "gsutil-%s" % pos[0], "uploads to Cloud Storage")]
        return []
    else:   # gcloud and az name the verb after one or more group words
        verbs = [p for p in pos[:5] if not p.startswith("gs://")]
        if cmd == "gcloud" and pos[:2] in (["storage", "cp"], ["storage", "mv"],
                                           ["storage", "rsync"]):
            return [] if not pos[-1].startswith("gs://") else [
                Finding("PUBLIC", "gcloud-storage", "uploads to Cloud Storage")]
    for v in verbs:
        if CLOUD_DELETE.match(v):
            return [Finding("DESTRUCTIVE", "%s-%s" % (cmd, v),
                            "deletes or stops cloud resources (`%s ... %s`)" % (cmd, v))]
    for v in verbs:
        if CLOUD_WRITE.match(v):
            return [Finding("PUBLIC", "%s-%s" % (cmd, v),
                            "creates or changes cloud resources (`%s ... %s`)" % (cmd, v))]
    return []


PKG_OPTS_VALUED = {"-w", "--workspace", "--filter", "-F", "-C", "--dir", "--prefix", "--cwd",
                   "--context", "-H", "--host", "-c", "--config", "-l", "--log-level",
                   "-n", "--namespace", "--kubeconfig", "--cluster", "--user", "-s", "--server",
                   "--kube-context", "--registry", "--otp", "--tag", "--access"}


def _subcommand(args):
    """The first positional word, skipping global options and the values they take."""
    i = 0
    while i < len(args):
        a = args[i]
        if a.startswith("-"):
            i += 2 if a in PKG_OPTS_VALUED else 1
        elif _is_operator(a):
            return ""
        else:
            return a
    return ""


def _check_publish(cmd, args):
    pos = _positional(args)
    first = _subcommand(args) if cmd in ("npm", "pnpm", "yarn", "bun", "docker", "podman",
                                         "kubectl", "helm", "oc") else (pos[0] if pos else "")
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
    elif cmd in ("docker", "podman", "buildah", "nerdctl") and (
            first == "push" or "--push" in args or pos[:2] in (["image", "push"],
                                                                ["compose", "push"],
                                                                ["manifest", "push"])):
        hit = "pushes an image"
    elif cmd == "docker-compose" and first == "push":
        hit = "pushes an image"
    elif cmd == "changeset" and first == "publish" or cmd == "lerna" and first == "publish":
        hit = "publishes packages"
    elif cmd in ("semantic-release", "np", "release-it", "goreleaser") and \
            "--dry-run" not in args and "--snapshot" not in args:
        hit = "makes and publishes a release"
    elif cmd in ("mvn", "mvnw") and "deploy" in pos:
        hit = "publishes artifacts"
    elif cmd in ("gradle", "gradlew") and any(p == "publish" or p.startswith("publish")
                                             and p.endswith(("Repository", "Publication"))
                                             or p in ("uploadArchives", "publishPlugins")
                                             for p in pos):
        hit = "publishes artifacts"
    elif cmd == "dotnet" and pos[:2] == ["nuget", "push"]:
        hit = "publishes a package"
    elif cmd in ("dart", "flutter") and pos[:2] == ["pub", "publish"]:
        hit = "publishes a package"
    elif cmd in ("vsce", "ovsx") and first == "publish":
        hit = "publishes an extension"
    elif cmd == "pod" and pos[:2] == ["trunk", "push"]:
        hit = "publishes a pod"
    elif cmd == "mix" and first == "hex.publish" or cmd == "hex" and first == "publish":
        hit = "publishes a package"
    elif cmd in ("huggingface-cli", "hf") and first in ("upload", "upload-large-folder") or \
            cmd in ("huggingface-cli", "hf") and pos[:2] in (["repo", "create"],):
        hit = "uploads to the Hugging Face Hub"
    elif cmd == "kaggle" and (pos[:2] in (["competitions", "submit"], ["c", "submit"],
                                          ["datasets", "create"], ["datasets", "version"],
                                          ["d", "create"], ["d", "version"], ["kernels", "push"],
                                          ["k", "push"], ["models", "create"])
                              or pos[:3] in (["models", "instances", "create"],
                                             ["models", "instances", "versions"])):
        hit = "uploads to Kaggle"
    elif cmd == "dvc" and first == "push":
        hit = "uploads data to a remote"
    elif cmd == "wandb" and first in ("sync", "artifact") and (first == "sync" or "put" in pos):
        hit = "uploads runs or artifacts to Weights & Biases"
    elif cmd in ("cdk", "sam", "serverless", "sls") and first in ("deploy",):
        hit = "deploys a cloud stack"
    elif cmd in ("cdk", "sam", "serverless", "sls") and first in ("destroy", "delete", "remove"):
        return [Finding("DESTRUCTIVE", "%s-%s" % (cmd, first), "destroys a cloud stack")]
    elif cmd in ("tofu", "terragrunt") and "destroy" in pos[:2]:
        return [Finding("DESTRUCTIVE", "%s-destroy" % cmd, "destroys infrastructure")]
    elif cmd == "pulumi" and first == "destroy":
        return [Finding("DESTRUCTIVE", "pulumi-destroy", "destroys infrastructure")]
    elif cmd == "railway" and first in ("up", "deploy", "redeploy"):
        hit = "deploys to Railway"
    elif cmd == "heroku" and (first.startswith(("container:push", "container:release",
                                                "releases:rollback")) or first == "deploy"):
        hit = "deploys to Heroku"
    elif cmd == "heroku" and first.startswith(("apps:destroy", "pg:reset", "addons:destroy")):
        return [Finding("DESTRUCTIVE", "heroku-destroy", "destroys a Heroku app or its data")]
    elif cmd == "surge" and "teardown" not in pos:
        hit = "publishes a site"
    elif cmd in ("aws", "gcloud", "az", "gsutil") and _check_cloud(cmd, pos):
        return _check_cloud(cmd, pos)
    elif cmd == "wrangler" and any(p in ("deploy", "publish") for p in pos[:3]):
        hit = "deploys to Cloudflare"
    elif cmd == "vercel" and (not pos or first in ("deploy", "promote", "alias", "redeploy",
                                                    "rollback") or "--prod" in args):
        hit = "deploys to Vercel"
    elif cmd in ("netlify", "firebase", "fly", "flyctl") and any(
            "deploy" in p.split(":") for p in pos[:2]):
        hit = "deploys a site or service"
    elif cmd == "vercel" and first in ("rm", "remove", "env") and (first != "env" or pos[1:2]
                                                                   in (["rm"], ["remove"])):
        return [Finding("DESTRUCTIVE", "vercel-%s" % first, "removes a Vercel deployment or setting")]
    elif cmd == "gcloud" and "deploy" in pos:
        hit = "deploys to Google Cloud"
    elif cmd == "aws" and pos[:1] == ["s3"] and len(pos) > 1 and pos[1] in ("cp", "sync", "mv") \
            and pos[-1].startswith("s3://"):
        hit = "uploads to S3"
    elif cmd in ("kubectl", "oc") and first in ("apply", "delete", "rollout", "scale", "replace",
                                                 "create", "patch", "edit", "set", "drain",
                                                 "cordon", "label", "annotate", "expose",
                                                 "autoscale", "run", "taint"):
        hit = "changes a cluster"
    elif cmd == "helm" and first in ("install", "upgrade", "uninstall", "rollback", "delete",
                                     "push"):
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


_TEMP_VARS = set()   # variables the command being classified set from mktemp


def _safe_delete_target(path, names, here, root):
    """A tree that `rm -r` may remove without asking: a dependency or cache directory by
    name, anything under the system temp directory that is not the project itself, or a
    variable the same command set from `mktemp` (`d=$(mktemp -d); ...; rm -r "$d"`)."""
    m = re.match(r"^\$\{?([A-Za-z_][A-Za-z0-9_]*)\}?/?$", path)
    if m and m.group(1) in _TEMP_VARS:
        return True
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
AMENDMENTS = ".mandatum/sheets/amendments.json"


PLUGIN_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SETTINGS_NAMES = ("settings.json", "settings.local.json")


def hook_control(full, root):
    """Why a path controls whether this hook runs at all, or None: Claude Code's settings
    files (they can switch hooks off), the installed plugins, and this plugin's own files."""
    home = os.path.join(os.path.expanduser("~"), ".claude")
    cands = {os.path.normpath(full)}
    try:
        cands.add(os.path.realpath(full))
    except (OSError, ValueError):
        pass
    for f in cands:
        low = f.casefold()
        if re.search(r"/\.git/hooks(/pre-push)?/?$", low) or "mandatum-push-ticket" in low or \
                low.endswith("/.git/config") or low in (
                    os.path.join(os.path.expanduser("~"), ".gitconfig").casefold(),
                    os.path.join(os.path.expanduser("~"), ".config", "git", "config").casefold()):
            return "is part of the git push lock, which refuses pushes the gate did not see"
        for base in (os.path.join(root, ".claude"), home):
            if any(low == os.path.join(base, n).casefold() for n in SETTINGS_NAMES) or \
                    low == base.casefold().rstrip("/"):
                return "is a Claude Code settings file, which can switch hooks off"
        for top in (PLUGIN_ROOT, os.path.join(home, "plugins")):
            t = top.casefold().rstrip("/")
            if low == t or low.startswith(t + "/") or t.startswith(low.rstrip("/") + "/"):
                return "holds the installed plugins, Mandatum included"
    return None


def charter_approved(root):
    try:
        with open(os.path.join(root, CHARTER), encoding="utf-8") as fh:
            return re.search(r"^Status:\s*approved", fh.read(4000), re.M | re.I) is not None
    except OSError:
        return False


def protected_paths(root):
    """Control files that only the owner changes, relative to the project root."""
    return list(CONTROL_FILES) + ([CHARTER, AMENDMENTS] if charter_approved(root) else [])


def classify_write(path, root, cfg, cwd=None):
    """Findings for a file write (Write, Edit, NotebookEdit)."""
    rel = _rel(path, cwd or root, root)
    low = rel.casefold()
    found = []
    g = _matches_any(rel, cfg.get("frozen", []))
    if not g:
        try:
            real = os.path.relpath(os.path.realpath(_full(path, cwd or root)),
                                   os.path.realpath(root))
        except (OSError, ValueError):
            real = rel
        if real != rel:
            g = _matches_any(real, cfg.get("frozen", []))
            low = real.casefold() if g or real.casefold() in (
                n.casefold() for n in CONTROL_FILES + (CHARTER,)) else low
            rel = real if g else rel
    if g:
        found.append(Finding("FREEZE", "frozen-write",
                             "`%s` is frozen (matches `%s`). Changing a frozen artifact starts "
                             "a new study or version" % (rel, g)))
    for name in CONTROL_FILES:
        if low == name.casefold() and os.path.exists(os.path.join(root, name)):
            found.append(Finding("OWNER", "control-file",
                                 "`%s` controls the gates themselves" % name))
    why = hook_control(_full(path, cwd or root), root)
    if why:
        found.append(Finding("OWNER", "hook-control", "`%s` %s" % (path, why)))
    if low == AMENDMENTS.casefold() and charter_approved(root):
        found.append(Finding("OWNER", "control-file",
                             "`%s` holds the charter amendments waiting for the owner; "
                             "`mandatum amend` adds a proposal" % AMENDMENTS))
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
                out.append((seg[i], "append" if seg[i - 1] in (">>", "&>>") else "clobber",
                            here))
        if seg[i] in REDIRECTS + ("<", "<<<") and seg[i - 1].isdigit():
            taken.add(i - 1)  # a file-descriptor number, not a path
    if cmd == "git":
        base = _git_base(args, here)
        sub, rest = _git_sub(args)
        if sub in ("apply", "am") and not any(a in ("--check", "--stat", "--numstat",
                                                     "--summary", "--abort", "--show-current-patch")
                                               for a in rest):
            out += _patched(_command_words(rest), seg, base)
        return out + [(p, kind, base) for p, kind in _git_targets(args)]
    fmt = _formatted(cmd, args)
    if fmt is not None:
        out += [(p, "format", here) for p in fmt]
    if cmd == "patch":
        words_p = [a for a in _command_words(args) if not a.startswith("-")]
        named = [args[i + 1] for i, a in enumerate(args[:-1]) if a in ("-i", "--input")]
        if words_p and not named:
            out += [(words_p[0], "write", here)]
        else:
            out += _patched(named, seg, here)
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
        return out  # the other words are read, not written
    elif cmd in WRITERS:
        out += [(w, "write", here) for w in words]
    return out + [(w, "name", here) for w in words]


FORMATTERS = {
    # command: (flags that make it write, flags that keep it read-only, writes by default)
    "prettier": ({"--write", "-w"}, set(), False),
    "black": (set(), {"--check", "--diff"}, True),
    "isort": (set(), {"--check", "--check-only", "-c", "--diff"}, True),
    "autopep8": ({"-i", "--in-place"}, set(), False),
    "autoflake": ({"-i", "--in-place"}, set(), False),
    "yapf": ({"-i", "--in-place"}, set(), False),
    "gofmt": ({"-w"}, set(), False),
    "goimports": ({"-w"}, set(), False),
    "clang-format": ({"-i"}, set(), False),
    "rustfmt": (set(), {"--check"}, True),
    "eslint": ({"--fix"}, set(), False),
    "stylelint": ({"--fix"}, set(), False),
    "markdownlint": ({"--fix"}, set(), False),
    "markdownlint-cli2": ({"--fix"}, set(), False),
    "dprint": (set(), {"check"}, False),
    "shfmt": ({"-w", "--write"}, set(), False),
}


def _formatted(cmd, args):
    """The paths a code formatter or fixer rewrites, or None when it rewrites nothing.
    "." stands for everything under the working directory."""
    words = [a for a in _command_words(args) if not a.startswith("-")]
    flags = set(a.split("=", 1)[0] for a in args if a.startswith("-"))
    if cmd == "ruff":
        if words[:1] == ["format"] and not flags & {"--check", "--diff"}:
            return words[1:] or ["."]
        if words[:1] == ["check"] and flags & {"--fix", "--unsafe-fixes"}:
            return words[1:] or ["."]
        return None
    if cmd == "cargo" and words[:1] in (["fmt"], ["fix"], ["clippy"]) and (
            words[0] != "clippy" or "--fix" in flags) and "--check" not in flags:
        return ["."]
    if cmd == "biome" and words[:1] in (["format"], ["check"], ["lint"]) and (
            flags & {"--write", "--apply", "--fix"}):
        return words[1:] or ["."]
    if cmd == "dprint":
        return ["."] if words[:1] == ["fmt"] else None
    spec = FORMATTERS.get(cmd)
    if not spec:
        return None
    writes, reads, default = spec
    if flags & reads or not (default or flags & writes or set(words) & writes):
        return None
    return [w for w in words if w not in writes] or ["."]


def _diff_paths(text):
    out = []
    for line in text.split("\n"):
        if line.startswith(("+++ ", "--- ")):
            p = line[4:].split("\t")[0].strip()
            if p == "/dev/null" or not p:
                continue
            if p[:2] in ("a/", "b/"):
                p = p[2:]
            if p not in out:
                out.append(p)
    return out


def _patched(names, seg, base):
    """The files a patch would change, read from the patch files named or redirected in.
    An unreadable patch counts as touching the whole tree."""
    files = list(names)
    for i in range(1, len(seg)):
        if seg[i - 1] == "<":
            files.append(seg[i])
    if not files:
        return [(".", "format", base)]
    out = []
    for f in files:
        try:
            with open(_full(f, base), encoding="utf-8", errors="replace") as fh:
                text = fh.read(2_000_000)
        except OSError:
            return [(".", "format", base)]
        out += [(p, "write", base) for p in _diff_paths(text)]
    return out


RECORDS = (".mandatum/STATUS.md", ".mandatum/DECISIONS.md", ".mandatum/HANDOFFS.md",
           ".mandatum/INCIDENTS.md", ".mandatum/CLAIMS.md", ".mandatum/CHARTER.md",
           ".mandatum/journal", ".mandatum/phases", ".mandatum/sheets")
# Logs that are only ever appended to: overwriting one loses history. The others are
# rewritten as a matter of course (the status file, a journal entry being filled in), so
# only deleting or moving them asks.
APPEND_ONLY = (".mandatum/DECISIONS.md", ".mandatum/HANDOFFS.md", ".mandatum/INCIDENTS.md")
RECORD_WRITERS = {"rm", "mv", "truncate", "shred", "unlink", "cp", "install", "ln", "dd", "rsync"}


def _relation_any(full, root, entries):
    """_relation, also tried on the paths with symbolic links resolved, so a link or a
    second spelling of the same directory (/tmp and /private/tmp) reaches the same entry."""
    first = _relation(full, root, entries)
    if first[0] or not entries:
        return first
    try:
        rfull, rroot = os.path.realpath(full), os.path.realpath(root)
    except (OSError, ValueError):
        return first
    if (rfull, rroot) == (full, root):
        return first
    second = _relation(rfull, rroot, entries)
    return second if second[0] else first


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
        # A formatter run on a directory rewrites what it holds, frozen files included.
        fkind = "move" if kind == "format" else kind
        ckind = "write" if kind == "format" else kind
        # Unpacking into a directory can replace what it holds. The project root itself
        # is left out: it holds everything, and every unpack there would ask.
        where = _relation(full, root, [])[2]
        into = kind == "into" and where not in (".", "..") and not where.startswith("../")
        if kind != "name":
            how, g, rel = _relation_any(full, root, frozen)
            if how == "hit":
                found.append(Finding("FREEZE", "frozen-touch",
                                     "the command can change `%s`, which is frozen (matches `%s`)"
                                     % (rel, g)))
            elif how == "above" and fkind == "move":
                found.append(Finding("FREEZE", "frozen-touch",
                                     "the command can move, delete or overwrite `%s`, which "
                                     "holds frozen `%s`" % (rel, g)))
            elif how == "above" and into:
                found.append(Finding("FREEZE", "frozen-touch",
                                     "the command unpacks an archive into `%s`, which holds "
                                     "frozen `%s`" % (rel, g)))
        if kind != "name" or not read_only:
            why = hook_control(full, root)
            if why:
                found.append(Finding("OWNER", "hook-control",
                                     "the command can change `%s`, which %s" % (path, why)))
        deletes = kind == "move" or (cmd in ("rm", "unlink", "shred", "truncate")
                                     and kind in ("write", "move"))
        overwrites = kind == "clobber" or (kind == "write" and cmd in RECORD_WRITERS)
        if deletes or overwrites:
            rec = _relation(full, root, [])[2]
            if (deletes and any(rec == r or rec.startswith(r + "/") or
                                (r + "/").startswith(rec + "/") and kind == "move"
                                for r in RECORDS)) or \
                    (overwrites and not deletes and rec in APPEND_ONLY):
                found.append(Finding("DESTRUCTIVE", "mandatum-record",
                                     "the command can delete or overwrite `%s`, part of the "
                                     "project's own record" % rec))
        how, g, rel = _relation_any(full, root, control)
        if how == "hit" and (ckind != "name" or not read_only):
            what = {CHARTER: "is the approved charter",
                    AMENDMENTS: "holds the charter amendments waiting for the owner"}.get(
                g, "controls the gates")
            found.append(Finding("OWNER", "control-file",
                                 "the command can change `%s`, which %s" % (rel, what)))
        elif how == "above" and ckind == "move":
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
    if len(command) > MAX_COMMAND:
        return False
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


def _check_claude(args):
    """Claude Code's own command line: switching plugins off, or a session that skips the
    permission checks and with them this hook's questions."""
    pos = _positional(args)
    if pos[:1] == ["plugin"] and len(pos) > 1 and pos[1] in (
            "disable", "uninstall", "remove", "rm"):
        return [Finding("OWNER", "claude-plugin-off",
                        "disables or removes a Claude Code plugin, which can remove these gates")]
    if pos[:2] == ["plugin", "marketplace"] and pos[2:3] in (["remove"], ["rm"]):
        return [Finding("OWNER", "claude-plugin-off", "removes a plugin marketplace")]
    joined = " ".join(args)
    if "--dangerously-skip-permissions" in args or re.search(
            r"--permission-mode[ =]bypassPermissions", joined) or "--allow-dangerously-skip-permissions" in args:
        return [Finding("OWNER", "claude-bypass",
                        "starts a Claude Code session that skips permission checks")]
    if pos[:2] == ["config", "set"] or pos[:2] == ["config", "add"]:
        return [Finding("OWNER", "claude-config", "changes Claude Code's settings")]
    return []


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
    if len(command) > MAX_COMMAND:
        return [Finding("OWNER", "too-long",
                        "the command is %d characters long, too long to check in the time a "
                        "hook has. Write long content with the file tools, then run a short "
                        "command" % len(command))]
    found = []
    if _depth == 0:
        _TEMP_VARS.clear()
        _TEMP_VARS.update(re.findall(r"\b([A-Za-z_][A-Za-z0-9_]*)=[\"']?\$\(\s*mktemp\b", command))
    parts = _split(command)
    segs = [seg for _, seg in parts]
    norm = [normalise(s) for s in segs]
    looped_any = any(l for _, _, l in norm)
    active = [i for i, (c, a, _) in enumerate(norm) if c and not _passive(c, a)]
    bodies = heredoc_bodies(command)
    owners = heredoc_owners(command)
    # A heredoc is input for the command that receives it. One fed to an interpreter is
    # not also shell input for a shell elsewhere on the line; one fed to anything else
    # (`cat <<EOF | sh`) may reach a shell, so it still counts for both.
    shell_bodies = [b for o, b in owners if o not in INTERPRETERS]
    code_bodies = [b for o, b in owners if o not in SHELLS]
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
        if cmd in SHELLS and shell_bodies and _depth < 3:
            for body in shell_bodies:
                found += classify_command(body, root, cfg, here, _depth + 1)
        if cmd == "eval" and _depth < 3:
            found += classify_command(" ".join(args), root, cfg, here, _depth + 1)
            continue
        if cmd in ("kubectl", "oc", "docker", "podman") and "exec" in args and "--" in args \
                and _depth < 3:
            inner = args[args.index("--") + 1:]
            found += classify_command(_join(inner), root, cfg, here, _depth + 1)
            continue
        if cmd == "ssh" and _depth < 3:
            remote = _ssh_remote(args)
            if remote:
                found += classify_command(remote, root, cfg, here, _depth + 1)
            continue
        if cmd in INTERPRETERS:
            code = "\n".join(code_bodies + _inline_code(args))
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
        if cmd == "claude":
            found += _check_claude(args)
        if cmd == "mandatum" and _positional(args)[:2] in (["grant", "add"], ["grant", "revoke"]):
            found.append(Finding("OWNER", "grant", "changes the standing approvals for a gate"))
        if cmd == "mandatum" and _positional(args)[:2] == ["amend", "apply"]:
            what = ""
            try:
                from . import amend
                what = amend.describe(root, (_positional(args)[2:] or [""])[0])
            except Exception:
                pass
            found.append(Finding("OWNER", "charter-amend",
                                 "applies an amendment to the approved charter%s"
                                 % (": " + what if what else "")))
        if _lock_off(seg, cmd, args):
            found.append(Finding("OWNER", "push-lock-off",
                                 "the command switches off the git push lock (it drops "
                                 "CLAUDECODE or points git at other hooks)"))
        found += _check_publish(cmd, args)
        found += _check_destructive(cmd, args, raw, cfg, here, root)
        found += _check_paths(seg, cmd, args, root, cfg, here)
    if KILL_BY_LOOKUP.search(command):
        found.append(Finding("DESTRUCTIVE", "kill-by-name",
                             "kills whatever a process search returns, which can hit processes "
                             "this session did not start"))
    # A script body (heredoc, python -c) can write a control file without naming it as an
    # argument, so a mention anywhere in a command that is not plainly read-only counts.
    def copies_from(cmd, args):
        """A copy that only reads a control file: it is named, but not as the destination."""
        words = [a for a in _command_words(args) if not a.startswith("-")]
        return cmd in ("cp", "rsync", "install", "scp") and len(words) >= 2 and \
            not CONTROL_MENTION.search(words[-1])

    def reads_only(cmd, args):
        return (cmd in READ_ONLY or cmd in TRIVIAL or copies_from(cmd, args)
                or (cmd in ("sed", "gsed") and not _edits_in_place(cmd, args))
                or (cmd in INTERPRETERS and _inline_code(args) and not bodies
                    and code_only_reads("\n".join(_inline_code(args)))
                    and not any(CONTROL_MENTION.search(a) for a in _command_words(args)
                                if a not in _inline_code(args))))
    # The mention counts where it sits in a part that does more than read, or in a script
    # body (heredoc, inline code) that could write the file without naming it as an
    # argument. A mention in `cat .mandatum/config.json` beside other commands does not.
    mentioned = [(c, a) for (c, a, _), seg in zip(norm, segs)
                 if c and CONTROL_MENTION.search(" ".join(seg))]
    # A body fed to an interpreter that can only read is a read, like `cat`.
    if any(CONTROL_MENTION.search(b) and not (o in INTERPRETERS and code_only_reads(b))
           for o, b in owners) or any(
            not reads_only(c, a) for c, a in mentioned):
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


def _inline_code(args):
    """The code strings an interpreter is given on its command line (`-c`, `-e`)."""
    return [args[i + 1] for i, a in enumerate(args[:-1]) if a in ("-c", "-e", "--eval", "-p")]


def _join(seg):
    return " ".join(t if _is_operator(t) else shlex.quote(t) for t in seg)


def gated_parts(command, root, cfg):
    """The top-level parts of a command that reach a live gate on their own, as
    (text, gates). An allow rule or a standing grant must cover each of them, so a rule
    written for one command does not let through what is chained after it. None when the
    command cannot be judged part by part (a heredoc fed to a shell beside other parts)."""
    if len(command) > MAX_COMMAND:
        return None
    parts = _split(command)
    if len(parts) > 1 and heredoc_bodies(command):
        return None
    modes = cfg.get("gates", {})
    out = []
    for _, seg in parts:
        text = _join(seg)
        live = sorted(set(f.gate for f in classify_command(text, root, cfg, root)
                          if modes.get(f.gate, "ask") != "off"))
        if live:
            out.append((text, live))
    return out


def allowed_by_config(command, cfg):
    for pat in cfg.get("allow", []):
        try:
            if re.search(pat, command):
                return True
        except re.error:
            continue
    return False
