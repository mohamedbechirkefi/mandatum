"""Structural checks on the skills, the agent and the manifests.

These do not test whether a skill changes a model's behaviour (that needs live runs).
They catch the mechanical defects: a skill that names a command or a file that does not
exist, a missing description, a manifest that disagrees with the code.
"""
import glob
import json
import os
import re
import unittest

from helpers import PLUGIN

import sys
sys.path.insert(0, os.path.join(PLUGIN, "lib"))
from mandatum_lib import __version__, cli  # noqa: E402

SKILLS = ["start", "continue", "phase", "build", "verify", "decide", "release", "design",
          "report", "closeout", "grant", "review", "audit"]
MAX_BYTES = 12000


def read(*parts):
    with open(os.path.join(PLUGIN, *parts), encoding="utf-8") as fh:
        return fh.read()


def frontmatter(text):
    m = re.match(r"---\n(.*?)\n---\n", text, re.S)
    if not m:
        return None
    out = {}
    for line in m.group(1).split("\n"):
        key, _, value = line.partition(":")
        out[key.strip()] = value.strip()
    return out


def subcommands():
    parser = cli.build_parser()
    for action in parser._actions:
        if getattr(action, "choices", None) and isinstance(action.choices, dict):
            return set(action.choices)
    return set()


class Skills(unittest.TestCase):
    def test_every_skill_exists_with_matching_name_and_a_real_description(self):
        found = sorted(os.path.basename(os.path.dirname(p))
                       for p in glob.glob(os.path.join(PLUGIN, "skills", "*", "SKILL.md")))
        self.assertEqual(found, sorted(SKILLS))
        for name in SKILLS:
            meta = frontmatter(read("skills", name, "SKILL.md"))
            self.assertIsNotNone(meta, name)
            self.assertEqual(meta.get("name"), name)
            self.assertGreater(len(meta.get("description", "")), 80, name)
            self.assertLess(len(meta.get("description", "")), 1024, name)

    def test_skills_stay_small_enough_to_load_cheaply(self):
        for name in SKILLS:
            size = len(read("skills", name, "SKILL.md").encode("utf-8"))
            self.assertLess(size, MAX_BYTES, "%s is %d bytes" % (name, size))

    def test_only_the_owner_can_invoke_grant(self):
        meta = frontmatter(read("skills", "grant", "SKILL.md"))
        self.assertEqual(meta.get("disable-model-invocation"), "true")
        for name in SKILLS:
            if name != "grant":
                self.assertNotIn("disable-model-invocation",
                                 frontmatter(read("skills", name, "SKILL.md")), name)

    def test_every_command_a_skill_names_exists(self):
        known = subcommands()
        self.assertIn("release-check", known)
        texts = glob.glob(os.path.join(PLUGIN, "skills", "**", "*.md"), recursive=True)
        texts += glob.glob(os.path.join(PLUGIN, "agents", "*.md"))
        texts += [os.path.join(PLUGIN, "README.md")]
        for path in texts:
            with open(path, encoding="utf-8") as fh:
                body = fh.read()
            for sub in re.findall(r"`mandatum ([a-z][a-z-]*)", body):
                self.assertIn(sub, known, "%s names `mandatum %s`" % (path, sub))

    def test_every_skill_and_reference_a_skill_points_to_exists(self):
        for path in glob.glob(os.path.join(PLUGIN, "skills", "**", "*.md"), recursive=True):
            with open(path, encoding="utf-8") as fh:
                body = fh.read()
            for other in re.findall(r"/mandatum:([a-z]+)", body):
                self.assertIn(other, SKILLS, "%s points to /mandatum:%s" % (path, other))
            if os.path.basename(path) == "SKILL.md":
                for ref in re.findall(r"`(references/[\w.-]+)`", body):
                    self.assertTrue(os.path.exists(os.path.join(os.path.dirname(path), ref)),
                                    "%s points to %s" % (path, ref))
            for tpl in re.findall(r"\.mandatum/templates/([\w.-]+)", body):
                self.assertTrue(os.path.exists(os.path.join(PLUGIN, "templates", tpl)),
                                "%s points to template %s" % (path, tpl))

    def test_the_session_brief_lists_only_real_skills(self):
        from mandatum_lib import state
        for name in re.findall(r"[/ ]:?(?:mandatum)?:([a-z]+)", state.BRIEF):
            self.assertIn(name, SKILLS)

    def test_the_session_brief_names_every_gate_and_says_what_the_hook_covers(self):
        from mandatum_lib import gates, state
        for gate in gates.GATES:
            self.assertIn(gate, state.BRIEF)
        self.assertIn("RIGHTS has no hook", state.BRIEF)
        self.assertIn("does not see everything", state.BRIEF)
        self.assertLess(len(state.BRIEF), 2600)

    def test_the_task_brief_template_carries_the_standing_prohibitions(self):
        text = read("templates", "brief.md")
        for phrase in ("git reset", "clean", "stash", "did not start"):
            self.assertIn(phrase, text)

    def test_the_refuter_is_read_only(self):
        meta = frontmatter(read("agents", "refuter.md"))
        self.assertEqual(meta.get("name"), "refuter")
        tools = set(t.strip() for t in meta.get("tools", "").split(","))
        self.assertFalse(tools & {"Write", "Edit", "MultiEdit", "NotebookEdit"})


class Manifests(unittest.TestCase):
    def test_versions_agree(self):
        plugin = json.loads(read(".claude-plugin", "plugin.json"))
        self.assertEqual(plugin["version"], __version__)
        self.assertEqual(plugin["name"], "mandatum")
        self.assertIn(__version__, read("CHANGELOG.md"))

    def test_the_marketplace_lists_the_plugin(self):
        market = json.loads(read(".claude-plugin", "marketplace.json"))
        self.assertEqual([p["name"] for p in market["plugins"]], ["mandatum"])

    def test_hooks_point_at_files_that_exist(self):
        hooks = json.loads(read("hooks", "hooks.json"))["hooks"]
        self.assertEqual(sorted(hooks), ["PreToolUse", "SessionStart", "Stop"])
        for groups in hooks.values():
            for group in groups:
                for hook in group["hooks"]:
                    m = re.search(r"\$\{CLAUDE_PLUGIN_ROOT\}/([\w./-]+)", hook["command"])
                    self.assertTrue(os.path.exists(os.path.join(PLUGIN, m.group(1))))

    def test_there_is_a_licence(self):
        self.assertTrue(read("LICENSE").startswith("MIT License"))


if __name__ == "__main__":
    unittest.main()
