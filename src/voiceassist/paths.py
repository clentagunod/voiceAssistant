"""Where the app keeps its files."""

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def data_dir() -> Path:
    """Return the data folder. Set VOICEASSIST_DATA to use a different one."""
    override = os.environ.get("VOICEASSIST_DATA")
    return Path(override).expanduser().resolve() if override else PROJECT_ROOT / "data"


def commands_path() -> Path:
    """The user's own commands."""
    return data_dir() / "commands.json"


def models_dir() -> Path:
    override = os.environ.get("VOICEASSIST_MODELS")
    return Path(override).expanduser().resolve() if override else data_dir() / "models"


def database_path() -> Path:
    return data_dir() / "voiceassist.db"
