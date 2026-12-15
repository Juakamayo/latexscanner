"""Deterministic and compiler-driven autofix for generated LaTeX."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from latexscanner.errors import VerificationError
from latexscanner.verify.compiler import (
    CompileError,
    ErrorKind,
    compile_tex,
    find_tectonic,
)

_PACKAGE_LINES: dict[str, str] = {
    "graphicx": r"\usepackage{graphicx}",
    "booktabs": r"\usepackage{booktabs}",
    "tabularx": r"\usepackage{tabularx}",
    "array": r"\usepackage{array}",
    "amsmath": r"\usepackage{amsmath}",
    "textpos": r"\usepackage[absolute,overlay]{textpos}",
    "geometry": r"\usepackage{geometry}",
    "hyperref": r"\usepackage[hidelinks]{hyperref}",
    "colortbl": r"\usepackage{colortbl}",
    "multirow": r"\usepackage{multirow}",
    "xcolor": r"\usepackage{xcolor}",
    "longtable": r"\usepackage{longtable}",
}

_REQUIRED_COMMANDS: tuple[tuple[re.Pattern[str], tuple[str, ...]], ...] = (
    (re.compile(r"\\includegraphics\b|\\rotatebox\b|\\scalebox\b|\\resizebox\b"), ("graphicx",)),
    (
        re.compile(r"\\(?:toprule|midrule|bottomrule|cmidrule|addlinespace)\b"),
        ("booktabs",),
    ),
    (re.compile(r"\\tabularx\b"), ("tabularx", "array")),
    (re.compile(r"\\arraybackslash\b"), ("array",)),
    (
        re.compile(
            r"\\(?:text|dfrac|tfrac|eqref|operatorname|DeclareMathOperator|substack"
            r"|overset|underset|boxed)\b"
        ),
        ("amsmath",),
    ),
    (re.compile(r"\\(?:TPGrid|textblock)\b"), ("textpos",)),
    (re.compile(r"\\geometry\b"), ("geometry",)),
    (re.compile(r"\\(?:href|url|hyperref)\b"), ("hyperref",)),
    (re.compile(r"\\(?:rowcolor|cellcolor|columncolor)\b"), ("colortbl",)),
    (re.compile(r"\\multirow\b"), ("multirow",)),
    (re.compile(r"\\(?:textcolor|color|colorbox|definecolor)\b"), ("xcolor",)),
)

_ENV_PACKAGES: dict[str, tuple[str, ...]] = {
    "tabularx": ("tabularx", "array"),
    "textblock": ("textpos",),
    "textblock*": ("textpos",),
    "longtable": ("longtable",),
    "align": ("amsmath",),
    "align*": ("amsmath",),
    "alignat": ("amsmath",),
    "alignat*": ("amsmath",),
    "flalign": ("amsmath",),
    "flalign*": ("amsmath",),
    "gather": ("amsmath",),
    "gather*": ("amsmath",),
    "multline": ("amsmath",),
    "multline*": ("amsmath",),
    "split": ("amsmath",),
    "cases": ("amsmath",),
    "matrix": ("amsmath",),
    "pmatrix": ("amsmath",),
    "bmatrix": ("amsmath",),
    "Bmatrix": ("amsmath",),
    "vmatrix": ("amsmath",),
    "Vmatrix": ("amsmath",),
}

_PACKAGE_RE = re.compile(r"\\usepackage\s*(?:\[[^\]]*\])?\s*\{([^}]*)\}")
_BEGIN_DOCUMENT_RE = re.compile(r"\\begin\s*\{document\}")
_ENV_TOKEN_RE = re.compile(r"\\(begin|end)\s*\{([^{}]+)\}")


@dataclass
class VerifyResult:
    ok: bool
    tex_path: Path
    pdf_path: Path | None = None
    fixes: list[str] = field(default_factory=list)
    errors: list[CompileError] = field(default_factory=list)
    attempts: int = 0
    offline: bool = False


def _comment_start(line: str) -> int:
    for index, char in enumerate(line):
        if char != "%":
            continue
        backslashes = 0
        cursor = index - 1
        while cursor >= 0 and line[cursor] == "\\":
            backslashes += 1
            cursor -= 1
        if backslashes % 2 == 0:
            return index
    return len(line)


def _strip_comments(text: str) -> str:
    return "\n".join(line[: _comment_start(line)] for line in text.splitlines())


def _installed_packages(text: str) -> set[str]:
    installed: set[str] = set()
    for match in _PACKAGE_RE.finditer(text):
        for name in match.group(1).split(","):
            cleaned = name.strip()
            if cleaned:
                installed.add(cleaned)
    return installed


def _insert_package_lines(text: str, entries: list[tuple[str, str]]) -> tuple[str, list[str]]:
    installed = _installed_packages(text)
    lines_to_add: list[str] = []
    names: list[str] = []
    for name, line in entries:
        if name in installed or name in names:
            continue
        names.append(name)
        lines_to_add.append(line)
    if not lines_to_add:
        return text, []
    match = _BEGIN_DOCUMENT_RE.search(text)
    if match is None:
        return text, []
    position = match.start()
    prefix = "" if position == 0 or text[position - 1] == "\n" else "\n"
    blank_prefix = "" if position >= 2 and text[position - 2 : position] == "\n\n" else "\n"
    insertion = prefix + "\n".join(lines_to_add) + blank_prefix
    updated = text[:position] + insertion + text[position:]
    fixes = [f"Añadido paquete '{name}'" for name in names]
    return updated, fixes


def _autofix_packages(text: str) -> tuple[str, list[str]]:
    scan = _strip_comments(text)
    entries: list[tuple[str, str]] = []
    for pattern, names in _REQUIRED_COMMANDS:
        if pattern.search(scan):
            for name in names:
                entries.append((name, _PACKAGE_LINES[name]))
    for match in _ENV_TOKEN_RE.finditer(scan):
        if match.group(1) != "begin":
            continue
        for name in _ENV_PACKAGES.get(match.group(2).strip(), ()):
            entries.append((name, _PACKAGE_LINES[name]))
    return _insert_package_lines(text, entries)


def _split_line_ending(line: str) -> tuple[str, str]:
    if line.endswith("\r\n"):
        return line[:-2], "\r\n"
    if line.endswith("\n"):
        return line[:-1], "\n"
    if line.endswith("\r"):
        return line[:-1], "\r"
    return line, ""


def balance_environments(text: str) -> tuple[str, list[str]]:
    """Close, repair or drop mismatched ``\\begin``/``\\end`` environments."""

    lines = text.splitlines(keepends=True)
    stack: list[str] = []
    fixes: list[str] = []
    output: list[str] = []

    for line in lines:
        body, ending = _split_line_ending(line)
        comment_index = _comment_start(body)
        code = body[:comment_index]
        rest = body[comment_index:]
        cursor = 0
        pieces: list[str] = []
        edited = False
        for match in _ENV_TOKEN_RE.finditer(code):
            pieces.append(code[cursor : match.start()])
            kind = match.group(1)
            env = match.group(2).strip()
            if kind == "begin":
                stack.append(env)
                pieces.append(match.group(0))
            elif stack and stack[-1] == env:
                stack.pop()
                pieces.append(match.group(0))
            elif env in stack:
                while stack and stack[-1] != env:
                    closed = stack.pop()
                    pieces.append(f"\\end{{{closed}}}")
                    fixes.append(f"Cerrado entorno '{closed}' antes de \\end{{{env}}}")
                if stack and stack[-1] == env:
                    stack.pop()
                pieces.append(match.group(0))
                edited = True
            elif stack and stack[-1] != "document":
                top = stack.pop()
                pieces.append(f"\\end{{{top}}}")
                fixes.append(f"Etiqueta \\end{{{env}}} corregida a \\end{{{top}}}")
                edited = True
            else:
                fixes.append(f"Etiqueta \\end{{{env}}} sobrante eliminada")
                edited = True
            cursor = match.end()
        if edited:
            pieces.append(code[cursor:])
            output.append("".join(pieces) + rest + ending)
        else:
            output.append(line)

    result = "".join(output)
    if stack:
        closings: list[str] = []
        while stack:
            env = stack.pop()
            closings.append(f"\\end{{{env}}}")
            fixes.append(f"Añadido \\end{{{env}}} al final")
        if result and not result.endswith(("\n", "\r")):
            result += "\n"
        result += "\n".join(closings) + "\n"
    return result, fixes


def static_autofix(text: str) -> tuple[str, list[str]]:
    """Apply fixes that do not need a compiler round-trip."""

    fixes: list[str] = []
    updated, package_fixes = _autofix_packages(text)
    fixes.extend(package_fixes)
    updated, env_fixes = balance_environments(updated)
    fixes.extend(env_fixes)
    return updated, fixes


def _escape_line(line: str, chars: str) -> tuple[str, int]:
    comment_index = _comment_start(line)
    code = line[:comment_index]
    rest = line[comment_index:]
    result: list[str] = []
    escaped = 0
    in_math = False
    index = 0
    while index < len(code):
        char = code[index]
        if char == "\\":
            result.append(char)
            if index + 1 < len(code):
                result.append(code[index + 1])
                index += 2
            else:
                index += 1
            continue
        if char == "$":
            in_math = not in_math
            result.append(char)
            index += 1
            continue
        if char in chars and not in_math:
            result.append("\\" + char)
            escaped += 1
            index += 1
            continue
        result.append(char)
        index += 1
    return "".join(result) + rest, escaped


def autofix_errors(text: str, errors: list[CompileError]) -> tuple[str, list[str]]:
    """Repair the source lines referenced by compiler diagnostics."""

    if not errors:
        return text, []

    lines = text.splitlines(keepends=True)
    fixes: list[str] = []
    needs_packages = False
    needs_balance = False

    for error in errors:
        line_index = error.line - 1 if error.line is not None else None
        has_line = line_index is not None and 0 <= line_index < len(lines)

        if error.kind is ErrorKind.UNESCAPED_CHARACTER and has_line:
            assert line_index is not None
            body, ending = _split_line_ending(lines[line_index])
            message = error.message
            if "alignment tab" in message or "&" in message:
                chars = "&"
                label = "'&'"
            elif "macro parameter" in message or "#" in message:
                chars = "#"
                label = "'#'"
            else:
                chars = "_^"
                label = "'_' o '^'"
            new_body, count = _escape_line(body, chars)
            if count:
                lines[line_index] = new_body + ending
                fixes.append(f"Escape de {label} en línea {error.line} ({count} carácter(es))")
        elif error.kind is ErrorKind.UNICODE and error.character:
            character = error.character
            replaced = False
            if has_line:
                assert line_index is not None
                body, ending = _split_line_ending(lines[line_index])
                if character in body:
                    lines[line_index] = body.replace(character, "?") + ending
                    replaced = True
            if not replaced:
                for index, raw in enumerate(lines):
                    body, ending = _split_line_ending(raw)
                    if character in body:
                        lines[index] = body.replace(character, "?") + ending
                        replaced = True
                        break
            if replaced:
                codepoint = f"U+{ord(character):04X}"
                fixes.append(f"Carácter Unicode {codepoint} sustituido por '?'")
        elif error.kind is ErrorKind.UNDEFINED_ENVIRONMENT and error.environment:
            env = error.environment
            if env in _ENV_PACKAGES:
                needs_packages = True
            else:
                pattern = re.compile(rf"\\(?:begin|end)\s*\{{{re.escape(env)}\}}")
                updated = pattern.sub("", text)
                if updated != text:
                    lines = updated.splitlines(keepends=True)
                    fixes.append(f"Entorno desconocido '{env}' desenvuelto")
        elif error.kind is ErrorKind.UNDEFINED_CONTROL_SEQUENCE:
            needs_packages = True
        elif error.kind is ErrorKind.UNCLOSED_ENVIRONMENT:
            needs_balance = True

    updated = "".join(lines)
    if needs_balance:
        updated, balance_fixes = balance_environments(updated)
        fixes.extend(balance_fixes)
    if needs_packages:
        updated, package_fixes = _autofix_packages(updated)
        fixes.extend(package_fixes)
    return updated, list(dict.fromkeys(fixes))


def verify_tex(
    tex_path: Path,
    *,
    offline: bool = False,
    max_rounds: int = 3,
    timeout: float = 300.0,
    tectonic_path: str | Path | None = None,
    output_dir: Path | None = None,
) -> VerifyResult:
    """Compile, autofix and recompile ``tex_path`` in place."""

    tex_path = Path(tex_path)
    if not tex_path.is_file():
        raise VerificationError(f"No existe el archivo a verificar: {tex_path.name}")
    if find_tectonic(tectonic_path) is None:
        raise VerificationError(
            "Tectonic no está instalado o no está en PATH; no se puede verificar el .tex."
        )

    original = tex_path.read_text(encoding="utf-8")
    working, fixes = static_autofix(original)
    if working != original:
        tex_path.write_text(working, encoding="utf-8")

    result = compile_tex(
        tex_path,
        offline=offline,
        timeout=timeout,
        tectonic_path=tectonic_path,
        output_dir=output_dir,
    )
    attempts = 1
    rounds = max(0, max_rounds)
    for _ in range(rounds):
        if result.ok:
            break
        updated, round_fixes = autofix_errors(working, result.errors)
        if updated == working or not round_fixes:
            break
        working = updated
        tex_path.write_text(working, encoding="utf-8")
        fixes.extend(round_fixes)
        result = compile_tex(
            tex_path,
            offline=offline,
            timeout=timeout,
            tectonic_path=tectonic_path,
            output_dir=output_dir,
        )
        attempts += 1

    return VerifyResult(
        ok=result.ok,
        tex_path=tex_path,
        pdf_path=result.pdf_path,
        fixes=list(dict.fromkeys(fixes)),
        errors=[] if result.ok else result.errors,
        attempts=attempts,
        offline=result.offline,
    )


__all__ = [
    "VerifyResult",
    "autofix_errors",
    "balance_environments",
    "static_autofix",
    "verify_tex",
]
