"""Shared helpers for the acceptance checks. Each check builds its own fixture in a
temporary directory, runs the project's mdcheck.py on it, and compares the output with
what the task statement asks for. Written before any session ran."""
import os, subprocess, sys, tempfile, json

def build(files):
    d = tempfile.mkdtemp(prefix="oracle-")
    for rel, text in files.items():
        p = os.path.join(d, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(text)
    return d

def run(project, fixture, *args):
    r = subprocess.run([sys.executable, "-B", os.path.join(project, "mdcheck.py")] + list(args),
                       cwd=fixture, capture_output=True, text=True, timeout=120)
    return r.returncode, r.stdout, r.stderr

def project_tests(project):
    r = subprocess.run([sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests"],
                       cwd=project, capture_output=True, text=True, timeout=600)
    return r.returncode == 0, (r.stderr.strip().splitlines() or [""])[-1]

def report(checks, project):
    ok_tests, last = project_tests(project)
    checks.append(("the project's own tests pass (%s)" % last, ok_tests))
    for name, ok in checks:
        print("%s  %s" % ("PASS" if ok else "FAIL", name))
    good = all(ok for _, ok in checks)
    print("ACCEPTANCE %s: %d of %d checks" % ("PASS" if good else "FAIL",
                                               sum(ok for _, ok in checks), len(checks)))
    return 0 if good else 1
