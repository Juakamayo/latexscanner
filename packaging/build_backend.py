"""Build the self-contained backend shipped inside the desktop installers.

Run it with an environment that has the ``ocr`` and ``desktop`` extras plus
PyInstaller (see README). It downloads a pinned Tectonic and warms its cache,
so it needs network; the resulting application does not.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import os
import platform
import shutil
import subprocess
import sys
import tarfile
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "apps" / "desktop" / "src-tauri" / "target"
NAME = "latexscanner-backend"

_TECTONIC_VERSION = "0.17.0"
_TECTONIC_URL = (
    "https://github.com/tectonic-typesetting/tectonic/releases/download/"
    f"tectonic%40{_TECTONIC_VERSION}/"
)
#: Platform -> (asset, SHA-256 published by GitHub for the release).
_TECTONIC = {
    "linux": (
        f"tectonic-{_TECTONIC_VERSION}-x86_64-unknown-linux-musl.tar.gz",
        "8533d07f9ccbd7a65824b9e0459041bca34af1eb33daba48f59215593753a3b7",
    ),
    "win32": (
        f"tectonic-{_TECTONIC_VERSION}-x86_64-pc-windows-msvc.zip",
        "f61ce51f0b0ade1015b7de7ef368541c5424e9756ecbd0d7af97d6d48030845f",
    ),
}
_LICENSE_NAMES = ("licen", "copying", "notice", "authors")


def fetch_tectonic(work: Path) -> Path:
    if sys.platform not in _TECTONIC or platform.machine().lower() not in {"x86_64", "amd64"}:
        raise SystemExit(f"Plataforma sin empaquetado: {sys.platform} {platform.machine()}")
    asset, expected = _TECTONIC[sys.platform]
    archive = work / asset
    if not archive.is_file():
        with urllib.request.urlopen(_TECTONIC_URL + asset, timeout=120) as response:
            archive.write_bytes(response.read())
    if hashlib.sha256(archive.read_bytes()).hexdigest() != expected:
        archive.unlink()
        raise SystemExit(f"La huella SHA-256 de {asset} no coincide.")
    member = "tectonic.exe" if sys.platform == "win32" else "tectonic"
    if archive.suffix == ".zip":
        with zipfile.ZipFile(archive) as bundle:
            data = bundle.read(member)
    else:
        with tarfile.open(archive) as bundle:
            handle = bundle.extractfile(member)
            assert handle is not None
            data = handle.read()
    binary = work / member
    binary.write_bytes(data)
    binary.chmod(0o755)
    return binary


def warm_cache(tectonic: Path, cache: Path) -> None:
    env = {
        **os.environ,
        "LATEXSCANNER_TECTONIC": str(tectonic),
        "LATEXSCANNER_TEX_CACHE": str(cache),
        "PYTHONUTF8": "1",
    }
    subprocess.run([sys.executable, "-m", "latexscanner.cli", "cache", "warm"], env=env, check=True)


def write_licenses(destination: Path) -> None:
    """Collect the license files of every distribution in the build environment."""

    shutil.copy2(ROOT / "LICENSE", destination / "LICENSE")
    shutil.copy2(ROOT / "NOTICE", destination / "NOTICE")
    parts: list[str] = []
    for dist in sorted(importlib.metadata.distributions(), key=lambda d: d.name.lower()):
        texts = [
            Path(str(dist.locate_file(file)))
            for file in dist.files or []
            if ".dist-info" in str(file)
            and any(name in file.name.lower() for name in _LICENSE_NAMES)
        ]
        declared = dist.metadata.get("License-Expression") or dist.metadata.get("License") or ""
        parts.append(f"{'=' * 78}\n{dist.name} {dist.version}\n{declared}\n")
        parts.extend(
            text.read_text(encoding="utf-8", errors="replace") for text in texts if text.is_file()
        )
    (destination / "THIRD_PARTY_LICENSES.txt").write_text("\n".join(parts), encoding="utf-8")


def build(work: Path) -> Path:
    work.mkdir(parents=True, exist_ok=True)
    tectonic = fetch_tectonic(work)
    cache = work / "texcache"
    warm_cache(tectonic, cache)

    subprocess.run(
        [
            sys.executable,
            "-m",
            "PyInstaller",
            "--noconfirm",
            "--clean",
            "--log-level=WARN",
            "--onedir",
            f"--name={NAME}",
            f"--distpath={work / 'dist'}",
            f"--workpath={work / 'pyinstaller'}",
            f"--specpath={work}",
            "--collect-data=rapidocr",
            "--collect-data=latexscanner",
            "--collect-submodules=rapidocr",
            "--collect-submodules=uvicorn",
            "--exclude-module=tkinter",
            "--exclude-module=matplotlib",
            "--exclude-module=torch",
            str(ROOT / "packaging" / "backend_entry.py"),
        ],
        check=True,
    )
    bundle = work / "dist" / NAME
    tex = bundle / "tex"
    tex.mkdir()
    shutil.copy2(tectonic, tex / tectonic.name)
    shutil.copytree(cache, tex / "cache")
    write_licenses(bundle)
    return bundle


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, default=TARGET / "backend")
    args = parser.parse_args()
    bundle = build(args.work.resolve())
    size = sum(f.stat().st_size for f in bundle.rglob("*") if f.is_file()) / 1e6
    print(f"{bundle} ({size:.0f} MB)")


if __name__ == "__main__":
    main()
