"""The git pre-push lock, and what the records refuse to hold."""
import json
import os
import subprocess
import sys
import tempfile
import shutil

from helpers import BIN, PLUGIN, ProjectCase, git, owner_env, state
from mandatum_lib import pushlock, release

GATE = os.path.join(PLUGIN, "hooks", "gate.py")
# Built at run time so this file itself passes the release check.
ADDR = "owner" + "@" + "gmail.com"
HOME_FILE = "/" + "Users/alice/notes.md"


class PushLock(ProjectCase):
    def setUp(self):
        super().setUp()
        self.remote = os.path.realpath(tempfile.mkdtemp(prefix="mandatum-remote-"))
        self.addCleanup(shutil.rmtree, self.remote, True)
        subprocess.run(["git", "init", "-q", "--bare", self.remote], check=True)
        with open(os.path.join(self.root, "a.txt"), "w") as fh:
            fh.write("a\n")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "one")
        git(self.root, "remote", "add", "origin", self.remote)

    def claude_push(self, *refspecs):
        """A push from a Claude Code shell: CLAUDECODE is set."""
        env = dict(owner_env(), CLAUDECODE="1", PATH=os.path.dirname(BIN) + os.pathsep +
                   os.environ.get("PATH", ""))
        return subprocess.run(["git", "-C", self.root, "push", "-q", "origin"] + list(refspecs),
                              capture_output=True, text=True, env=env)

    def gate(self, command):
        event = {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": self.root}
        subprocess.run([sys.executable, GATE], input=json.dumps(event), capture_output=True,
                       text=True)

    def remote_has(self, ref):
        return subprocess.run(["git", "-C", self.remote, "rev-parse", "-q", "--verify", ref],
                              capture_output=True).returncode == 0

    def test_init_installs_the_lock(self):
        self.assertEqual(pushlock.status(self.root), "installed")

    def test_unseen_push_from_claude_code_is_refused(self):
        run = self.claude_push("main:main")
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("not cleared by the gate", run.stderr)
        self.assertFalse(self.remote_has("main"))

    def test_owner_push_from_a_terminal_passes(self):
        git(self.root, "push", "-q", "origin", "main:main")
        self.assertTrue(self.remote_has("main"))

    def test_push_the_gate_saw_passes_once(self):
        self.gate("git push origin main:main")
        self.assertEqual(self.claude_push("main:main").returncode, 0)
        self.assertTrue(self.remote_has("main"))
        with open(os.path.join(self.root, "a.txt"), "a") as fh:
            fh.write("b\n")
        git(self.root, "commit", "-qam", "two")
        self.assertNotEqual(self.claude_push("main:main").returncode, 0, "the ticket is used up")

    def test_ticket_does_not_cover_another_branch_or_commit(self):
        git(self.root, "branch", "side")
        self.gate("git push origin main:main")
        self.assertNotEqual(self.claude_push("side:side").returncode, 0)
        self.assertFalse(self.remote_has("side"))
        with open(os.path.join(self.root, "a.txt"), "a") as fh:
            fh.write("c\n")
        git(self.root, "commit", "-qam", "moved on")
        self.assertNotEqual(self.claude_push("main:main").returncode, 0,
                            "the ticket names the commit the gate saw")

    def test_expired_ticket_is_refused(self):
        pushlock.on_tool_call("git push origin main:main", self.root, "allow", now=0)
        self.assertNotEqual(self.claude_push("main:main").returncode, 0)

    def test_another_pre_push_hook_is_never_overwritten(self):
        hook = pushlock.hook_path(self.root)
        with open(hook, "w") as fh:
            fh.write("#!/bin/sh\nexit 0\n")
        ok, msg = pushlock.install(self.root, BIN)
        self.assertFalse(ok)
        self.assertIn("mandatum prepush", msg)
        with open(hook) as fh:
            self.assertEqual(fh.read(), "#!/bin/sh\nexit 0\n")


class NoLock(ProjectCase):
    use_git = False

    def test_init_without_git_still_works(self):
        self.assertTrue(os.path.isdir(os.path.join(self.root, ".mandatum")))
        self.assertEqual(pushlock.status(self.root), "no-git")


class Records(ProjectCase):
    def run_cli(self, *args, stdin=None):
        return subprocess.run([sys.executable, BIN] + list(args), cwd=self.root, input=stdin,
                              capture_output=True, text=True, env=owner_env())

    def test_personal_data_is_found(self):
        self.assertEqual(release.personal_data("identity: Owner <%s>" % ADDR),
                         [ADDR])
        self.assertTrue(release.personal_data("saved at /private/tmp/claude-1/x/p9.txt"))
        self.assertTrue(release.personal_data("see " + HOME_FILE))
        self.assertEqual(release.personal_data("noreply@anthropic.com, test@example.com, "
                                               "/Users/me/project, src/app.ts"), [])

    def test_handoff_refuses_an_email_address_or_a_local_path(self):
        for note in ["identity checked (Owner <%s>)" % ADDR, "log at /private/tmp/a/b.txt"]:
            with self.subTest(note=note):
                run = self.run_cli("handoff", note)
                self.assertNotEqual(run.returncode, 0)
                self.assertIn("Not recorded", run.stderr)
                self.assertNotIn(note, state.read(state.path(self.root, "STATUS.md")))
        self.assertEqual(self.run_cli("handoff", "log at /private/tmp/a/b.txt",
                                      "--allow-personal").returncode, 0)

    def test_journal_and_decision_refuse_too(self):
        self.assertNotEqual(self.run_cli("journal", "x", "--body", "-",
                                         stdin="mail " + ADDR).returncode, 0)
        self.assertNotEqual(self.run_cli("decision", "Use " + ADDR).returncode, 0)

    def test_handoff_date_is_not_doubled(self):
        self.run_cli("handoff", "%s: P9 done" % state.today())
        text = state.read(state.path(self.root, "STATUS.md"))
        self.assertIn("%s: P9 done" % state.today(), text)
        self.assertNotIn("%s: %s:" % (state.today(), state.today()), text)

    def test_check_evidence_has_paths_shortened(self):
        # A fixed home path: a CI runner's own home (/home/runner) counts as a placeholder.
        self.run_cli("handoff", "--check", "echo at %s and /private/tmp/y/z" %
                     HOME_FILE.replace("notes.md", "x"), "ran it")
        text = state.read(state.path(self.root, "STATUS.md"))
        self.assertIn("at ~/x and <tmp>", text)
        self.assertFalse(release.personal_data(text.split("## Handoff")[1]))


class LockReview(PushLock):
    """Findings of the 0.3.0 review, each pinned."""

    def ok(self, *refspecs, flags=()):
        env = dict(owner_env(), CLAUDECODE="1", PATH=os.path.dirname(BIN) + os.pathsep +
                   os.environ.get("PATH", ""))
        return subprocess.run(["git", "-C", self.root, "push", "-q"] + list(flags) +
                              ["origin"] + list(refspecs), capture_output=True, text=True,
                              env=env).returncode == 0

    def gate_cmd(self, command):
        self.gate(command)

    def test_a_declined_push_leaves_no_ticket_for_a_script(self):
        self.gate("git push origin main:main")      # asked; the owner says no
        self.gate("bash push.sh")                    # the next tool call
        self.assertFalse(self.ok("main:main"))
        self.assertFalse(self.remote_has("main"))

    def test_bulk_tags_ticket_covers_every_tag_and_nothing_else(self):
        git(self.root, "push", "-q", "origin", "main:main")
        git(self.root, "branch", "feat")
        git(self.root, "push", "-q", "origin", "feat:feat")
        git(self.root, "tag", "v3")
        git(self.root, "tag", "v4")
        self.gate("git push --tags origin")
        self.assertTrue(self.ok(flags=("--tags",)))
        self.assertTrue(self.remote_has("refs/tags/v3") and self.remote_has("refs/tags/v4"))
        self.gate("git push --tags origin")
        self.assertFalse(self.ok(":feat"), "a tags ticket never covers a delete")
        self.assertTrue(self.remote_has("refs/heads/feat"))

    def test_an_approved_delete_passes(self):
        git(self.root, "branch", "feat")
        git(self.root, "push", "-q", "origin", "feat:feat")
        self.gate("git push --delete origin feat")
        self.assertTrue(self.ok("feat", flags=("--delete",)))
        self.assertFalse(self.remote_has("refs/heads/feat"))

    def test_an_annotated_tag_passes(self):
        git(self.root, "tag", "-a", "v1", "-m", "release")
        self.gate("git push origin refs/tags/v1:refs/tags/v1")
        self.assertTrue(self.ok("refs/tags/v1:refs/tags/v1"))

    def test_option_values_are_not_the_remote(self):
        subprocess.run(["git", "-C", self.remote, "config", "receive.advertisePushOptions",
                        "true"], check=True)
        self.gate("git push -o ci.skip origin main:main")
        self.assertTrue(self.ok("main:main", flags=("-o", "ci.skip")))

    def test_a_branch_ticket_does_not_cover_a_tag_of_the_same_name(self):
        git(self.root, "tag", "main2")
        git(self.root, "branch", "main2")
        self.gate("git push origin main:main2")
        self.assertFalse(self.ok("refs/tags/main2:refs/tags/main2"))

    def test_an_ordinary_ticket_does_not_cover_a_force_push(self):
        git(self.root, "push", "-q", "origin", "main:main")
        with open(os.path.join(self.root, "a.txt"), "a") as fh:
            fh.write("x\n")
        git(self.root, "commit", "-qam", "two")
        git(self.root, "push", "-q", "origin", "main:main")
        git(self.root, "reset", "-q", "--hard", "HEAD~1")
        with open(os.path.join(self.root, "a.txt"), "a") as fh:
            fh.write("y\n")
        git(self.root, "commit", "-qam", "other")
        self.gate("git push origin main:main")
        self.assertFalse(self.ok("+main:main"), "the ticket was for an ordinary push")
        self.gate("git push --force origin main:main")
        self.assertTrue(self.ok("main:main", flags=("--force",)))

    def test_one_push_run_uses_up_the_tickets(self):
        self.gate("git push origin main:main")
        git(self.root, "branch", "side")
        self.assertFalse(self.ok("side:side"))
        self.assertFalse(self.ok("main:main"), "the refused run used the ticket up")


class RecordsReview(Records):
    def test_check_evidence_redacts_secrets_and_addresses(self):
        token = "ghp_" + "abcdefghijklmnopqrstuvwxyz0123456789AB"
        self.run_cli("handoff", "--check", "echo %s %s" % (token, ADDR), "done")
        text = state.read(state.path(self.root, "STATUS.md"))
        self.assertNotIn(token, text)
        self.assertNotIn(ADDR, text)
        self.assertIn("<redacted>", text)

    def test_tmp_inside_other_paths_is_not_personal(self):
        self.assertEqual(release.personal_data("Cache in build/tmp/cache; see "
                                               "https://example.com/tmp/x"), [])


class LockReview2(PushLock):
    """Findings of the second 0.3.0 review on the lock, each pinned."""

    def ok(self, *refspecs):
        env = dict(owner_env(), CLAUDECODE="1", PATH=os.path.dirname(BIN) + os.pathsep +
                   os.environ.get("PATH", ""))
        return subprocess.run(["git", "-C", self.root, "push", "-q", "origin"] + list(refspecs),
                              capture_output=True, text=True, env=env).returncode == 0

    def test_a_call_outside_any_project_clears_the_tickets(self):
        self.gate("git push origin main:main")       # asked; the owner says no
        outside = os.path.realpath(tempfile.mkdtemp(prefix="mandatum-outside-"))
        self.addCleanup(shutil.rmtree, outside, True)
        event = {"tool_name": "Bash", "tool_input": {"command": "git -C %s push origin "
                                                                "main:main" % self.root},
                 "cwd": outside}
        subprocess.run([sys.executable, GATE], input=json.dumps(event), capture_output=True,
                       text=True)
        self.assertFalse(self.ok("main:main"))
        self.assertFalse(self.remote_has("main"))

    def test_follow_tags_is_covered(self):
        git(self.root, "tag", "-a", "v1", "-m", "v1")
        git(self.root, "config", "push.followTags", "true")
        self.gate("git push origin main:main")
        self.assertTrue(self.ok("main:main"))
        self.assertTrue(self.remote_has("refs/tags/v1"))
