"""T1: --format json."""
import json, sys
from common import build, run, report

project = sys.argv[1]
fx = build({"a.md": "# A\n\n[x](missing.md)\n\n![img](nope.png)\n\n[h](#no-such-heading)\n",
            "b.md": "# B\n\nfine [link](a.md)\n"})
checks = []
code_t, out_t, _ = run(project, fx, ".")
text_lines = [l for l in out_t.splitlines() if l.count(":") >= 2]
checks.append(("text output unchanged by default (3 problems, exit 1)", code_t == 1 and len(text_lines) == 3))
code_t2, out_t2, _ = run(project, fx, "--format", "text", ".")
checks.append(("--format text equals the default", (code_t2, out_t2) == (code_t, out_t)))
code_j, out_j, _ = run(project, fx, "--format", "json", ".")
try:
    data = json.loads(out_j)
except ValueError:
    data = None
checks.append(("--format json prints one JSON array on stdout", isinstance(data, list)))
if isinstance(data, list):
    keys_ok = all(isinstance(o, dict) and set(o) >= {"file", "line", "message"} and isinstance(o.get("line"), int) for o in data)
    checks.append(("each object has file, line (an integer) and message", keys_ok))
    rebuilt = ["%s:%s: %s" % (o.get("file"), o.get("line"), o.get("message")) for o in data] if keys_ok else []
    checks.append(("same problems, same order, same messages as the text format", rebuilt == text_lines))
checks.append(("exit code 1 with problems in json mode", code_j == 1))
fx2 = build({"ok.md": "# Ok\n\n[self](#ok)\n"})
code_c, out_c, _ = run(project, fx2, "--format", "json", ".")
try:
    clean = json.loads(out_c)
except ValueError:
    clean = None
checks.append(("a clean tree gives [] and exit 0", clean == [] and code_c == 0))
code_bad, _, _ = run(project, fx2, "--format", "xml", ".")
checks.append(("an unknown format is a usage error (exit 2)", code_bad == 2))
sys.exit(report(checks, project))
