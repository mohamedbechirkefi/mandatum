"""Release check: what must be true before anything leaves this machine.

Scans the files git would publish for personal identifiers and secrets, and checks the
branch, the tree and the commit identity. It reports; the owner decides.
"""
from __future__ import annotations

import os
import re
import subprocess

EMAIL = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}\b")
EMAIL_OK = re.compile(r"(noreply|no-reply|example\.(com|org|net)|@users\.noreply\.github\.com|"
                      r"@\d+x\.(png|jpg|webp)|\.(png|jpg|svg|webp|gif)$)", re.I)
HOME = re.compile(r"(/Users/[A-Za-z0-9._-]+/|/home/[A-Za-z0-9._-]+/|[A-Za-z]:\\\\?Users\\\\?[A-Za-z0-9._-]+)")
HOME_OK = re.compile(r"/(Users|home)/(me|you|user|username|name|runner|ubuntu|shared|<[^>]+>|\$\w+)/", re.I)
TEMP = re.compile(r"(?<![\w./:~-])(?:/private)?/(?:tmp|var/folders)/[^\s'\"`)\]]+")


def personal_data(text):
    """What in a piece of text should not go into a record that is published with the
    project: e-mail addresses, home-directory paths, temporary paths of this machine and
    secrets. Returns the hits, each as found."""
    hits = []
    for m in EMAIL.finditer(text):
        if not EMAIL_OK.search(m.group(0)):
            hits.append(m.group(0))
    for m in HOME.finditer(text):
        if not HOME_OK.search(m.group(0)):
            hits.append(m.group(0))
    hits += [m.group(0) for m in TEMP.finditer(text)]
    for name, rx in SECRETS:
        if rx.search(text):
            hits.append("a %s" % name)
    return list(dict.fromkeys(hits))


def scrub_paths(text):
    """The text with home and temporary paths shortened, and e-mail addresses and secrets
    replaced by `<redacted>`, for evidence that is recorded as it was produced (a check's
    command and last line)."""
    text = HOME.sub(lambda m: m.group(0) if HOME_OK.search(m.group(0)) else "~/", text)
    text = TEMP.sub("<tmp>", text)
    text = EMAIL.sub(lambda m: m.group(0) if EMAIL_OK.search(m.group(0)) else "<redacted>", text)
    for _, rx in SECRETS:
        text = rx.sub("<redacted>", text)
    return text


SECRETS = [
    ("private key", re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY-----")),
    ("GitHub token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{36,}\b|\bgithub_pat_[A-Za-z0-9_]{40,}\b")),
    ("AWS access key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("API key", re.compile(r"\bsk-(?:ant-|proj-)?[A-Za-z0-9_-]{24,}\b")),
    ("Slack token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b")),
    ("Google API key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("Hugging Face token", re.compile(r"\bhf_[A-Za-z0-9]{30,}\b")),
    ("Stripe live key", re.compile(r"\b(?:sk|rk)_live_[0-9A-Za-z]{20,}\b")),
    ("npm token", re.compile(r"\bnpm_[A-Za-z0-9]{36}\b")),
    ("GitLab token", re.compile(r"\bglpat-[A-Za-z0-9_-]{20,}\b")),
    ("PyPI token", re.compile(r"\bpypi-AgEIcHlwaS5vcmc[A-Za-z0-9_-]{50,}")),
    ("Slack webhook", re.compile(r"https://hooks\.slack\.com/services/[A-Za-z0-9/]{20,}")),
]
ENV_FILE = re.compile(r"(^|/)\.env(\.(?!example|sample|template)[\w.-]+)?$")
BINARY_EXT = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".pdf", ".woff", ".woff2", ".ttf",
              ".otf", ".zip", ".gz", ".mp4", ".mov", ".npz", ".npy", ".pt", ".bin", ".parquet")


def _git(root, *args):
    try:
        out = subprocess.run(["git", "-C", root] + list(args), capture_output=True, text=True,
                             timeout=60)
        return out.returncode, out.stdout
    except (OSError, subprocess.SubprocessError):
        return 1, ""


def tracked_files(root):
    code, out = _git(root, "ls-files", "-z")
    if code == 0:
        return [f for f in out.split("\0") if f], True
    files = []
    for base, dirs, names in os.walk(root):
        dirs[:] = [d for d in dirs if d not in (".git", "node_modules", ".venv", "__pycache__")]
        files += [os.path.relpath(os.path.join(base, n), root) for n in names]
    return files, False


WEB_COMMITTER = "noreply@github.com"   # merges and edits made on the GitHub site


def _commit_identities(root, ident, allow_emails=()):
    """One failure line when a commit about to be published was not authored and
    committed by the release identity, else None.

    With an upstream, the commits are those not yet on it. With none (a first
    publication) every commit reachable from HEAD is about to be published, so the whole
    history is read. Names are compared when `identity.name` is set and addresses when
    `identity.email` is set."""
    code, _ = _git(root, "rev-parse", "--verify", "--quiet", "@{u}")
    span = "@{u}..HEAD" if code == 0 else "HEAD"
    code, out = _git(root, "log", span, "--format=%an%x1f%ae%x1f%cn%x1f%ce")
    if code != 0:
        return None   # no commits yet
    want_name, want_email = ident.get("name") or "", (ident.get("email") or "").lower()

    def ours(name, email):
        if email.lower() == WEB_COMMITTER or email.lower() in allow_emails:
            return True
        return ((not want_name or name == want_name)
                and (not want_email or email.lower() == want_email))

    commits = [line.split("\x1f") for line in out.split("\n") if line.count("\x1f") == 3]
    wrong, others = 0, []
    for an, ae, cn, ce in commits:
        bad = ["%s <%s>" % who for who in ((an, ae), (cn, ce)) if not ours(*who)]
        wrong += 1 if bad else 0
        for who in bad:
            if who not in others:
                others.append(who)
    if not wrong:
        return None
    shown = ", ".join(others[:3]) + (" and %d more" % (len(others) - 3) if len(others) > 3 else "")
    if span == "HEAD":
        return ("%d of %d commits are not by the release identity (%s); no upstream is set, "
                "so the whole history was checked" % (wrong, len(commits), shown))
    return ("%d of %d unpushed commits are not by the release identity (%s)"
            % (wrong, len(commits), shown))


def _a(name):
    return ("an " if name[:1].lower() in "aeiou" or name.startswith(("npm", "RSA", "SSH", "HF"))
            else "a ") + name


def _history_secrets(root, current=(), limit=20):
    """Secrets added in the commits about to be published, including ones a later commit
    removed: a push publishes every commit, not only the last tree. With an upstream the
    commits are those not yet on it; with none (a first publication), all of HEAD's history.
    Secrets already reported in the current files (`current`, as (path, kind) pairs) are
    not repeated. Returns failure lines, at most `limit`."""
    code, _ = _git(root, "rev-parse", "--verify", "--quiet", "@{u}")
    span = "@{u}..HEAD" if code == 0 else "HEAD"
    code, out = _git(root, "log", span, "-p", "--no-color", "--no-ext-diff", "--format=%x1e%h",
                     "--diff-filter=ACMR", "--no-renames")
    if code != 0:
        return []
    found, seen = [], set()
    for chunk in out.split("\x1e")[1:]:
        sha, _, body = chunk.partition("\n")
        path = "?"
        for line in body.split("\n"):
            if line.startswith("+++ "):
                path = line[6:] if line.startswith("+++ b/") else line[4:]
                continue
            if not line.startswith("+") or len(line) > 4000:
                continue
            for name, pat in SECRETS:
                if pat.search(line) and (path, name) not in seen and (path, name) not in current:
                    seen.add((path, name))
                    found.append("commit %s, %s: %s was committed here. It is gone from the "
                                 "files now but still in the history a push publishes"
                                 % (sha.strip(), path, _a(name)))
                    if len(found) >= limit:
                        return found
    return found


def run(root, cfg):
    rel_cfg = cfg.get("release", {})
    fails, warns = [], []
    files, is_git = tracked_files(root)
    allow_emails = set(e.lower() for e in rel_cfg.get("allow_emails", []))
    max_bytes = float(rel_cfg.get("max_file_mb", 20)) * 1024 * 1024
    in_tree = set()
    for rel in files:
        full = os.path.join(root, rel)
        if ENV_FILE.search(rel):
            fails.append("%s: an environment file is tracked" % rel)
        try:
            size = os.path.getsize(full)
        except OSError:
            continue
        if size > max_bytes:
            warns.append("%s: %.1f MB is tracked" % (rel, size / 1048576))
        if rel.lower().endswith(BINARY_EXT) or size > 2 * 1024 * 1024:
            continue
        try:
            with open(full, encoding="utf-8") as fh:
                lines = fh.read().split("\n")
        except (OSError, UnicodeDecodeError):
            continue
        for n, line in enumerate(lines, 1):
            if len(line) > 4000:
                continue
            for m in EMAIL.finditer(line):
                addr = m.group(0)
                if not EMAIL_OK.search(addr) and addr.lower() not in allow_emails:
                    fails.append("%s:%d: e-mail address" % (rel, n))
                    break
            m = HOME.search(line)
            if m and not HOME_OK.search(line):
                fails.append("%s:%d: home directory path" % (rel, n))
            for name, pat in SECRETS:
                if pat.search(line):
                    fails.append("%s:%d: looks like %s" % (rel, n, _a(name)))
                    in_tree.add((rel, name))
    if not any(re.match(r"(?i)^(licen[sc]e|copying)(\.\w+)?$", f) for f in files):
        warns.append("no licence file at the top level; the licence choice is the owner's")
    if is_git:
        code, out = _git(root, "status", "--porcelain")
        if out.strip():
            fails.append("the working tree is not clean (%d paths)" % len(out.strip().split("\n")))
        _, branch = _git(root, "rev-parse", "--abbrev-ref", "HEAD")
        want = rel_cfg.get("branch")
        if want and branch.strip() != want:
            fails.append("on branch `%s`, release branch is `%s`" % (branch.strip(), want))
        ident = rel_cfg.get("identity", {})
        for key in ("name", "email"):
            want = ident.get(key)
            if not want:
                continue
            _, have = _git(root, "config", "user." + key)
            if have.strip() != want:
                fails.append("git user.%s is not the configured release identity" % key)
        for line in _history_secrets(root, in_tree):
            if line not in fails:
                fails.append(line)
        if ident.get("name") or ident.get("email"):
            problem = _commit_identities(root, ident, allow_emails)
            if problem:
                fails.append(problem)
    else:
        warns.append("not a git repository: every file was scanned, tree checks skipped")
    return {"files": len(files), "fails": fails, "warns": warns}


def render(report):
    lines = ["FAIL  " + f for f in report["fails"]] + ["WARN  " + w for w in report["warns"]]
    if report["fails"]:
        lines.append("RELEASE-CHECK FAIL: %d problems in %d files (%d warnings)"
                     % (len(report["fails"]), report["files"], len(report["warns"])))
    else:
        lines.append("RELEASE-CHECK PASS: %d files scanned, %d warnings"
                     % (report["files"], len(report["warns"])))
    return "\n".join(lines)
