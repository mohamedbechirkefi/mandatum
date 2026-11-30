"""The shortcut ledger: deliberate shortcuts are marked in the code with a comment that
starts `shortcut:`, and this collects them into one list so they are revisited rather
than forgotten. Reads the files git tracks; never changes them."""
from __future__ import annotations

import os
import re
import subprocess

COMMENT = r"(?:#|//|--|;|/\*+|<!--|\{/\*)"
SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build", ".mandatum"}
MAX_BYTES = 1_000_000


def _files(root):
    try:
        out = subprocess.run(["git", "-C", root, "ls-files", "-z"], capture_output=True, text=True,
                             timeout=60)
        if out.returncode == 0:
            return [f for f in out.stdout.split("\0") if f and not f.startswith(".mandatum/")]
    except (OSError, subprocess.SubprocessError):
        pass
    found = []
    for base, dirs, names in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        found += [os.path.relpath(os.path.join(base, n), root) for n in sorted(names)]
    return found


def collect(root, word="shortcut"):
    """(file, line, text) for every `<comment> <word>: ...` in the tracked text files."""
    pat = re.compile(r"%s\s*%s\s*:\s*(.*?)\s*(?:\*/|-->|\*/\})?\s*$" % (COMMENT, re.escape(word)),
                     re.IGNORECASE)
    items = []
    for rel in _files(root):
        full = os.path.join(root, rel)
        try:
            if os.path.getsize(full) > MAX_BYTES:
                continue
            with open(full, encoding="utf-8") as fh:
                lines = fh.read().split("\n")
        except (OSError, UnicodeDecodeError, ValueError):
            continue
        for n, line in enumerate(lines, 1):
            m = pat.search(line)
            if m and m.group(1):
                items.append((rel, n, m.group(1)))
    return items


def render(items, word="shortcut", date=""):
    head = ["# Shortcut ledger", "",
            "Deliberate shortcuts marked in the code with `%s:` comments, collected by "
            "`mandatum debt`%s. Each one says when to revisit it. This file is rewritten on "
            "every run; the comments in the code are the source." % (word, " on " + date if date else ""),
            ""]
    if not items:
        return "\n".join(head + ["No `%s:` comments found." % word, ""])
    rows = ["| Where | Shortcut |", "| --- | --- |"]
    rows += ["| `%s:%d` | %s |" % (f, n, t.replace("|", "\\|")) for f, n, t in items]
    return "\n".join(head + rows + [""])
