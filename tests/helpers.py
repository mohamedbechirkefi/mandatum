"""Shared fixtures: a throwaway project with a .mandatum/ directory."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(PLUGIN, "lib"))

from mandatum_lib import cli, state  # noqa: E402

BIN = os.path.join(PLUGIN, "bin", "mandatum")


def owner_env():
    """The environment of the owner's own terminal: without CLAUDECODE, which Claude Code
    sets, so the git push lock treats the tests' setup pushes as the owner's."""
    env = dict(os.environ)
    env.pop("CLAUDECODE", None)
    return env


def git(root, *args):
    return subprocess.run(
        ["git", "-C", root, "-c", "user.name=Test", "-c", "user.email=test@example.com",
         "-c", "commit.gpgsign=false"] + list(args),
        capture_output=True, text=True, check=True, env=owner_env()).stdout


class ProjectCase(unittest.TestCase):
    """Creates self.root as an initialised project inside a git repository."""

    use_git = True

    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="mandatum-test-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        if self.use_git:
            git(self.root, "init", "-q", "-b", "main")
        out = subprocess.run([sys.executable, BIN, "init", self.root, "--name", "Demo"],
                             capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)

    def cfg(self, **over):
        p = state.path(self.root, "config.json")
        with open(p, encoding="utf-8") as fh:
            data = json.load(fh)
        data.update(over)
        with open(p, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        return state.load_config(self.root)[0]

    def write(self, rel, text):
        full = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8") as fh:
            fh.write(text)
        return full

    def run_cli(self, *args, cwd=None):
        return subprocess.run([sys.executable, BIN] + list(args), capture_output=True, text=True,
                              cwd=cwd or self.root)

    def run_hook(self, name, event, cwd=None):
        env = dict(os.environ)
        env.pop("CLAUDE_PROJECT_DIR", None)
        return subprocess.run([sys.executable, os.path.join(PLUGIN, "hooks", name)],
                              input=json.dumps(event) if not isinstance(event, str) else event,
                              capture_output=True, text=True, cwd=cwd or self.root, env=env)


__all__ = ["ProjectCase", "PLUGIN", "BIN", "git", "cli", "state"]
