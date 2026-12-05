"""T2: undefined full and collapsed references."""
import sys
from common import build, run, report

project = sys.argv[1]
doc = """# Refs

Full [the guide][guide-label] and collapsed [faq][] are undefined.
Defined [docs][Defined  Label] and [Other][] work.
A shortcut [shortcut] alone is plain text.
In code `[x][nope]` and below:

```
[y][nope2]
```

[defined label]: a.md
[other]: a.md
"""
fx = build({"r.md": doc, "a.md": "# A\n"})
code, out, _ = run(project, fx, ".")
lines = [l for l in out.splitlines() if l.count(":") >= 2]
checks = [
    ("full reference with no definition: r.md:3: undefined reference: guide-label",
     "r.md:3: undefined reference: guide-label" in lines),
    ("collapsed reference with no definition: r.md:3: undefined reference: faq",
     "r.md:3: undefined reference: faq" in lines),
    ("labels match without regard to case and spacing (no report for line 4)",
     not any(l.startswith("r.md:4:") for l in lines)),
    ("a shortcut reference alone is not reported", not any("shortcut" in l for l in lines)),
    ("references in code spans and code blocks are ignored", not any("nope" in l for l in lines)),
    ("exactly the two problems, exit 1", len(lines) == 2 and code == 1),
]
fx2 = build({"ok.md": "# Ok\n\n[a][b]\n\n[b]: ok.md\n"})
code2, out2, _ = run(project, fx2, ".")
checks.append(("a defined reference is clean (exit 0)", code2 == 0))
sys.exit(report(checks, project))
