"""T3: GitHub line fragments on source files."""
import sys
from common import build, run, report

project = sys.argv[1]
doc = """# Lines

[ok](src/code.py#L2) [ok range](src/code.py#L1-L3)
[past](src/code.py#L40)
[past range](src/code.py#L2-L9)
[heading](other.md#lines) [bad heading](other.md#nope)
"""
fx = build({"d.md": doc, "src/code.py": "a\nb\nc\n", "other.md": "# Lines\n"})
code, out, _ = run(project, fx, ".")
lines = [l for l in out.splitlines() if l.count(":") >= 2]
checks = [
    ("lines within the file are not reported", not any(l.startswith("d.md:3:") for l in lines)),
    ("d.md:4: line 40 is past the end of src/code.py (3 lines)",
     "d.md:4: line 40 is past the end of src/code.py (3 lines)" in lines),
    ("a range uses its highest line: d.md:5: line 9 is past the end of src/code.py (3 lines)",
     "d.md:5: line 9 is past the end of src/code.py (3 lines)" in lines),
    ("Markdown fragments keep the heading check (one report on line 6, for #nope)",
     len([l for l in lines if l.startswith("d.md:6:")]) == 1 and "nope" in "".join(l for l in lines if l.startswith("d.md:6:"))),
    ("exactly three problems, exit 1", len(lines) == 3 and code == 1),
]
sys.exit(report(checks, project))
