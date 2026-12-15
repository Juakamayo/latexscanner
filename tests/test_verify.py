from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

import latexscanner.verify.autofix as autofix_module
import latexscanner.verify.cache as cache_module
from latexscanner.cli import app
from latexscanner.config import tex_cache_dir
from latexscanner.errors import VerificationError
from latexscanner.verify import (
    CACHE_WARM_VERSION,
    CompileError,
    CompileResult,
    ErrorKind,
    TexCacheStatus,
    VerifyResult,
    autofix_errors,
    balance_environments,
    compile_tex,
    parse_tectonic_errors,
    static_autofix,
    tex_cache_status,
    verify_tex,
    warm_tex_cache,
)

runner = CliRunner()


def _doc(body: str) -> str:
    return f"\\documentclass{{article}}\n\\begin{{document}}\n{body}\n\\end{{document}}\n"


def test_parse_tectonic_errors_structured() -> None:
    output = "\n".join(
        [
            "note: Running TeX ...",
            "error: main.tex:4: Unable to load picture or PDF file 'nope.png'",
            "error: main.tex:5: LaTeX Error: File `notreal.sty' not found.",
            "error: main.tex:3: LaTeX Error: \\begin{itemize} on input line 2 "
            "ended by \\end{document}.",
            "error: main.tex:3: Undefined control sequence",
            "error: main.tex:3: Misplaced alignment tab character &",
            "error: main.tex:3: You can't use `macro parameter character #' in horizontal mode",
            "error: main.tex:3: Unicode character U+1F600 not set up for use with LaTeX.",
            "error: something bad happened inside XeTeX; its output follows:",
        ]
    )
    errors = parse_tectonic_errors(output, "main.tex")
    by_message = {error.message: error for error in errors}
    missing_file = by_message["Unable to load picture or PDF file 'nope.png'"]
    assert missing_file.kind is ErrorKind.MISSING_FILE
    assert missing_file.line == 4
    assert missing_file.file == "main.tex"

    missing_package = by_message["LaTeX Error: File `notreal.sty' not found."]
    assert missing_package.kind is ErrorKind.MISSING_PACKAGE
    assert missing_package.package == "notreal"

    unclosed = next(error for error in errors if error.kind is ErrorKind.UNCLOSED_ENVIRONMENT)
    assert unclosed.line == 3
    assert by_message["Undefined control sequence"].kind is ErrorKind.UNDEFINED_CONTROL_SEQUENCE
    assert by_message["Misplaced alignment tab character &"].kind is ErrorKind.UNESCAPED_CHARACTER
    assert (
        by_message["You can't use `macro parameter character #' in horizontal mode"].kind
        is ErrorKind.UNESCAPED_CHARACTER
    )
    unicode_error = by_message["Unicode character U+1F600 not set up for use with LaTeX."]
    assert unicode_error.kind is ErrorKind.UNICODE
    assert unicode_error.character == "\U0001f600"


def test_parse_tectonic_errors_fallback_log_format() -> None:
    output = "! LaTeX Error: Environment foo undefined.\nl.7 \\begin{foo}\n"
    errors = parse_tectonic_errors(output, "doc.tex")
    assert len(errors) == 1
    assert errors[0].kind is ErrorKind.UNDEFINED_ENVIRONMENT
    assert errors[0].environment == "foo"
    assert errors[0].line == 7


def test_parse_tectonic_errors_generic_driver_error() -> None:
    output = (
        'error: failed to open input file "tectonic-format-latex.tex"\n'
        "error: something bad happened inside XeTeX; its output follows:\n"
        "error: the XeTeX engine had an unrecoverable error\n"
        "caused by: halted on potentially-recoverable error as specified\n"
    )
    errors = parse_tectonic_errors(output, "doc.tex")
    assert len(errors) == 1
    assert errors[0].kind is ErrorKind.OTHER
    assert "tectonic-format-latex.tex" in errors[0].message


def test_static_autofix_adds_required_packages_and_is_idempotent() -> None:
    text = _doc(
        "\n".join(
            [
                r"\includegraphics[width=\linewidth]{assets/a.png}",
                r"\toprule",
                r"\begin{tabularx}{\linewidth}{X} a \\ \end{tabularx}",
                r"\begin{equation}\text{x}^2\end{equation}",
                r"\begin{textblock}{100}(10,10)hola\end{textblock}",
                r"\href{https://example.invalid}{web}",
            ]
        )
    )
    fixed, fixes = static_autofix(text)
    assert r"\usepackage{graphicx}" in fixed
    assert r"\usepackage{booktabs}" in fixed
    assert r"\usepackage{tabularx}" in fixed
    assert r"\usepackage{array}" in fixed
    assert r"\usepackage{amsmath}" in fixed
    assert r"\usepackage[absolute,overlay]{textpos}" in fixed
    assert r"\usepackage[hidelinks]{hyperref}" in fixed
    assert any("graphicx" in fix for fix in fixes)
    assert fixed.index(r"\usepackage{graphicx}") < fixed.index(r"\begin{document}")

    again, again_fixes = static_autofix(fixed)
    assert again == fixed
    assert again_fixes == []


def test_static_autofix_ignores_comments_and_existing_packages() -> None:
    text = (
        "\\documentclass{article}\n"
        "\\usepackage[absolute,overlay]{textpos}\n"
        "\\begin{document}\n"
        "% \\includegraphics{nope.png} \\toprule\n"
        "\\begin{textblock}{10}(0,0)x\\end{textblock}\n"
        "\\end{document}\n"
    )
    fixed, fixes = static_autofix(text)
    assert fixed == text
    assert fixes == []


def test_balance_environments_closes_mismatches_and_removes_strays() -> None:
    unclosed = _doc("\\begin{itemize}\n\\item uno")
    fixed, fixes = balance_environments(unclosed)
    assert fixed.count(r"\end{itemize}") == 1
    assert fixed.index(r"\end{itemize}") < fixed.index(r"\end{document}")
    assert any("itemize" in fix for fix in fixes)

    mismatched = _doc("\\begin{itemize}\n\\item uno\n\\end{enumerate}")
    fixed, fixes = balance_environments(mismatched)
    assert r"\end{enumerate}" not in fixed
    assert fixed.count(r"\end{itemize}") == 1
    assert any("corregida" in fix for fix in fixes)

    stray = _doc("hola\n\\end{itemize}")
    fixed, fixes = balance_environments(stray)
    assert r"\end{itemize}" not in fixed
    assert any("sobrante" in fix for fix in fixes)

    commented = _doc("% \\begin{foo}\nhola")
    fixed, fixes = balance_environments(commented)
    assert fixed == commented
    assert fixes == []


def test_balance_environments_closes_inner_environment_before_outer_end() -> None:
    text = _doc("\\begin{a}\\begin{b}x\\end{a}")
    fixed, fixes = balance_environments(text)
    assert fixed.endswith(
        "\\begin{document}\n\\begin{a}\\begin{b}x\\end{b}\\end{a}\n\\end{document}\n"
    )
    assert any("'b'" in fix for fix in fixes)


def test_autofix_errors_escapes_specials_outside_math_and_comments() -> None:
    text = _doc("A & B _ C # D $x_1$ y_2 % comentario & # _")
    errors = [
        CompileError(
            "Misplaced alignment tab character &", line=3, kind=ErrorKind.UNESCAPED_CHARACTER
        ),
        CompileError(
            "You can't use `macro parameter character #'",
            line=3,
            kind=ErrorKind.UNESCAPED_CHARACTER,
        ),
        CompileError("Missing $ inserted", line=3, kind=ErrorKind.UNESCAPED_CHARACTER),
    ]
    fixed, fixes = autofix_errors(text, errors)
    assert r"A \& B \_ C \# D $x_1$ y\_2 % comentario & # _" in fixed
    assert len(fixes) == 3


def test_autofix_errors_replaces_unicode_character() -> None:
    error = CompileError(
        "Unicode character U+1F600 not set up",
        line=3,
        kind=ErrorKind.UNICODE,
        character="\U0001f600",
    )
    fixed, fixes = autofix_errors(_doc("Hola \U0001f600 mundo"), [error])
    assert "Hola ? mundo" in fixed
    assert any("U+1F600" in fix for fix in fixes)


def test_autofix_errors_handles_environments_and_control_sequences() -> None:
    align = _doc("\\begin{align}x\\end{align}")
    error = CompileError(
        "LaTeX Error: Environment align undefined.",
        line=3,
        kind=ErrorKind.UNDEFINED_ENVIRONMENT,
        environment="align",
    )
    fixed, fixes = autofix_errors(align, [error])
    assert r"\usepackage{amsmath}" in fixed
    assert any("amsmath" in fix for fix in fixes)

    unknown = _doc("\\begin{custom}x\\end{custom}")
    error = CompileError(
        "LaTeX Error: Environment custom undefined.",
        line=3,
        kind=ErrorKind.UNDEFINED_ENVIRONMENT,
        environment="custom",
    )
    fixed, fixes = autofix_errors(unknown, [error])
    assert r"\begin{custom}" not in fixed
    assert r"\end{custom}" not in fixed
    assert "x" in fixed
    assert any("custom" in fix for fix in fixes)

    rule = _doc("\\toprule")
    error = CompileError(
        "Undefined control sequence", line=3, kind=ErrorKind.UNDEFINED_CONTROL_SEQUENCE
    )
    fixed, fixes = autofix_errors(rule, [error])
    assert r"\usepackage{booktabs}" in fixed
    assert any("booktabs" in fix for fix in fixes)

    unclosed = _doc("\\begin{itemize}\\item x")
    error = CompileError(
        "LaTeX Error: \\begin{itemize} ended by \\end{document}.",
        line=4,
        kind=ErrorKind.UNCLOSED_ENVIRONMENT,
    )
    fixed, fixes = autofix_errors(unclosed, [error])
    assert fixed.count(r"\end{itemize}") == 1
    assert fixes


def test_verify_tex_applies_error_fixes_and_retries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tex_path = tmp_path / "main.tex"
    tex_path.write_text(_doc("A & B"), encoding="utf-8")
    calls: list[bool] = []

    def fake_find_tectonic(tectonic_path: str | Path | None = None) -> str:
        del tectonic_path
        return "tectonic"

    def fake_compile(
        path: Path,
        *,
        offline: bool = False,
        output_dir: Path | None = None,
        timeout: float = 300.0,
        tectonic_path: str | Path | None = None,
    ) -> CompileResult:
        del output_dir, timeout, tectonic_path
        assert path == tex_path
        calls.append(offline)
        if len(calls) == 1:
            return CompileResult(
                ok=False,
                returncode=1,
                errors=[
                    CompileError(
                        "Misplaced alignment tab character &",
                        line=3,
                        kind=ErrorKind.UNESCAPED_CHARACTER,
                    )
                ],
                offline=offline,
            )
        pdf = tmp_path / "main.pdf"
        pdf.write_bytes(b"%PDF")
        return CompileResult(
            ok=True,
            returncode=0,
            pdf_path=pdf,
            offline=offline,
        )

    monkeypatch.setattr(autofix_module, "find_tectonic", fake_find_tectonic)
    monkeypatch.setattr(autofix_module, "compile_tex", fake_compile)
    result = verify_tex(tex_path)
    assert result.ok
    assert result.attempts == 2
    assert result.fixes
    assert result.pdf_path == tmp_path / "main.pdf"
    assert calls == [False, False]
    assert r"A \& B" in tex_path.read_text(encoding="utf-8")


def test_verify_tex_reports_unfixed_errors(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    tex_path = tmp_path / "main.tex"
    tex_path.write_text(_doc("hola"), encoding="utf-8")
    error = CompileError("Missing file", line=3, kind=ErrorKind.MISSING_FILE)

    def fake_compile(
        path: Path,
        *,
        offline: bool = False,
        output_dir: Path | None = None,
        timeout: float = 300.0,
        tectonic_path: str | Path | None = None,
    ) -> CompileResult:
        del path, output_dir, timeout, tectonic_path
        return CompileResult(ok=False, returncode=1, errors=[error], offline=offline)

    monkeypatch.setattr(autofix_module, "find_tectonic", lambda _p=None: "tectonic")
    monkeypatch.setattr(autofix_module, "compile_tex", fake_compile)
    result = verify_tex(tex_path)
    assert not result.ok
    assert result.attempts == 1
    assert result.errors == [error]


def test_verify_tex_requires_tectonic(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    tex_path = tmp_path / "main.tex"
    tex_path.write_text(_doc("hola"), encoding="utf-8")
    monkeypatch.setattr(autofix_module, "find_tectonic", lambda _p=None: None)
    with pytest.raises(VerificationError):
        verify_tex(tex_path)


def test_compile_tex_missing_file_and_missing_tectonic(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(VerificationError):
        compile_tex(tmp_path / "missing.tex")
    doc = tmp_path / "doc.tex"
    doc.write_text(_doc("hola"), encoding="utf-8")
    monkeypatch.setattr("latexscanner.verify.compiler.find_tectonic", lambda _p=None: None)
    with pytest.raises(VerificationError):
        compile_tex(doc)


def test_compile_tex_uses_cache_and_offline_flags(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import subprocess

    tex_path = tmp_path / "main.tex"
    tex_path.write_text(_doc("hola"), encoding="utf-8")
    cache_path = tmp_path / "texcache"
    monkeypatch.setenv("LATEXSCANNER_TEX_CACHE", str(cache_path))
    seen: dict[str, object] = {}

    class Completed:
        returncode = 0
        stdout = ""
        stderr = ""

    def fake_run(command: list[str], **kwargs: object) -> Completed:
        seen["command"] = command
        seen["cwd"] = kwargs.get("cwd")
        seen["env"] = kwargs.get("env")
        (tmp_path / "main.pdf").write_bytes(b"%PDF")
        return Completed()

    monkeypatch.setattr("latexscanner.verify.compiler.find_tectonic", lambda _p=None: "tectonic")
    monkeypatch.setattr(subprocess, "run", fake_run)
    result = compile_tex(tex_path, offline=True)
    assert result.ok
    assert result.offline is True
    assert result.pdf_path == tmp_path / "main.pdf"
    command = seen["command"]
    assert isinstance(command, list)
    assert "--only-cached" in command
    assert command[-1] == "main.tex"
    env = seen["env"]
    assert isinstance(env, dict)
    assert env["TECTONIC_CACHE_DIR"] == str(cache_path)


def test_tex_cache_dir_override(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LATEXSCANNER_TEX_CACHE", str(tmp_path / "mycache"))
    assert tex_cache_dir() == tmp_path / "mycache"


def test_warm_tex_cache_and_status(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LATEXSCANNER_TEX_CACHE", str(tmp_path / "texcache"))
    written: dict[str, str] = {}

    def fake_compile(
        path: Path,
        *,
        offline: bool = False,
        output_dir: Path | None = None,
        timeout: float = 300.0,
        tectonic_path: str | Path | None = None,
    ) -> CompileResult:
        del offline, output_dir, timeout, tectonic_path
        written[path.name] = path.read_text(encoding="utf-8")
        (tmp_path / "texcache").mkdir(parents=True, exist_ok=True)
        (tmp_path / "texcache" / "bundle").write_bytes(b"cache")
        written[path.name] = path.read_text(encoding="utf-8")
        return CompileResult(ok=True, returncode=0)

    monkeypatch.setattr(cache_module, "compile_tex", fake_compile)
    target = warm_tex_cache()
    assert target == tmp_path / "texcache"
    assert "textpos" in written["warm.tex"]
    assert "tabularx" in written["warm.tex"]
    assert "amsmath" in written["warm-plain.tex"]

    monkeypatch.setattr(cache_module, "find_tectonic", lambda _p=None: "tectonic")
    monkeypatch.setattr(cache_module, "tectonic_version", lambda _p=None: "Tectonic 0.17.0")
    status = tex_cache_status()
    assert status.exists
    assert status.file_count == 2
    assert status.size_bytes > 5
    assert status.templates_ready
    assert status.warm_version == CACHE_WARM_VERSION
    assert status.tectonic_version == "Tectonic 0.17.0"

    def failing_compile(
        path: Path,
        *,
        offline: bool = False,
        output_dir: Path | None = None,
        timeout: float = 300.0,
        tectonic_path: str | Path | None = None,
    ) -> CompileResult:
        del path, offline, output_dir, timeout, tectonic_path
        return CompileResult(
            ok=False,
            returncode=1,
            errors=[CompileError("Missing file", kind=ErrorKind.MISSING_FILE)],
        )

    monkeypatch.setattr(cache_module, "compile_tex", failing_compile)
    with pytest.raises(VerificationError):
        warm_tex_cache()


def test_cli_verify_command_success_and_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tex_path = tmp_path / "main.tex"
    tex_path.write_text(_doc("hola"), encoding="utf-8")
    seen: dict[str, object] = {}

    def fake_verify(
        path: Path,
        *,
        offline: bool = False,
        max_rounds: int = 3,
        timeout: float = 300.0,
        tectonic_path: str | Path | None = None,
        output_dir: Path | None = None,
    ) -> VerifyResult:
        del timeout, tectonic_path, output_dir
        seen.update(path=path, offline=offline, max_rounds=max_rounds)
        return VerifyResult(
            ok=True,
            tex_path=path,
            pdf_path=path.with_suffix(".pdf"),
            fixes=["Añadido paquete 'booktabs'"],
            attempts=2,
            offline=offline,
        )

    monkeypatch.delenv("LATEXSCANNER_OFFLINE", raising=False)
    monkeypatch.setattr("latexscanner.cli.verify_tex", fake_verify)
    result = runner.invoke(app, ["verify", str(tex_path), "--offline", "--max-rounds", "2"])
    assert result.exit_code == 0, result.stdout
    assert "Autofix" in result.stdout
    assert "Verificación" in result.stdout
    assert seen == {"path": tex_path, "offline": True, "max_rounds": 2}

    def failing_verify(
        path: Path,
        *,
        offline: bool = False,
        max_rounds: int = 3,
        timeout: float = 300.0,
        tectonic_path: str | Path | None = None,
        output_dir: Path | None = None,
    ) -> VerifyResult:
        del offline, max_rounds, timeout, tectonic_path, output_dir
        return VerifyResult(
            ok=False,
            tex_path=path,
            errors=[CompileError("Undefined control sequence", line=5)],
            attempts=2,
        )

    monkeypatch.setattr("latexscanner.cli.verify_tex", failing_verify)
    result = runner.invoke(app, ["verify", str(tex_path)])
    assert result.exit_code == 1
    assert "fallida" in result.stdout
    assert "línea 5" in result.stdout

    result = runner.invoke(app, ["verify", str(tmp_path / "not-tex.txt")])
    assert result.exit_code != 0


def test_cli_convert_with_verify_flag(
    sample_pdf: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = tmp_path / "out"
    seen: dict[str, object] = {}

    def fake_verify(
        path: Path,
        *,
        offline: bool = False,
        max_rounds: int = 3,
        timeout: float = 300.0,
        tectonic_path: str | Path | None = None,
        output_dir: Path | None = None,
    ) -> VerifyResult:
        del max_rounds, timeout, tectonic_path, output_dir
        seen.update(path=path, offline=offline)
        return VerifyResult(ok=True, tex_path=path, attempts=1, offline=offline)

    monkeypatch.delenv("LATEXSCANNER_OFFLINE", raising=False)
    monkeypatch.setattr("latexscanner.cli.verify_tex", fake_verify)
    result = runner.invoke(app, ["convert", str(sample_pdf), "-o", str(out), "--verify"])
    assert result.exit_code == 0, result.stdout
    assert seen == {"path": out / "main.tex", "offline": False}
    assert "Verificación" in result.stdout

    monkeypatch.setenv("LATEXSCANNER_OFFLINE", "1")
    result = runner.invoke(
        app, ["convert", str(sample_pdf), "-o", str(tmp_path / "out2"), "--verify"]
    )
    assert result.exit_code == 0, result.stdout
    assert seen["offline"] is True


def test_cli_cache_status_and_warm(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    status = TexCacheStatus(
        path=tmp_path / "texcache",
        exists=True,
        file_count=3,
        size_bytes=2048,
        tectonic_path="tectonic",
        tectonic_version="Tectonic 0.17.0",
    )
    monkeypatch.setattr("latexscanner.cli.tex_cache_status", lambda: status)
    result = runner.invoke(app, ["cache", "status"])
    assert result.exit_code == 0, result.stdout
    assert "Tectonic 0.17.0" in result.stdout
    assert "Directorio" in result.stdout
    assert "Archivos" in result.stdout

    empty_status = TexCacheStatus(
        path=tmp_path / "texcache",
        exists=False,
        file_count=0,
        size_bytes=0,
        tectonic_path=None,
        tectonic_version=None,
    )
    monkeypatch.setattr("latexscanner.cli.tex_cache_status", lambda: empty_status)
    result = runner.invoke(app, ["cache", "status"])
    assert result.exit_code == 0, result.stdout
    assert "no disponible" in result.stdout

    monkeypatch.setattr("latexscanner.cli.warm_tex_cache", lambda: tmp_path / "texcache")
    result = runner.invoke(app, ["cache", "warm"])
    assert result.exit_code == 0, result.stdout
    assert "Caché TeX lista" in result.stdout

    def fail_warm() -> Path:
        raise VerificationError("sin red")

    monkeypatch.setattr("latexscanner.cli.warm_tex_cache", fail_warm)
    result = runner.invoke(app, ["cache", "warm"])
    assert result.exit_code == 1
    assert "sin red" in result.stderr or "sin red" in result.output
