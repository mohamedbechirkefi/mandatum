"""The three hooks, driven the way the harness drives them: JSON on stdin."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

from helpers import BIN, PLUGIN, ProjectCase, git, state


def bash(command, cwd):
    return {"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": cwd,
            "session_id": "abc-123", "tool_input": {"command": command}}


def decision(out):
    return json.loads(out.stdout)["hookSpecificOutput"]


class GateHook(ProjectCase):
    def test_silent_outside_a_project(self):
        outside = os.path.realpath(tempfile.mkdtemp(prefix="mandatum-outside-"))
        self.addCleanup(shutil.rmtree, outside, True)
        out = self.run_hook("gate.py", bash("git push", outside), cwd=outside)
        self.assertEqual((out.returncode, out.stdout, out.stderr), (0, "", ""))

    def test_ordinary_command_produces_no_output(self):
        out = self.run_hook("gate.py", bash("npm test", self.root))
        self.assertEqual((out.returncode, out.stdout, out.stderr), (0, "", ""))

    def test_push_asks_with_a_reason(self):
        out = self.run_hook("gate.py", bash("git push origin main:main", self.root))
        got = decision(out)
        self.assertEqual(got["hookEventName"], "PreToolUse")
        self.assertEqual(got["permissionDecision"], "ask")
        self.assertIn("G-PUBLIC", got["permissionDecisionReason"])

    def test_unnamed_push_is_denied(self):
        got = decision(self.run_hook("gate.py", bash("git push", self.root)))
        self.assertEqual(got["permissionDecision"], "deny")
        self.assertIn("name the remote", got["permissionDecisionReason"])

    def test_project_found_from_a_subdirectory(self):
        sub = os.path.join(self.root, "src", "deep")
        os.makedirs(sub)
        got = decision(self.run_hook("gate.py", bash("npm publish", sub), cwd=sub))
        self.assertEqual(got["permissionDecision"], "ask")

    def test_write_tools(self):
        self.cfg(frozen=["protocol.md"])
        for tool, key in (("Write", "file_path"), ("Edit", "file_path"),
                          ("NotebookEdit", "notebook_path")):
            event = {"tool_name": tool, "cwd": self.root,
                     "tool_input": {key: os.path.join(self.root, "protocol.md")}}
            got = decision(self.run_hook("gate.py", event))
            self.assertEqual(got["permissionDecision"], "ask", tool)
            self.assertIn("G-FREEZE", got["permissionDecisionReason"])
        event = {"tool_name": "Write", "cwd": self.root,
                 "tool_input": {"file_path": os.path.join(self.root, "src/a.py")}}
        self.assertEqual(self.run_hook("gate.py", event).stdout, "")
        event = {"tool_name": "Edit", "cwd": self.root,
                 "tool_input": {"file_path": state.path(self.root, "grants.json")}}
        self.assertIn("G-OWNER", decision(self.run_hook("gate.py", event))
                      ["permissionDecisionReason"])

    def test_other_tools_and_bad_input_pass(self):
        event = {"tool_name": "Read", "cwd": self.root, "tool_input": {"file_path": "x"}}
        self.assertEqual(self.run_hook("gate.py", event).stdout, "")
        out = self.run_hook("gate.py", "this is not json")
        self.assertEqual((out.returncode, out.stdout), (0, ""))

    def test_broken_grants_file_grants_nothing(self):
        self.write(".mandatum/grants.json", "[1, 2")
        got = decision(self.run_hook("gate.py", bash("npm publish", self.root)))
        self.assertEqual(got["permissionDecision"], "ask")

    def test_standing_grant_lets_the_exact_command_through(self):
        state.save_grants(self.root, [{"id": "S-001", "gate": "PUBLIC", "mode": "exact",
                                       "match": "git push origin main:main", "uses": 1}])
        self.assertEqual(self.run_hook("gate.py", bash("git push origin main:main",
                                                       self.root)).stdout, "")
        got = decision(self.run_hook("gate.py", bash("git push origin main:main", self.root)))
        self.assertEqual(got["permissionDecision"], "ask")


class SessionStartHook(ProjectCase):
    def test_brief_carries_status_and_pending_gates(self):
        state.gate_request(self.root, "PUBLIC", "publish the v1 site")
        out = self.run_hook("session_start.py", {"cwd": self.root, "source": "startup"})
        got = json.loads(out.stdout)["hookSpecificOutput"]
        self.assertEqual(got["hookEventName"], "SessionStart")
        text = got["additionalContext"]
        self.assertIn("<mandatum-brief>", text)
        self.assertIn("# Status: Demo", text)
        self.assertIn("G-001 PUBLIC: publish the v1 site", text)
        self.assertIn("no charter yet", text)

    def test_long_status_is_truncated_with_a_notice(self):
        self.write(".mandatum/STATUS.md", "# Status\n\n" + "filler line\n" * 2000)
        out = self.run_hook("session_start.py", {"cwd": self.root})
        text = json.loads(out.stdout)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("STATUS.md truncated at 6000 characters", text)
        self.assertLess(len(text), 9000)

    def test_silent_outside_a_project(self):
        outside = os.path.realpath(tempfile.mkdtemp(prefix="mandatum-outside-"))
        self.addCleanup(shutil.rmtree, outside, True)
        out = self.run_hook("session_start.py", {"cwd": outside}, cwd=outside)
        self.assertEqual((out.returncode, out.stdout), (0, ""))


class CloseoutHook(ProjectCase):
    def setUp(self):
        super().setUp()
        readme = self.write("README.md", "x\n")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "init")
        old = time.time() - 3600
        os.utime(state.path(self.root, "STATUS.md"), (old, old))
        os.utime(readme, (old - 3600, old - 3600))   # the first commit is older work
        self.event = {"cwd": self.root, "session_id": "sess-1", "stop_hook_active": False}

    def touch(self, n):
        for i in range(n):
            self.write("src/f%d.py" % i, "x = %d\n" % i)

    def test_quiet_turn_is_not_blocked(self):
        self.touch(2)
        self.assertEqual(self.run_hook("closeout.py", self.event).stdout, "")

    def test_real_work_with_stale_status_blocks_once(self):
        self.touch(3)
        got = json.loads(self.run_hook("closeout.py", self.event).stdout)
        self.assertEqual(got["decision"], "block")
        self.assertIn("3 files changed", got["reason"])
        # the same session is not nagged again inside the reminder window
        self.assertEqual(self.run_hook("closeout.py", self.event).stdout, "")
        # another session still gets its own reminder
        other = dict(self.event, session_id="sess-2")
        self.assertIn("block", self.run_hook("closeout.py", other).stdout)

    def test_never_blocks_a_forced_continuation(self):
        self.touch(5)
        event = dict(self.event, stop_hook_active=True)
        self.assertEqual(self.run_hook("closeout.py", event).stdout, "")

    def test_fresh_status_is_enough(self):
        self.touch(5)
        os.utime(state.path(self.root, "STATUS.md"), None)
        future = time.time() + 5
        os.utime(state.path(self.root, "STATUS.md"), (future, future))
        self.assertEqual(self.run_hook("closeout.py", self.event).stdout, "")

    def test_can_be_switched_off(self):
        self.touch(5)
        self.cfg(closeout={"mode": "off"})
        old = time.time() - 3600
        os.utime(state.path(self.root, "STATUS.md"), (old, old))
        self.assertEqual(self.run_hook("closeout.py", self.event).stdout, "")


def verdict(out):
    """The decision a hook run stands for: no output means the action goes through."""
    return decision(out)["permissionDecision"] if out.stdout.strip() else "allow"


class BrokenConfig(ProjectCase):
    """While config.json cannot be parsed, the project's own rules are unknown, so every
    action that changes something goes to the owner. Reading stays free."""

    def setUp(self):
        super().setUp()
        self.write(".mandatum/config.json", "{ not json")

    def test_every_command_that_does_something_asks_and_says_why(self):
        for command in ("npm publish", "npm test", "rm notes.txt", "python3 train.py",
                        "echo x > out.txt", "git commit -m wip", "make", "ls | xargs touch"):
            got = decision(self.run_hook("gate.py", bash(command, self.root)))
            self.assertEqual(got["permissionDecision"], "ask", command)
            reason = got["permissionDecisionReason"]
            self.assertIn("G-OWNER", reason, command)
            self.assertIn("config.json cannot be read", reason, command)
            self.assertIn("mandatum doctor", reason, command)

    def test_every_file_write_asks(self):
        for tool, key in (("Write", "file_path"), ("Edit", "file_path"),
                          ("MultiEdit", "file_path"), ("NotebookEdit", "notebook_path")):
            event = {"tool_name": tool, "cwd": self.root,
                     "tool_input": {key: os.path.join(self.root, "src", "a.py")}}
            got = decision(self.run_hook("gate.py", event))
            self.assertEqual(got["permissionDecision"], "ask", tool)
            self.assertIn("mandatum doctor", got["permissionDecisionReason"])

    def test_reading_stays_quiet(self):
        for command in ("ls -la", "git status", "git diff --stat", "cat .mandatum/config.json",
                        "grep -rn TODO src", "mandatum doctor", "pwd && ls",
                        "python3 %s doctor" % BIN, "wc -l README.md 2>/dev/null"):
            out = self.run_hook("gate.py", bash(command, self.root))
            self.assertEqual((out.returncode, out.stdout, out.stderr), (0, "", ""), command)
        event = {"tool_name": "Read", "cwd": self.root, "tool_input": {"file_path": "x"}}
        self.assertEqual(self.run_hook("gate.py", event).stdout, "")

    def test_a_refused_command_stays_refused(self):
        got = decision(self.run_hook("gate.py", bash("git push", self.root)))
        self.assertEqual(got["permissionDecision"], "deny")

    def test_check_says_the_same(self):
        out = self.run_cli("check", "npm test")
        self.assertEqual(out.returncode, 3, out.stdout)
        self.assertTrue(out.stdout.startswith("ASK"), out.stdout)
        self.assertIn("mandatum doctor", out.stdout)
        self.assertIn("OWNER config-unreadable", out.stdout)
        out = self.run_cli("check", "ls -la")
        self.assertEqual((out.returncode, out.stdout.strip()), (0, "ALLOW"))

    def test_a_good_config_is_not_affected(self):
        self.run_cli("init", self.root)  # does not overwrite
        self.write(".mandatum/config.json", "{}")
        for command in ("npm test", "rm notes.txt", "python3 train.py", "echo x > out.txt"):
            self.assertEqual(self.run_hook("gate.py", bash(command, self.root)).stdout, "",
                             command)


class CheckAgreesWithTheHook(ProjectCase):
    """`mandatum check` is the dry run of the hook: same answer, nothing spent."""

    def both(self, command):
        check = self.run_cli("check", command)
        word = check.stdout.split("\n")[0].split(":")[0].strip().lower()
        self.assertEqual(check.returncode, 0 if word == "allow" else 3, check.stdout)
        hook = verdict(self.run_hook("gate.py", bash(command, self.root)))
        return word, hook

    def same(self, command, want):
        self.assertEqual(self.both(command), (want, want), command)

    def grant(self, match, gate="PUBLIC", uses=None, mode="exact"):
        state.save_grants(self.root, [{"id": "S-001", "gate": gate, "mode": mode,
                                       "match": match, "uses": uses}])

    def test_defaults(self):
        self.same("npm test", "allow")
        self.same("npm publish", "ask")
        self.same("git push", "deny")

    def test_a_gate_in_deny_mode(self):
        self.cfg(gates={"PUBLIC": "deny"})
        self.same("npm publish", "deny")
        self.same("npm test", "allow")
        self.grant("npm publish")
        self.same("npm publish", "allow")
        self.same("npm publish --tag next", "deny")

    def test_an_allow_rule(self):
        self.cfg(allow=["^gh issue comment "])
        self.same("gh issue comment 12 --body done", "allow")
        self.same("gh issue close 12", "ask")
        self.cfg(allow=["^gh issue comment "], gates={"PUBLIC": "deny"})
        self.same("gh issue comment 12 --body done", "allow")
        self.same("gh issue close 12", "deny")

    def test_a_gate_switched_off(self):
        self.cfg(gates={"PUBLIC": "off"})
        self.same("npm publish", "allow")
        self.same("git push", "deny")           # a refusal is not a gate mode
        self.same("rm -rf src", "ask")          # the other gates still ask

    def test_two_gates_need_two_grants(self):
        self.cfg(frozen=["data/test/"])
        self.write("data/test/labels.csv", "a\n")
        self.grant("rm -rf data", gate="DESTRUCTIVE")
        self.same("rm -rf data", "ask")

    def test_check_spends_nothing_and_the_hook_spends_one(self):
        self.grant("npm publish", uses=1)
        for _ in range(3):
            out = self.run_cli("check", "npm publish")
            self.assertTrue(out.stdout.startswith("ALLOW"), out.stdout)
            self.assertIn("standing grant", out.stdout)
        self.assertEqual(state.load_grants(self.root)[0]["uses"], 1)
        self.same("npm publish", "allow")
        self.assertEqual(state.load_grants(self.root)[0]["uses"], 0)
        self.same("npm publish", "ask")

    def test_a_clean_command_prints_one_word(self):
        out = self.run_cli("check", "ls", "-la")
        self.assertEqual((out.returncode, out.stdout), (0, "ALLOW\n"))


class CloseoutWhatCounts(ProjectCase):
    """Which changes the stop hook counts as work done since STATUS.md was written."""

    def setUp(self):
        super().setUp()
        readme = self.write("README.md", "x\n")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "init")
        self.age_status(self.root)
        then = time.time() - 7200
        os.utime(readme, (then, then))   # the first commit is older work
        self.event = {"cwd": self.root, "session_id": "sess-1", "stop_hook_active": False}

    def age_status(self, root, seconds=3600):
        then = time.time() - seconds
        os.utime(state.path(root, "STATUS.md"), (then, then))

    def blocked(self, event=None):
        out = self.run_hook("closeout.py", event or self.event)
        self.assertEqual((out.returncode, out.stderr), (0, ""))
        return json.loads(out.stdout)["reason"] if out.stdout.strip() else None

    def test_work_that_was_committed_still_counts(self):
        for i in range(3):
            self.write("src/f%d.py" % i, "x = %d\n" % i)
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "work")
        self.assertEqual(git(self.root, "status", "--porcelain", "--", "src"), "")
        reason = self.blocked()
        self.assertIsNotNone(reason)
        self.assertIn("3 files changed", reason)
        self.assertIn("src/f0.py", reason)

    def test_committed_and_uncommitted_work_add_up_without_double_counting(self):
        self.write("src/a.py", "a\n")
        self.write("src/b.py", "b\n")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "work")
        self.write("src/b.py", "b2\n")
        self.assertIsNone(self.blocked())           # two files, the limit is three
        self.write("src/c.py", "c\n")
        self.assertIn("3 files changed", self.blocked())

    def test_status_written_after_the_work_is_enough_even_if_the_commit_comes_later(self):
        for i in range(4):
            self.write("src/f%d.py" % i, "x = %d\n" % i)
        soon = time.time() + 5
        os.utime(state.path(self.root, "STATUS.md"), (soon, soon))
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "work and status")
        self.assertIsNone(self.blocked())

    def test_old_commits_and_the_record_itself_do_not_count(self):
        for i in range(3):
            self.write(".mandatum/journal/j%d.md" % i, "entry\n")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "records")
        self.assertIsNone(self.blocked())

    def test_project_in_a_subdirectory_of_the_repository(self):
        repo = os.path.realpath(tempfile.mkdtemp(prefix="mandatum-mono-"))
        self.addCleanup(shutil.rmtree, repo, True)
        git(repo, "init", "-q", "-b", "main")
        app = os.path.join(repo, "app")
        out = subprocess.run([sys.executable, BIN, "init", app, "--name", "App"],
                             capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.age_status(app)
        event = dict(self.event, cwd=app)
        for i in range(4):   # work in a sibling package is not this project's work
            with open(os.path.join(repo, "other%d.py" % i), "w") as fh:
                fh.write("x\n")
        self.assertIsNone(self.blocked(event))
        os.makedirs(os.path.join(app, "src"))
        for i in range(3):
            with open(os.path.join(app, "src", "f%d.py" % i), "w") as fh:
                fh.write("x\n")
        reason = self.blocked(event)
        self.assertIsNotNone(reason)
        self.assertIn("3 files changed", reason)
        self.assertIn("src/f0.py", reason)
        self.assertNotIn("other", reason)


class CloseoutWithoutGit(ProjectCase):
    use_git = False

    def setUp(self):
        super().setUp()
        then = time.time() - 3600
        os.utime(state.path(self.root, "STATUS.md"), (then, then))
        self.event = {"cwd": self.root, "session_id": "sess-1", "stop_hook_active": False}

    def test_changed_files_are_found_by_their_dates(self):
        for i in range(3):
            self.write("src/f%d.py" % i, "x\n")
        got = json.loads(self.run_hook("closeout.py", self.event).stdout)
        self.assertEqual(got["decision"], "block")
        self.assertIn("3 files changed", got["reason"])

    def test_dependencies_caches_and_old_files_do_not_count(self):
        for i in range(4):
            self.write("node_modules/pkg/f%d.js" % i, "x\n")
            self.write("src/__pycache__/f%d.pyc" % i, "x\n")
            self.write(".venv/lib/f%d.py" % i, "x\n")
            self.write(".mandatum/journal/j%d.md" % i, "x\n")
            self.write(".git/objects/o%d" % i, "x\n")
            old = self.write("docs/old%d.md" % i, "x\n")
            then = time.time() - 7200
            os.utime(old, (then, then))
        self.write("src/a.py", "x\n")
        self.write("src/b.py", "x\n")
        self.assertEqual(self.run_hook("closeout.py", self.event).stdout, "")


class HooksNeverCrash(ProjectCase):
    """A hook that raises must not take the session down with it. The copies below have
    no library next to them, so every import fails."""

    def setUp(self):
        super().setUp()
        self.broken = os.path.realpath(tempfile.mkdtemp(prefix="mandatum-broken-"))
        self.addCleanup(shutil.rmtree, self.broken, True)
        shutil.copytree(os.path.join(PLUGIN, "hooks"), os.path.join(self.broken, "hooks"),
                        ignore=shutil.ignore_patterns("__pycache__"))
        self.outside = os.path.realpath(tempfile.mkdtemp(prefix="mandatum-outside-"))
        self.addCleanup(shutil.rmtree, self.outside, True)

    def run_broken(self, name, event, cwd):
        env = dict(os.environ)
        env.pop("CLAUDE_PROJECT_DIR", None)
        return subprocess.run([sys.executable, os.path.join(self.broken, "hooks", name)],
                              input=event if isinstance(event, str) else json.dumps(event),
                              capture_output=True, text=True, cwd=cwd, env=env)

    def test_outside_a_project_a_broken_hook_is_silent(self):
        for name in ("gate.py", "closeout.py", "session_start.py"):
            out = self.run_broken(name, bash("git push", self.outside), self.outside)
            self.assertEqual((out.returncode, out.stdout, out.stderr), (0, "", ""), name)

    def test_inside_a_project_a_broken_gate_asks(self):
        for event in (bash("git push", self.root), bash("ls", self.root),
                      {"tool_name": "Write", "cwd": self.root,
                       "tool_input": {"file_path": "a.py"}}):
            out = self.run_broken("gate.py", event, self.root)
            self.assertEqual((out.returncode, out.stderr), (0, ""))
            got = decision(out)
            self.assertEqual(got["permissionDecision"], "ask")
            self.assertIn("mandatum doctor", got["permissionDecisionReason"])
        event = {"tool_name": "Read", "cwd": self.root, "tool_input": {"file_path": "a.py"}}
        self.assertEqual(self.run_broken("gate.py", event, self.root).stdout, "")

    def test_inside_a_project_the_other_hooks_stay_out_of_the_way(self):
        out = self.run_broken("closeout.py", {"cwd": self.root, "session_id": "s"}, self.root)
        self.assertEqual((out.returncode, out.stdout, out.stderr), (0, "", ""))
        out = self.run_broken("session_start.py", {"cwd": self.root}, self.root)
        self.assertEqual((out.returncode, out.stderr), (0, ""))
        text = json.loads(out.stdout)["hookSpecificOutput"]["additionalContext"]
        self.assertIn(".mandatum/STATUS.md", text)

    def test_input_that_is_not_an_event_is_ignored(self):
        for name in ("gate.py", "closeout.py", "session_start.py"):
            for raw in ("", "not json", "[1, 2]", '"text"', "null", '{"tool_name": "Bash", '
                        '"tool_input": "ls", "cwd": 7}'):
                out = self.run_hook(name, raw, cwd=self.outside)
                self.assertEqual((out.returncode, out.stdout, out.stderr), (0, "", ""),
                                 "%s given %r" % (name, raw))

    def test_a_status_file_that_cannot_be_decoded_does_not_crash_the_brief(self):
        with open(state.path(self.root, "STATUS.md"), "wb") as fh:
            fh.write(b"# Status\n\xff\xfe broken bytes\n")
        out = self.run_hook("session_start.py", {"cwd": self.root})
        self.assertEqual((out.returncode, out.stderr), (0, ""))
        self.assertIn("mandatum-brief", out.stdout)


if __name__ == "__main__":
    unittest.main()
