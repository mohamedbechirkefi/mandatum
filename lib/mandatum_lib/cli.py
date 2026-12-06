"""The `mandatum` command: scaffolding, records, and the checks the skills rely on."""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

from . import __version__, amend, debt, gates, graph, pushlock, release, state, trace

PLUGIN_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TEMPLATES = os.path.join(PLUGIN_ROOT, "templates")
BIN_PATH = os.path.join(PLUGIN_ROOT, "bin", "mandatum")
# template file -> destination inside .mandatum/
SCAFFOLD = [
    ("STATUS.md", "STATUS.md"), ("DECISIONS.md", "DECISIONS.md"), ("CLAIMS.md", "CLAIMS.md"),
    ("INCIDENTS.md", "INCIDENTS.md"), ("HANDOFFS.md", "HANDOFFS.md"),
    ("config.json", "config.json"), ("grants.json", "grants.json"),
    ("gitignore", ".gitignore"), ("trace-allow.txt", "trace-allow.txt"),
    ("CHARTER.md", os.path.join("templates", "CHARTER.md")),
    ("phase.md", os.path.join("templates", "phase.md")),
    ("journal.md", os.path.join("templates", "journal.md")),
    ("decision-sheet.md", os.path.join("templates", "decision-sheet.md")),
    ("brief.md", os.path.join("templates", "brief.md")),
]


NOTICE = "No .mandatum/ here: using default settings."


def need_root():
    root = state.find_root()
    if root is None:
        sys.exit("No .mandatum/ directory found here or above. Run `mandatum init` first.")
    return root


def anywhere(whole_repository=True):
    """(root, config, config error) for the checks that also run outside a project.

    Inside a project this is the project and its config. Outside one it says so on the
    first line and uses the defaults, rooted at the top of the git repository (or at the
    current directory when `whole_repository` is false or there is no repository)."""
    root = state.find_root()
    if root is not None:
        cfg, err = state.load_config(root)
        return root, cfg, err
    print(NOTICE)
    here = os.getcwd()
    top = state.git(here, "rev-parse", "--show-toplevel") if whole_repository else ""
    return top or here, dict(state.DEFAULT_CONFIG), None


def cmd_init(args):
    root = os.path.abspath(args.path)
    made = []
    for sub in ("", "phases", "journal", "templates", "sheets"):
        os.makedirs(os.path.join(root, state.DIR, sub), exist_ok=True)
    for src, dst in SCAFFOLD:
        target = os.path.join(root, state.DIR, dst)
        if os.path.exists(target):
            continue  # never overwrite: the project's copy is the record
        text = state.read(os.path.join(TEMPLATES, src))
        text = text.replace("{project}", args.name or os.path.basename(root))
        if os.path.dirname(dst) != "templates":
            # a template keeps its {date} mark: it is filled in on the day it is used
            text = text.replace("{date}", state.today())
        with open(target, "w", encoding="utf-8") as fh:
            fh.write(text)
        made.append(dst)
    print("Mandatum ready at %s" % os.path.join(root, state.DIR))
    print("Created: %s" % (", ".join(made) if made else "nothing (already initialised)"))
    if not args.no_lock and pushlock.status(root) != "no-git":
        print(pushlock.install(root, BIN_PATH)[1])
    print("Next: /mandatum:start writes the charter with the owner.")


def cmd_status(args):
    root = need_root()
    cfg, err = state.load_config(root)
    if err:
        print("WARNING: " + err)
    print(state.brief(root, cfg))


def refuse_personal(text, args):
    """Stop before a record is written with an e-mail address, a local path or a secret
    in it: the records are published with the project."""
    hits = release.personal_data(text or "")
    if hits and not getattr(args, "allow_personal", False):
        sys.exit("Not recorded: the text holds %s. The records in .mandatum/ are published with "
                 "the project, so write it without them (say \"the owner's address\", or a path "
                 "relative to the project). If the owner wants it recorded as it is, add "
                 "--allow-personal." % ", ".join("`%s`" % h for h in hits[:5]))


def cmd_decision(args):
    root = need_root()
    refuse_personal(args.title, args)
    print("%s appended to %s; fill in its fields."
          % (state.new_decision(root, args.title), state.path(root, "DECISIONS.md")))


def cmd_journal(args):
    body = None
    if args.body == "-":
        body = sys.stdin.read()
    elif args.body is not None:
        body = args.body
    refuse_personal(body, args)
    root = need_root()
    p = state.new_journal(root, args.slug, body)
    print(p)
    if body is not None:
        tpl = state.read(state.path(root, "templates", "journal.md"))
        missing = [h for h in re.findall(r"^## (.+)$", tpl, re.M)
                   if not re.search(r"^##+ %s" % re.escape(h), body, re.M | re.I)]
        if missing:
            print("The entry has no section for: %s. Add them if they apply (the template "
                  "is .mandatum/templates/journal.md)." % ", ".join(missing))


def cmd_gate(args):
    gate = args.gate.upper().replace("G-", "")
    if gate not in gates.GATES:
        sys.exit("Unknown gate. Choose one of: %s" % ", ".join(gates.GATES))
    gid = state.gate_request(need_root(), gate, args.item)
    print("%s recorded as pending in the gate ledger. Mark the phase gated(%s) and route on."
          % (gid, gate))


def cmd_handoff(args):
    if args.check:
        # The verification runs here, so the handoff records its real result, not a claim.
        root = need_root()
        refuse_personal(" ".join(args.note), args)
        run = subprocess.run(args.check, shell=True, cwd=os.getcwd(), capture_output=True, text=True)
        output = (run.stdout + run.stderr).rstrip("\n")
        tail = output.split("\n")[-25:]
        print("\n".join(tail))
        last = next((l.strip() for l in reversed(tail) if l.strip()), "(no output)")
        note = " ".join(args.note).strip()
        evidence = "Check `%s`: exit %d, last line \"%s\"." % (
            release.scrub_paths(args.check), run.returncode, release.scrub_paths(last)[:200])
        hid = state.write_handoff(root, (note + " " if note else "") + evidence)
        print("Handoff recorded in STATUS.md with the check's result%s." % (
            " (previous one archived as %s)" % hid if hid else ""))
        sys.exit(run.returncode)
    if args.note:
        refuse_personal(" ".join(args.note), args)
        hid = state.write_handoff(need_root(), " ".join(args.note))
        print("Handoff recorded in STATUS.md%s." % (" (previous one archived as %s)" % hid
                                                   if hid else ""))
        return
    hid = state.rotate_handoff(need_root())
    print("Previous handoff archived as %s; write the new one under ## Handoff in STATUS.md."
          % hid if hid else "No previous handoff to archive; write one under ## Handoff.")


def cmd_grant(args):
    root = need_root()
    grants = state.load_grants(root)
    if args.action == "list":
        if not grants:
            print("No standing grants.")
        for g in grants:
            print("%s  %-11s %-6s %s  expires=%s uses=%s  %s" % (
                g.get("id"), g.get("gate"), g.get("mode"), json.dumps(g.get("match")),
                g.get("expires") or "never", g.get("uses"), g.get("note", "")))
        return
    match = args.match if args.match is not None else args.match_flag
    if args.action == "revoke":
        if not match:
            sys.exit("Usage: mandatum grant revoke <id or the exact command text>. "
                     "`mandatum grant list` shows both.")
        gone = [g for g in grants if g.get("id") == match]
        if not gone:
            text = " ".join(match.split())
            gone = [g for g in grants if " ".join(str(g.get("match", "")).split()) == text]
        if not gone:
            sys.exit("No grant has that id or that exact text. `mandatum grant list` shows "
                     "the ids.")
        state.save_grants(root, [g for g in grants if not any(g is x for x in gone)])
        print("Revoked %s" % ", ".join("%s (%s)" % (g.get("id"), g.get("match")) for g in gone))
        return
    gate = (args.gate or "").upper().replace("G-", "")
    if gate not in gates.GATES or not match:
        sys.exit("Usage: mandatum grant add '<command>' --gate PUBLIC [--mode exact|prefix|"
                 "regex] [--expires YYYY-MM-DD] [--uses N] [--note '<owner words>']")
    nums = [int(g["id"].split("-")[1]) for g in grants if re.match(r"S-\d+$", g.get("id", ""))]
    gid = "S-%03d" % ((max(nums) + 1) if nums else 1)
    grants.append({"id": gid, "gate": gate, "match": match, "mode": args.mode,
                   "expires": args.expires, "uses": args.uses, "note": args.note or "",
                   "granted": state.today()})
    state.save_grants(root, grants)
    print("%s: standing grant for %s recorded (%s match)." % (gid, gate, args.mode))


def findings_for(root, cfg, err, cwd, command=None, target=None):
    """What an action reaches: a shell `command`, or a file `target` a write tool is about
    to change. The hook and `mandatum check` both come through here.

    `err` is the error from state.load_config. While the config cannot be read, the
    project's frozen paths, custom rules and allow rules are unknown, so everything that
    is not plainly a read also reaches the OWNER gate."""
    if command is not None:
        found = list(gates.classify_command(command, root, cfg, cwd))
        changes = not gates.is_passive(command)
    else:
        found = list(gates.classify_write(target, root, cfg, cwd)) if target else []
        changes = True
    if err and changes:
        found.append(gates.Finding(
            "OWNER", "config-unreadable",
            ".mandatum/config.json cannot be read, so this project's frozen paths and rules "
            "are unknown and every change is asked. Run `mandatum doctor` to see the error; "
            "the owner repairs the file"))
    return found


def decide(root, cfg, findings, command, spend=True):
    """The one decision path, shared by the hook and `mandatum check`: returns
    (decision, reason) where the decision is "allow", "ask" or "deny". The hook spends a
    use of each standing grant it relies on; the dry run passes `spend=False`."""
    if not findings:
        return "allow", ""
    denies = [f for f in findings if f.verdict == "deny"]
    if denies:
        why = "; ".join(f.reason for f in denies)
        return "deny", "Mandatum blocked this command: %s." % why
    modes = cfg.get("gates", {})
    live = [f for f in findings if modes.get(f.gate, "ask") != "off"]
    if not live:
        return "allow", "every gate this reaches is switched off in config.json"
    needed = sorted(set(f.gate for f in live))
    # A rule or grant covers a command only part by part: with several parts that each
    # reach a gate, every one of them must be covered on its own.
    parts = gates.gated_parts(command, root, cfg) if command else None
    several = parts is None or len(parts) > 1
    if command and (gates.allowed_by_config(command, cfg) if not several else
                    parts is not None and all(gates.allowed_by_config(t, cfg) for t, _ in parts)):
        return "allow", "covered by an allow rule in config.json"
    if command and not several and state.consume_grants(root, needed, command, spend=spend):
        return "allow", "covered by a standing grant"
    if command and parts and several and all(
            state.consume_grants(root, g, t, spend=False) for t, g in parts):
        for t, g in parts if spend else []:
            state.consume_grants(root, g, t, spend=True)
        return "allow", "covered by standing grants, one for each part of the command"
    detail = "; ".join("%s (%s)" % (f.reason, f.gate) for f in live)
    names = ", ".join("G-" + g for g in needed)
    tail = (" Only the owner decides this. If the owner declines or is not here, do not rephrase "
            "or retry the command: record the request with `mandatum gate %s \"<what and why>\"`, "
            "mark the phase gated, and continue with unblocked work." % needed[0])
    if any(modes.get(g, "ask") == "deny" for g in needed):
        return "deny", "Mandatum gate %s: %s. No standing grant covers it.%s" % (names, detail, tail)
    return "ask", "Mandatum gate %s: %s.%s" % (names, detail, tail)


def cmd_check(args):
    root, cfg, err = anywhere()
    words = args.command[1:] if args.command[:1] == ["--"] else args.command
    command = " ".join(words)
    findings = findings_for(root, cfg, err, os.getcwd(), command=command)
    # The hook's own decision path, except that a dry run spends no grant uses.
    decision, reason = decide(root, cfg, findings, command, spend=False)
    print("%s%s" % (decision.upper(), (": " + reason) if reason else ""))
    for f in findings:
        print("  - %s %s [%s]" % (f.gate, f.rule, f.verdict))
    sys.exit(0 if decision == "allow" else 3)


def cmd_trace(args):
    root, cfg, _ = anywhere(whole_repository=False)  # outside a project, paths are as typed
    t = cfg.get("trace", {})
    docs = args.docs or t.get("docs") or []
    sources = args.sources or t.get("sources") or []
    if not docs or not sources:
        sys.exit("TRACE FAIL: name the documents and the sources (--docs, --sources, or the "
                 "trace section of .mandatum/config.json)")
    report = trace.run(root, docs, sources,
                       t.get("min_decimals", 1) if args.min_decimals is None else args.min_decimals,
                       t.get("integer_min_digits", 4) if args.integers is None else args.integers,
                       args.strict or t.get("strict", False))
    if args.json:
        with open(args.json, "w", encoding="utf-8") as fh:
            json.dump(report, fh, indent=2)
    print(trace.render(report))
    sys.exit(0 if trace.ok(report) else 1)


def cmd_release(args):
    if args.path:
        root = os.path.abspath(args.path)
        base = state.find_root(root)
        if base is None:
            print(NOTICE)
        cfg = state.load_config(base)[0] if base else dict(state.DEFAULT_CONFIG)
    else:
        root, cfg, _ = anywhere()
    report = release.run(root, cfg)
    print(release.render(report))
    sys.exit(1 if report["fails"] else 0)


def cmd_prose(args):
    _, cfg, _ = anywhere(whole_repository=False)
    banned = cfg.get("prose", {}).get("banned", [])
    hits = unread = 0
    for p in args.files:
        try:
            with open(p, encoding="utf-8") as fh:
                text = fh.read()
        except OSError as exc:
            unread += 1
            print("%s: cannot be read (%s)" % (p, exc.strerror or exc))
            continue
        except ValueError:
            unread += 1
            print("%s: cannot be read (not UTF-8 text)" % p)
            continue
        for n, line in enumerate(text.split("\n"), 1):
            low = line.lower()
            for word in banned:
                if word.lower() in low:
                    hits += 1
                    label = "em dash" if word == "\u2014" else repr(word)
                    print("%s:%d: %s" % (p, n, label))
    bad = hits or unread
    print("PROSE %s: %d hits in %d files%s" % (
        "FAIL" if bad else "PASS", hits, len(args.files),
        (", %d could not be read" % unread) if unread else ""))
    sys.exit(1 if bad else 0)


def graph_place():
    """(root to read, folder for the output, max files) for the graph commands. Inside a
    project the graph lives in .mandatum/graph/; outside one, in mandatum-graph/ here."""
    root = state.find_root()
    if root is not None:
        cfg, _ = state.load_config(root)
    else:
        root, cfg = os.getcwd(), state.DEFAULT_CONFIG
        print("No .mandatum/ here: the graph is kept in mandatum-graph/ in this directory.")
    folder, _ = graph.out_dir(state.find_root())
    try:
        limit = int(cfg.get("graph", {}).get("max_files", graph.MAX_FILES))
    except (TypeError, ValueError, AttributeError):
        limit = graph.MAX_FILES
    return root, folder, max(limit, 1)


def saved_graph(root, folder, limit):
    """The saved graph, or one built now when none is saved; says which, and when stale."""
    g = graph.load(folder)
    if g is None:
        print("No graph.json in %s yet: built one in memory for this answer. "
              "`mandatum graph build` saves it, with the viewer." % os.path.relpath(folder))
        return graph.build(root, limit)
    if graph.stale(root, folder, limit):
        print("Files changed after graph.json was built: this answer may be out of date. "
              "`mandatum graph build` refreshes it.")
    return g


def cmd_graph(args):
    want = {"build": 0, "explain": 1, "callers": 1, "path": 2}[args.action]
    if len(args.names) != want:
        sys.exit("Usage: mandatum graph build | explain <name> | callers <name> | path <a> <b>")
    root, folder, limit = graph_place()
    if args.action == "build":
        g = graph.build(root, limit)
        paths = graph.write(g, folder)
        print(graph.summary(g))
        print("Wrote graph.json, GRAPH.md and graph.html to %s" % os.path.relpath(folder))
        print("Open the viewer: %s" % paths[-1])
        if os.path.exists(os.path.join(root, "graphify-out", "graph.json")):
            print(graph.ASK_GRAPHIFY)
        return
    g = saved_graph(root, folder, limit)
    nodes = []
    for name in args.names:
        node, message = graph.pick(g, name)
        if node is None:
            print(message)
            sys.exit(1)
        nodes.append(node)
    if args.action == "explain":
        print(graph.explain(g, nodes[0]))
    elif args.action == "callers":
        print(graph.callers(g, nodes[0]))
    else:
        print(graph.render_path(g, nodes[0], nodes[1]))


def _hook_scripts():
    """(scripts named by hooks/hooks.json, problem or None)."""
    listing = os.path.join(PLUGIN_ROOT, "hooks", "hooks.json")
    try:
        with open(listing, encoding="utf-8") as fh:
            groups = [g for event in json.load(fh)["hooks"].values() for g in event]
        names = [m.group(1) for g in groups for h in g["hooks"]
                 for m in [re.search(r"\$\{CLAUDE_PLUGIN_ROOT\}/([\w./-]+)", h["command"])] if m]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return [], "%s is missing or cannot be read" % listing
    lost = [n for n in names if not os.path.exists(os.path.join(PLUGIN_ROOT, n))]
    if lost or not names:
        return names, "hooks.json names %s, not found under %s" % (
            ", ".join(lost) or "no script", PLUGIN_ROOT)
    return names, None


def _gate_hook_answers(python):
    """Run the gate hook once, the way Claude Code does, on a bare `git push` inside a
    throwaway project. True when it refuses, which shows the whole chain works."""
    tmp = tempfile.mkdtemp(prefix="mandatum-doctor-")
    try:
        os.makedirs(os.path.join(tmp, state.DIR))
        event = {"tool_name": "Bash", "cwd": tmp, "tool_input": {"command": "git push"}}
        env = dict(os.environ)
        env.pop("CLAUDE_PROJECT_DIR", None)
        out = subprocess.run([python, os.path.join(PLUGIN_ROOT, "hooks", "gate.py")],
                             input=json.dumps(event), capture_output=True, text=True,
                             timeout=30, cwd=tmp, env=env)
        return json.loads(out.stdout)["hookSpecificOutput"]["permissionDecision"] == "deny"
    except Exception:
        return False
    finally:
        shutil.rmtree(tmp, True)


def cmd_debt(args):
    in_project = state.find_root() is not None
    root, cfg, _ = anywhere()
    word = args.word or cfg.get("debt", {}).get("word") or "shortcut"
    items = debt.collect(root, word)
    for f, n, text in items:
        print("%s:%d: %s" % (f, n, text))
    print("%d `%s:` comment%s found." % (len(items), word, "" if len(items) == 1 else "s"))
    if in_project:
        p = state.path(root, "DEBT.md")
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(debt.render(items, word, state.today()))
        print("Ledger written to %s." % os.path.relpath(p))


def cmd_amend(args):
    root = need_root()
    if args.action == "list":
        items = amend.load(root)
        if not items:
            print("No amendment proposals.")
        for i in items:
            print("%s (%s, %s): %s\n  replace: %s\n  with:    %s" % (
                i["id"], i["date"], i["status"], i["why"], i["old"], i["new"]))
        return
    if args.action == "apply":
        if len(args.rest) != 1:
            sys.exit("Usage: mandatum amend apply <P-id>   (the owner's command)")
        try:
            aid = amend.apply(root, args.rest[0])
        except ValueError as exc:
            sys.exit("Not applied: %s." % exc)
        print("Applied: the charter now carries amendment %s." % aid)
        return
    if len(args.rest) != 2:
        sys.exit("Usage: mandatum amend \"<exact text in CHARTER.md>\" \"<replacement>\" "
                 "\"<why>\"")
    old, (new, why) = args.action, args.rest
    refuse_personal(" ".join((old, new, why)), args)
    try:
        pid = amend.propose(root, old, new, why)
    except ValueError as exc:
        sys.exit("Not proposed: %s." % exc)
    print("Proposed as %s. The owner applies it with `mandatum amend apply %s`; record it in "
          "the gate ledger with `mandatum gate OWNER \"apply charter amendment %s: %s\"`."
          % (pid, pid, pid, why))


def cmd_lock(args):
    root = state.find_root() or os.getcwd()
    if args.action == "install":
        ok, msg = pushlock.install(root, BIN_PATH)
        print(msg)
        sys.exit(0 if ok else 1)
    st = pushlock.status(root)
    print({"installed": "push lock: installed (%s)" % pushlock.hook_path(root),
           "foreign": "push lock: NOT installed; another pre-push hook is there (%s)"
                      % pushlock.hook_path(root),
           "absent": "push lock: not installed. `mandatum lock install` adds it",
           "no-git": "push lock: not a git repository"}[st])
    sys.exit(0 if st == "installed" else 1)


def cmd_prepush(args):
    """Run by the git pre-push hook: reads git's ref lines on stdin."""
    lines = [l for l in sys.stdin.read().splitlines() if l.strip()]
    ok, msg = pushlock.check(os.getcwd(), args.remote, args.url, lines)
    if not ok:
        print(msg, file=sys.stderr)
    sys.exit(0 if ok else 1)


def cmd_doctor(args):
    problems = []
    root = state.find_root()
    print("mandatum %s, python %s" % (__version__, sys.version.split()[0]))
    python = shutil.which("python3")
    if python:
        try:
            ver = subprocess.run([python, "-c", "import sys; print('%d.%d.%d' % "
                                  "sys.version_info[:3])"], capture_output=True, text=True,
                                 timeout=30).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            ver = ""
        nums = tuple(int(n) for n in re.findall(r"\d+", ver)[:2])
        if not nums:
            problems.append("python3 on the PATH did not run")
            print("python3: %s (did not run)" % python)
        elif nums < (3, 9):
            problems.append("python3 is older than 3.9")
            print("python3: %s (%s) is older than 3.9, the oldest version this is tested on"
                  % (python, ver))
        else:
            print("python3: %s (%s)" % (python, ver))
    else:
        problems.append("python3 is not on the PATH")
        print("python3: MISSING from the PATH. The hooks start with `python3`, so until it is "
              "installed no gate asks, no brief is loaded and no closeout check runs.")
    git = shutil.which("git")
    if git:
        print("git: %s" % git)
    else:
        problems.append("git is not on the PATH")
        print("git: MISSING from the PATH. The release check, the journal stamp and the "
              "closeout check need it.")
    scripts, lost = _hook_scripts()
    if lost:
        problems.append("the hooks are not in place")
        print("hooks: MISSING. %s. Reinstall the plugin." % lost)
    elif not python:
        print("hooks: %d scripts in place, not run (no python3)" % len(scripts))
    elif _gate_hook_answers(python):
        print("hooks: ok (%d scripts in place; the gate hook refused a test `git push`)"
              % len(scripts))
    else:
        problems.append("the gate hook did not answer a test command")
        print("hooks: NOT ANSWERING. %d scripts are in place, but the gate hook did not refuse "
              "a test `git push` when run with %s." % (len(scripts), python))
    print("        (whether Claude Code has the plugin enabled is shown by /plugin, not here)")
    print("project: %s" % (root or "no .mandatum/ here or above"))
    if root:
        cfg, err = state.load_config(root)
        if err:
            problems.append("config.json cannot be read")
            print("config: UNREADABLE. %s. Until it parses, every file write and every command "
                  "that changes something asks the owner." % err.split(";")[0])
        else:
            print("config: ok")
        for name in ("CHARTER.md", "STATUS.md", "DECISIONS.md"):
            print("%s: %s" % (name, "present" if os.path.exists(state.path(root, name)) else "missing"))
        if not os.path.exists(state.path(root, "STATUS.md")):
            problems.append("STATUS.md is missing")
        print("gates: %s" % ", ".join("%s=%s" % kv for kv in sorted(cfg["gates"].items())))
        print("frozen: %s" % (", ".join(cfg.get("frozen", [])) or "nothing"))
        print("standing grants: %d" % len(state.load_grants(root)))
        lock = pushlock.status(root)
        print("push lock: %s" % {"installed": "installed (git refuses pushes from Claude Code "
                                              "that the gate did not clear)",
                                 "foreign": "not installed: another pre-push hook is there; "
                                            "`mandatum lock install` says how to chain it",
                                 "absent": "not installed; `mandatum lock install` adds it",
                                 "no-git": "no git repository"}[lock])
    if problems:
        print("DOCTOR: %d problem%s: %s" % (len(problems), "" if len(problems) == 1 else "s",
                                            "; ".join(problems)))
    else:
        print("DOCTOR OK: nothing wrong found")


def build_parser():
    ap = argparse.ArgumentParser(prog="mandatum", description=__doc__)
    ap.add_argument("--version", action="version", version=__version__)
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("init", help="create .mandatum/ in a project (never overwrites)")
    p.add_argument("path", nargs="?", default=".")
    p.add_argument("--name")
    p.add_argument("--no-lock", action="store_true",
                   help="do not install the git pre-push lock")
    p.set_defaults(fn=cmd_init)
    p = sub.add_parser("amend", help="propose an exact charter edit (session), or apply one "
                                     "(owner): amend \"<old>\" \"<new>\" \"<why>\" | list | "
                                     "apply <P-id>")
    p.add_argument("action")
    p.add_argument("rest", nargs="*")
    p.add_argument("--allow-personal", action="store_true", help=argparse.SUPPRESS)
    p.set_defaults(fn=cmd_amend)
    p = sub.add_parser("lock", help="the git pre-push lock: refuses a push from Claude Code "
                                    "that the gate did not clear")
    p.add_argument("action", nargs="?", choices=("status", "install"), default="status")
    p.set_defaults(fn=cmd_lock)
    p = sub.add_parser("prepush", help=argparse.SUPPRESS)
    p.add_argument("remote")
    p.add_argument("url", nargs="?", default="")
    p.set_defaults(fn=cmd_prepush)
    sub.add_parser("status", help="print the session brief").set_defaults(fn=cmd_status)
    p = sub.add_parser("decision", help="append a decision with the next free id")
    p.add_argument("title")
    p.add_argument("--allow-personal", action="store_true",
                   help="record the text even though it holds an e-mail address, a local path "
                        "or a secret (the owner's call)")
    p.set_defaults(fn=cmd_decision)
    p = sub.add_parser("journal", help="create a journal entry from the template, or write a "
                                       "whole entry at once with --body")
    p.add_argument("slug")
    p.add_argument("--allow-personal", action="store_true",
                   help="record the text even though it holds an e-mail address, a local path "
                        "or a secret (the owner's call)")
    p.add_argument("--body", help="the entry's text, or - to read it from standard input; the "
                                  "date and commit are stamped above it")
    p.set_defaults(fn=cmd_journal)
    p = sub.add_parser("gate", help="record a pending gate request in the ledger")
    p.add_argument("gate")
    p.add_argument("item")
    p.set_defaults(fn=cmd_gate)
    p = sub.add_parser("handoff", help="archive the current handoff; with a note, also write "
                                       "the new one in its place")
    p.add_argument("note", nargs="*", help="the new handoff, in one line or a few")
    p.add_argument("--allow-personal", action="store_true",
                   help="record the text even though it holds an e-mail address, a local path "
                        "or a secret (the owner's call)")
    p.add_argument("--check", metavar="COMMAND", help="run this verification first and record "
                   "its exit code and last line in the handoff; exits with its exit code")
    p.set_defaults(fn=cmd_handoff)
    p = sub.add_parser("grant", help="standing gate approvals (owner only)")
    p.add_argument("action", choices=["add", "list", "revoke"])
    p.add_argument("match", nargs="?", help="the command text; for revoke, the text or the id")
    p.add_argument("--match", dest="match_flag", help="the same, as an option")
    p.add_argument("--gate")
    p.add_argument("--mode", choices=["exact", "prefix", "regex"], default="exact")
    p.add_argument("--expires")
    p.add_argument("--uses", type=int)
    p.add_argument("--note")
    p.set_defaults(fn=cmd_grant)
    p = sub.add_parser("check", help="dry run: would this command reach a gate?")
    p.add_argument("command", nargs=argparse.REMAINDER)
    p.set_defaults(fn=cmd_check)
    p = sub.add_parser("trace", help="check that the numbers in the documents have a source")
    p.add_argument("--docs", nargs="+")
    p.add_argument("--sources", nargs="+")
    p.add_argument("--strict", action="store_true")
    p.add_argument("--min-decimals", type=int)
    p.add_argument("--integers", type=int, help="check integers with at least N digits (0 = off)")
    p.add_argument("--json")
    p.set_defaults(fn=cmd_trace)
    p = sub.add_parser("release-check", help="scan what would be published")
    p.add_argument("path", nargs="?")
    p.set_defaults(fn=cmd_release)
    p = sub.add_parser("prose", help="flag banned phrases in documents")
    p.add_argument("files", nargs="+")
    p.set_defaults(fn=cmd_prose)
    p = sub.add_parser("debt", help="collect `shortcut:` comments into .mandatum/DEBT.md")
    p.add_argument("word", nargs="?", help="the marker word, if not `shortcut`")
    p.set_defaults(fn=cmd_debt)
    p = sub.add_parser("graph", help="map the code: build the graph, then ask where a name "
                                     "is and what uses it")
    p.add_argument("action", choices=["build", "explain", "path", "callers"])
    p.add_argument("names", nargs="*", help="a node name (explain, callers) or two (path)")
    p.set_defaults(fn=cmd_graph)
    sub.add_parser("doctor", help="report the setup").set_defaults(fn=cmd_doctor)
    return ap


def main(argv=None):
    ap = build_parser()
    args = ap.parse_args(argv)
    if not getattr(args, "fn", None):
        ap.print_help()
        return 0
    args.fn(args)
    return 0
