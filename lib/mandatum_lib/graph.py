"""The code graph: files, definitions, headings and tables, and the edges between them.

Python is read with the `ast` module. JavaScript, TypeScript, Go, Rust, Ruby and Java
are read with patterns, not syntax trees. Markdown gives headings, links and backtick
mentions; SQL gives tables and foreign keys. Every edge says whether the source states it
(EXTRACTED) or Mandatum resolved it (INFERRED), and names its file and line, so an answer
can be checked by opening one line. The output is deterministic: the same files give a
byte-identical graph.json."""
from __future__ import annotations

import ast
import json
import os
import posixpath
import re
from collections import Counter, deque
from urllib.parse import unquote

from . import __version__, state

SCHEMA_VERSION = 1
MAX_FILES = 5000
MAX_BYTES = 1_000_000
KINDS = ("file", "class", "function", "doc_section", "table")
EDGE_KINDS = ("defines", "imports", "inherits", "calls", "references", "mentions")
SKIP_DIRS = {".git", ".hg", ".svn", "node_modules", ".venv", "venv", "env", ".env", "__pycache__",
             ".mypy_cache", ".pytest_cache", ".ruff_cache", ".tox", ".nox", ".cache", ".turbo",
             ".next", ".nuxt", ".svelte-kit", ".parcel-cache", ".gradle", ".idea", ".mandatum",
             "mandatum-graph", "graphify-out", "site-packages", "htmlcov"}
LANGS = {".py": "python", ".js": "js", ".mjs": "js", ".cjs": "js", ".jsx": "js", ".ts": "js",
         ".tsx": "js", ".mts": "js", ".cts": "js", ".go": "go", ".rs": "rust", ".rb": "ruby",
         ".java": "java", ".md": "markdown", ".markdown": "markdown", ".sql": "sql"}
LANG_NAMES = {"python": "Python", "js": "JavaScript and TypeScript", "go": "Go", "rust": "Rust",
              "ruby": "Ruby", "java": "Java", "markdown": "Markdown", "sql": "SQL"}
HOW_READ = {
    "python": "the standard `ast` module: definitions, imports and inheritance are exact. "
              "Calls are resolved by name within the module and through imports (INFERRED); a "
              "call through a variable or an object attribute is not seen.",
    "js": "patterns, not a syntax tree: `import`, `export ... from`, `require()` and "
          "`import()` with a relative path, and definitions that start a line. A call to a "
          "function defined at the top of the same file, or imported from one by name, is "
          "resolved by name (INFERRED), and the caller is taken to be the nearest definition "
          "above the call; method calls (`obj.f()`) are not seen.",
    "go": "patterns: import paths under the module named in go.mod, and top-level `func` "
          "and `type` lines.",
    "rust": "patterns: `mod` and `use crate::`/`super::`/`self::` paths, and `fn`, `struct`, "
            "`enum` and `trait` lines (methods inside `impl` blocks too).",
    "ruby": "patterns: `require_relative` and `require` with a path, and `class`, `module` and "
            "`def` lines.",
    "java": "patterns: single-type `import` lines, and class, interface, enum and method "
            "declarations.",
    "markdown": "headings, links to tracked files, and names in backticks that match exactly "
                "one definition (INFERRED).",
    "sql": "`CREATE TABLE` statements and their `REFERENCES` clauses, also inside `ALTER "
           "TABLE`.",
}
ASK_GRAPHIFY = ("A Graphify graph is present (graphify-out/graph.json). `graphify explain`, "
                "`graphify path` and `graphify query` give richer results for other languages "
                "and for media; Mandatum does not read that file.")


# ----------------------------------------------------------------------------- files

def list_files(root, max_files=MAX_FILES):
    """(relative paths, notes). Tracked files in a git repository, otherwise a walk of the
    tree that skips version control, dependencies, virtual environments and caches."""
    notes = []
    inside = state.git(root, "rev-parse", "--is-inside-work-tree") == "true"
    if inside:
        out = state.git(root, "ls-files", "-z")
        rels = [r for r in out.split("\0") if r]
    else:
        rels = []
        for here, dirs, names in os.walk(root):
            dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not d.endswith(".egg-info"))
            rel_here = os.path.relpath(here, root)
            for name in names:
                rels.append(name if rel_here == "." else posixpath.join(
                    rel_here.replace(os.sep, "/"), name))
            if len(rels) > max_files * 4:
                break
    rels = sorted(set(r for r in rels if not any(p in SKIP_DIRS for p in r.split("/")[:-1])))
    if len(rels) > max_files:
        notes.append("%d files listed; only the first %d (in path order) were read "
                     "(`graph.max_files` in config.json)." % (len(rels), max_files))
        rels = rels[:max_files]
    return rels, notes


def language(rel, root):
    lang = LANGS.get(posixpath.splitext(rel)[1].lower())
    if lang is None and "." not in posixpath.basename(rel):
        # an extensionless script such as bin/tool with a python shebang
        try:
            with open(os.path.join(root, rel), "rb") as fh:
                first = fh.readline(200)
            if first.startswith(b"#!") and b"python" in first:
                lang = "python"
        except OSError:
            pass
    return lang


def read_text(full):
    """The file's text, or None for a binary file."""
    try:
        with open(full, "rb") as fh:
            data = fh.read(MAX_BYTES + 1)
    except OSError:
        return None
    if b"\0" in data[:8192]:
        return None
    return data.decode("utf-8", errors="replace")


def line_at(text, offset):
    return text.count("\n", 0, offset) + 1


# ----------------------------------------------------------------------------- the graph

class Builder:
    """Accumulates nodes and edges; an edge seen twice keeps its first evidence and a count."""

    def __init__(self, root, rels):
        self.root = root
        self.rels = rels
        self.tracked = set(rels)
        self.nodes = {}
        self.edges = {}
        self.notes = []
        self.langs = Counter()
        self.py = {}  # rel -> parsed Python module facts
        self.js = {}  # rel -> [(line, kind, name, node)] for JavaScript and TypeScript
        self.bases = {}  # class node -> base class nodes the graph resolved
        self.md = {}  # rel -> [(line, section node)]
        self.tables = {}  # table name -> table nodes
        self.go_mods = None
        self.unique_names = None
        self.py_index = {}
        for r in rels:
            if r.endswith(".py"):
                stem = posixpath.basename(r)[:-3]
                key = posixpath.basename(posixpath.dirname(r)) if stem == "__init__" else stem
                self.py_index.setdefault(key, []).append(r)

    def node(self, kind, name, rel, line, key=None):
        nid = "%s:%s" % (kind, rel) if kind == "file" else "%s:%s:%s" % (kind, rel, key or name)
        base, n = nid, 2
        while nid in self.nodes and kind != "file":
            nid, n = "%s@%d" % (base, n), n + 1
        if nid not in self.nodes:
            self.nodes[nid] = {"id": nid, "kind": kind, "name": name, "file": rel, "line": line}
        return nid

    def file_node(self, rel):
        return self.node("file", rel, rel, 1)

    def edge(self, kind, source, target, confidence, rel, line, what):
        if source == target:
            return
        key = (kind, source, target)
        old = self.edges.get(key)
        if old is None:
            self.edges[key] = {"kind": kind, "source": source, "target": target,
                               "confidence": confidence, "why": "%s:%d %s" % (rel, line, what),
                               "_lines": [line]}
        elif line not in old["_lines"]:
            old["_lines"].append(line)


def build(root, max_files=MAX_FILES):
    """The whole graph as a dict ready for graph.json."""
    rels, notes = list_files(root, max_files)
    b = Builder(root, rels)
    b.notes.extend(notes)
    texts = {}
    for rel in rels:
        lang = language(rel, root)
        if lang is None:
            continue
        full = os.path.join(root, rel)
        try:
            size = os.path.getsize(full)
        except OSError:
            continue
        b.file_node(rel)
        if size > MAX_BYTES:
            b.notes.append("%s is over 1 MB and was not read." % rel)
            continue
        text = read_text(full)
        if text is None:
            continue
        b.langs[lang] += 1
        texts[rel] = (lang, text)
    # definitions first, so every resolution below sees all of them
    for rel, (lang, text) in sorted(texts.items()):
        if lang == "python":
            py_collect(b, rel, text)
        elif lang == "markdown":
            md_collect(b, rel, text)
        elif lang == "sql":
            sql_collect(b, rel, text)
        else:
            PATTERN_COLLECT[lang](b, rel, text)
    for rel in sorted(b.py):
        py_imports(b, rel)
    for rel in sorted(b.py):
        py_bases(b, rel)
    for rel in sorted(b.py):
        py_calls(b, rel)
    for rel, (lang, text) in sorted(texts.items()):
        if lang == "markdown":
            md_resolve(b, rel, text)
        elif lang == "sql":
            sql_resolve(b, rel, text)
        elif lang in PATTERN_RESOLVE:
            PATTERN_RESOLVE[lang](b, rel, text)
    return finish(b)


# ----------------------------------------------------------------------------- Python

def dotted(expr):
    """`a.b.c` for a chain of names and attributes, else None."""
    parts = []
    while isinstance(expr, ast.Attribute):
        parts.append(expr.attr)
        expr = expr.value
    if isinstance(expr, ast.Name):
        parts.append(expr.id)
        return ".".join(reversed(parts))
    return None


def py_module_file(b, rel, module, level):
    """The tracked file a module name points to, or None."""
    if level:
        base = posixpath.dirname(rel)
        for _ in range(level - 1):
            base = posixpath.dirname(base)
        parts = [p for p in (module or "").split(".") if p]
        stem = posixpath.join(base, *parts) if parts else base
        for cand in (stem + ".py", posixpath.join(stem, "__init__.py")):
            if cand in b.tracked:
                return cand
        return None
    tail = module.replace(".", "/")
    hits = [r for r in b.py_index.get(tail.split("/")[-1], ())
            if r == tail + ".py" or r.endswith("/" + tail + ".py")
            or r == tail + "/__init__.py" or r.endswith("/" + tail + "/__init__.py")]
    if not hits:
        return None
    here = posixpath.dirname(rel)

    def closeness(r):
        common = posixpath.commonprefix([here + "/", posixpath.dirname(r) + "/"])
        return (-common.count("/"), r.count("/"), r)
    return sorted(hits, key=closeness)[0]


def py_collect(b, rel, text):
    fid = b.file_node(rel)
    try:
        tree = ast.parse(text, filename=rel)
    except (SyntaxError, ValueError, RecursionError, MemoryError) as exc:
        where = getattr(exc, "lineno", None)
        b.notes.append("%s%s could not be parsed as Python (%s); only its file node is in "
                       "the graph." % (rel, ":%d" % where if where else "",
                                       type(exc).__name__))
        return
    facts = {"defs": {}, "classes": {}, "bases": [], "calls": [], "imports": [], "file": fid}
    b.py[rel] = facts

    def visit(node, owner, cls, fn):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef) and fn is None:
                qual = "%s.%s" % (cls, child.name) if cls else child.name
                cid = b.node("class", qual, rel, child.lineno)
                facts["defs"][qual] = cid
                facts["classes"][qual] = cid
                b.edge("defines", owner, cid, "EXTRACTED", rel, child.lineno, "defines " + qual)
                for base in child.bases:
                    name = dotted(base)
                    if name:
                        facts["bases"].append((cid, qual, name, child.lineno))
                visit(child, cid, qual, None)
            elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) and fn is None:
                qual = "%s.%s" % (cls, child.name) if cls else child.name
                did = b.node("function", qual, rel, child.lineno)
                facts["defs"].setdefault(qual, did)
                b.edge("defines", owner, did, "EXTRACTED", rel, child.lineno, "defines " + qual)
                visit(child, did, cls, did)
            else:
                if isinstance(child, ast.Call):
                    name = dotted(child.func)
                    if name:
                        facts["calls"].append((fn or owner, name, child.lineno, cls))
                elif isinstance(child, ast.Import):
                    for alias in child.names:
                        facts["imports"].append((child.lineno, alias.name, 0, None, alias.asname))
                elif isinstance(child, ast.ImportFrom):
                    for alias in child.names:
                        facts["imports"].append((child.lineno, child.module, child.level,
                                                 alias.name, alias.asname))
                visit(child, owner, cls, fn)

    visit(tree, fid, None, None)


def py_imports(b, rel):
    """Import edges, and the names each import binds in the module."""
    facts = b.py[rel]
    fid = facts["file"]
    binds = {}
    for line, module, level, name, asname in facts["imports"]:
        written = "." * level + (module or "")
        if name is None:  # import a.b [as m]
            target = py_module_file(b, rel, module, 0)
            if target:
                b.edge("imports", fid, b.file_node(target), "EXTRACTED", rel, line,
                       "imports " + module)
                binds[asname or module] = ("module", target)
                top = module.split(".")[0]
                if not asname and top != module:
                    t2 = py_module_file(b, rel, top, 0)
                    if t2:
                        binds.setdefault(top, ("module", t2))
            continue
        if name == "*":
            target = py_module_file(b, rel, module, level)
            if target:
                b.edge("imports", fid, b.file_node(target), "EXTRACTED", rel, line,
                       "imports * from " + written)
            continue
        sub = py_module_file(b, rel, ((module + ".") if module else "") + name, level)
        if sub:
            b.edge("imports", fid, b.file_node(sub), "EXTRACTED", rel, line,
                   "imports %s from %s" % (name, written or "."))
            binds[asname or name] = ("module", sub)
            continue
        target = py_module_file(b, rel, module, level)
        if target:
            b.edge("imports", fid, b.file_node(target), "EXTRACTED", rel, line,
                   "imports %s from %s" % (name, written))
            binds[asname or name] = ("name", target, name)
    facts["binds"] = binds


def py_bases(b, rel):
    for cid, qual, name, line in b.py[rel]["bases"]:
        target = py_lookup(b, rel, name, None)
        if target and target != cid and b.nodes[target]["kind"] == "class":
            same = b.nodes[target]["file"] == rel
            b.edge("inherits", cid, target, "EXTRACTED" if same else "INFERRED", rel, line,
                   "%s inherits %s" % (qual, name))
            b.bases.setdefault(cid, []).append(target)


def py_calls(b, rel):
    for source, name, line, cls in b.py[rel]["calls"]:
        target = py_lookup(b, rel, name, cls)
        if target and b.nodes[target]["kind"] in ("function", "class"):
            b.edge("calls", source, target, "INFERRED", rel, line, "calls %s" % name)


def py_lookup(b, rel, name, cls, depth=0):
    """The node a dotted name used in `rel` refers to, or None."""
    facts = b.py.get(rel)
    if facts is None or depth > 4:
        return None
    defs = facts["defs"]
    parts = name.split(".")
    if parts[0] in ("self", "cls") and cls and len(parts) == 2:
        return py_method(b, rel, cls, parts[1], 0)
    if name in defs:
        return defs[name]
    binds = facts.get("binds", {})
    for cut in range(len(parts), 0, -1):
        head, rest = ".".join(parts[:cut]), ".".join(parts[cut:])
        bound = binds.get(head)
        if bound is None:
            continue
        if bound[0] == "module":
            return py_lookup(b, bound[1], rest, None, depth + 1) if rest else None
        return py_lookup(b, bound[1], bound[2] + ("." + rest if rest else ""), None, depth + 1)
    return None


def py_method(b, rel, cls, method, depth):
    """A method of class `cls` in `rel`, looked up through the bases the graph resolved."""
    facts = b.py.get(rel)
    if facts is None or depth > 5:
        return None
    hit = facts["defs"].get("%s.%s" % (cls, method))
    if hit:
        return hit
    for base in b.bases.get(facts["classes"].get(cls), []):
        node = b.nodes[base]
        hit = py_method(b, node["file"], node["name"], method, depth + 1)
        if hit:
            return hit
    return None


# ----------------------------------------------------------------------------- pattern languages

JS_IMPORT = re.compile(r"""(?:\bfrom\s*|\bimport\s*\(?\s*|\brequire\s*\(\s*)(['"])([^'"\n]+)\1""")
JS_DEFS = [
    (re.compile(r"^(?:export\s+)?(?:default\s+)?(?:abstract\s+)?class\s+([A-Za-z_$][\w$]*)", re.M),
     "class"),
    (re.compile(r"^(?:export\s+)?(?:declare\s+)?(?:interface|enum)\s+([A-Za-z_$][\w$]*)", re.M),
     "class"),
    (re.compile(r"^(?:export\s+)?type\s+([A-Za-z_$][\w$]*)\s*(?:<[^=]*>)?\s*=", re.M), "class"),
    (re.compile(r"^(?:export\s+)?(?:default\s+)?(?:async\s+)?function\s*\*?\s*([A-Za-z_$][\w$]*)",
                re.M), "function"),
    (re.compile(r"^(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*(?::[^=]+)?=\s*"
                r"(?:async\s+)?(?:function\b|\([^)]*\)\s*(?::[^=]+)?=>|[A-Za-z_$][\w$]*\s*=>)",
                re.M), "function"),
]
JS_EXTS = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".mts", ".cts")


def defs_from(b, rel, text, patterns):
    """Add the definitions the patterns find; returns [(line, kind, name, node)]."""
    fid = b.file_node(rel)
    found, out = [], []
    for pat, kind in patterns:
        for m in pat.finditer(text):
            found.append((m.start(), kind, m.group(1)))
    for start, kind, name in sorted(found):
        line = line_at(text, start)
        nid = b.node(kind, name, rel, line)
        b.edge("defines", fid, nid, "EXTRACTED", rel, line, "defines " + name)
        out.append((line, kind, name, nid))
    return out


def js_collect(b, rel, text):
    b.js.setdefault(rel, defs_from(b, rel, text, JS_DEFS))


def js_target(b, rel, spec):
    if not spec.startswith((".", "/")):
        return None  # a package, not a file of this project
    base = spec.lstrip("/") if spec.startswith("/") else posixpath.join(posixpath.dirname(rel), spec)
    p = posixpath.normpath(base)
    stem, ext = posixpath.splitext(p)
    cands = [p] + [p + e for e in JS_EXTS] + [posixpath.join(p, "index" + e) for e in JS_EXTS]
    if ext in (".js", ".jsx", ".mjs", ".cjs"):
        cands += [stem + e for e in (".ts", ".tsx", ".mts", ".cts")]
    return next((c for c in cands if c in b.tracked), None)


JS_NAMED_IMPORT = re.compile(r"""\bimport\s+(?:type\s+)?(?:[A-Za-z_$][\w$]*\s*,\s*)?\{([^}]*)\}\s*"""
                             r"""from\s*(['"])([^'"\n]+)\2""")
JS_CALL = re.compile(r"(?<![\w$.])([A-Za-z_$][\w$]*)\s*(?:<[^<>()]*>)?\s*\(")
JS_NOT_CALLS = {"if", "for", "while", "switch", "catch", "function", "return", "typeof", "new",
                "await", "super", "import", "require", "yield", "void", "delete", "in", "of"}


def js_strip(text):
    """The text with comments and string contents blanked out, line numbers kept."""
    def blank(m):
        return re.sub(r"[^\n]", " ", m.group(0))
    return re.sub(r"/\*.*?\*/|//[^\n]*|'(?:\\.|[^'\\\n])*'|\"(?:\\.|[^\"\\\n])*\"|`(?:\\.|[^`\\])*`",
                  blank, text, flags=re.S)


def js_resolve(b, rel, text):
    fid = b.file_node(rel)
    for m in JS_IMPORT.finditer(text):
        target = js_target(b, rel, m.group(2))
        if target:
            b.edge("imports", fid, b.file_node(target), "EXTRACTED", rel, line_at(text, m.start()),
                   "imports '%s'" % m.group(2))
    js_calls(b, rel, text)


def js_calls(b, rel, text):
    """Calls by name: to a function defined at the top of this file, or imported from
    another file of the project by name. INFERRED: a pattern, not a syntax tree."""
    defs = b.js.get(rel, [])
    known = {name: nid for _, kind, name, nid in defs if kind == "function"}
    for m in JS_NAMED_IMPORT.finditer(text):
        target = js_target(b, rel, m.group(3))
        if not target:
            continue
        theirs = {name: nid for _, kind, name, nid in b.js.get(target, []) if kind == "function"}
        for item in m.group(1).split(","):
            item = item.strip()
            if not item or item.startswith("type "):
                continue
            src, _, local = item.partition(" as ")
            src, local = src.strip(), (local or src).strip()
            if src in theirs and local not in known:
                known[local] = theirs[src]
    if not known:
        return
    starts = sorted((line, nid, name) for line, kind, name, nid in defs if kind == "function")
    fid = b.file_node(rel)
    clean = js_strip(text)
    for m in JS_CALL.finditer(clean):
        name = m.group(1)
        if name in JS_NOT_CALLS or name not in known:
            continue
        line = line_at(clean, m.start())
        here = [d for d in starts if d[0] <= line]
        if here and here[-1][0] == line and here[-1][2] == name:
            continue  # the definition's own line: `function name(`
        source = here[-1][1] if here else fid
        b.edge("calls", source, known[name], "INFERRED", rel, line, "calls %s" % name)


GO_DEFS = [
    (re.compile(r"^func\s+\(\s*\w*\s*\*?\s*(\w+)(?:\[[^\]]*\])?\s*\)\s*(\w+)", re.M), "method"),
    (re.compile(r"^func\s+(\w+)", re.M), "function"),
    (re.compile(r"^type\s+(\w+)", re.M), "class"),
]


def go_collect(b, rel, text):
    fid = b.file_node(rel)
    found = []
    for pat, kind in GO_DEFS:
        for m in pat.finditer(text):
            if kind == "method":
                found.append((m.start(), "function", "%s.%s" % (m.group(1), m.group(2))))
            else:
                found.append((m.start(), kind, m.group(1)))
    for start, kind, name in sorted(found):
        line = line_at(text, start)
        b.edge("defines", fid, b.node(kind, name, rel, line), "EXTRACTED", rel, line,
               "defines " + name)


def go_modules(b):
    if b.go_mods is None:
        mods = []
        for r in sorted(b.tracked):
            if posixpath.basename(r) == "go.mod":
                text = read_text(os.path.join(b.root, r)) or ""
                m = re.search(r"^module\s+(\S+)", text, re.M)
                if m:
                    mods.append((posixpath.dirname(r), m.group(1)))
        b.go_mods = mods
    return b.go_mods


def go_resolve(b, rel, text):
    fid = b.file_node(rel)
    specs = []
    for m in re.finditer(r"^import\s+(?:[\w.]+\s+)?\"([^\"]+)\"", text, re.M):
        specs.append((m.start(), m.group(1)))
    for block in re.finditer(r"^import\s*\((.*?)\)", text, re.M | re.S):
        for m in re.finditer(r"\"([^\"]+)\"", block.group(1)):
            specs.append((block.start(1) + m.start(), m.group(1)))
    for start, spec in sorted(specs):
        for moddir, mod in go_modules(b):
            if spec != mod and not spec.startswith(mod + "/"):
                continue
            pkg = posixpath.normpath(posixpath.join(moddir, spec[len(mod) + 1:]))
            pkg = "" if pkg == "." else pkg
            for r in sorted(b.tracked):
                if (r.endswith(".go") and not r.endswith("_test.go")
                        and posixpath.dirname(r) == pkg and r != rel):
                    b.edge("imports", fid, b.file_node(r), "EXTRACTED", rel,
                           line_at(text, start), 'imports "%s"' % spec)


RS_VIS = r"(?:pub(?:\([^)]*\))?\s+)?"
RS_FN = re.compile(r"^(\s*)" + RS_VIS + r"(?:const\s+)?(?:async\s+)?(?:unsafe\s+)?(?:extern\s+\"[^\"]*\"\s+)?fn\s+(\w+)")
RS_TYPE = re.compile(r"^" + RS_VIS + r"(struct|enum|trait|union|type)\s+(\w+)")
RS_IMPL = re.compile(r"^impl(?:<[^>]*>)?\s+(?:[\w:<>, ]+?\s+for\s+)?([\w:]+)")


def rust_collect(b, rel, text):
    fid = b.file_node(rel)
    impl = None
    for i, line in enumerate(text.split("\n"), 1):
        m = RS_IMPL.match(line)
        if m:
            impl = m.group(1).split("::")[-1]
            continue
        if line.startswith("}"):
            impl = None
        m = RS_TYPE.match(line)
        if m:
            b.edge("defines", fid, b.node("class", m.group(2), rel, i), "EXTRACTED", rel, i,
                   "defines " + m.group(2))
            continue
        m = RS_FN.match(line)
        if m and (not m.group(1) or impl):
            name = "%s.%s" % (impl, m.group(2)) if m.group(1) and impl else m.group(2)
            b.edge("defines", fid, b.node("function", name, rel, i), "EXTRACTED", rel, i,
                   "defines " + name)


def rust_module_dir(rel):
    """The directory that holds the children of the module defined by `rel`."""
    d, base = posixpath.dirname(rel), posixpath.basename(rel)
    if base in ("lib.rs", "main.rs", "mod.rs"):
        return d
    return posixpath.join(d, base[:-3])


def rust_crate_root(b, rel):
    d = posixpath.dirname(rel)
    while True:
        if any(posixpath.join(d, name) in b.tracked for name in ("lib.rs", "main.rs")):
            return d
        if not d:
            return None
        d = posixpath.dirname(d)


def rust_find(b, base, segs):
    for cut in range(len(segs), 0, -1):
        stem = posixpath.join(base, *segs[:cut]) if base else posixpath.join(*segs[:cut])
        for cand in (stem + ".rs", posixpath.join(stem, "mod.rs")):
            if cand in b.tracked:
                return cand
    return None


def rust_resolve(b, rel, text):
    fid = b.file_node(rel)
    for m in re.finditer(r"^\s*" + RS_VIS + r"mod\s+(\w+)\s*;", text, re.M):
        target = rust_find(b, rust_module_dir(rel), [m.group(1)])
        if target:
            b.edge("imports", fid, b.file_node(target), "EXTRACTED", rel,
                   line_at(text, m.start()), "declares mod " + m.group(1))
    for m in re.finditer(r"^\s*" + RS_VIS + r"use\s+((?:crate|super|self)(?:::\w+)+)", text, re.M):
        segs = m.group(1).split("::")
        if segs[0] == "crate":
            base = rust_crate_root(b, rel)
        elif segs[0] == "self":
            base = rust_module_dir(rel)
        else:
            base = posixpath.dirname(rust_module_dir(rel))
        if base is None:
            continue
        target = rust_find(b, base, segs[1:])
        if target and target != rel:
            b.edge("imports", fid, b.file_node(target), "EXTRACTED", rel,
                   line_at(text, m.start()), "uses " + m.group(1))


RB_DEF = re.compile(r"^(\s*)(class|module|def)\s+(?:self\.)?([A-Za-z_][\w:]*[?!=]?)")


def ruby_collect(b, rel, text):
    fid = b.file_node(rel)
    stack = []  # (indent, name)
    for i, line in enumerate(text.split("\n"), 1):
        m = RB_DEF.match(line)
        if not m:
            continue
        indent = len(m.group(1).expandtabs(2))
        while stack and stack[-1][0] >= indent:
            stack.pop()
        if m.group(2) == "def":
            name = "%s.%s" % (stack[-1][1], m.group(3)) if stack else m.group(3)
            b.edge("defines", fid, b.node("function", name, rel, i), "EXTRACTED", rel, i,
                   "defines " + name)
        else:
            name = "%s.%s" % (stack[-1][1], m.group(3)) if stack else m.group(3)
            b.edge("defines", fid, b.node("class", name, rel, i), "EXTRACTED", rel, i,
                   "defines " + name)
            stack.append((indent, name))


def ruby_resolve(b, rel, text):
    fid = b.file_node(rel)
    for m in re.finditer(r"^\s*(require_relative|require|load)\s*\(?\s*(['\"])([^'\"]+)\2",
                         text, re.M):
        spec = m.group(3)
        spec_rb = spec if spec.endswith(".rb") else spec + ".rb"
        if m.group(1) == "require_relative":
            cands = [posixpath.normpath(posixpath.join(posixpath.dirname(rel), spec_rb))]
        else:
            cands = [spec_rb, "lib/" + spec_rb] + sorted(
                r for r in b.tracked if r.endswith("/" + spec_rb))
        target = next((c for c in cands if c in b.tracked), None)
        if target:
            b.edge("imports", fid, b.file_node(target), "EXTRACTED", rel,
                   line_at(text, m.start()), "%s '%s'" % (m.group(1), spec))


JAVA_TYPE = re.compile(r"^(\s*)(?:(?:public|protected|private|abstract|final|static|sealed|"
                       r"non-sealed|strictfp)\s+)*(?:class|interface|enum|record|@interface)\s+"
                       r"(\w+)")
JAVA_METHOD = re.compile(r"^\s+(?:@\w+\s+)*(?:(?:public|protected|private|static|final|abstract|"
                         r"synchronized|native|default)\s+)+(?:<[^>]+>\s+)?[\w<>\[\],.? ]+?\s+"
                         r"(\w+)\s*\(")


def java_collect(b, rel, text):
    fid = b.file_node(rel)
    outer = None
    for i, line in enumerate(text.split("\n"), 1):
        m = JAVA_TYPE.match(line)
        if m:
            name = m.group(2) if not m.group(1) or not outer else "%s.%s" % (outer, m.group(2))
            if not m.group(1):
                outer = m.group(2)
            b.edge("defines", fid, b.node("class", name, rel, i), "EXTRACTED", rel, i,
                   "defines " + name)
            continue
        m = JAVA_METHOD.match(line)
        if m and outer and m.group(1) not in ("if", "for", "while", "switch", "return", "new"):
            name = "%s.%s" % (outer, m.group(1))
            b.edge("defines", fid, b.node("function", name, rel, i), "EXTRACTED", rel, i,
                   "defines " + name)


def java_resolve(b, rel, text):
    fid = b.file_node(rel)
    for m in re.finditer(r"^import\s+(static\s+)?([\w.]+)\s*;", text, re.M):
        parts = m.group(2).split(".")
        if m.group(1):
            parts = parts[:-1]
        tail = "/".join(parts) + ".java"
        hits = sorted(r for r in b.tracked if r == tail or r.endswith("/" + tail))
        if hits:
            b.edge("imports", fid, b.file_node(hits[0]), "EXTRACTED", rel,
                   line_at(text, m.start()), "imports " + m.group(2))


PATTERN_COLLECT = {"js": js_collect, "go": go_collect, "rust": rust_collect,
                   "ruby": ruby_collect, "java": java_collect}
PATTERN_RESOLVE = {"js": js_resolve, "go": go_resolve, "rust": rust_resolve,
                   "ruby": ruby_resolve, "java": java_resolve}


# ----------------------------------------------------------------------------- Markdown

MD_HEADING = re.compile(r"^ {0,3}(#{1,6})\s+(.+?)\s*#*\s*$")
MD_FENCE = re.compile(r"^ {0,3}(```|~~~)")
MD_LINK = re.compile(r"!?\[[^\]]*\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)"
                     r"|\b(?:href|src|srcset)=\"([^\"]+)\"")
MD_CODE = re.compile(r"(`+)([^`\n]+?)\1")


def md_lines(text):
    """(line number, line, inside a fenced block) for each line."""
    fenced = False
    for i, line in enumerate(text.split("\n"), 1):
        if MD_FENCE.match(line):
            fenced = not fenced
            yield i, line, True
            continue
        yield i, line, fenced


def md_collect(b, rel, text):
    fid = b.file_node(rel)
    sections = []
    seen = Counter()
    for i, line, fenced in md_lines(text):
        m = None if fenced else MD_HEADING.match(line)
        if not m:
            continue
        title = re.sub(r"[`*_]|\[([^\]]*)\]\([^)]*\)", lambda x: x.group(1) or "", m.group(2))
        title = title.strip() or m.group(2).strip()
        slug = re.sub(r"[^\w\- ]", "", title.lower()).strip().replace(" ", "-") or "section"
        seen[slug] += 1
        key = slug if seen[slug] == 1 else "%s-%d" % (slug, seen[slug] - 1)
        sid = b.node("doc_section", title, rel, i, key)
        b.edge("defines", fid, sid, "EXTRACTED", rel, i, "has the heading \"%s\"" % title)
        sections.append((i, sid))
    b.md[rel] = sections


def md_link_target(b, rel, href):
    href = href.split()[0] if href.strip() else href
    if re.match(r"^[a-zA-Z][\w+.-]*:", href) or href.startswith(("#", "//")):
        return None
    href = unquote(href.split("#")[0].split("?")[0])
    if not href:
        return None
    p = posixpath.normpath(href.lstrip("/") if href.startswith("/")
                           else posixpath.join(posixpath.dirname(rel), href))
    return p if p in b.tracked and p != rel else None


def code_names(b):
    """name -> node id for names that point at exactly one definition or tracked file."""
    if b.unique_names is None:
        full, short = {}, {}
        for nid, n in b.nodes.items():
            if n["kind"] in ("class", "function", "table"):
                full.setdefault(n["name"], []).append(nid)
                short.setdefault(n["name"].split(".")[-1], []).append(nid)
        names = {k: v[0] for k, v in short.items() if len(v) == 1 and k not in full}
        names.update({k: v[0] for k, v in full.items() if len(v) == 1})
        b.unique_names = {k: v for k, v in names.items() if len(k) >= 3}
    return b.unique_names


def md_resolve(b, rel, text):
    fid = b.file_node(rel)
    sections = b.md.get(rel, [])
    names = code_names(b)
    current = fid
    pos = 0
    for i, line, fenced in md_lines(text):
        while pos < len(sections) and sections[pos][0] <= i:
            current = sections[pos][1]
            pos += 1
        if fenced:
            continue
        for m in MD_LINK.finditer(line):
            for href in (m.group(1) or m.group(2) or "").split(","):
                target = md_link_target(b, rel, href.strip())
                if target:
                    b.edge("references", fid, b.file_node(target), "EXTRACTED", rel, i,
                           "links to " + target)
        for m in MD_CODE.finditer(line):
            raw = m.group(2).strip()
            word = raw[:-2] if raw.endswith("()") else raw
            if word in b.tracked and word != rel:
                b.edge("mentions", current, b.file_node(word), "INFERRED", rel, i,
                       "names `%s` in backticks" % raw)
            elif word in names and looks_like_code(raw):
                b.edge("mentions", current, names[word], "INFERRED", rel, i,
                       "names `%s` in backticks" % raw)


def looks_like_code(word):
    """A plain lowercase word in backticks is as often a setting or a value as a function,
    so it counts only when written as a call, `name()`."""
    if not re.match(r"^[A-Za-z_][\w.]*(\(\))?$", word):
        return False
    return word.endswith("()") or "_" in word or "." in word or word[1:] != word[1:].lower()


# ----------------------------------------------------------------------------- SQL

SQL_NAME = r"((?:[`\"\[]?[\w$]+[`\"\]]?\.)*[`\"\[]?[\w$]+[`\"\]]?)"
SQL_CREATE = re.compile(r"\bCREATE\s+(?:OR\s+REPLACE\s+)?(?:(?:GLOBAL|LOCAL)\s+)?(?:TEMP(?:ORARY)?\s+)?"
                        r"(?:UNLOGGED\s+)?TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?" + SQL_NAME, re.I)
SQL_ALTER = re.compile(r"\bALTER\s+TABLE\s+(?:ONLY\s+)?(?:IF\s+EXISTS\s+)?" + SQL_NAME
                       + r"([^;]*)", re.I)
SQL_REF = re.compile(r"\bREFERENCES\s+" + SQL_NAME, re.I)


def sql_clean(text):
    """The text with comments blanked out, line numbers kept."""
    def blank(m):
        return re.sub(r"[^\n]", " ", m.group(0))
    return re.sub(r"--[^\n]*|/\*.*?\*/", blank, text, flags=re.S)


def sql_name(raw):
    return re.sub(r"[`\"\[\]]", "", raw).split(".")[-1].lower()


def sql_tables(text):
    """(name, offset, body, body offset) for each CREATE TABLE."""
    out = []
    for m in SQL_CREATE.finditer(text):
        start = text.find("(", m.end())
        depth, end = 0, len(text)
        for j in range(start, len(text)) if start >= 0 else ():
            if text[j] == "(":
                depth += 1
            elif text[j] == ")":
                depth -= 1
                if depth == 0:
                    end = j
                    break
        body = text[start:end] if start >= 0 else ""
        out.append((sql_name(m.group(1)), m.start(), body, max(start, 0)))
    return out


def sql_collect(b, rel, text):
    fid = b.file_node(rel)
    clean = sql_clean(text)
    for name, start, _, _ in sql_tables(clean):
        line = line_at(clean, start)
        tid = b.node("table", name, rel, line)
        b.edge("defines", fid, tid, "EXTRACTED", rel, line, "creates table " + name)
        b.tables.setdefault(name, []).append(tid)


def sql_table(b, rel, name):
    """(table node, confidence) for a table name used in `rel`."""
    hits = sorted(b.tables.get(name, []))
    same = [h for h in hits if b.nodes[h]["file"] == rel]
    if same:
        return same[0], "EXTRACTED"
    if len(hits) == 1:
        return hits[0], "EXTRACTED"
    return (hits[0], "INFERRED") if hits else (None, None)


def sql_resolve(b, rel, text):
    clean = sql_clean(text)
    pairs = sql_tables(clean) + [(sql_name(m.group(1)), m.start(), m.group(2), m.start(2))
                                 for m in SQL_ALTER.finditer(clean)]
    for name, _, body, base in pairs:
        src, _ = sql_table(b, rel, name)
        if src is None:
            continue
        for r in SQL_REF.finditer(body):
            dst_name = sql_name(r.group(1))
            dst, conf = sql_table(b, rel, dst_name)
            if dst:
                b.edge("references", src, dst, conf, rel, line_at(clean, base + r.start()),
                       "%s references %s" % (name, dst_name))


# ----------------------------------------------------------------------------- metrics

def communities(node_ids, edges):
    """Label propagation over the undirected edges other than `defines`. Fixed node order,
    a node keeps its label when it is among the most frequent, otherwise the smallest
    label wins, so the result is deterministic. Nodes with no such edge join the group of
    whatever defines them."""
    index = {n: i for i, n in enumerate(node_ids)}
    nbrs = {n: Counter() for n in node_ids}
    parent = {}
    for e in edges:
        if e["kind"] == "defines":
            parent.setdefault(e["target"], e["source"])
            continue
        nbrs[e["source"]][e["target"]] += 1
        nbrs[e["target"]][e["source"]] += 1
    label = dict(index)
    for _ in range(40):
        changed = False
        for n in node_ids:
            if not nbrs[n]:
                continue
            counts = Counter()
            for m, w in sorted(nbrs[n].items()):
                counts[label[m]] += w
            best = max(counts.values())
            if counts.get(label[n], 0) == best:
                continue
            label[n] = min(l for l, c in counts.items() if c == best)
            changed = True
        if not changed:
            break

    def settle(n, seen=()):
        if nbrs[n] or n not in parent or n in seen:
            return label[n]
        return settle(parent[n], seen + (n,))
    return {n: settle(n) for n in node_ids}


def finish(b):
    """Metrics, ordering and the final dict."""
    for e in b.edges.values():
        more = sorted(e.pop("_lines")[1:])
        if more:
            shown = ", ".join(str(n) for n in more[:3])
            e["why"] += " (also line%s %s%s)" % (
                "s" if len(more) > 1 else "", shown,
                " and %d more" % (len(more) - 3) if len(more) > 3 else "")
    edges = sorted(b.edges.values(), key=lambda e: (e["source"], e["kind"], e["target"]))
    ids = sorted(b.nodes)
    degree, links = Counter(), Counter()
    for e in edges:
        degree[e["source"]] += 1
        degree[e["target"]] += 1
        if e["kind"] != "defines":
            links[e["source"]] += 1
            links[e["target"]] += 1
    groups = {}
    for n, lab in communities(ids, edges).items():
        groups.setdefault(lab, []).append(n)
    ordered = sorted(groups.values(), key=lambda g: (-len(g), min(g)))
    subsystems, used = [], set()
    for k, members in enumerate(ordered):
        hub = sorted(members, key=lambda n: (-links[n], n))[0]
        dirs = Counter(posixpath.dirname(b.nodes[n]["file"]) or "(top level)" for n in members)
        top = sorted(dirs.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
        label = top if top not in used else "%s / %s" % (top, b.nodes[hub]["name"])
        used.add(top)
        subsystems.append({"id": k, "label": label, "size": len(members), "hub": hub})
        for n in members:
            b.nodes[n]["subsystem"] = k
    nodes = []
    for n in ids:
        node = b.nodes[n]
        node["degree"] = degree[n]
        node["links"] = links[n]
        nodes.append(node)
    hubs = [{"id": n, "name": b.nodes[n]["name"], "kind": b.nodes[n]["kind"], "links": links[n]}
            for n in sorted((n for n in ids if links[n]), key=lambda n: (-links[n], n))[:10]]
    count_edges = {}
    for e in edges:
        c = count_edges.setdefault(e["kind"], {"EXTRACTED": 0, "INFERRED": 0})
        c[e["confidence"]] += 1
    return {
        "schema_version": SCHEMA_VERSION,
        "mandatum_version": __version__,
        "project": posixpath.basename(os.path.abspath(b.root)),
        "counts": {
            "files_listed": len(b.rels),
            "files_read": sum(b.langs.values()),
            "languages": dict(sorted(b.langs.items())),
            "nodes": {k: sum(1 for n in nodes if n["kind"] == k) for k in KINDS},
            "edges": {k: count_edges.get(k, {"EXTRACTED": 0, "INFERRED": 0}) for k in EDGE_KINDS},
            "total_nodes": len(nodes), "total_edges": len(edges),
        },
        "notes": sorted(set(b.notes), key=b.notes.index),
        "hubs": hubs,
        "subsystems": subsystems,
        "nodes": nodes,
        "edges": edges,
    }


# ----------------------------------------------------------------------------- output

def dumps(graph):
    return json.dumps(graph, indent=1, sort_keys=True, ensure_ascii=False) + "\n"


def out_dir(project_root):
    """(directory for the output, whether it is inside a Mandatum project)."""
    if project_root:
        return state.path(project_root, "graph"), True
    return os.path.join(os.getcwd(), "mandatum-graph"), False


def write(graph, folder):
    os.makedirs(folder, exist_ok=True)
    files = []
    for name, text in (("graph.json", dumps(graph)), ("GRAPH.md", report(graph)),
                       ("graph.html", viewer(graph))):
        p = os.path.join(folder, name)
        tmp = p + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.replace(tmp, p)
        files.append(p)
    return files


def load(folder):
    """The saved graph, or None."""
    try:
        with open(os.path.join(folder, "graph.json"), encoding="utf-8") as fh:
            data = json.load(fh)
        return data if data.get("schema_version") == SCHEMA_VERSION else None
    except (OSError, ValueError, AttributeError):
        return None


def stale(root, folder, max_files=MAX_FILES):
    """True when a listed file changed after graph.json was written."""
    try:
        built = os.path.getmtime(os.path.join(folder, "graph.json"))
    except OSError:
        return True
    rels, _ = list_files(root, max_files)
    for rel in rels:
        try:
            if os.path.getmtime(os.path.join(root, rel)) > built:
                return True
        except OSError:
            continue
    return False


def where(node):
    return "%s:%d" % (node["file"], node["line"])


def report(g):
    """GRAPH.md: what a person reads in a minute."""
    c = g["counts"]
    by_id = {n["id"]: n for n in g["nodes"]}
    out = ["# Code graph of %s" % g["project"], "",
           "Built by `mandatum graph build` (Mandatum %s) from %d listed files, %d of them read. "
           "Open `graph.html` in a browser to explore it; `mandatum graph explain <name>`, "
           "`path <a> <b>` and `callers <name>` answer from `graph.json`."
           % (g["mandatum_version"], c["files_listed"], c["files_read"]), "",
           "## Counts", "", "| Node kind | Count |", "| --- | --- |"]
    out += ["| %s | %d |" % (k, v) for k, v in c["nodes"].items()]
    out += ["", "| Edge kind | EXTRACTED | INFERRED |", "| --- | --- | --- |"]
    out += ["| %s | %d | %d |" % (k, v["EXTRACTED"], v["INFERRED"]) for k, v in c["edges"].items()]
    out += ["", "EXTRACTED means the source states the link (an import line, a class "
            "statement, a Markdown link). INFERRED means Mandatum resolved it by name, so it "
            "can be wrong. Every edge in `graph.json` names the file and line it comes from.",
            "", "## How each language was read", ""]
    for lang, n in c["languages"].items():
        out.append("- %s (%d files): %s" % (LANG_NAMES[lang], n, HOW_READ[lang]))
    if not c["languages"]:
        out.append("- No file in a supported language was found.")
    out += ["", "## Hubs", "", "The nodes with the most connections, not counting the "
            "definitions a file or class contains.", ""]
    for i, h in enumerate(g["hubs"], 1):
        n = by_id[h["id"]]
        out.append("%d. `%s` (%s, %s): %d connections" % (i, n["name"], n["kind"], where(n),
                                                         h["links"]))
    if not g["hubs"]:
        out.append("No node has a connection besides its definitions.")
    subs = g["subsystems"]
    big = [s for s in subs if s["size"] > 1]
    out += ["", "## Subsystems", "", "Groups of nodes more connected to each other than to "
            "the rest (label propagation). %d groups, %d of them with more than one node."
            % (len(subs), len(big)), "", "| Group | Label | Nodes | Most connected |",
            "| --- | --- | --- | --- |"]
    for s in big[:15]:
        out.append("| %d | %s | %d | `%s` |" % (s["id"], s["label"], s["size"],
                                                by_id[s["hub"]]["name"]))
    if len(big) > 15:
        out.append("| | %d smaller groups | %d | |" % (len(big) - 15,
                                                       sum(s["size"] for s in big[15:])))
    out += ["", "## Start here", ""] + ["- " + s for s in start_here(g, by_id)]
    if g["notes"]:
        out += ["", "## Notes", ""] + ["- " + n for n in g["notes"][:30]]
        if len(g["notes"]) > 30:
            out.append("- %d more notes in `graph.json`." % (len(g["notes"]) - 30))
    out += ["", "Ideas from Graphify (Apache-2.0).", ""]
    return "\n".join(out)


def start_here(g, by_id):
    tips = []
    if g["hubs"]:
        n = by_id[g["hubs"][0]["id"]]
        tips.append("`%s` at %s is the most connected node: most paths through the code "
                    "touch it." % (n["name"], where(n)))
    imported = Counter(e["target"] for e in g["edges"] if e["kind"] == "imports")
    outgoing = Counter(e["source"] for e in g["edges"] if e["kind"] == "imports")
    entries = sorted((n for n in outgoing if not imported[n]), key=lambda n: (-outgoing[n], n))
    if entries:
        tips.append("Entry points (import others, imported by none): %s." % ", ".join(
            "`%s`" % by_id[n]["file"] for n in entries[:3]))
    core = sorted((n for n in imported), key=lambda n: (-imported[n], n))
    if core:
        tips.append("The most imported files: %s." % ", ".join(
            "`%s` (%d)" % (by_id[n]["file"], imported[n]) for n in core[:3]))
    referenced = Counter(e["target"] for e in g["edges"] if e["kind"] in ("references", "mentions")
                         and by_id[e["source"]]["kind"] in ("file", "doc_section"))
    docs = [n for n in sorted(by_id) if by_id[n]["kind"] == "file"
            and by_id[n]["file"].lower().endswith((".md", ".markdown"))]
    if docs:
        readme = next((d for d in docs if posixpath.basename(by_id[d]["file"]).lower()
                       == "readme.md"), docs[0])
        tips.append("Read `%s` first for intent; %d code definitions and files are named in "
                    "the documents." % (by_id[readme]["file"], len(referenced)))
    for s in [s for s in g["subsystems"] if s["size"] > 1][:2]:
        tips.append("To learn the `%s` group (%d nodes), start at `%s`." % (
            s["label"], s["size"], by_id[s["hub"]]["name"]))
    return tips or ["The graph is empty: no file in a supported language was found."]


def summary(g):
    """The one-screen summary `mandatum graph build` prints."""
    c = g["counts"]
    lines = ["Code graph of %s: %d files listed, %d read." % (g["project"], c["files_listed"],
                                                              c["files_read"]),
             "Nodes %d: %s." % (c["total_nodes"], ", ".join(
                 "%s %d" % kv for kv in c["nodes"].items() if kv[1])),
             "Edges %d: %s." % (c["total_edges"], ", ".join(
                 "%s %d%s" % (k, v["EXTRACTED"] + v["INFERRED"],
                              " (%d inferred)" % v["INFERRED"] if v["INFERRED"] else "")
                 for k, v in c["edges"].items() if v["EXTRACTED"] + v["INFERRED"]))]
    langs = ", ".join("%s %d" % (LANG_NAMES[k], v) for k, v in c["languages"].items())
    lines.append("Read: %s. Python through its syntax tree; other code languages by patterns."
                 % (langs or "nothing"))
    if g["hubs"]:
        lines.append("Hubs: %s." % ", ".join("%s (%d)" % (h["name"], h["links"])
                                             for h in g["hubs"][:6]))
    big = [s for s in g["subsystems"] if s["size"] > 1]
    if big:
        lines.append("Subsystems %d: %s." % (len(big), ", ".join(
            "%s %d" % (s["label"], s["size"]) for s in big[:5])))
    for note in g["notes"][:3]:
        lines.append("Note: " + note)
    if len(g["notes"]) > 3:
        lines.append("Note: %d more in GRAPH.md." % (len(g["notes"]) - 3))
    return "\n".join(lines)


# ----------------------------------------------------------------------------- queries

def find(g, name):
    """(matches, how) for a name: exact, then case-insensitive, then unique substring."""
    nodes = g["nodes"]

    def keys(n):
        short = n["name"].split(".")[-1] if n["kind"] in ("class", "function") else (
            posixpath.basename(n["name"]) if n["kind"] == "file" else n["name"])
        return {n["id"], n["name"], short}
    exact = [n for n in nodes if name in keys(n)]
    if exact:
        return exact, "exact"
    if ":" in name:
        # `state.py:brief` or `state.py:425`: a name or a line inside one file
        part, _, rest = name.rpartition(":")
        inside = [n for n in nodes if n["file"] == part or n["file"].endswith("/" + part)]
        hits = [n for n in inside if (str(n["line"]) == rest and n["kind"] != "file")
                or rest in keys(n)]
        if hits:
            return hits, "in " + part
    low = name.lower()
    folded = [n for n in nodes if low in {k.lower() for k in keys(n)}]
    if folded:
        return folded, "case-insensitive"
    return [n for n in nodes if low in n["name"].lower()], "substring"


def pick(g, name):
    """(node, message): one node, or None and the text to print instead."""
    hits, how = find(g, name)
    if len(hits) == 1:
        return hits[0], None
    if not hits:
        return None, "No node matches \"%s\"." % name
    # one definition beats the files and headings that share its name
    code = [n for n in hits if n["kind"] in ("class", "function", "table")]
    if how != "substring" and len(code) == 1:
        return code[0], None
    ranked = sorted(hits, key=lambda n: (-n.get("links", 0), n["id"]))
    lines = ["%d nodes match \"%s\" (%s); name one of these, with its file when names "
             "repeat (`%s:%s`):" % (len(hits), name, how,
                                     posixpath.basename(ranked[0]["file"]),
                                     ranked[0]["name"].split(".")[-1])]
    lines += ["  %-11s %-40s %s" % (n["kind"], n["name"], where(n)) for n in ranked[:25]]
    if len(hits) > 25:
        lines.append("  ... and %d more" % (len(hits) - 25))
    return None, "\n".join(lines)


VERBS = {"defines": ("defines", "defined in"), "imports": ("imports", "imported by"),
         "inherits": ("inherits", "inherited by"), "calls": ("calls", "called by"),
         "references": ("references", "referenced by"), "mentions": ("mentions", "mentioned in")}


def label(n):
    return "%s %s (%s)" % (n["kind"], n["name"], where(n))


def connections(g, node, kinds=None, outgoing=True, incoming=True):
    """[(heading, [lines])] for a node's edges, grouped by kind and direction."""
    by_id = {n["id"]: n for n in g["nodes"]}
    groups = []
    for kind in EDGE_KINDS:
        if kinds and kind not in kinds:
            continue
        for out in (True, False):
            if (out and not outgoing) or (not out and not incoming):
                continue
            es = [e for e in g["edges"] if e["kind"] == kind
                  and e["source" if out else "target"] == node["id"]]
            if not es:
                continue
            arrow = "->" if out else "<-"
            lines = ["  %s %s  [%s] %s" % (arrow, label(by_id[e["target" if out else "source"]]),
                                           e["confidence"], e["why"]) for e in es]
            groups.append(("%s (%d)" % (VERBS[kind][0 if out else 1], len(es)), lines))
    return groups


def explain(g, node):
    sub = next((s for s in g["subsystems"] if s["id"] == node.get("subsystem")), None)
    lines = ["%s %s" % (node["kind"], node["name"]), "  at %s" % where(node),
             "  %d connections (%d besides definitions)%s" % (
                 node.get("degree", 0), node.get("links", 0),
                 ", subsystem %d \"%s\"" % (sub["id"], sub["label"]) if sub else "")]
    for head, rows in connections(g, node):
        shown = rows[:40]
        lines += ["", head + ":"] + shown
        if len(rows) > 40:
            lines.append("  ... and %d more" % (len(rows) - 40))
    if len(lines) == 3:
        lines += ["", "No edges: nothing in the graph links to or from it."]
    return "\n".join(lines)


def shortest_path(g, a, b):
    """The edges of a shortest path from node a to node b, following edges either way."""
    adj = {}
    for e in g["edges"]:
        adj.setdefault(e["source"], []).append((e["target"], e, True))
        adj.setdefault(e["target"], []).append((e["source"], e, False))
    prev = {a["id"]: None}
    queue = deque([a["id"]])
    while queue:
        n = queue.popleft()
        if n == b["id"]:
            break
        for m, e, fwd in sorted(adj.get(n, []), key=lambda t: (t[0], t[1]["kind"])):
            if m not in prev:
                prev[m] = (n, e, fwd)
                queue.append(m)
    if b["id"] not in prev:
        return None
    hops, n = [], b["id"]
    while prev[n] is not None:
        p, e, fwd = prev[n]
        hops.append((p, e, fwd, n))
        n = p
    return list(reversed(hops))


def render_path(g, a, b):
    by_id = {n["id"]: n for n in g["nodes"]}
    hops = shortest_path(g, a, b)
    if hops is None:
        return "No path links %s and %s, in either direction." % (label(a), label(b))
    if not hops:
        return "Both names are the same node: %s." % label(a)
    lines = ["%d hop%s from %s to %s:" % (len(hops), "" if len(hops) == 1 else "s", a["name"],
                                         b["name"]), "  " + label(a)]
    for _, e, fwd, n in hops:
        verb = VERBS[e["kind"]][0 if fwd else 1]
        lines.append("    %s %s %s  [%s] %s" % ("--" if fwd else "<-", verb, "->" if fwd else "--",
                                                e["confidence"], e["why"]))
        lines.append("  " + label(by_id[n]))
    return "\n".join(lines)


def callers(g, node):
    groups = connections(g, node, kinds=("calls", "imports", "inherits", "references", "mentions"),
                         outgoing=False)
    head = "Who uses %s:" % label(node)
    if not groups:
        return head + "\n  nothing in the graph calls, imports, inherits, references or " \
                      "mentions it."
    out = [head]
    for title, rows in groups:
        out += ["", title + ":"] + rows
    return "\n".join(out)


# ----------------------------------------------------------------------------- the viewer

VIEWER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "graph_viewer.html")


def viewer_data(g):
    """The graph in the compact shape the viewer reads: lists instead of objects, and an
    edge's evidence stored without its file when the file is the source's."""
    ids = {n["id"]: i for i, n in enumerate(g["nodes"])}
    files = sorted(set(n["file"] for n in g["nodes"]))
    fidx = {f: i for i, f in enumerate(files)}
    nodes = [[KINDS.index(n["kind"]), n["name"], fidx[n["file"]], n["line"], n["links"],
              n["subsystem"], n["degree"]] for n in g["nodes"]]
    edges = []
    for e in g["edges"]:
        src = g["nodes"][ids[e["source"]]]
        why = e["why"]
        if why.startswith(src["file"] + ":"):
            why = why[len(src["file"]):]
        edges.append([ids[e["source"]], ids[e["target"]], EDGE_KINDS.index(e["kind"]),
                      0 if e["confidence"] == "EXTRACTED" else 1, why])
    return {"project": g["project"], "version": g["mandatum_version"], "kinds": list(KINDS),
            "edgeKinds": list(EDGE_KINDS), "files": files, "nodes": nodes, "edges": edges,
            "hubs": [ids[h["id"]] for h in g["hubs"]],
            "subsystems": [[s["label"], s["size"], ids[s["hub"]]] for s in g["subsystems"]],
            "counts": g["counts"]}


def viewer(g):
    data = json.dumps(viewer_data(g), separators=(",", ":"), sort_keys=True, ensure_ascii=True)
    # inside <script> the text must never close the element or open a comment
    data = data.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    with open(VIEWER, encoding="utf-8") as fh:
        page = fh.read()
    title = re.sub(r"[<>&\"]", "", g["project"])
    return page.replace("__GRAPH_TITLE__", title).replace("__GRAPH_DATA__", data)
