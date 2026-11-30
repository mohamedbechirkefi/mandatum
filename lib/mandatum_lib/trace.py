"""Number trace: every figure a document states must be found in a result file.

A document token matches a source value when the value, rounded to the precision the
document prints, equals the token. A paragraph can be bound to named sources with a
comment (`<!-- src: results/table.csv -->` in Markdown or HTML, `% src: ...` in LaTeX);
bound tokens must be found in those files, which removes coincidental matches.
"""
from __future__ import annotations

import csv
import glob
import json
import os
import re
from bisect import bisect_left
from decimal import Decimal, InvalidOperation

DOC_EXT = (".md", ".markdown", ".tex", ".html", ".htm", ".txt", ".rst")
SRC_TEXT_EXT = (".md", ".txt", ".log", ".tex", ".rst", ".yaml", ".yml", ".toml")
NUM = re.compile(
    r"(?<![\w.])(?P<sign>[-\u2212+]?)"
    r"(?P<num>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)"
    r"(?P<exp>[eE][-+]?\d+)?"
    r"(?P<pct>\s?\\?%|\s(?:percent|per cent)\b)?"
    r"(?!\d)")
SRC_DIRECTIVE = re.compile(r"(?:<!--|^\s*%)\s*src(?P<default>-default)?:\s*(?P<paths>[^>\n]*?)\s*(?:-->|$)",
                           re.M)
STRIP = [
    re.compile(r"```.*?```", re.S),                       # fenced code
    re.compile(r"~~~.*?~~~", re.S),
    re.compile(r"`[^`\n]*`"),                             # inline code
    re.compile(r"<(script|style)\b.*?</\1>", re.S | re.I),
    re.compile(r"https?://\S+"),                          # links
    re.compile(r"\b10\.\d{4,9}/\S+"),                     # DOIs
    re.compile(r"\b\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2})?)?\b"),  # dates
    re.compile(r"\b\d{1,2}:\d{2}(?::\d{2})?\b"),          # clock times
    re.compile(r"\bv?\d+\.\d+\.\d+(?:[.-][\w.]+)?\b"),    # versions
    re.compile(r"\\(?:ref|cite\w*|label|eqref|autoref|input|include(?:graphics)?)(?:\[[^\]]*\])?\{[^}]*\}"),
    re.compile(r"<!--.*?-->", re.S),                      # comments (directives are read first)
    re.compile(r"</?[A-Za-z][^>\n]*>"),                   # html tags
]
SECTION_REF = re.compile(r"(?i)\b(?:section|sec\.|chapter|ch\.|figure|fig\.|table|appendix|"
                         r"equation|eq\.|step|phase|page|p\.|pp\.|line|version|python|node)\s*$")


class Token:
    def __init__(self, text, value, decimals, percent, line, block):
        self.text, self.value, self.decimals = text, value, decimals
        self.percent, self.line, self.block = percent, line, block


def _blank(match):
    return re.sub(r"[^\n]", " ", match.group(0))


def _clean(text):
    for pat in STRIP:
        text = pat.sub(_blank, text)
    return text


def _blocks(text):
    """Yield (block_index, start_offset, end_offset) for blank-line separated blocks."""
    idx, pos = 0, 0
    for m in re.finditer(r"\n[ \t]*\n", text):
        if text[pos:m.start()].strip():
            yield idx, pos, m.start()
            idx += 1
        pos = m.end()
    if text[pos:].strip():
        yield idx, pos, len(text)


def read_directives(text):
    """Return (default_sources, {block_index: [sources]}). A directive alone in its
    block binds the next block; otherwise it binds the block it sits in."""
    default, bound = [], {}
    blocks = list(_blocks(text))
    for m in SRC_DIRECTIVE.finditer(text):
        paths = [p.strip() for p in m.group("paths").split(",") if p.strip()]
        if m.group("default"):
            default += paths
            continue
        for i, start, end in blocks:
            if start <= m.start() < end:
                alone = not SRC_DIRECTIVE.sub("", text[start:end]).strip()
                bound.setdefault(i + 1 if alone else i, []).extend(paths)
                break
    return default, bound


def extract_tokens(text, min_decimals=1, integer_min_digits=4):
    cleaned = _clean(text)
    tokens = []
    for bi, start, end in _blocks(text):
        for m in NUM.finditer(cleaned, start, end):
            tail = cleaned[m.end():m.end() + 12]
            if re.match(r"[A-Za-z]+\d", tail) or re.match(r"[A-Za-z_]*[_]", tail):
                continue  # identifier or hash, not a quantity
            raw = m.group("num").replace(",", "")
            decimals = len(raw.split(".")[1]) if "." in raw else 0
            percent = bool(m.group("pct"))
            grouped = "," in m.group("num")
            if decimals == 0 and not percent:
                digits = len(raw)
                if integer_min_digits <= 0 or digits < integer_min_digits:
                    continue
                if digits == 4 and not grouped and 1900 <= int(raw) <= 2100:
                    continue  # a year
                if SECTION_REF.search(cleaned[max(0, m.start() - 12):m.start()]):
                    continue
            elif decimals < min_decimals and not percent:
                continue
            elif decimals and SECTION_REF.search(cleaned[max(0, m.start() - 12):m.start()]):
                continue  # "Section 3.2"
            try:
                value = Decimal(raw + (m.group("exp") or ""))
            except InvalidOperation:
                continue
            if m.group("exp"):
                decimals = max(0, -value.as_tuple().exponent)
            if m.group("sign") in ("-", "\u2212"):
                value = -value
            line = text.count("\n", 0, m.start()) + 1
            tokens.append(Token(m.group(0).strip(), value, decimals, percent, line, bi))
    return tokens


def _walk_json(node, out):
    if isinstance(node, dict):
        for v in node.values():
            _walk_json(v, out)
    elif isinstance(node, list):
        for v in node:
            _walk_json(v, out)
    elif isinstance(node, bool) or node is None:
        return
    elif isinstance(node, Decimal):
        if node.is_finite():
            out.append(node)
    elif isinstance(node, str):
        _numbers_in_text(node, out)


def _numbers_in_text(text, out):
    for m in NUM.finditer(text):
        try:
            v = Decimal(m.group("num").replace(",", "") + (m.group("exp") or ""))
        except InvalidOperation:
            continue
        out.append(-v if m.group("sign") in ("-", "\u2212") else v)


def source_values(path):
    """All numeric values in one source file."""
    out = []
    ext = os.path.splitext(path)[1].lower()
    try:
        if ext == ".json":
            with open(path, encoding="utf-8") as fh:
                _walk_json(json.load(fh, parse_float=Decimal, parse_int=Decimal), out)
        elif ext == ".jsonl":
            with open(path, encoding="utf-8") as fh:
                for line in fh:
                    if line.strip():
                        _walk_json(json.loads(line, parse_float=Decimal, parse_int=Decimal), out)
        elif ext in (".csv", ".tsv"):
            with open(path, encoding="utf-8", newline="") as fh:
                for row in csv.reader(fh, delimiter="\t" if ext == ".tsv" else ","):
                    for cell in row:
                        _numbers_in_text(cell, out)
        elif ext in SRC_TEXT_EXT:
            with open(path, encoding="utf-8") as fh:
                _numbers_in_text(fh.read(), out)
    except (OSError, ValueError, UnicodeDecodeError):
        return []
    return out


def expand(root, patterns, exts=None):
    files = []
    for pat in patterns:
        full = pat if os.path.isabs(pat) else os.path.join(root, pat)
        if os.path.isdir(full):
            for base, dirs, names in os.walk(full):
                dirs[:] = [d for d in dirs if d not in (".git", "node_modules", ".mandatum")]
                files += [os.path.join(base, n) for n in names]
        else:
            files += glob.glob(full, recursive=True)
    files = sorted(set(f for f in files if os.path.isfile(f)))
    if exts:
        files = [f for f in files if f.lower().endswith(exts)]
    return files


class Pool:
    """Sorted source values with a nearest-within-tolerance lookup."""

    def __init__(self, values):
        self.values = sorted(set(values))

    def has(self, target, tol):
        i = bisect_left(self.values, target - tol)
        return i < len(self.values) and self.values[i] <= target + tol


def token_in(pool, tok):
    """True when a source value rounds to the token at the token's printed precision.
    A percentage also matches its fraction; signs are compared loosely because prose
    says "fell by 3.2" where the file holds -3.2."""
    tol = Decimal(5) / (Decimal(10) ** (tok.decimals + 1))
    candidates = [(tok.value, tol)]
    if tok.percent:
        candidates.append((tok.value / 100, tol / 100))
    for value, t in candidates:
        if pool.has(value, t) or pool.has(-value, t):
            return True
    return False


def load_allow(root, rel="trace-allow.txt"):
    """Lines of `document | token | reason`. A line without a reason is ignored."""
    allow, bad = set(), []
    p = os.path.join(root, ".mandatum", rel)
    try:
        with open(p, encoding="utf-8") as fh:
            for n, line in enumerate(fh, 1):
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                cells = [c.strip() for c in line.split("|")]
                if len(cells) >= 3 and cells[2]:
                    allow.add((cells[0], cells[1]))
                else:
                    bad.append(n)
    except OSError:
        pass
    return allow, bad


def run(root, docs, sources, min_decimals=1, integer_min_digits=4, strict=False):
    doc_files = expand(root, docs, DOC_EXT)
    src_files = [f for f in expand(root, sources) if f not in set(doc_files)]
    per_file = {f: source_values(f) for f in src_files}
    everything = Pool([v for vals in per_file.values() for v in vals])
    allow, bad_allow = load_allow(root)
    cache = {}

    def pool_for(paths):
        key = tuple(paths)
        if key not in cache:
            files = expand(root, paths)
            vals = []
            for f in files:
                vals += per_file[f] if f in per_file else source_values(f)
            cache[key] = (Pool(vals), bool(files))
        return cache[key]

    report = {"documents": [], "checked": 0, "bound": 0, "unmatched": 0,
              "sources": len(src_files), "bad_allow_lines": bad_allow}
    for doc in doc_files:
        rel = os.path.relpath(doc, root)
        try:
            with open(doc, encoding="utf-8") as fh:
                text = fh.read()
        except (OSError, UnicodeDecodeError):
            continue
        default, bound = read_directives(text)
        misses = []
        tokens = extract_tokens(text, min_decimals, integer_min_digits)
        for tok in tokens:
            if (rel, tok.text) in allow:
                continue
            report["checked"] += 1
            paths = bound.get(tok.block) or default
            if paths:
                report["bound"] += 1
                pool, exists = pool_for(paths)
                if not exists:
                    misses.append({"line": tok.line, "token": tok.text,
                                   "why": "bound source not found: %s" % ", ".join(paths)})
                elif not token_in(pool, tok):
                    misses.append({"line": tok.line, "token": tok.text,
                                   "why": "not in bound source: %s" % ", ".join(paths)})
            elif strict:
                misses.append({"line": tok.line, "token": tok.text,
                               "why": "no src binding (strict mode)"})
            elif not token_in(everything, tok):
                misses.append({"line": tok.line, "token": tok.text, "why": "not in any source"})
        report["unmatched"] += len(misses)
        report["documents"].append({"path": rel, "numbers": len(tokens), "unmatched": misses})
    return report


def render(report):
    lines = []
    for doc in report["documents"]:
        for miss in doc["unmatched"]:
            lines.append("%s:%d  %s  (%s)" % (doc["path"], miss["line"], miss["token"], miss["why"]))
    if report["bad_allow_lines"]:
        lines.append("trace-allow.txt: lines %s have no reason and were ignored"
                     % ", ".join(map(str, report["bad_allow_lines"])))
    n_docs = len(report["documents"])
    if not n_docs:
        lines.append("TRACE FAIL: no documents matched; nothing was checked")
    elif not report["sources"]:
        lines.append("TRACE FAIL: no source files matched; nothing can be traced")
    elif report["unmatched"]:
        lines.append("TRACE FAIL: %d of %d numbers in %d documents have no source"
                     % (report["unmatched"], report["checked"], n_docs))
    else:
        lines.append("TRACE PASS: %d numbers in %d documents traced to %d source files "
                     "(%d bound to a named source)"
                     % (report["checked"], n_docs, report["sources"], report["bound"]))
    return "\n".join(lines)


def ok(report):
    return bool(report["documents"]) and bool(report["sources"]) and not report["unmatched"]
