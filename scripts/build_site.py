#!/usr/bin/env python3
"""Build the generated parts of the Mandatum website.

The site in `site/` is hand-written HTML, CSS and JavaScript. Three things in it are
generated, because they must come from the plugin itself and not from a copy typed by
hand:

1. `site/py/mandatum_lib/` and `site/py/manifest.json`: the plugin's Python package,
   copied from `lib/mandatum_lib/`, which the playground loads into Pyodide.
2. `site/examples.json`: the output of the real `bin/mandatum check` for every preset
   command of the playground, recorded in a temporary project. The page shows these,
   labelled as recorded, when the live engine cannot load.
3. `site/logo.svg`, `site/logo-small.svg`, `site/icon.png` and `site/og.png`: refreshed
   from `assets/`.

The preset commands and the default frozen paths are read from `site/index.html`
(`data-preset` buttons and the `data-frozen` attribute of the playground), so the page
is their single source.

Standard library only. Running it twice gives the same files.

    python3 scripts/build_site.py
"""
from __future__ import annotations

import filecmp
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from html.parser import HTMLParser

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SITE = os.path.join(ROOT, "site")
LIB = os.path.join(ROOT, "lib", "mandatum_lib")
CLI = os.path.join(ROOT, "bin", "mandatum")
ASSETS = (("assets/logo.svg", "logo.svg"), ("assets/logo-small.svg", "logo-small.svg"),
          ("assets/icon.png", "icon.png"), ("assets/og.png", "og.png"))
GATES = ("FREEZE", "SPEND", "PUBLIC", "CONTACT", "DESTRUCTIVE", "OWNER")
VERDICT = re.compile(r"^(ALLOW|ASK|DENY)\b")


class PageReader(HTMLParser):
    """Collects the preset commands and the default frozen paths from index.html."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.presets = []
        self.frozen = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if "data-preset" in a and a.get("data-cmd"):
            if a["data-cmd"] not in self.presets:
                self.presets.append(a["data-cmd"])
        if a.get("data-frozen") and self.frozen is None:
            self.frozen = json.loads(a["data-frozen"])


def say(msg):
    print(msg)


def write_if_changed(path, data):
    """Write bytes only when they differ; returns True when the file changed."""
    try:
        with open(path, "rb") as fh:
            if fh.read() == data:
                return False
    except OSError:
        pass
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(data)
    return True


def sync_assets():
    for src_rel, dst_rel in ASSETS:
        src, dst = os.path.join(ROOT, src_rel), os.path.join(SITE, dst_rel)
        if not os.path.exists(src):
            say("assets: %s is missing, kept the existing site/%s" % (src_rel, dst_rel))
            continue
        if os.path.exists(dst) and filecmp.cmp(src, dst, shallow=False):
            say("assets: site/%s is up to date" % dst_rel)
        else:
            shutil.copyfile(src, dst)
            say("assets: copied %s to site/%s" % (src_rel, dst_rel))


def package_version():
    with open(os.path.join(LIB, "__init__.py"), encoding="utf-8") as fh:
        m = re.search(r"^__version__\s*=\s*[\"']([^\"']+)[\"']", fh.read(), re.M)
    return m.group(1) if m else "unknown"


def sync_package():
    """Mirror lib/mandatum_lib/*.py into site/py/mandatum_lib/ and write the manifest."""
    dest_root = os.path.join(SITE, "py")
    dest = os.path.join(dest_root, "mandatum_lib")
    wanted = []
    for base, dirs, files in os.walk(LIB):
        dirs[:] = sorted(d for d in dirs if d != "__pycache__")
        for name in sorted(files):
            if name.endswith(".py"):
                wanted.append(os.path.relpath(os.path.join(base, name), LIB))
    changed = 0
    for rel in wanted:
        with open(os.path.join(LIB, rel), "rb") as fh:
            changed += write_if_changed(os.path.join(dest, rel), fh.read())
    stale = 0
    for base, dirs, files in os.walk(dest):
        for name in files:
            rel = os.path.relpath(os.path.join(base, name), dest)
            if rel not in wanted:
                os.remove(os.path.join(base, name))
                stale += 1
    version = package_version()
    manifest = {
        "package": "mandatum_lib",
        "version": version,
        "files": ["mandatum_lib/" + rel.replace(os.sep, "/") for rel in wanted],
    }
    write_if_changed(os.path.join(dest_root, "manifest.json"),
                     (json.dumps(manifest, indent=2) + "\n").encode("utf-8"))
    say("package: mandatum_lib %s, %d files in site/py/mandatum_lib/ (%d written, %d stale "
        "removed), manifest at site/py/manifest.json" % (version, len(wanted), changed, stale))
    return version


def read_page():
    reader = PageReader()
    with open(os.path.join(SITE, "index.html"), encoding="utf-8") as fh:
        reader.feed(fh.read())
    if not reader.presets:
        sys.exit("build_site: no data-preset commands found in site/index.html")
    if reader.frozen is None:
        sys.exit("build_site: no data-frozen attribute found in site/index.html")
    return reader.presets, reader.frozen


def record_examples(presets, frozen, version):
    """Run the real command-line tool on every preset inside a temporary project."""
    config = {"gates": {g: "ask" for g in GATES}, "frozen": frozen}
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    env.pop("CLAUDE_PROJECT_DIR", None)
    examples, bad = [], []
    with tempfile.TemporaryDirectory(prefix="mandatum-site-") as project:
        os.makedirs(os.path.join(project, ".mandatum"))
        with open(os.path.join(project, ".mandatum", "config.json"), "w", encoding="utf-8") as fh:
            json.dump(config, fh, indent=2)
        for cmd in presets:
            run = subprocess.run([sys.executable, "-B", CLI, "check", cmd], cwd=project, env=env,
                                 capture_output=True, text=True, timeout=60)
            examples.append({"command": cmd, "stdout": run.stdout, "stderr": run.stderr,
                             "exit_code": run.returncode})
            m = VERDICT.match(run.stdout)
            if not m:
                bad.append(cmd)
            say("  %-5s %s" % (m.group(1) if m else "?????", cmd))
    data = {
        "note": "Recorded by scripts/build_site.py from the real `bin/mandatum check`, run in "
                "a temporary project with the config below. Do not edit by hand.",
        "mandatum_version": version,
        "config": config,
        "examples": examples,
    }
    changed = write_if_changed(os.path.join(SITE, "examples.json"),
                               (json.dumps(data, indent=2, ensure_ascii=False) + "\n")
                               .encode("utf-8"))
    say("examples: %d presets recorded with frozen=%s, site/examples.json %s"
        % (len(examples), json.dumps(frozen), "written" if changed else "unchanged"))
    if bad:
        sys.exit("build_site: FAIL, no verdict line for: %s" % "; ".join(bad))


def main():
    if not os.path.isdir(LIB) or not os.path.isfile(os.path.join(SITE, "index.html")):
        sys.exit("build_site: run from a checkout that has lib/mandatum_lib/ and site/index.html")
    say("Building the generated parts of %s" % os.path.relpath(SITE, ROOT))
    sync_assets()
    version = sync_package()
    presets, frozen = read_page()
    record_examples(presets, frozen, version)
    say("build_site: done")
    return 0


if __name__ == "__main__":
    sys.exit(main())
