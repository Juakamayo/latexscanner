"""Runtime configuration.

Offline is the default and the only supported behaviour in M0: the tool never
performs network requests on its own.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

APP_NAME = "LaTeXScanner"
APP_DIR_NAME = "latexscanner"


def user_data_dir() -> Path:
    """Per-platform writable directory for caches and downloaded models."""

    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    return base / APP_DIR_NAME


@dataclass(frozen=True)
class Settings:
    models_dir: Path = user_data_dir() / "models"
    cache_dir: Path = user_data_dir() / "cache"
    offline: bool = True
