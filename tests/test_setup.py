"""Walks through `outsource setup` in a temporary folder, never the real one."""

import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from outsource import setup
from outsource.config import Settings, load_key, load_settings

MADE_UP_KEY = "made-up-key"
OUTSOURCE = Path(sys.executable).with_name("outsource")


class Setup(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name)
        self.folder = self.home / ".outsource"

    def run_setup(self, *answers, paste=None, open_settings="no"):
        """Answer each question in turn; `open_settings` answers the last one.

        `paste` is what the user saves when the key file opens.
        """

        def open_file(path):
            self.opened.append(path)
            if paste is not None and path.name == ".env":
                path.write_text(path.read_text() + paste)

        self.opened = []
        screen = io.StringIO()
        with (
            mock.patch("builtins.input", side_effect=[*answers, open_settings]),
            mock.patch.object(setup, "open_file", open_file),
            contextlib.redirect_stdout(screen),
        ):
            setup.run(self.folder)
        return screen.getvalue()

    def test_yes_opens_the_key_file_and_finds_the_key(self):
        screen = self.run_setup("yes", "", paste=MADE_UP_KEY)
        self.assertEqual(self.opened, [self.folder / ".env"])
        self.assertEqual(load_key(self.folder), MADE_UP_KEY)
        self.assertIn("I've made a folder", screen)
        self.assertIn("Your key is saved.", screen)
        self.assertNotIn(MADE_UP_KEY, screen)

    def test_yes_but_nothing_pasted_says_there_is_no_key_yet(self):
        screen = self.run_setup("yes", "")
        self.assertIn("no Cursor key yet", screen)
        self.assertIn("ask again when you start your first job", screen)
        self.assertNotIn("Your key is saved.", screen)

    def test_no_carries_on_without_opening_anything(self):
        screen = self.run_setup("no")
        self.assertEqual(self.opened, [])
        self.assertIn("ask again when you start your first job", screen)
        self.assertIn("You're ready.", screen)

    def test_the_last_screen_names_the_settings_and_their_file(self):
        screen = self.run_setup("no")
        self.assertIn("whether outsource opens the browser tab", screen)
        self.assertIn("which AI model Cursor uses", screen)
        self.assertIn("whether Cursor opens a pull request", screen)
        self.assertIn(str(self.folder / "settings.toml"), screen)
        self.assertIn("kept for 7 days", screen)  # people should know before their first job

    def test_yes_at_the_end_opens_the_settings_file(self):
        self.run_setup("no", open_settings="yes")
        self.assertEqual(self.opened, [self.folder / "settings.toml"])

    def test_any_other_answer_is_asked_again(self):
        self.assertIn("Please type yes or no.", self.run_setup("what key?", "NO"))

    def test_the_new_settings_file_holds_the_starting_values(self):
        self.run_setup("no")
        self.assertTrue((self.folder / "settings.toml").exists())
        self.assertEqual(load_settings(self.folder), Settings())

    def test_running_it_again_keeps_the_key_and_the_settings(self):
        self.run_setup("yes", "", paste=MADE_UP_KEY)
        (self.folder / "settings.toml").write_text("open_tab = false\n")
        screen = self.run_setup()  # only the settings question: it must not ask for the key again
        self.assertNotIn("I've made a folder", screen)
        self.assertIn("already have a Cursor key", screen)
        self.assertEqual(load_key(self.folder), MADE_UP_KEY)
        self.assertFalse(load_settings(self.folder).open_tab)

    def test_no_program_to_open_the_file_says_where_it_is(self):
        with (
            mock.patch("builtins.input", side_effect=["yes", "", "yes"]),
            mock.patch.object(setup.subprocess, "Popen", side_effect=FileNotFoundError),
            contextlib.redirect_stdout(io.StringIO()) as screen,
        ):
            setup.run(self.folder)
        for name in (".env", "settings.toml"):
            self.assertIn(f"open it yourself:\n   {self.folder / name}", screen.getvalue())

    @unittest.skipIf(os.name == "nt", "Windows keeps other users out of the home folder")
    def test_only_the_user_can_read_the_key_file(self):
        self.run_setup("no")
        self.assertEqual((self.folder / ".env").stat().st_mode & 0o777, 0o600)

    def run_command(self, *arguments, typed):
        home = {"HOME": str(self.home), "USERPROFILE": str(self.home)}
        return subprocess.run([OUTSOURCE, *arguments], input=typed, env=os.environ | home,
                              capture_output=True, text=True, timeout=30)

    def test_the_real_command_makes_the_folder(self):
        result = self.run_command("setup", typed="no\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("You're ready.", result.stdout)
        self.assertTrue((self.folder / ".env").exists())

    def test_the_real_command_with_nobody_to_answer_carries_on(self):
        result = self.run_command("setup", typed="")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("You're ready.", result.stdout)

    def test_a_misspelled_command_is_refused(self):
        result = self.run_command("setpu", typed="")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.folder.exists())


if __name__ == "__main__":
    unittest.main()
