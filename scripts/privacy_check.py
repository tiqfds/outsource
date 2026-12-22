#!/usr/bin/env python3
"""Privacy checker: keeps personal data out of this public repo.

Usage:
    python scripts/privacy_check.py staged            # pre-commit hook
    python scripts/privacy_check.py commit-msg FILE   # commit-msg hook
    python scripts/privacy_check.py tracked           # every tracked file
    python scripts/privacy_check.py history [REV...]  # default: --all

Each finding names where it is (file and line, or commit and field) and its
kind, never the leaked text. A path that itself leaks is withheld too.
Exit status: 0 clean, 1 findings, 2 usage or git error.

The private-terms list (names of people, accounts and other projects) comes
from PRIVATE_TERMS in the environment, or else from a gitignored .env in this
worktree or the main checkout: PRIVATE_TERMS=first,second. Terms match
case-insensitively. An empty list is a warning locally and an error in CI.

Standard library only, Python 3.9+, so the hooks need nothing installed.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Iterable, Iterator, List, Optional, Sequence, Tuple

HOME_PATH = "home-path"
EMAIL = "email"
SECRET = "secret"
PRIVATE_TERM = "private-term"

# A username segment: starts with a letter or digit. Placeholders such as
# <name>, $USER, ${USER}, %USERNAME% and ~ never match it.
_NAME = r"([A-Za-z0-9][\w.-]*)"

_HOME_PATTERNS = [
    # Windows: drive, Users, then <name>, with either slash, single or doubled.
    re.compile(r"(?i:[a-z]:)[\\/]+(?i:users)[\\/]+" + _NAME),
    # WSL view of a Windows home: /mnt/<drive>/Users/<name>
    re.compile(r"/mnt/[A-Za-z]/(?i:users)/" + _NAME),
    # Windows view of a WSL home: wsl.localhost or wsl$, <distro>, home, <name>
    re.compile(r"(?i:wsl(?:\.localhost|\$))[\\/]+[^\\/\s]+[\\/]+home[\\/]+" + _NAME),
    # Linux and macOS homes, but not inside a URL such as example.com/home/x
    re.compile(r"(?<![\w.:/-])/home/" + _NAME),
    re.compile(r"(?<![\w.:/-])/Users/" + _NAME),
]

# Folder names under a home root that are not a person.
_SAFE_HOME_NAMES = {
    "all users", "default", "default user", "public", "shared",
    "user", "username", "yourname", "you", "runner", "example",
}

_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,})")
_SAFE_EMAIL_LOCAL = {"noreply", "no-reply", "git"}  # git@github.com is an SSH remote

_SECRET_PATTERNS = [
    re.compile(r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{22,}"),
    re.compile(r"\bsk-ant-[A-Za-z0-9_-]{20,}"),
    re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9_-]{32,}"),
    re.compile(r"\bA(?:KIA|SIA)[0-9A-Z]{16}\b"),
    re.compile(r"\bxox[abposr]-[A-Za-z0-9-]{10,}"),
    re.compile(r"\bglpat-[A-Za-z0-9_-]{20,}"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{35}"),
    re.compile(r"\bpypi-AgE[A-Za-z0-9_-]{50,}"),
    re.compile(r"\bnpm_[A-Za-z0-9]{36}"),
    re.compile(r"\bkey_[A-Za-z0-9]{40,}"),  # Cursor API keys
]


def _home_path(line: str) -> bool:
    for pattern in _HOME_PATTERNS:
        for match in pattern.finditer(line):
            if match.group(1).lower() not in _SAFE_HOME_NAMES:
                return True
    return False


def _safe_email(local: str, domain: str) -> bool:
    local, domain = local.lower(), domain.lower()
    return (
        local in _SAFE_EMAIL_LOCAL
        or domain == "users.noreply.github.com"
        or domain.startswith("example.")
        or domain.endswith(".example")
    )


def _email(line: str) -> bool:
    for match in _EMAIL.finditer(line):
        local = match.group(0).split("@", 1)[0]
        if not _safe_email(local, match.group(1)):
            return True
    return False


def _secret(line: str) -> bool:
    return any(p.search(line) for p in _SECRET_PATTERNS)


def scan_line(line: str, terms: Sequence[str]) -> List[str]:
    """Return the kinds of leak in one line of text, in a fixed order."""
    kinds = []
    if _home_path(line):
        kinds.append(HOME_PATH)
    if _email(line):
        kinds.append(EMAIL)
    if _secret(line):
        kinds.append(SECRET)
    lowered = line.lower()
    if any(term in lowered for term in terms):
        kinds.append(PRIVATE_TERM)
    return kinds


def scan_ident(name: str, email: str, terms: Sequence[str]) -> List[str]:
    """Kinds of leak in a git author or committer.

    localhost is allowed here, and only here: it is the repo's own author.
    """
    kinds = scan_line(name, terms)
    if not email.lower().endswith("@localhost") and _email(email):
        kinds.append(EMAIL)
    if any(term in email.lower() for term in terms):
        kinds.append(PRIVATE_TERM)
    return sorted(set(kinds), key=kinds.index)


# --- the private-terms list -------------------------------------------------


def _git(args: Sequence[str], cwd: Optional[Path] = None) -> str:
    result = subprocess.run(
        ["git", *args], cwd=cwd, capture_output=True,
        text=True, encoding="utf-8", errors="replace",
    )
    if result.returncode != 0:
        # git's own message can quote paths; keep only the command.
        raise GitError("git " + (args[0] if args else "") + " failed")
    return result.stdout


class GitError(Exception):
    pass


def _env_files() -> List[Path]:
    """.env in this worktree, then in the main checkout (worktrees share it)."""
    files = []
    try:
        top = Path(_git(["rev-parse", "--show-toplevel"]).strip())
        files.append(top / ".env")
        common = Path(_git(["rev-parse", "--path-format=absolute", "--git-common-dir"]).strip())
        files.append(common.parent / ".env")
    except GitError:
        pass
    return files


def _read_env_value(path: Path, key: str) -> Optional[str]:
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("export "):
            line = line[len("export "):].lstrip()
        if not line.startswith(key + "="):
            continue
        value = line[len(key) + 1:].strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        return value
    return None


def load_terms() -> List[str]:
    value = os.environ.get("PRIVATE_TERMS")
    if not value:
        for path in _env_files():
            value = _read_env_value(path, "PRIVATE_TERMS")
            if value:
                break
    terms = [t.strip().lower() for t in (value or "").split(",")]
    return sorted({t for t in terms if t})


def _in_ci() -> bool:
    return os.environ.get("CI", "").strip().lower() not in ("", "0", "false", "no")


# --- reporting --------------------------------------------------------------


class Report:
    def __init__(self) -> None:
        self.count = 0
        self._withheld: dict = {}

    def path_label(self, path: str, terms: Sequence[str]) -> str:
        """The path to print: withheld when the path itself leaks."""
        if not scan_line(path, terms):
            return path
        if path not in self._withheld:
            self._withheld[path] = "[path withheld #%d]" % (len(self._withheld) + 1)
        return self._withheld[path]

    def add(self, where: str, kinds: Iterable[str]) -> None:
        for kind in kinds:
            self.count += 1
            print("%s: %s" % (where, kind))


# --- modes ------------------------------------------------------------------

_HUNK = re.compile(r"^@@+ (?:-\d+(?:,\d+)? )+\+(\d+)(?:,\d+)? @@+")


def _added_lines(patch: str) -> Iterator[Tuple[str, Optional[str], int, str]]:
    """Yield (event, path, line_no, text) from a -U0 patch.

    event is "path" for each file name the patch touches (line_no 0) and
    "line" for each added line.
    """
    path: Optional[str] = None
    line_no = 0
    in_hunk = False
    for raw in patch.split("\n"):
        line = raw[:-1] if raw.endswith("\r") else raw
        if line.startswith("diff --git ") or line.startswith("diff --cc "):
            in_hunk = False
            path = None
        elif not in_hunk and line.startswith("+++ "):
            target = line[4:]
            if target != "/dev/null":
                path = target[2:] if target.startswith("b/") else target
                yield "path", path, 0, path
        elif not in_hunk and (line.startswith("rename to ") or line.startswith("copy to ")):
            path = line.split(" to ", 1)[1]
            yield "path", path, 0, path
        elif line.startswith("@@"):
            match = _HUNK.match(line)
            in_hunk = match is not None
            line_no = int(match.group(1)) if match else 0
        elif in_hunk and line.startswith("+"):
            yield "line", path, line_no, line[1:]
            line_no += 1
        elif in_hunk and line.startswith(" "):
            line_no += 1


def _scan_patch(patch: str, prefix: str, terms: Sequence[str], report: Report) -> None:
    for event, path, line_no, text in _added_lines(patch):
        label = report.path_label(path or "?", terms)
        if event == "path":
            if label != path:
                report.add(prefix + label + " (file name)", scan_line(path or "", terms))
        else:
            report.add("%s%s:%d" % (prefix, label, line_no), scan_line(text, terms))


def _split_ident(ident: str) -> Tuple[str, str]:
    """'Name <email> 123 +0000' -> ('Name', 'email')."""
    match = re.match(r"^(.*?) <([^>]*)>", ident)
    return (match.group(1), match.group(2)) if match else (ident, "")


def mode_staged(terms: Sequence[str], report: Report) -> None:
    patch = _git(["diff", "--cached", "--no-color", "--no-ext-diff", "-U0",
                  "--diff-filter=ACMR", "--find-renames"])
    _scan_patch(patch, "", terms, report)
    for var, label in (("GIT_AUTHOR_IDENT", "next commit author"),
                       ("GIT_COMMITTER_IDENT", "next commit committer")):
        name, email = _split_ident(_git(["var", var]).strip())
        report.add(label, scan_ident(name, email, terms))


def mode_commit_msg(path: str, terms: Sequence[str], report: Report) -> None:
    text = Path(path).read_text(encoding="utf-8", errors="replace")
    for number, line in enumerate(text.splitlines(), 1):
        if line.startswith("#"):
            continue
        report.add("commit message:%d" % number, scan_line(line, terms))


def _is_binary(data: bytes) -> bool:
    return b"\0" in data[:8192]


def mode_tracked(terms: Sequence[str], report: Report) -> None:
    top = Path(_git(["rev-parse", "--show-toplevel"]).strip())
    for path in _git(["ls-files", "-z"], cwd=top).split("\0"):
        if not path:
            continue
        label = report.path_label(path, terms)
        if label != path:
            report.add(label + " (file name)", scan_line(path, terms))
        try:
            data = (top / path).read_bytes()
        except OSError:
            continue  # deleted in the working tree, or a submodule
        if _is_binary(data):
            continue
        text = data.decode("utf-8", errors="replace")
        for number, line in enumerate(text.splitlines(), 1):
            report.add("%s:%d" % (label, number), scan_line(line, terms))


_COMMIT = "\0COMMIT "
_MSG_END = "\0ENDMSG"


def mode_history(revs: Sequence[str], terms: Sequence[str], report: Report) -> None:
    fmt = "%x00COMMIT %h%n%an%n%ae%n%cn%n%ce%n%B%x00ENDMSG"
    out = _git(["log", "--no-color", "--no-ext-diff", "-p", "-U0", "--find-renames",
                "--remerge-diff", "--format=" + fmt, *(revs or ["--all"])])
    for chunk in out.split(_COMMIT)[1:]:
        head, _, patch = chunk.partition(_MSG_END)
        patch = patch.lstrip("\n")
        sha, an, ae, cn, ce, message = (head.split("\n", 5) + [""] * 6)[:6]
        where = "commit " + sha
        report.add(where + " author", scan_ident(an, ae, terms))
        report.add(where + " committer", scan_ident(cn, ce, terms))
        for number, line in enumerate(message.splitlines(), 1):
            report.add("%s message:%d" % (where, number), scan_line(line, terms))
        _scan_patch(patch, where + " ", terms, report)


USAGE = __doc__.split("\n\n")[1]


def main(argv: Sequence[str]) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    if not argv or argv[0] not in ("staged", "commit-msg", "tracked", "history"):
        print(USAGE, file=sys.stderr)
        return 2
    mode, rest = argv[0], list(argv[1:])
    if mode == "commit-msg" and len(rest) != 1 or mode in ("staged", "tracked") and rest:
        print(USAGE, file=sys.stderr)
        return 2

    terms = load_terms()
    missing_terms = not terms
    if missing_terms:
        where = "CI" if _in_ci() else "warning"
        print("%s: the private-terms list is empty, so names are not checked. "
              "Set PRIVATE_TERMS in .env or the environment." % where, file=sys.stderr)

    report = Report()
    try:
        if mode == "staged":
            mode_staged(terms, report)
        elif mode == "commit-msg":
            mode_commit_msg(rest[0], terms, report)
        elif mode == "tracked":
            mode_tracked(terms, report)
        else:
            mode_history(rest, terms, report)
    except GitError as error:
        print("privacy check: %s" % error, file=sys.stderr)
        return 2

    sys.stdout.flush()  # findings first, then the summary on stderr
    if report.count:
        print("privacy check (%s): %d finding(s). Remove them; never weaken the check."
              % (mode, report.count), file=sys.stderr)
        return 1
    if missing_terms and _in_ci():
        print("privacy check (%s): failing because CI must check private terms."
              % mode, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
