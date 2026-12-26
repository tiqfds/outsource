"""Reads the key and the settings from a temporary folder, never the real one."""

import tempfile
import unittest
from pathlib import Path

from outsource.config import FOLDER, ConfigError, Settings, load_key, load_settings

MADE_UP_KEY = "made-up-key"


class Config(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)

    def write(self, name, text, encoding="utf-8"):
        (self.folder / name).write_text(text, encoding=encoding)

    def settings_error(self, text):
        self.write("settings.toml", text)
        with self.assertRaises(ConfigError) as caught:
            load_settings(self.folder)
        return str(caught.exception)

    def key_error(self):
        with self.assertRaises(ConfigError) as caught:
            load_key(self.folder)
        return str(caught.exception)


class Folder(unittest.TestCase):
    def test_is_in_the_home_folder(self):
        self.assertEqual(FOLDER, Path.home() / ".outsource")


class ReadingSettings(Config):
    def test_no_file_gives_the_starting_values(self):
        self.assertEqual(load_settings(self.folder), Settings(open_tab=True, model="default", pull_request="automatic"))

    def test_uses_what_the_user_wrote(self):
        self.write("settings.toml", 'open_tab = false\nmodel = "some-model"\npull_request = "ask"\n')
        self.assertEqual(load_settings(self.folder), Settings(open_tab=False, model="some-model", pull_request="ask"))

    def test_a_setting_left_out_keeps_its_starting_value(self):
        self.write("settings.toml", "open_tab = false\n")
        self.assertEqual(load_settings(self.folder), Settings(open_tab=False, model="default"))

    def test_a_misspelled_value_says_where_and_what_is_allowed(self):
        message = self.settings_error("# my settings\nopen_tab = flase\n")
        self.assertIn("settings.toml", message)
        self.assertIn("line 2", message)
        self.assertIn("open_tab should be true or false", message)

    def test_the_wrong_kind_of_value_says_what_is_allowed(self):
        self.assertIn("open_tab should be true or false", self.settings_error('open_tab = "false"\n'))
        self.assertIn("model should be a name in quotes", self.settings_error("model = 5\n"))
        self.assertIn("model should be a name in quotes", self.settings_error('model = ""\n'))
        for value in ('"never"', "true", "[]"):
            with self.subTest(pull_request=value):
                self.assertIn('pull_request should be "automatic" or "ask"', self.settings_error(f"pull_request = {value}\n"))

    def test_a_misspelled_name_is_named(self):
        self.assertIn("opentab", self.settings_error("opentab = false\n"))


class ReadingTheKey(Config):
    def test_finds_the_key(self):
        for text in (
            f"# Paste your key below\nCURSOR_API_KEY={MADE_UP_KEY}\n",
            f'CURSOR_API_KEY = "{MADE_UP_KEY}"\n',
        ):
            with self.subTest(text=text):
                self.write(".env", text)
                self.assertEqual(load_key(self.folder), MADE_UP_KEY)

    def test_a_missing_key_says_where_it_goes(self):
        self.assertIn(str(self.folder / ".env"), self.key_error())
        for text in ("", "CURSOR_API_KEY=\n", f"#CURSOR_API_KEY={MADE_UP_KEY}\n"):
            with self.subTest(text=text):
                self.write(".env", text)
                message = self.key_error()
                self.assertIn(str(self.folder / ".env"), message)
                self.assertNotIn(MADE_UP_KEY, message)


class FilesSavedByWindowsEditors(Config):
    def test_a_hidden_mark_at_the_start_is_ignored(self):
        self.write(".env", f"CURSOR_API_KEY={MADE_UP_KEY}\n", encoding="utf-8-sig")
        self.write("settings.toml", "open_tab = false\n", encoding="utf-8-sig")
        self.assertEqual(load_key(self.folder), MADE_UP_KEY)
        self.assertFalse(load_settings(self.folder).open_tab)

    def test_another_text_format_is_explained_without_showing_the_key(self):
        self.write(".env", f"CURSOR_API_KEY={MADE_UP_KEY}\n", encoding="utf-16")
        message = self.key_error()
        self.assertIn("UTF-8", message)
        self.assertNotIn(MADE_UP_KEY, message)


if __name__ == "__main__":
    unittest.main()
