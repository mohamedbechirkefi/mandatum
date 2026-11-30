"""The release check: what a repository must not carry when it leaves the machine."""
import subprocess
import unittest

from helpers import ProjectCase, git, state
from mandatum_lib import release

# Fixtures are assembled at run time so this file itself stays clean under the check.
ADDRESS = "jane.doe" + "@" + "corp-mail.io"
HOME_PATH = "/" + "Users" + "/janedoe/projects/x"
TOKEN = "ghp_" + "a1B2" * 9
PRIVATE_KEY = "-----BEGIN " + "OPENSSH PRIVATE KEY-----"


class Release(ProjectCase):
    def commit(self, message="work"):
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", message)

    def report(self, **release_cfg):
        cfg = self.cfg(release=release_cfg) if release_cfg else state.load_config(self.root)[0]
        if release_cfg:
            self.commit("config")
        return release.run(self.root, cfg)

    def test_clean_repository_passes_and_notes_the_missing_licence(self):
        self.write("README.md", "Contact: see the profile page. Mail someone@example.com.\n")
        self.commit()
        rep = self.report()
        self.assertEqual(rep["fails"], [])
        self.assertTrue(any("licence" in w for w in rep["warns"]))
        self.assertIn("RELEASE-CHECK PASS", release.render(rep))

    def test_licence_file_silences_the_warning(self):
        self.write("LICENSE", "MIT\n")
        self.commit()
        self.assertEqual(self.report()["warns"], [])

    def test_personal_identifiers_and_secrets_fail_with_locations(self):
        self.write("src/a.py", "x = 1\n# contact %s\n" % ADDRESS)
        self.write("notes.md", "ran in %s\n" % HOME_PATH)
        self.write("deploy.sh", "export GH=%s\n" % TOKEN)
        self.write("id_key", PRIVATE_KEY + "\nabc\n")
        self.write(".env", "A=1\n")
        self.write(".env.example", "A=\n")
        self.commit()
        fails = self.report()["fails"]
        self.assertIn("src/a.py:2: e-mail address", fails)
        self.assertIn("notes.md:1: home directory path", fails)
        self.assertIn("deploy.sh:1: looks like a GitHub token", fails)
        self.assertIn("id_key:1: looks like a private key", fails)
        self.assertIn(".env: an environment file is tracked", fails)
        self.assertFalse(any(f.startswith(".env.example") for f in fails))
        self.assertIn("RELEASE-CHECK FAIL: 5 problems", release.render(self.report()))

    def test_untracked_files_are_not_what_gets_published(self):
        self.write("README.md", "ok\n")
        self.commit()
        self.write("scratch.txt", ADDRESS + "\n")
        fails = self.report()["fails"]
        self.assertEqual(fails, ["the working tree is not clean (1 paths)"])

    def test_allowed_addresses_and_placeholder_paths(self):
        self.write("README.md", "Write to %s or noreply@anything.dev.\nPath /home/user/x and "
                                "/Users/<you>/x.\n" % ADDRESS)
        self.commit()
        self.assertEqual(self.report(allow_emails=[ADDRESS.upper()])["fails"], [])

    def test_wrong_branch_and_identity(self):
        self.write("README.md", "ok\n")
        self.commit()
        git(self.root, "config", "user.name", "Somebody Else")
        git(self.root, "config", "user.email", "else@example.com")
        fails = self.report(branch="release", identity={"name": "Owner", "email": "o@example.com"})["fails"]
        self.assertIn("on branch `main`, release branch is `release`", fails)
        self.assertIn("git user.name is not the configured release identity", fails)
        self.assertIn("git user.email is not the configured release identity", fails)

    def as_owner(self):
        git(self.root, "config", "user.name", "Owner")
        git(self.root, "config", "user.email", "o@example.com")

    def commit_as(self, name, email, message="work", committer=None):
        who = committer or (name, email)
        git(self.root, "add", "-A")
        subprocess.run(["git", "-C", self.root, "-c", "user.name=" + who[0],
                        "-c", "user.email=" + who[1], "-c", "commit.gpgsign=false", "commit",
                        "-q", "--allow-empty", "-m", message,
                        "--author", "%s <%s>" % (name, email)], check=True, capture_output=True)

    def identity_fails(self, **identity):
        fails = self.report_as_owner(identity)
        return [f for f in fails if "release identity" in f]

    def report_as_owner(self, identity):
        cfg = self.cfg(release={"identity": identity})
        self.commit_as("Owner", "o@example.com", "config")
        return release.run(self.root, cfg)["fails"]

    def test_with_no_upstream_every_commit_is_checked(self):
        self.as_owner()
        self.write("README.md", "ok\n")
        self.commit_as("Somebody Else", "else@example.com")
        self.commit_as("Owner", "o@example.com", "more")
        got = self.identity_fails(name="Owner", email="o@example.com")
        self.assertEqual(len(got), 1, got)
        self.assertIn("1 of 3 commits", got[0])
        self.assertIn("no upstream is set, so the whole history was checked", got[0])
        self.assertIn("Somebody Else <else@example.com>", got[0])

    def test_names_are_compared_as_well_as_addresses(self):
        self.as_owner()
        self.write("README.md", "ok\n")
        self.commit_as("Old Handle", "o@example.com")
        self.assertEqual(self.identity_fails(email="o@example.com"), [])
        got = self.identity_fails(name="Owner", email="o@example.com")
        self.assertEqual(len(got), 1, got)
        self.assertIn("Old Handle", got[0])
        got = self.identity_fails(name="Owner")
        self.assertEqual(len(got), 1, got)

    def test_the_committer_counts_as_much_as_the_author(self):
        self.as_owner()
        self.write("README.md", "ok\n")
        self.commit_as("Owner", "o@example.com", committer=("Build Bot", "bot@example.com"))
        got = self.identity_fails(name="Owner", email="o@example.com")
        self.assertEqual(len(got), 1, got)
        self.assertIn("Build Bot", got[0])

    def test_a_history_by_the_owner_alone_passes(self):
        self.as_owner()
        self.write("README.md", "ok\n")
        self.commit_as("Owner", "o@example.com")
        self.commit_as("Owner", "o@example.com", "more")
        self.assertEqual(self.identity_fails(name="Owner", email="o@example.com"), [])
        # with no identity configured nothing about identity is checked
        self.commit_as("Somebody Else", "else@example.com", "third")
        self.assertEqual(self.identity_fails(), [])

    def test_with_an_upstream_only_unpushed_commits_are_checked(self):
        self.as_owner()
        self.write("README.md", "ok\n")
        self.commit_as("Somebody Else", "else@example.com")
        # an upstream that already holds this commit, set up without talking to any remote
        git(self.root, "config", "remote.origin.url", "https://example.com/demo.git")
        git(self.root, "config", "remote.origin.fetch", "+refs/heads/*:refs/remotes/origin/*")
        git(self.root, "update-ref", "refs/remotes/origin/main", "HEAD")
        git(self.root, "config", "branch.main.remote", "origin")
        git(self.root, "config", "branch.main.merge", "refs/heads/main")
        self.assertEqual(self.identity_fails(name="Owner", email="o@example.com"), [])
        self.commit_as("Somebody Else", "else@example.com", "after the push")
        got = self.identity_fails(name="Owner", email="o@example.com")
        self.assertEqual(len(got), 1, got)
        self.assertIn("1 of 3 unpushed commits", got[0])

    def test_cli_exit_code(self):
        self.write("README.md", "ok\n")
        self.commit()
        out = self.run_cli("release-check")
        self.assertEqual(out.returncode, 0, out.stdout)
        self.write("b.txt", ADDRESS + "\n")
        self.commit()
        out = self.run_cli("release-check")
        self.assertEqual(out.returncode, 1)
        self.assertIn("RELEASE-CHECK FAIL", out.stdout)


class ReleaseWithoutGit(ProjectCase):
    use_git = False

    def test_plain_directory_is_scanned_with_a_warning(self):
        self.write("a.txt", ADDRESS + "\n")
        rep = release.run(self.root, state.load_config(self.root)[0])
        self.assertIn("a.txt:1: e-mail address", rep["fails"])
        self.assertTrue(any("not a git repository" in w for w in rep["warns"]))


class ReleaseHistory(ProjectCase):
    def commit(self, message="work"):
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", message)

    def test_a_secret_removed_later_is_still_reported(self):
        self.write("LICENSE", "MIT\n")
        self.write("keys.py", 'KEY = "%s"\n' % ("AKIA" + "ABCDEFGHIJKLMNOP"))
        self.commit("add")
        git(self.root, "rm", "-q", "keys.py")
        self.commit("remove")
        fails = release.run(self.root, state.load_config(self.root)[0])["fails"]
        self.assertTrue(any("keys.py" in f and "AWS access key" in f and "history" in f
                            for f in fails), fails)

    def test_more_token_formats(self):
        self.write("LICENSE", "MIT\n")
        self.write("cfg.py", "\n".join([
            'a = "%s"' % ("hf_" + "abcdefghijklmnopqrstuvwxyz0123456"),
            'b = "%s"' % ("sk_live_" + "abcdefghijklmnopqrstuvwx"),
            'c = "%s"' % ("npm_" + "abcdefghijklmnopqrstuvwxyz0123456789"),
            'd = "%s"' % ("glpat-" + "abcdefghijklmnopqrstu")]) + "\n")
        self.commit()
        fails = release.run(self.root, state.load_config(self.root)[0])["fails"]
        for kind in ("Hugging Face token", "Stripe live key", "npm token", "GitLab token"):
            self.assertTrue(any("cfg.py" in f and kind in f for f in fails), (kind, fails))
        self.assertFalse(any("history" in f for f in fails), fails)


if __name__ == "__main__":
    unittest.main()
