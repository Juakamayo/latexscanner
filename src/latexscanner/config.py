"""Runtime configuration.

Everything is local: the data directory only holds downloaded models and
temporary caches. ``LATEXSCANNER_MODELS_DIR`` overrides the models location,
which is handy for air-gapped installs and for tests.
"""

from __future__ import annotations

import os
from pathlib import Path

APP_NAME = "LaTeXScanner"
APP_DIR_NAME = "latexscanner"

MODELS_DIR_ENV = "LATEXSCANNER_MODELS_DIR"
TEX_CACHE_DIR_ENV = "LATEXSCANNER_TEX_CACHE"
OFFLINE_ENV = "LATEXSCANNER_OFFLINE"
TECTONIC_ENV = "LATEXSCANNER_TECTONIC"
JOBS_DIR_ENV = "LATEXSCANNER_JOBS_DIR"


def user_data_dir() -> Path:
    """Per-platform writable directory for caches and downloaded models."""

    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    else:
        base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / APP_DIR_NAME


def models_dir() -> Path:
    override = os.environ.get(MODELS_DIR_ENV)
    if override:
        return Path(override)
    return user_data_dir() / "models"


def cache_dir() -> Path:
    return user_data_dir() / "cache"


def tex_cache_dir() -> Path:
    """Tectonic resource cache, pre-populated for air-gapped verification."""

    override = os.environ.get(TEX_CACHE_DIR_ENV)
    if override:
        return Path(override)
    return cache_dir() / "tectonic"


def offline_env_enabled() -> bool:
    value = os.environ.get(OFFLINE_ENV, "").strip().lower()
    return value in {"1", "true", "yes", "on"}


def jobs_dir() -> Path:
    """Persistent job queue directory for the desktop API."""

    override = os.environ.get(JOBS_DIR_ENV)
    if override:
        return Path(override)
    return user_data_dir() / "jobs"
