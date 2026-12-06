"""Charter amendments: proposed by a session, applied by the owner."""
import shutil
import subprocess
import sys

from helpers import BIN, PLUGIN, ProjectCase, owner_env, state
from mandatum_lib import amend, cli, gates


class Amend(ProjectCase):
    def setUp(self):
        super().setUp()
        shutil.copy(PLUGIN + "/templates/CHARTER.md", state.path(self.root, "CHARTER.md"))
        p = state.path(self.root, "CHARTER.md")
        text = state.read(p).replace("Status: draft", "Status: approved (2026-12-06)", 1)
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(text)

    def run_cli(self, *args):
        return subprocess.run([sys.executable, BIN] + list(args), cwd=self.root,
                              capture_output=True, text=True, env=owner_env())

    def charter(self):
        return state.read(state.path(self.root, "CHARTER.md"))

    def test_propose_then_apply(self):
        run = self.run_cli("amend", "## End state", "## End state (what done means)", "clearer")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("P-001", run.stdout)
        self.assertNotIn("what done means", self.charter(), "a proposal changes nothing")
        run = self.run_cli("amend", "apply", "P-001")
        self.assertEqual(run.returncode, 0, run.stderr)
        text = self.charter()
        self.assertIn("## End state (what done means)", text)
        self.assertIn("**A-1 (%s, applied by the owner from proposal P-001).** clearer."
                      % state.today(), text)
        self.assertNotIn("(none)", text.split("## Amendments")[1])
        self.assertNotEqual(self.run_cli("amend", "apply", "P-001").returncode, 0)

    def test_old_text_must_appear_exactly_once(self):
        self.assertNotEqual(self.run_cli("amend", "no such text", "x", "y").returncode, 0)
        self.assertNotEqual(self.run_cli("amend", "|", "x", "y").returncode, 0)

    def test_a_charter_changed_since_the_proposal_is_not_patched(self):
        pid = amend.propose(self.root, "## End state", "## Goal", "shorter")
        p = state.path(self.root, "CHARTER.md")
        text = self.charter().replace("## End state", "## Target")
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(text)
        with self.assertRaises(ValueError):
            amend.apply(self.root, pid)

    def test_applying_asks_the_owner_and_proposing_does_not(self):
        cfg = state.load_config(self.root)[0]
        apply_rules = [f.rule for f in gates.classify_command(
            "mandatum amend apply P-001", self.root, cfg, self.root)]
        self.assertEqual(apply_rules, ["charter-amend"])
        self.assertEqual(gates.classify_command(
            'mandatum amend "## End state" "## Goal" "shorter"', self.root, cfg, self.root), [])

    def test_numbering_continues_after_existing_amendments(self):
        p = state.path(self.root, "CHARTER.md")
        text = self.charter().replace("## Amendments\n\n(none)",
                                      "## Amendments\n\n**A-2 (2026-11-30).** Earlier.")
        self.assertIn("**A-2", text)
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(text)
        aid = amend.apply(self.root, amend.propose(self.root, "## Scope", "## Scope and limits",
                                                   "names the limits"))
        self.assertEqual(aid, "A-3")
        self.assertLess(self.charter().index("**A-2"), self.charter().index("**A-3"))


class AmendReview(Amend):
    def test_the_same_text_can_be_amended_twice(self):
        amend.apply(self.root, amend.propose(self.root, "## Scope", "## Scope v2", "first"))
        pid = amend.propose(self.root, "## Scope v2", "## Scope v3", "second")
        self.assertEqual(amend.apply(self.root, pid), "A-2")
        self.assertIn("## Scope v3", self.charter())

    def test_the_owner_question_shows_the_edit(self):
        amend.propose(self.root, "## Scope", "## Scope and limits", "names the limits")
        cfg = state.load_config(self.root)[0]
        reason = gates.classify_command("mandatum amend apply P-001", self.root, cfg,
                                        self.root)[0].reason
        self.assertIn("`## Scope` with `## Scope and limits`", reason)

    def test_proposals_are_protected_once_the_charter_is_approved(self):
        cfg = state.load_config(self.root)[0]
        self.assertIn("OWNER", [f.gate for f in gates.classify_write(
            state.path(self.root, "sheets", "amendments.json"), self.root, cfg, self.root)])
        self.assertIn("OWNER", [f.gate for f in gates.classify_command(
            "echo '[]' > .mandatum/sheets/amendments.json", self.root, cfg, self.root)])
