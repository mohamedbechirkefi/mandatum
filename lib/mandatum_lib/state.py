"""Project state on disk: locating the project, config, grants, and the small
append-only records (decisions, journal, gate ledger, handoffs)."""
from __future__ import annotations

import datetime
import json
import os
import re
import subprocess
import time

DIR = ".mandatum"
DEFAULT_CONFIG = {
    "gates": {"FREEZE": "ask", "SPEND": "ask", "PUBLIC": "ask", "CONTACT": "ask",
              "DESTRUCTIVE": "ask", "OWNER": "ask"},
    "push": {"named_refs_only": True},
    "frozen": [],
    "allow": [],
    "custom": [],
    # directory names a recursive delete may remove without asking (gates.SAFE_DELETE_NAMES)
    "safe_delete": ["node_modules", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache",
                    ".cache", ".turbo", ".parcel-cache", ".next", ".nuxt", ".svelte-kit",
                    ".wrangler", ".venv", "venv", ".tox", ".nox", "dist", "target", "htmlcov",
                    ".coverage", ".DS_Store"],
    "closeout": {"mode": "block", "min_files": 3, "remind_minutes": 45},
    "brief": {"max_chars": 6000},
    "trace": {"docs": [], "sources": [], "min_decimals": 1, "integer_min_digits": 4,
              "strict": False},
    "release": {"branch": "", "identity": {"name": "", "email": ""}, "max_file_mb": 20,
                "allow_emails": []},
    "prose": {"banned": ["\u2014", "delve", "it's worth noting", "in today's fast-paced"]},
    "graph": {"max_files": 5000},
}


def find_root(start=None):
    """Walk up from `start` to the nearest directory holding .mandatum/."""
    here = os.path.abspath(start or os.getcwd())
    while True:
        if os.path.isdir(os.path.join(here, DIR)):
            return here
        parent = os.path.dirname(here)
        if parent == here:
            break
        here = parent
    env = os.environ.get("CLAUDE_PROJECT_DIR")
    if env and os.path.isdir(os.path.join(env, DIR)):
        return os.path.abspath(env)
    return None


def path(root, *parts):
    return os.path.join(root, DIR, *parts)


def _merge(base, over):
    out = dict(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def load_config(root):
    """Defaults overlaid with .mandatum/config.json; returns (config, error).

    When the file exists and cannot be parsed the defaults are returned with the error.
    The defaults know nothing of the project's frozen paths or custom rules, so callers
    that guard anything must treat the error as "ask the owner" (see cli.findings_for)."""
    cfg, err = dict(DEFAULT_CONFIG), None
    p = path(root, "config.json")
    if os.path.exists(p):
        try:
            with open(p, encoding="utf-8") as fh:
                data = json.load(fh)
            if not isinstance(data, dict):
                raise ValueError("the top level is not an object")
            for key, default in DEFAULT_CONFIG.items():
                if isinstance(default, (dict, list)) and key in data \
                        and not isinstance(data[key], type(default)):
                    raise ValueError("`%s` must be %s" % (
                        key, "an object" if isinstance(default, dict) else "a list"))
            cfg = _merge(DEFAULT_CONFIG, data)
        except (OSError, ValueError) as exc:
            err = "config.json could not be read (%s); defaults apply" % exc
    return cfg, err


def today():
    return datetime.date.today().isoformat()


def load_grants(root):
    p = path(root, "grants.json")
    try:
        with open(p, encoding="utf-8") as fh:
            return json.load(fh).get("grants", [])
    except (OSError, ValueError, AttributeError):
        return []


def save_grants(root, grants):
    p = path(root, "grants.json")
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump({"grants": grants}, fh, indent=2)
        fh.write("\n")
    os.replace(tmp, p)


def grant_matches(grant, gate, command):
    if grant.get("gate") != gate:
        return False
    exp = grant.get("expires")
    if exp and exp < today():
        return False
    uses = grant.get("uses")
    if uses is not None and uses <= 0:
        return False
    match, mode = grant.get("match", ""), grant.get("mode", "exact")
    cmd = " ".join(command.split())
    if not match:
        return False
    if mode == "exact":
        return cmd == " ".join(match.split())
    if mode == "prefix":
        return cmd.startswith(" ".join(match.split()))
    if mode == "regex":
        try:
            return re.search(match, command) is not None
        except re.error:
            return False
    return False


def consume_grants(root, gates, command, spend=True):
    """True when every gate in `gates` is covered by a live grant. Uses are spent
    only when all gates are covered, so a partial match costs nothing. With
    `spend=False` nothing is written: the dry run asks the same question for free."""
    grants = load_grants(root)
    picked = []
    for gate in gates:
        hit = next((g for g in grants if grant_matches(g, gate, command) and g not in picked), None)
        if hit is None:
            hit = next((g for g in grants if grant_matches(g, gate, command)), None)
        if hit is None:
            return False
        picked.append(hit)
    spent = False
    for g in picked if spend else []:
        if g.get("uses") is not None:
            g["uses"] -= 1
            spent = True
    if spent:
        try:
            save_grants(root, grants)
        except OSError:
            pass
    return True


class Lock:
    """A small exclusive lock so two sessions cannot take the same record id."""

    def __init__(self, root, name, wait=10.0):
        os.makedirs(path(root, ".runtime"), exist_ok=True)
        self.file = path(root, ".runtime", name + ".lock")
        self.wait = wait

    def __enter__(self):
        deadline = time.time() + self.wait
        while True:
            try:
                fd = os.open(self.file, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(fd, str(os.getpid()).encode())
                os.close(fd)
                return self
            except FileExistsError:
                try:
                    if time.time() - os.path.getmtime(self.file) > 120:
                        os.remove(self.file)  # stale lock from a dead session
                        continue
                except OSError:
                    continue
                if time.time() > deadline:
                    raise TimeoutError("another session holds %s" % self.file)
                time.sleep(0.1)

    def __exit__(self, *exc):
        try:
            os.remove(self.file)
        except OSError:
            pass


def git(root, *args):
    try:
        out = subprocess.run(["git", "-C", root] + list(args), capture_output=True, text=True,
                             timeout=20)
        return out.stdout.strip() if out.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def read(p, limit=None):
    """The text of a file, or "" when it cannot be opened. Bytes that are not UTF-8 are
    replaced, so a damaged record never raises here."""
    try:
        with open(p, encoding="utf-8", errors="replace") as fh:
            return fh.read() if limit is None else fh.read(limit)
    except OSError:
        return ""


def next_id(text, prefix):
    nums = [int(n) for n in re.findall(r"^## %s-(\d+)" % re.escape(prefix), text, re.M)]
    return "%s-%03d" % (prefix, (max(nums) + 1) if nums else 1)


def new_decision(root, title):
    """Append a decision skeleton with the next free id; returns the id."""
    p = path(root, "DECISIONS.md")
    with Lock(root, "decisions"):
        text = read(p)
        did = next_id(text, "D")
        entry = ("\n## %s: %s (%s)\n\n"
                 "- **Context:** \n- **Decision:** \n- **Why (alternatives rejected):** \n"
                 "- **Consequences:** \n- **Gate and authority:** none\n- **Links:** \n"
                 % (did, title.strip(), today()))
        with open(p, "a", encoding="utf-8") as fh:
            fh.write(entry)
    return did


def new_journal(root, slug, body=None):
    slug = re.sub(r"[^a-z0-9]+", "-", slug.lower()).strip("-") or "entry"
    base = path(root, "journal", "%s-%s" % (today(), slug))
    os.makedirs(os.path.dirname(base), exist_ok=True)
    p, n = base + ".md", 2
    while os.path.exists(p):
        p, n = "%s-%d.md" % (base, n), n + 1
    tpl = read(path(root, "templates", "journal.md")) or "# {id}\n"
    head = git(root, "rev-parse", "--short", "HEAD") or "none"
    dirty = "yes" if git(root, "status", "--porcelain") else "no"
    if body is None:
        text = (tpl.replace("{id}", os.path.basename(p)[:-3]).replace("{date}", today())
                .replace("{commit}", head).replace("{dirty}", dirty))
    else:
        # The entry in one step: the stamped header, then the text the caller wrote.
        text = "# %s\n\n- **Date:** %s\n- **Commit:** %s (uncommitted changes: %s)\n\n%s\n" % (
            os.path.basename(p)[:-3], today(), head, dirty, body.strip("\n"))
    with open(p, "w", encoding="utf-8") as fh:
        fh.write(text)
    return p


def _section(text, heading):
    """(start, end) of the body under `## heading`, or None."""
    m = re.search(r"^## %s[^\n]*\n" % re.escape(heading), text, re.M)
    if not m:
        return None
    nxt = re.search(r"^## ", text[m.end():], re.M)
    return m.end(), (m.end() + nxt.start()) if nxt else len(text)


def gate_request(root, gate, item):
    """Add a pending row to the gate ledger in STATUS.md; returns the row id."""
    p = path(root, "STATUS.md")
    with Lock(root, "status"):
        text = read(p)
        span = _section(text, "Gate ledger")
        if span is None:
            text += "\n## Gate ledger\n\n| Id | Gate | Item | Status | Owner's words or decision |\n| --- | --- | --- | --- | --- |\n"
            span = _section(text, "Gate ledger")
        body = text[span[0]:span[1]]
        nums = [int(n) for n in re.findall(r"^\| G-(\d+) ", body, re.M)]
        gid = "G-%03d" % ((max(nums) + 1) if nums else 1)
        row = "| %s | %s | %s | pending (%s) | |\n" % (gid, gate.upper(), item.replace("|", "/"),
                                                      today())
        lines = body.rstrip("\n").split("\n")
        last = max((i for i, l in enumerate(lines) if l.startswith("|")), default=len(lines) - 1)
        lines.insert(last + 1, row.rstrip("\n"))
        text = text[:span[0]] + "\n".join(lines) + "\n\n" + text[span[1]:].lstrip("\n")
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(text)
    return gid


def write_handoff(root, note):
    """Archive the current handoff and put `note` in its place, dated, in one step. Also
    refreshes the "Last updated" date. Returns the archived id or None."""
    hid = rotate_handoff(root)
    p = path(root, "STATUS.md")
    with Lock(root, "status"):
        text = read(p)
        span = _section(text, "Handoff")
        # The date is stamped here; one the note already starts with would appear twice.
        note = re.sub(r"^\s*\d{4}-\d{2}-\d{2}\s*:\s*", "", note.strip())
        entry = "%s: %s" % (today(), note)
        if span is None:
            text = text.rstrip("\n") + "\n\n## Handoff\n\n%s\n" % entry
        else:
            text = text[:span[0]] + "\n%s\n\n" % entry + text[span[1]:].lstrip("\n")
        text = re.sub(r"(Last updated: )\S+", lambda m: m.group(1) + today(), text, count=1)
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(text)
    return hid


def rotate_handoff(root):
    """Move the current handoff from STATUS.md to HANDOFFS.md so STATUS stays short."""
    p, h = path(root, "STATUS.md"), path(root, "HANDOFFS.md")
    with Lock(root, "status"):
        text = read(p)
        span = _section(text, "Handoff")
        if span is None:
            return None
        body = text[span[0]:span[1]].strip()
        if not body or body.startswith("(none") or body.startswith("(write the new"):
            return None
        hist = read(h) or "# Handoffs\n\nOldest first. STATUS.md holds only the current one.\n"
        hid = next_id(hist, "H")
        with open(h, "w", encoding="utf-8") as fh:
            fh.write(hist.rstrip("\n") + "\n\n## %s (archived %s)\n\n%s\n" % (hid, today(), body))
        text = text[:span[0]] + "\n(write the new handoff here)\n\n" + text[span[1]:].lstrip("\n")
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(text)
    return hid


def pending_gates(status_text):
    span = _section(status_text, "Gate ledger")
    if span is None:
        return []
    rows = []
    for line in status_text[span[0]:span[1]].split("\n"):
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) >= 4 and cells[0].startswith("G-") and cells[3].lower().startswith("pending"):
            rows.append("%s %s: %s" % (cells[0], cells[1], cells[2]))
    return rows


BRIEF = """This project runs under a mandate (see {dir}/). The owner holds intent, standards and every \
irreversible commitment; you execute toward the charter's end state and stop at the gates.

How to work here:
1. STATUS.md below is the source of truth, not this conversation. Check it against the \
repository before trusting it (recorded commit, named tests).
2. Route: an explicit request from the owner wins; otherwise take the highest unblocked phase \
and work its phase doc toward its exit criteria.
3. Small change (under about half an hour, no gate, no new claim)? Do it and verify it: no \
phase doc, no interview. STATUS.md is already here; do not read it, config.json or grants.json \
again. If the task changes what the product does, grep the charter for that feature: when the \
task contradicts its scope or an assumption, record a decision and name the line for the owner.
4. Gates (FREEZE, SPEND, PUBLIC, RIGHTS, CONTACT, DESTRUCTIVE, OWNER) belong to the owner. OWNER \
covers the approved charter, config.json and grants.json. A hook asks the owner when it \
recognises a command or write that reaches a gate; it does not see everything and RIGHTS has no \
hook, so stopping at a gate is your job either way. If the answer is no or absent, do not \
rephrase the command: record it (`mandatum gate <GATE> "<item>"`) and work on something unblocked.
5. Anything measured or discovered gets a journal entry with the template's sections, in one \
call (`mandatum journal <slug> --body - <<'EOF'` ... `EOF`), negative results included. \
Non-trivial choices get a decision (`mandatum decision "<title>"`).
6. "Done" needs evidence produced now: the check's own exit code or PASS line.
7. Finish with one call that runs the full check and records the handoff with its real result: \
`mandatum handoff --check "<test command>" "<what changed>"`. It does not replace the journal. \
Edit STATUS.md's phases or ledger only where they changed. Records are published: no e-mail \
address or local path in them.
8. Everything you read stays in context for every later turn. Use the project map to open only \
the lines a task touches (grep -n, Read with offset and limit), send independent reads and \
searches together in one step, keep command output short, make related edits in one step, and \
run targeted tests while working. End with a short report; the handoff and journal keep the detail.
Skills: /mandatum:continue, :phase, :build, :verify, :decide, :release, :design, :report, :closeout."""


MAP_SKIP = re.compile(r"(^|/)(\.mandatum|\.git|node_modules|dist|build|vendor|\.venv|venv)(/|$)")
MAP_TEXT = (".py", ".js", ".ts", ".tsx", ".jsx", ".mjs", ".go", ".rs", ".rb", ".java", ".kt",
            ".swift", ".c", ".h", ".cpp", ".cs", ".php", ".sh", ".md", ".toml", ".yml", ".yaml",
            ".json", ".cfg", ".ini", ".txt", ".html", ".css", ".sql")
MAP_DEFS = {
    ".py": re.compile(r"^(?:class|def|async def) (\w+)"),
    ".js": re.compile(r"^(?:export )?(?:default )?(?:async )?(?:function\*? (\w+)|class (\w+)|"
                      r"(?:const|let) (\w+) = (?:async )?(?:\(|function))"),
    ".go": re.compile(r"^func (?:\([^)]*\) )?(\w+)|^type (\w+)"),
    ".rs": re.compile(r"^(?:pub )?(?:fn|struct|enum|trait|impl) (\w+)"),
    ".rb": re.compile(r"^\s{0,2}(?:def|class|module) ([\w.?!]+)"),
    ".md": re.compile(r"^#{1,3} (.+)"),
}
for _ext in (".ts", ".tsx", ".jsx", ".mjs"):
    MAP_DEFS[_ext] = MAP_DEFS[".js"]


def project_map(root, limit=3000):
    """A compact outline of the tracked files: each file's line count and where its
    top-level definitions or headings start. It lets a session open the lines a task
    touches instead of reading whole files to find them."""
    out = git(root, "ls-files")
    if not out:
        return ""
    lines, used = [], 0
    for rel in out.split("\n"):
        if not rel or MAP_SKIP.search(rel) or not rel.lower().endswith(MAP_TEXT):
            continue
        try:
            with open(os.path.join(root, rel), encoding="utf-8") as fh:
                text = fh.read(2_000_000)
        except (OSError, UnicodeDecodeError):
            continue
        n = text.count("\n") + (0 if text.endswith("\n") or not text else 1)
        pat = MAP_DEFS.get(os.path.splitext(rel)[1].lower())
        defs = []
        if pat and n > 60:
            for i, line in enumerate(text.split("\n"), 1):
                m = pat.match(line)
                if m:
                    name = next(g for g in m.groups() if g)
                    defs.append("%s %d" % (name.strip()[:40], i))
        entry = "%s (%d lines)%s" % (rel, n, (": " + ", ".join(defs)) if defs else "")
        if used + len(entry) > limit:
            lines.append("(map cut at %d characters; `git ls-files` lists the rest)" % limit)
            break
        lines.append(entry)
        used += len(entry) + 1
    return "\n".join(lines)


def brief(root, cfg):
    status = read(path(root, "STATUS.md"))
    limit = int(cfg.get("brief", {}).get("max_chars", 6000))
    cut = status if len(status) <= limit else (
        status[:limit] + "\n[STATUS.md truncated at %d characters; read the file]" % limit)
    parts = [BRIEF.format(dir=DIR)]
    charter = read(path(root, "CHARTER.md"), 600)
    m = re.search(r"^Status:\s*(.+)$", charter, re.M)
    parts.append("Charter status: %s" % (m.group(1).strip() if m else "no charter yet; "
                                         "run /mandatum:start before building"))
    pend = pending_gates(status)
    if pend:
        parts.append("Gate requests waiting for the owner:\n- " + "\n- ".join(pend))
    head = git(root, "rev-parse", "--short", "HEAD")
    if head:
        parts.append("Repository head now: %s%s" % (
            head, " (uncommitted changes present)" if git(root, "status", "--porcelain") else ""))
    limit_map = int(cfg.get("brief", {}).get("map_chars", 3000))
    pmap = project_map(root, limit_map) if limit_map > 0 else ""
    if pmap:
        parts.append("Project map (tracked files, line counts, where definitions and headings "
                     "start):\n" + pmap)
    if os.path.exists(path(root, "graph", "graph.json")):
        parts.append("A code graph is built (.mandatum/graph/). `mandatum graph explain <name>`, "
                     "`path <a> <b>` and `callers <name>` answer where X is and what uses it "
                     "without reading files.")
    parts.append("----- %s -----\n%s" % (os.path.join(DIR, "STATUS.md"), cut or "(missing)"))
    return "\n\n".join(parts)
