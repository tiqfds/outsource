"""Planted-leak tests for scripts/privacy_check.py.

Every check must fail on a planted leak and pass on safe strings. The leaks
are assembled from pieces at run time, so this file passes its own scan.
The fake names below are made up; none is a real person or account.

Run: python -m unittest discover -s tests/privacy -v
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CHECKER = ROOT / "scripts" / "privacy_check.py"
sys.path.insert(0, str(CHECKER.parent))

import privacy_check as pc  # noqa: E402

S = "/"
B = "\\"
AT = "@"
FAKE_USER = "zq" + "alice"            # a made-up first name
FAKE_TERM = "zq" + "projectkite"      # a made-up other project
TERMS = [FAKE_USER, FAKE_TERM]


def kinds(line: str, terms=()) -> list:
    return pc.scan_line(line, list(terms))


class HomePaths(unittest.TestCase):
    LEAKS = [
        "C:" + B + "Users" + B + FAKE_USER + B + "repo",
        "C:" + S + "Users" + S + FAKE_USER + S + "repo",
        "c:" + B + B + "users" + B + B + FAKE_USER,
        S + "mnt" + S + "c" + S + "Users" + S + FAKE_USER + S + "x",
        S + "home" + S + FAKE_USER + S + "repo",
        "cd " + S + "Users" + S + FAKE_USER,
        B + B + "wsl.localhost" + B + "Ubuntu" + B + "home" + B + FAKE_USER,
        S + S + "wsl$" + S + "Ubuntu" + S + "home" + S + FAKE_USER,
        "path='" + S + "home" + S + FAKE_USER + "'",
    ]
    SAFE = [
        "C:" + B + "Users" + B + "<name>" + B + "repo",
        S + "home" + S + "<user>" + S + "repo",
        S + "Users" + S + "$USER" + S + "x",
        "C:" + B + "Users" + B + "%USERNAME%",
        "~" + S + "repo",
        "$HOME" + S + "repo",
        S + "mnt" + S + "c" + S + "Windows" + S + "System32",
        "C:" + B + "Users" + B + "Public",
        "https://example.com" + S + "home" + S + "page",
        "https://api.github.com" + S + "users" + S + "octocat",
        S + "usr" + S + "local" + S + "bin",
    ]

    def test_leaks_fail(self):
        for line in self.LEAKS:
            with self.subTest(i=self.LEAKS.index(line)):
                self.assertIn(pc.HOME_PATH, kinds(line))

    def test_safe_pass(self):
        for line in self.SAFE:
            with self.subTest(line=line):
                self.assertEqual(kinds(line), [])


class Emails(unittest.TestCase):
    def test_leaks_fail(self):
        for line in [FAKE_USER + AT + "gmail.com", "Contact: a.b+c" + AT + "mail.co.uk"]:
            with self.subTest(i=line.count(".")):
                self.assertIn(pc.EMAIL, kinds(line))

    def test_safe_pass(self):
        for line in [
            "Co-Authored-By: Claude <noreply" + AT + "anthropic.com>",
            "123+someone" + AT + "users.noreply.github.com",
            "outsource <outsource" + AT + "localhost>",
            "jane" + AT + "example.com",
            "git" + AT + "github.com:owner/repo.git",
            "pip install pkg" + AT + "1.2.3",
        ]:
            with self.subTest(line=line):
                self.assertEqual(kinds(line), [])


class Secrets(unittest.TestCase):
    def test_leaks_fail(self):
        for line in [
            "-----BEGIN " + "OPENSSH PRIVATE KEY-----",
            "-----BEGIN " + "PRIVATE KEY-----",
            "token = gh" + "p_" + "a1" * 18,
            "github" + "_pat_" + "A" * 30,
            "sk-" + "ant-" + "x" * 30,
            "sk-" + "proj-" + "y" * 40,
            "AK" + "IA" + "ABCDEFGHIJKLMNOP",
            "xo" + "xb-" + "1234567890-abc",
            "CURSOR_API_KEY=key" + "_" + "f" * 64,
        ]:
            with self.subTest(prefix=line[:8]):
                self.assertIn(pc.SECRET, kinds(line))

    def test_safe_pass(self):
        for line in ["-----BEGIN PUBLIC KEY-----", "task-runner", "sk-short", "key_name = 1"]:
            with self.subTest(line=line):
                self.assertEqual(kinds(line), [])


class PrivateTerms(unittest.TestCase):
    def test_case_insensitive(self):
        self.assertEqual(kinds("see " + FAKE_TERM.upper() + " notes", TERMS), [pc.PRIVATE_TERM])

    def test_empty_list_finds_nothing(self):
        self.assertEqual(kinds("see " + FAKE_TERM), [])

    def test_ident(self):
        self.assertEqual(pc.scan_ident(FAKE_USER.title(), "a" + AT + "localhost", TERMS),
                         [pc.PRIVATE_TERM])
        self.assertEqual(pc.scan_ident("outsource", "outsource" + AT + "localhost", TERMS), [])
        self.assertEqual(pc.scan_ident("x", FAKE_USER + AT + "gmail.com", []), [pc.EMAIL])


# --- end to end, in throwaway repos ---------------------------------------


class Repo:
    """A temporary git repo isolated from the developer's git config."""

    def __init__(self, test: unittest.TestCase, terms: str = ",".join(TERMS)):
        self.dir = tempfile.TemporaryDirectory()
        test.addCleanup(self.dir.cleanup)
        self.path = Path(self.dir.name)
        self.env = {k: v for k, v in os.environ.items()
                    if not k.startswith("GIT_") and k not in ("PRIVATE_TERMS", "CI")}
        self.env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
                        GIT_AUTHOR_NAME="outsource", GIT_AUTHOR_EMAIL="outsource" + AT + "localhost",
                        GIT_COMMITTER_NAME="outsource",
                        GIT_COMMITTER_EMAIL="outsource" + AT + "localhost")
        self.git("init", "-q", "-b", "main")
        self.git("config", "core.autocrlf", "false")
        if terms:
            self.write(".env", "PRIVATE_TERMS=" + terms + "\n")
        self.write("README.md", "clean\n")
        self.commit("start")

    def git(self, *args: str, env=None) -> str:
        return subprocess.run(["git", *args], cwd=self.path, env=env or self.env, check=True,
                              capture_output=True, text=True).stdout

    def write(self, name: str, text: str) -> None:
        target = self.path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8", newline="\n")

    def commit(self, message: str, *files: str, env=None) -> None:
        self.git("add", *(files or ["README.md"]))
        self.git("commit", "-q", "--no-verify", "-m", message, env=env)

    def check(self, *args: str, extra_env=None) -> subprocess.CompletedProcess:
        env = dict(self.env, **(extra_env or {}))
        return subprocess.run([sys.executable, str(CHECKER), *args], cwd=self.path, env=env,
                              capture_output=True, text=True, encoding="utf-8")


class Modes(unittest.TestCase):
    def assert_fails(self, result, *wheres):
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        for where in wheres:
            self.assertIn(where, result.stdout)
        # The report names places and kinds, never the leaked text.
        self.assertNotIn(FAKE_USER, (result.stdout + result.stderr).lower())
        self.assertNotIn(FAKE_TERM, (result.stdout + result.stderr).lower())

    def test_staged_line(self):
        repo = Repo(self)
        repo.write("a.txt", "ok\nfrom " + FAKE_TERM + "\n")
        repo.git("add", "a.txt")
        self.assert_fails(repo.check("staged"), "a.txt:2: private-term")

    def test_staged_clean(self):
        repo = Repo(self)
        repo.write("a.txt", "ok\n")
        repo.git("add", "a.txt")
        result = repo.check("staged")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stderr, "")

    def test_staged_file_name_is_withheld(self):
        repo = Repo(self)
        repo.write("notes/" + FAKE_TERM + ".md", "ok\n")
        repo.git("add", ".")
        self.assert_fails(repo.check("staged"), "[path withheld #1] (file name): private-term")

    def test_staged_author(self):
        # A first name as author, as a careless global config would give.
        repo = Repo(self)
        repo.write("a.txt", "ok\n")
        repo.git("add", "a.txt")
        result = repo.check("staged", extra_env={"GIT_AUTHOR_NAME": FAKE_USER.title()})
        self.assert_fails(result, "next commit author: private-term")

    def test_commit_msg(self):
        repo = Repo(self)
        repo.write("msg.txt", "Fix it\n\n# " + FAKE_USER + AT + "gmail.com is ignored\n"
                   "Thanks " + FAKE_USER + AT + "gmail.com\n")
        result = repo.check("commit-msg", "msg.txt")
        self.assert_fails(result, "commit message:4: email")
        self.assertNotIn("commit message:3", result.stdout)  # git's own # lines

    def test_tracked(self):
        repo = Repo(self)
        repo.write("src/x.py", "p = '" + S + "home" + S + FAKE_USER + "'\n")
        repo.commit("add", "src/x.py")
        self.assert_fails(repo.check("tracked"), "src/x.py:1: home-path")

    def test_history_finds_a_leak_a_later_commit_removed(self):
        repo = Repo(self)
        repo.write("a.md", "see C:" + B + "Users" + B + FAKE_USER + B + "x\n")
        repo.commit("add path", "a.md")
        repo.write("a.md", "see <path>\n")
        repo.commit("remove path", "a.md")
        self.assertEqual(repo.check("tracked").returncode, 0)
        self.assert_fails(repo.check("history"), "a.md:1: home-path")

    def test_history_author_and_message(self):
        repo = Repo(self)
        env = dict(repo.env, GIT_AUTHOR_NAME=FAKE_USER.title())
        repo.write("README.md", "two\n")
        repo.commit("Reported by " + FAKE_USER + AT + "gmail.com", env=env)
        self.assert_fails(repo.check("history"), " author: private-term", " message:1: email")

    def test_history_range(self):
        repo = Repo(self)
        repo.git("branch", "base")
        repo.write("README.md", FAKE_TERM + "\n")
        repo.commit("leak")
        self.assert_fails(repo.check("history", "base..main"), "README.md:1: private-term")
        repo.git("reset", "-q", "--hard", "base")
        self.assertEqual(repo.check("history", "base..main").returncode, 0)

    def test_empty_terms_warn_locally_and_fail_in_ci(self):
        repo = Repo(self, terms="")
        local = repo.check("tracked")
        self.assertEqual(local.returncode, 0)
        self.assertIn("private-terms list is empty", local.stderr)
        ci = repo.check("tracked", extra_env={"CI": "true"})
        self.assertEqual(ci.returncode, 1)
        self.assertIn("private-terms list is empty", ci.stderr)

    def test_terms_from_environment(self):
        repo = Repo(self, terms="")
        repo.write("README.md", FAKE_TERM + "\n")
        repo.commit("x")
        self.assert_fails(repo.check("tracked", extra_env={"PRIVATE_TERMS": FAKE_TERM}),
                          "README.md:1: private-term")

    def test_bad_usage(self):
        repo = Repo(self)
        self.assertEqual(repo.check("nope").returncode, 2)
        self.assertEqual(repo.check("commit-msg").returncode, 2)


class ThisRepo(unittest.TestCase):
    """The repo itself, including this file and the checker, scans clean."""

    def test_tracked_files_are_clean(self):
        result = subprocess.run([sys.executable, str(CHECKER), "tracked"], cwd=ROOT,
                                capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(result.stdout, "")


if __name__ == "__main__":
    unittest.main()
