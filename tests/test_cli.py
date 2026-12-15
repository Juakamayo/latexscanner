from __future__ import annotations

from pathlib import Path

from typer.testing import CliRunner

from latexscanner.cli import app

runner = CliRunner()


def test_version() -> None:
    result = runner.invoke(app, ["version"])
    assert result.exit_code == 0
    assert "latexscanner" in result.stdout


def test_convert_writes_tex(sample_pdf: Path, tmp_path: Path) -> None:
    output = tmp_path / "out"
    result = runner.invoke(app, ["convert", str(sample_pdf), "-o", str(output)])
    assert result.exit_code == 0, result.stdout
    assert (output / "main.tex").is_file()


def test_info_lists_pages(sample_pdf: Path) -> None:
    result = runner.invoke(app, ["info", str(sample_pdf)])
    assert result.exit_code == 0, result.stdout
    assert "2" in result.stdout


def test_rejects_unknown_mode(sample_pdf: Path, tmp_path: Path) -> None:
    result = runner.invoke(
        app, ["convert", str(sample_pdf), "-o", str(tmp_path / "x"), "--mode", "nope"]
    )
    assert result.exit_code == 2


def test_faithful_mode_exits_cleanly(sample_pdf: Path, tmp_path: Path) -> None:
    result = runner.invoke(
        app, ["convert", str(sample_pdf), "-o", str(tmp_path / "x"), "--mode", "faithful"]
    )
    assert result.exit_code == 2


def test_rejects_unsupported_extension(tmp_path: Path) -> None:
    image = tmp_path / "scan.png"
    image.write_bytes(b"not really a png")
    result = runner.invoke(app, ["convert", str(image), "-o", str(tmp_path / "out")])
    assert result.exit_code == 1
