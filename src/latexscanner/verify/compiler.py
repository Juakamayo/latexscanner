"""Tectonic compiler wrapper and structured error parser."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

from latexscanner.config import TECTONIC_ENV, tex_cache_dir
from latexscanner.errors import TectonicNotAvailableError, VerificationError


class ErrorKind(StrEnum):
    MISSING_PACKAGE = "missing_package"
    MISSING_FILE = "missing_file"
    UNDEFINED_ENVIRONMENT = "undefined_environment"
    UNDEFINED_CONTROL_SEQUENCE = "undefined_control_sequence"
    UNCLOSED_ENVIRONMENT = "unclosed_environment"
    UNESCAPED_CHARACTER = "unescaped_character"
    UNICODE = "unicode"
    OTHER = "other"


@dataclass(frozen=True)
class CompileError:
    """One diagnostic reported by Tectonic/XeTeX."""

    message: str
    line: int | None = None
    file: str | None = None
    kind: ErrorKind = ErrorKind.OTHER
    package: str | None = None
    environment: str | None = None
    character: str | None = None


@dataclass
class CompileResult:
    ok: bool
    returncode: int
    errors: list[CompileError] = field(default_factory=list)
    output: str = ""
    pdf_path: Path | None = None
    offline: bool = False
    duration_s: float = 0.0


_LINE_ERROR_RE = re.compile(
    r"^error:\s+(?P<file>.+?):(?P<line>\d+):\s*(?P<message>.+?)\s*$", re.MULTILINE
)
_BANG_RE = re.compile(r"^!\s*(?P<message>.+?)\s*$", re.MULTILINE)
_LOG_LINE_RE = re.compile(r"^l\.(\d+)\s", re.MULTILINE)
_GENERIC_ERROR_RE = re.compile(r"^error:\s+(?P<message>.+?)\s*$", re.MULTILINE)
_INTERNAL_ERROR_PREFIXES = (
    "something bad happened",
    "the XeTeX engine",
    "the xdvipdfmx engine",
    "halted on",
    "caused by",
    "Writing ",
)

_PACKAGE_NOT_FOUND_RE = re.compile(r"File [`']([^`']+?)\.sty' not found")
_FILE_NOT_FOUND_RE = re.compile(
    r"(?:File [`']([^`']+)' not found|Unable to load picture or PDF file '([^']+)')"
)
_ENV_UNDEFINED_RE = re.compile(r"Environment (\S+) undefined")
_UNICODE_RE = re.compile(r"U\+([0-9A-Fa-f]{4,6})")


def find_tectonic(tectonic_path: str | Path | None = None) -> str | None:
    """Locate a Tectonic binary via explicit path, env var or ``PATH``."""

    candidates: list[str] = []
    if tectonic_path is not None:
        candidates.append(str(tectonic_path))
    env_path = os.environ.get(TECTONIC_ENV)
    if env_path:
        candidates.append(env_path)
    candidates.append("tectonic")
    for candidate in candidates:
        direct = Path(candidate)
        if direct.is_file():
            return str(direct)
        found = shutil.which(candidate)
        if found:
            return found
    return None


def tectonic_version(tectonic_path: str | Path | None = None) -> str | None:
    """Return the first line of ``tectonic --version`` or ``None``."""

    executable = find_tectonic(tectonic_path)
    if executable is None:
        return None
    try:
        completed = subprocess.run(
            [executable, "--version"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if completed.returncode != 0:
        return None
    lines = [line.strip() for line in completed.stdout.splitlines() if line.strip()]
    return lines[0] if lines else None


def _classify(message: str) -> tuple[ErrorKind, str | None, str | None, str | None]:
    """Return ``(kind, package, environment, character)`` for a message."""

    package_match = _PACKAGE_NOT_FOUND_RE.search(message)
    if package_match:
        return ErrorKind.MISSING_PACKAGE, package_match.group(1), None, None

    file_match = _FILE_NOT_FOUND_RE.search(message)
    if file_match:
        return ErrorKind.MISSING_FILE, None, None, None

    env_match = _ENV_UNDEFINED_RE.search(message)
    if env_match:
        return ErrorKind.UNDEFINED_ENVIRONMENT, None, env_match.group(1), None

    if "ended by" in message:
        return ErrorKind.UNCLOSED_ENVIRONMENT, None, None, None

    if "Undefined control sequence" in message:
        return ErrorKind.UNDEFINED_CONTROL_SEQUENCE, None, None, None

    if (
        "Misplaced alignment tab character" in message
        or "macro parameter character" in message
        or "Missing $ inserted" in message
    ):
        return ErrorKind.UNESCAPED_CHARACTER, None, None, None

    if "Unicode character" in message:
        unicode_match = _UNICODE_RE.search(message)
        character = chr(int(unicode_match.group(1), 16)) if unicode_match else None
        return ErrorKind.UNICODE, None, None, character

    return ErrorKind.OTHER, None, None, None


def _make_error(file: str, line: int, message: str) -> CompileError:
    kind, package, environment, character = _classify(message)
    return CompileError(
        message=message,
        line=line,
        file=file,
        kind=kind,
        package=package,
        environment=environment,
        character=character,
    )


def parse_tectonic_errors(output: str, tex_name: str = "") -> list[CompileError]:
    """Extract structured diagnostics from Tectonic/XeTeX chatter."""

    errors: list[CompileError] = []
    seen: set[tuple[str | None, int | None, str]] = set()

    for match in _LINE_ERROR_RE.finditer(output):
        file = match.group("file").strip()
        line = int(match.group("line"))
        message = match.group("message").strip()
        key = (file, line, message)
        if key in seen:
            continue
        seen.add(key)
        errors.append(_make_error(file, line, message))

    if errors:
        return errors

    # Fallback for logs that only contain classic "! ..." / "l.N" pairs.
    bang_matches = list(_BANG_RE.finditer(output))
    for index, bang in enumerate(bang_matches):
        message = bang.group("message").strip()
        end = bang_matches[index + 1].start() if index + 1 < len(bang_matches) else len(output)
        segment = output[bang.end() : end]
        line_match = _LOG_LINE_RE.search(segment)
        log_line = int(line_match.group(1)) if line_match else None
        fallback_key = (tex_name, log_line, message)
        if fallback_key in seen:
            continue
        seen.add(fallback_key)
        kind, package, environment, character = _classify(message)
        errors.append(
            CompileError(
                message=message,
                line=log_line,
                file=tex_name or None,
                kind=kind,
                package=package,
                environment=environment,
                character=character,
            )
        )

    if errors:
        return errors

    # Last resort: driver-level failures without a source location (missing cache, etc.).
    for match in _GENERIC_ERROR_RE.finditer(output):
        message = match.group("message").strip()
        if message.startswith(_INTERNAL_ERROR_PREFIXES):
            continue
        generic_key = (tex_name, None, message)
        if generic_key in seen:
            continue
        seen.add(generic_key)
        errors.append(CompileError(message=message, file=tex_name or None, kind=ErrorKind.OTHER))
    return errors


def compile_tex(
    tex_path: Path,
    *,
    offline: bool = False,
    untrusted: bool = False,
    output_dir: Path | None = None,
    timeout: float = 300.0,
    tectonic_path: str | Path | None = None,
) -> CompileResult:
    """Compile ``tex_path`` with Tectonic using the LaTeXScanner cache dir."""

    tex_path = Path(tex_path).resolve()
    if not tex_path.is_file():
        raise VerificationError(f"No existe el archivo a compilar: {tex_path.name}")
    executable = find_tectonic(tectonic_path)
    if executable is None:
        raise TectonicNotAvailableError(
            "Tectonic no está instalado o no está en PATH. Instálalo o define "
            f"{TECTONIC_ENV} con la ruta al ejecutable."
        )

    target_dir = Path(output_dir).resolve() if output_dir is not None else tex_path.parent
    target_dir.mkdir(parents=True, exist_ok=True)
    cache = tex_cache_dir()
    cache.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env["TECTONIC_CACHE_DIR"] = str(cache)

    command = [
        executable,
        "--color",
        "never",
        "-X",
        "compile",
        "--outdir",
        str(target_dir),
    ]
    if offline:
        command.append("--only-cached")
    if untrusted:
        command.append("--untrusted")
    command.append(tex_path.name)

    started = time.perf_counter()
    try:
        completed = subprocess.run(
            command,
            cwd=tex_path.parent,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            env=env,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise VerificationError(
            f"La compilación con Tectonic superó el tiempo límite ({timeout:.0f} s)."
        ) from exc
    except OSError as exc:
        raise VerificationError(f"No se pudo ejecutar Tectonic: {exc}") from exc
    duration = time.perf_counter() - started

    output = "\n".join(part for part in (completed.stdout, completed.stderr) if part).strip()
    ok = completed.returncode == 0
    errors = [] if ok else parse_tectonic_errors(output, tex_path.name)
    pdf_candidate = target_dir / f"{tex_path.stem}.pdf"
    pdf_path = pdf_candidate if ok and pdf_candidate.is_file() else None
    return CompileResult(
        ok=ok,
        returncode=completed.returncode,
        errors=errors,
        output=output,
        pdf_path=pdf_path,
        offline=offline,
        duration_s=duration,
    )


__all__ = [
    "CompileError",
    "CompileResult",
    "ErrorKind",
    "compile_tex",
    "find_tectonic",
    "parse_tectonic_errors",
    "tectonic_version",
]
