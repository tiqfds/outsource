"""Keeps a stopped job's unfinished work on this computer, because Cursor deletes its record after a day."""

import os
import shutil
import time
from datetime import date, timedelta
from pathlib import Path

from outsource.cursor import JOB_ID, Work

KEEP_DAYS = 7
NOTES = "NOTES.md"


def save(folder: Path, job_id: str, link: str, work: Work) -> tuple[Path, list[str]]:
    """Save the files and notes. Returns their folder, and the files that couldn't be saved."""
    stopped = folder / "stopped"
    stopped.mkdir(parents=True, exist_ok=True)
    os.chmod(stopped, 0o700)  # it's the user's code, so other people on this computer can't read it
    place = stopped / job_id
    files = place / "files"
    files.mkdir(parents=True, exist_ok=True)

    left_out = list(work.unreadable)
    written = []
    for name, text in work.files.items():
        target = (files / name).resolve()
        # The names come from Cursor, so one could point anywhere on this computer.
        if not target.is_relative_to(files.resolve()):
            left_out.append(name)
            continue
        if os.name == "nt" and ":" in name:  # Windows hides what's after a colon
            left_out.append(name)
            continue
        # On Windows and Mac, README.md and readme.md are one file. Keep the first.
        if any(path.exists() and target.exists() and target.samefile(path) for path in written):
            left_out.append(name)
            continue
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8", errors="replace", newline="")
        except (OSError, ValueError):  # a name this computer doesn't allow
            left_out.append(name)
            continue
        if not target.is_file():  # writing to NUL on Windows can succeed and leave no file
            left_out.append(name)
            continue
        written.append(target)

    (place / NOTES).write_text(_notes(link, work, left_out), encoding="utf-8", errors="replace")
    return place, left_out


def clear_old(folder: Path) -> None:
    """Delete saved progress older than KEEP_DAYS. Leaves alone anything outsource didn't make."""
    oldest = time.time() - KEEP_DAYS * 24 * 60 * 60
    for place in (folder / "stopped").glob("*"):
        notes = place / NOTES
        if JOB_ID.fullmatch(place.name) and notes.is_file() and notes.stat().st_mtime < oldest:
            shutil.rmtree(place, ignore_errors=True)


def delete_after() -> date:
    return date.today() + timedelta(days=KEEP_DAYS)


def _notes(link: str, work: Work, left_out: list[str]) -> str:
    """What Cursor planned, did and ran into, for whoever finishes the job."""
    lines = ["# What Cursor did before it was stopped", "", f"The job: {link}", ""]
    if not work.complete:
        lines += ["Some of Cursor's record couldn't be read, so files or steps may be missing.", ""]
    if work.activity.todos:
        lines += ["## Its to-do list", "", *(f"- {status}: {text}" for text, status in work.activity.todos), ""]
    if work.activity.last_step:
        lines += [f"The last thing it did or started: {work.activity.last_step}", ""]
    if work.activity.last_said:
        lines += [f'The last thing it said: "{work.activity.last_said.strip()}"', ""]
    if left_out:
        lines += ["## Files that couldn't be saved", "", *(f"- {name}" for name in left_out), ""]
    lines += ["## Its steps, in order", "", *(work.steps or ["None recorded."]), ""]
    return "\n".join(lines)
