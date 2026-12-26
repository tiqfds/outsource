"""Reads outsource's own folder: the user's Cursor key and their settings."""

import tomllib
from dataclasses import dataclass
from pathlib import Path

FOLDER = Path.home() / ".outsource"

PULL_REQUEST = ("automatic", "ask")

ALLOWED = (
    "open_tab should be true or false, model should be a name in quotes, "
    'and pull_request should be "automatic" or "ask".'
)


class ConfigError(Exception):
    """Something the user needs to fix. The message says what and where, never the key."""


@dataclass(frozen=True)
class Settings:
    """What the user can change. These are the starting values."""

    open_tab: bool = True
    model: str = "default"  # "default" means Cursor chooses the model
    pull_request: str = "automatic"  # "ask" puts the pull request question in the box


def load_settings(folder: Path = FOLDER) -> Settings:
    """Read settings.toml. Anything the user hasn't set keeps its starting value."""
    path = folder / "settings.toml"
    try:
        values = tomllib.loads(_read(path))
    except tomllib.TOMLDecodeError as error:
        raise ConfigError(f"Can't read {path}: {error}. {ALLOWED}") from None

    unknown = values.keys() - {"open_tab", "model", "pull_request"}
    if unknown:
        names = ", ".join(sorted(unknown))
        raise ConfigError(f"{path} has a setting outsource doesn't know: {names}. {ALLOWED}")

    settings = Settings(**values)
    if (
        not isinstance(settings.open_tab, bool)
        or not isinstance(settings.model, str)
        or not settings.model
        or settings.pull_request not in PULL_REQUEST
    ):
        raise ConfigError(f"{path} has a value outsource can't use. {ALLOWED}")
    return settings


def load_key(folder: Path = FOLDER) -> str:
    """Read the Cursor key from .env."""
    path = folder / ".env"
    for line in _read(path).splitlines():
        name, _, value = line.partition("=")
        key = value.strip().strip("\"'")
        if name.strip() == "CURSOR_API_KEY" and key:
            return key
    raise ConfigError(f"There's no Cursor key yet. Add it to {path}, after CURSOR_API_KEY=")


def _read(path: Path) -> str:
    """The file's text, or nothing if there's no file yet."""
    try:
        return path.read_text(encoding="utf-8-sig")  # utf-8-sig ignores a hidden mark some Windows editors add
    except FileNotFoundError:
        return ""
    except UnicodeDecodeError:
        raise ConfigError(f"Can't read {path}. Save it again as UTF-8 text.") from None
