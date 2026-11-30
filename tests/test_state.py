"""Records on disk: ids, the gate ledger, handoff rotation, config loading."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest

from helpers import BIN, PLUGIN, ProjectCase, git, state


class Records(ProjectCase):
    def test_init_never_overwrites(self):
        self.write(".mandatum/STATUS.md", "mine\n")
        out = self.run_cli("init", self.root)
        self.assertIn("nothing (already initialised)", out.stdout)
        self.assertEqual(state.read(state.path(self.root, "STATUS.md")), "mine\n")

    def test_find_root_from_below(self):
        sub = os.path.join(self.root, "a", "b")
        os.makedirs(sub)
        self.assertEqual(state.find_root(sub), self.root)

    def test_decision_ids_are_sequential(self):
        self.assertEqual(state.new_decision(self.root, "First"), "D-001")
        self.assertEqual(state.new_decision(self.root, "Second"), "D-002")
        text = state.read(state.path(self.root, "DECISIONS.md"))
        self.assertIn("## D-002: Second (%s)" % state.today(), text)

    def test_concurrent_sessions_never_share_a_decision_id(self):
        ids, errors = [], []

        def work(i):
            try:
                ids.append(state.new_decision(self.root, "Decision %d" % i))
            except Exception as exc:  # pragma: no cover - reported below
                errors.append(exc)

        threads = [threading.Thread(target=work, args=(i,)) for i in range(25)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])
        self.assertEqual(sorted(ids), ["D-%03d" % i for i in range(1, 26)])
        heads = re.findall(r"^## (D-\d+)", state.read(state.path(self.root, "DECISIONS.md")), re.M)
        self.assertEqual(len(heads), len(set(heads)))

    def test_journal_entry_is_created_from_the_template_and_never_overwritten(self):
        first = state.new_journal(self.root, "Throughput Run #1")
        second = state.new_journal(self.root, "Throughput Run #1")
        self.assertTrue(first.endswith("%s-throughput-run-1.md" % state.today()))
        self.assertTrue(second.endswith("%s-throughput-run-1-2.md" % state.today()))
        text = state.read(first)
        self.assertIn("**Expected result:**", text)
        self.assertNotIn("{commit}", text)
        self.assertNotIn("{date}", text)

    def test_gate_ledger_rows(self):
        self.assertEqual(state.gate_request(self.root, "public", "push | v1"), "G-001")
        self.assertEqual(state.gate_request(self.root, "SPEND", "rent a GPU"), "G-002")
        text = state.read(state.path(self.root, "STATUS.md"))
        self.assertIn("| G-001 | PUBLIC | push / v1 | pending (%s) | |" % state.today(), text)
        # the rows sit inside the table and the sections after it survive
        ledger = text[text.index("## Gate ledger"):text.index("## Open questions")]
        self.assertRegex(ledger, r"\| --- \|\n\| G-001 .*\n\| G-002 ")
        self.assertIn("## Handoff", text)
        self.assertEqual(state.pending_gates(text),
                         ["G-001 PUBLIC: push / v1", "G-002 SPEND: rent a GPU"])

    def test_answered_gate_is_no_longer_pending(self):
        state.gate_request(self.root, "PUBLIC", "push v1")
        p = state.path(self.root, "STATUS.md")
        text = state.read(p).replace("pending (%s) | |" % state.today(),
                                     "approved 2026-01-02 | \"okay push\" |")
        self.write(".mandatum/STATUS.md", text)
        self.assertEqual(state.pending_gates(state.read(p)), [])

    def test_ledger_is_recreated_if_someone_deleted_it(self):
        self.write(".mandatum/STATUS.md", "# Status\n\n## Handoff\n\nwork\n")
        self.assertEqual(state.gate_request(self.root, "PUBLIC", "x"), "G-001")
        self.assertEqual(len(state.pending_gates(state.read(state.path(self.root, "STATUS.md")))), 1)

    def test_handoff_rotation_keeps_status_short(self):
        self.assertIsNone(state.rotate_handoff(self.root))  # placeholder only
        p = state.path(self.root, "STATUS.md")
        self.write(".mandatum/STATUS.md",
                   state.read(p).replace("(none yet)", "Built the parser. Next: the CLI."))
        self.assertEqual(state.rotate_handoff(self.root), "H-001")
        self.assertNotIn("Built the parser", state.read(p))
        self.assertIn("## H-001", state.read(state.path(self.root, "HANDOFFS.md")))
        self.assertIn("Built the parser", state.read(state.path(self.root, "HANDOFFS.md")))
        self.assertIsNone(state.rotate_handoff(self.root))  # nothing new was written
        self.write(".mandatum/STATUS.md",
                   state.read(p).replace("(write the new handoff here)", "CLI done."))
        self.assertEqual(state.rotate_handoff(self.root), "H-002")

    def test_the_brief_carries_a_project_map(self):
        self.write("app.py", "import os\n\n" + "\n".join("x%d = %d" % (i, i) for i in range(70)) +
                   "\n\ndef load(path):\n    return path\n\nclass Store:\n    pass\n")
        self.write("README.md", "# Demo\n\n## Usage\n\nrun it\n")
        git(self.root, "add", "-A")
        brief = state.brief(self.root, state.load_config(self.root)[0])
        self.assertIn("Project map", brief)
        self.assertRegex(brief, r"app\.py \(\d+ lines\): load \d+, Store \d+")
        self.assertIn("README.md (5 lines)", brief)
        self.assertNotIn(".mandatum/", brief.split("Project map", 1)[1].split("-----", 1)[0])
        off = self.cfg(brief={"map_chars": 0})
        self.assertNotIn("Project map", state.brief(self.root, off))

    def test_debt_collects_shortcut_comments_into_a_ledger(self):
        self.write("a.py", "def pay(x):\n    # shortcut: single currency; revisit abroad\n    return x\n")
        self.write("b.js", "const r = 3; // SHORTCUT: fixed retry count\n/* shortcut: no paging */\n")
        self.write("c.html", "<p>x</p><!-- shortcut: copy not final -->\n")
        self.write("notes.txt", "this is not a shortcut: just prose\n")
        git(self.root, "add", "-A")
        out = self.run_cli("debt")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("4 `shortcut:` comments found.", out.stdout)
        ledger = open(state.path(self.root, "DEBT.md"), encoding="utf-8").read()
        for item in ("`a.py:2` | single currency; revisit abroad", "`b.js:1` | fixed retry count",
                     "`b.js:2` | no paging", "`c.html:1` | copy not final"):
            self.assertIn(item, ledger)
        self.assertNotIn("just prose", ledger)
        other = self.run_cli("debt", "hack")
        self.assertIn("0 `hack:` comments found.", other.stdout)

    def test_handoff_in_one_call(self):
        out = self.run_cli("handoff", "Added --format json; 3 new tests pass.")
        self.assertEqual(out.returncode, 0, out.stderr)
        text = open(state.path(self.root, "STATUS.md"), encoding="utf-8").read()
        self.assertIn(": Added --format json; 3 new tests pass.", text.split("## Handoff", 1)[1])
        out = self.run_cli("handoff", "Second note.")
        self.assertIn("archived as H-", out.stdout)
        text = open(state.path(self.root, "STATUS.md"), encoding="utf-8").read()
        self.assertIn("Second note.", text)
        self.assertNotIn("Added --format json", text)
        hist = open(state.path(self.root, "HANDOFFS.md"), encoding="utf-8").read()
        self.assertIn("Added --format json", hist)

    def test_handoff_with_a_check_records_the_real_result(self):
        ok = self.run_cli("handoff", "--check", "echo '3 tests OK'", "Added --format json.")
        self.assertEqual(ok.returncode, 0, ok.stderr)
        text = open(state.path(self.root, "STATUS.md"), encoding="utf-8").read()
        self.assertIn('Added --format json. Check `echo \'3 tests OK\'`: exit 0, last line "3 tests OK".',
                      text)
        bad = self.run_cli("handoff", "--check", "echo 'FAILED (failures=1)'; exit 1", "Tried X.")
        self.assertEqual(bad.returncode, 1)
        text = open(state.path(self.root, "STATUS.md"), encoding="utf-8").read()
        self.assertIn('exit 1, last line "FAILED (failures=1)"', text)

    def test_journal_in_one_call_keeps_the_stamp_and_names_missing_sections(self):
        out = subprocess.run([sys.executable, BIN, "journal", "corpus", "--body", "-"],
                             input="## Result\n\n40 new findings.\n", capture_output=True,
                             text=True, cwd=self.root)
        self.assertEqual(out.returncode, 0, out.stderr)
        path = out.stdout.splitlines()[0]
        body = open(path, encoding="utf-8").read()
        self.assertIn("- **Date:** ", body)
        self.assertIn("- **Commit:** ", body)
        self.assertIn("40 new findings.", body)
        self.assertIn("Setup", out.stdout)
        self.assertIn("Interpretation", out.stdout)

    def test_broken_config_falls_back_to_defaults_and_says_so(self):
        self.write(".mandatum/config.json", "{ nope")
        cfg, err = state.load_config(self.root)
        self.assertIn("defaults apply", err)
        self.assertEqual(cfg["gates"]["PUBLIC"], "ask")

    def test_partial_config_keeps_the_other_defaults(self):
        self.write(".mandatum/config.json", '{"gates": {"SPEND": "deny"}, "frozen": ["a"]}')
        cfg, err = state.load_config(self.root)
        self.assertIsNone(err)
        self.assertEqual((cfg["gates"]["SPEND"], cfg["gates"]["PUBLIC"]), ("deny", "ask"))
        self.assertEqual(cfg["closeout"]["min_files"], 3)

    def test_cli_gate_rejects_unknown_gates(self):
        out = self.run_cli("gate", "WHATEVER", "x")
        self.assertNotEqual(out.returncode, 0)
        out = self.run_cli("gate", "G-PUBLIC", "post the article")
        self.assertIn("G-001", out.stdout)

    def test_cli_grant_roundtrip(self):
        out = self.run_cli("grant", "add", "git push origin main:main", "--gate", "PUBLIC",
                           "--uses", "2", "--note", "okay push")
        self.assertIn("S-001", out.stdout)
        self.assertIn("S-001", self.run_cli("grant", "list").stdout)
        self.assertEqual(state.load_grants(self.root)[0]["uses"], 2)
        self.run_cli("grant", "revoke", "S-001")
        self.assertEqual(state.load_grants(self.root), [])

    def test_prose_check(self):
        self.write("a.md", "Clean line.\nA line with a dash \u2014 here.\nLet us delve in.\n")
        out = self.run_cli("prose", "a.md")
        self.assertEqual(out.returncode, 1)
        self.assertIn("a.md:2: em dash", out.stdout)
        self.assertIn("PROSE FAIL: 2 hits", out.stdout)
        self.write("b.md", "Clean line.\n")
        self.assertIn("PROSE PASS", self.run_cli("prose", "b.md").stdout)

    def test_prose_fails_on_a_file_it_cannot_read(self):
        self.write("b.md", "Clean line.\n")
        out = self.run_cli("prose", "b.md", "missing.md")
        self.assertEqual(out.returncode, 1, out.stdout)
        self.assertIn("missing.md: cannot be read", out.stdout)
        self.assertIn("PROSE FAIL: 0 hits in 2 files, 1 could not be read", out.stdout)
        os.makedirs(os.path.join(self.root, "docs"))
        with open(os.path.join(self.root, "bytes.md"), "wb") as fh:
            fh.write(b"caf\xe9 \xff\xfe\n")
        out = self.run_cli("prose", "docs", "bytes.md")
        self.assertEqual(out.returncode, 1)
        self.assertIn("docs: cannot be read", out.stdout)
        self.assertIn("bytes.md: cannot be read", out.stdout)
        self.assertIn("PROSE FAIL: 0 hits in 2 files, 2 could not be read", out.stdout)

    def test_init_fills_the_records_and_leaves_the_templates_blank(self):
        today = state.today()
        self.assertIn("Last updated: %s" % today, state.read(state.path(self.root, "STATUS.md")))
        for name in ("CHARTER.md", "journal.md", "decision-sheet.md"):
            text = state.read(state.path(self.root, "templates", name))
            self.assertIn("{date}", text, name)
            self.assertNotIn(today, text, name)
        charter = state.read(state.path(self.root, "templates", "CHARTER.md"))
        self.assertIn("# Charter: Demo", charter)
        # the journal command still fills the date in when it uses the template
        self.assertIn("**Date:** %s" % today, state.read(state.new_journal(self.root, "x")))

    def test_grant_revoke_by_id_or_by_the_exact_text(self):
        self.run_cli("grant", "add", "git push origin main:main", "--gate", "PUBLIC")
        self.run_cli("grant", "add", "npm publish", "--gate", "PUBLIC")
        self.run_cli("grant", "add", "npm publish --tag next", "--gate", "PUBLIC")
        out = self.run_cli("grant", "revoke", "npm publish")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("S-002", out.stdout)
        self.assertEqual([g["id"] for g in state.load_grants(self.root)], ["S-001", "S-003"])
        out = self.run_cli("grant", "revoke", "S-003")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual([g["id"] for g in state.load_grants(self.root)], ["S-001"])
        for miss in ("git push origin", "S-009", "git push origin main:main --force"):
            out = self.run_cli("grant", "revoke", miss)
            self.assertNotEqual(out.returncode, 0, miss)
            self.assertIn("mandatum grant list", out.stderr)
        self.assertEqual([g["id"] for g in state.load_grants(self.root)], ["S-001"])
        out = self.run_cli("grant", "revoke")
        self.assertNotEqual(out.returncode, 0)

    def test_grant_add_takes_the_text_either_way(self):
        out = self.run_cli("grant", "add", "--gate", "PUBLIC", "--match", "npm publish")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(state.load_grants(self.root)[0]["match"], "npm publish")
        out = self.run_cli("grant", "add", "--gate", "PUBLIC")
        self.assertNotEqual(out.returncode, 0)
        self.assertIn("mandatum grant add '<command>' --gate PUBLIC", out.stderr)

    def test_default_safe_delete_list_is_the_same_everywhere(self):
        from mandatum_lib import gates
        names = list(gates.SAFE_DELETE_NAMES)
        self.assertEqual(state.DEFAULT_CONFIG["safe_delete"], names)
        with open(os.path.join(PLUGIN, "templates", "config.json"), encoding="utf-8") as fh:
            self.assertEqual(json.load(fh)["safe_delete"], names)
        self.assertEqual(state.load_config(self.root)[0]["safe_delete"], names)
        for gone in ("build", "out", "coverage"):
            self.assertNotIn(gone, names)
        doc = state.read(os.path.join(PLUGIN, "docs", "CONFIG.md"))
        for name in names:
            self.assertIn("`%s`" % name, doc, "CONFIG.md does not list %s" % name)


def run_plain(cwd, *args, **env_over):
    env = dict(os.environ)
    env.pop("CLAUDE_PROJECT_DIR", None)
    env.update(env_over)
    return subprocess.run([sys.executable, BIN] + list(args), capture_output=True, text=True,
                          cwd=cwd, env=env)


NOTICE = "No .mandatum/ here: using default settings."


class WithoutAProject(unittest.TestCase):
    """The checks work in any directory with the default settings; the records do not."""

    def setUp(self):
        self.dir = os.path.realpath(tempfile.mkdtemp(prefix="mandatum-plain-"))
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.assertIsNone(state.find_root(self.dir))

    def write(self, rel, text):
        full = os.path.join(self.dir, rel)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8") as fh:
            fh.write(text)

    def lines(self, out):
        return out.stdout.strip().split("\n")

    def test_check(self):
        out = run_plain(self.dir, "check", "npm publish")
        self.assertEqual(out.returncode, 3, out.stderr)
        self.assertEqual(self.lines(out)[0], NOTICE)
        self.assertTrue(self.lines(out)[1].startswith("ASK: Mandatum gate G-PUBLIC"), out.stdout)
        out = run_plain(self.dir, "check", "git push")
        self.assertEqual(out.returncode, 3)
        self.assertTrue(self.lines(out)[1].startswith("DENY"), out.stdout)
        out = run_plain(self.dir, "check", "npm", "test")
        self.assertEqual((out.returncode, self.lines(out)), (0, [NOTICE, "ALLOW"]))
        self.assertFalse(os.path.exists(os.path.join(self.dir, ".mandatum")))

    def test_release_check_in_a_repository_with_no_setup(self):
        git(self.dir, "init", "-q", "-b", "main")
        self.write("README.md", "ok\n")
        self.write("LICENSE", "MIT License\n")
        git(self.dir, "add", "-A")
        git(self.dir, "commit", "-q", "-m", "init")
        out = run_plain(self.dir, "release-check")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertEqual(self.lines(out)[0], NOTICE)
        self.assertTrue(self.lines(out)[-1].startswith("RELEASE-CHECK PASS: 2 files"), out.stdout)
        self.write("notes.txt", "reach me at %s\n" % ("someone" + "@" + "corp-mail.io"))
        git(self.dir, "add", "-A")
        git(self.dir, "commit", "-q", "-m", "more")
        sub = os.path.join(self.dir, "src")
        os.makedirs(sub)
        out = run_plain(sub, "release-check")   # from below, the whole repository is checked
        self.assertEqual(out.returncode, 1)
        self.assertIn("FAIL  notes.txt:1: e-mail address", out.stdout)
        self.assertTrue(self.lines(out)[-1].startswith("RELEASE-CHECK FAIL"), out.stdout)

    def test_release_check_in_a_plain_directory(self):
        self.write("a.txt", "fine\n")
        out = run_plain(self.dir, "release-check")
        self.assertEqual(self.lines(out)[0], NOTICE)
        self.assertTrue(self.lines(out)[-1].startswith("RELEASE-CHECK PASS"), out.stdout)

    def test_prose_and_trace(self):
        self.write("a.md", "The score was 0.731 on the test set.\n")
        self.write("results.json", '{"score": 0.731}\n')
        out = run_plain(self.dir, "prose", "a.md")
        self.assertEqual((out.returncode, self.lines(out)),
                         (0, [NOTICE, "PROSE PASS: 0 hits in 1 files"]))
        out = run_plain(self.dir, "trace", "--docs", "a.md", "--sources", "results.json")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertEqual(self.lines(out)[0], NOTICE)
        self.assertTrue(self.lines(out)[-1].startswith("TRACE PASS"), out.stdout)
        self.write("a.md", "The score was 0.999 on the test set.\n")
        out = run_plain(self.dir, "trace", "--docs", "a.md", "--sources", "results.json")
        self.assertEqual(out.returncode, 1)
        self.assertTrue(self.lines(out)[-1].startswith("TRACE FAIL"), out.stdout)

    def test_the_records_still_need_a_project(self):
        for args in (("decision", "x"), ("journal", "x"), ("gate", "PUBLIC", "x"), ("handoff",),
                     ("grant", "list"), ("grant", "add", "npm publish", "--gate", "PUBLIC"),
                     ("status",)):
            out = run_plain(self.dir, *args)
            self.assertNotEqual(out.returncode, 0, args)
            self.assertIn("No .mandatum/ directory found", out.stderr, args)
            self.assertEqual(out.stdout, "", args)
        self.assertEqual(os.listdir(self.dir), [])

    def test_inside_a_project_there_is_no_notice(self):
        subprocess.run([sys.executable, BIN, "init", self.dir], capture_output=True, check=True)
        out = run_plain(self.dir, "check", "npm", "test")
        self.assertEqual(out.stdout, "ALLOW\n")


class Doctor(ProjectCase):
    def test_a_healthy_setup(self):
        out = run_plain(self.root, "doctor")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertRegex(out.stdout, r"(?m)^python3: /\S+ \(\d+\.\d+")
        self.assertRegex(out.stdout, r"(?m)^git: /\S+")
        self.assertRegex(out.stdout, r"(?m)^hooks: ok")
        self.assertRegex(out.stdout, r"(?m)^config: ok$")
        self.assertNotIn("MISSING", out.stdout)
        self.assertTrue(out.stdout.strip().split("\n")[-1].startswith("DOCTOR OK"), out.stdout)

    def test_python3_or_git_not_on_the_path(self):
        empty = os.path.join(self.root, "empty-bin")
        os.makedirs(empty)
        out = run_plain(self.root, "doctor", PATH=empty)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertRegex(out.stdout, r"(?m)^python3: MISSING")
        self.assertRegex(out.stdout, r"(?m)^git: MISSING")
        last = out.stdout.strip().split("\n")[-1]
        self.assertTrue(last.startswith("DOCTOR: 2 problems"), out.stdout)

    def test_hooks_not_where_they_should_be(self):
        copy = os.path.realpath(tempfile.mkdtemp(prefix="mandatum-copy-"))
        self.addCleanup(shutil.rmtree, copy, True)
        for part in ("bin", "lib", "templates"):
            shutil.copytree(os.path.join(PLUGIN, part), os.path.join(copy, part),
                            ignore=shutil.ignore_patterns("__pycache__"))
        env = dict(os.environ)
        env.pop("CLAUDE_PROJECT_DIR", None)
        out = subprocess.run([sys.executable, os.path.join(copy, "bin", "mandatum"), "doctor"],
                             capture_output=True, text=True, cwd=self.root, env=env)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertRegex(out.stdout, r"(?m)^hooks: MISSING")
        self.assertIn("hooks.json", out.stdout)

    def test_an_unreadable_config_is_a_problem(self):
        self.write(".mandatum/config.json", "{ nope")
        out = run_plain(self.root, "doctor")
        self.assertRegex(out.stdout, r"(?m)^config: UNREADABLE")
        self.assertIn("DOCTOR: 1 problem", out.stdout)

    def test_outside_a_project(self):
        outside = os.path.realpath(tempfile.mkdtemp(prefix="mandatum-outside-"))
        self.addCleanup(shutil.rmtree, outside, True)
        out = run_plain(outside, "doctor")
        self.assertEqual(out.returncode, 0)
        self.assertIn("project: no .mandatum/ here or above", out.stdout)


if __name__ == "__main__":
    unittest.main()
