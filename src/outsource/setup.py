"""`outsource setup`: makes outsource's folder and helps the user add their Cursor key."""

import os
import subprocess
import sys
from pathlib import Path

from outsource.config import FOLDER, ConfigError, load_key
from outsource.saved import KEEP_DAYS

KEY_FILE = """\
# Paste your Cursor key after the = sign, then save.
# You can create a key at https://grok.com/dashboard/api-keys
CURSOR_API_KEY="""

SETTINGS_FILE = """\
# Open Cursor's session in your browser when a job starts?
# false: Claude gives you a link to it instead.
open_tab = true

# Which AI model Cursor uses. "default" lets Cursor choose.
model = "default"

# Should Cursor open a pull request when it's done?
# "automatic": always. "ask": you choose in the question box, for each job.
pull_request = "automatic"
"""


def run(folder: Path = FOLDER) -> None:
    """Walk the user through setup. Safe to run again: it only adds what's missing."""
    key_file = folder / ".env"
    settings_file = folder / "settings.toml"
    first_time = not folder.exists()
    folder.mkdir(exist_ok=True)
    create(key_file, KEY_FILE)
    create(settings_file, SETTINGS_FILE)

    where = "I've made a folder for your key and settings" if first_time else "Your key and settings are in this folder"
    print(f"\nWelcome to outsource.\n\n{where}:\n   {folder}\n")
    if has_key(folder):
        print("You already have a Cursor key.")
    elif said_yes("Do you want to add your Cursor key now? (yes / no) "):
        add_key(folder, key_file)
    else:
        print("No problem. I'll ask again when you start your first job.")

    print(
        "\nYou're ready.\n\n"
        "You can change these settings any time:\n"
        "   - whether outsource opens the browser tab\n"
        "   - which AI model Cursor uses\n"
        "   - whether Cursor opens a pull request, or asks you first\n\n"
        f"They're in this file:\n   {settings_file}\n\n"
        "If you stop a job, outsource saves Cursor's progress on this computer.\n"
        f"It's kept for {KEEP_DAYS} days, then deleted the next time you stop a job. It's saved here:\n"
        f"   {folder / 'stopped'}\n"
    )
    if said_yes("Do you want to open your settings now? (yes / no) "):
        open_file(settings_file)
        print(f"Your settings are opening. If you don't see the file, open it yourself:\n   {settings_file}")


def add_key(folder: Path, key_file: Path) -> None:
    """Open the key file, wait for the user to save it, and say whether a key is there now."""
    open_file(key_file)
    print(f"The key file is opening. If you don't see it, open it yourself:\n   {key_file}")
    ask("Paste your key, save the file, then press Enter here. ")
    try:
        load_key(folder)
    except ConfigError as error:
        print(f"{error}\nI'll ask again when you start your first job.")
    else:
        print("Your key is saved.")


def open_key_file(folder: Path) -> Path:
    """Open the key file outside setup, making it first if setup was never run."""
    folder.mkdir(exist_ok=True)
    key_file = folder / ".env"
    create(key_file, KEY_FILE)
    open_file(key_file)
    return key_file


def has_key(folder: Path) -> bool:
    try:
        load_key(folder)
    except ConfigError:
        return False
    return True


def said_yes(question: str) -> bool:
    while (answer := ask(question).strip().lower()) not in ("yes", "y", "no", "n"):
        print("Please type yes or no.")
    return answer in ("yes", "y")


def ask(question: str) -> str:
    """The user's answer, or "no" when nobody is there to type one."""
    try:
        return input(question)
    except EOFError:
        print()
        return "no"


def create(path: Path, text: str) -> None:
    """Write a new file that only the user can read. A file that's already there is left alone."""
    try:
        with open(path, "x", encoding="utf-8", opener=lambda name, flags: os.open(name, flags, 0o600)) as file:
            file.write(text)
    except FileExistsError:
        pass


def open_file(path: Path) -> None:
    """Try to open a text file for the user to edit. Not every computer has a program for it."""
    if sys.platform == "win32":
        command = ["notepad"]
    elif sys.platform == "darwin":
        command = ["open", "-t"]
    else:
        command = ["xdg-open"]
    try:
        subprocess.Popen([*command, str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        pass
