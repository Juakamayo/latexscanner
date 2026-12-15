from __future__ import annotations

from pathlib import Path

import pytest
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
    out = tmp_path / "x"
    result = runner.invoke(app, ["convert", str(sample_pdf), "-o", str(out), "--mode", "faithful"])
    assert result.exit_code == 0, result.stdout
    tex = (out / "main.tex").read_text(encoding="utf-8")
    assert r"\begin{textblock}" in tex


def test_convert_rich_pdf_writes_assets(rich_pdf: Path, tmp_path: Path) -> None:
    out = tmp_path / "out"
    result = runner.invoke(app, ["convert", str(rich_pdf), "-o", str(out)])
    assert result.exit_code == 0, result.stdout
    tex = (out / "main.tex").read_text(encoding="utf-8")
    assert "assets/" in tex
    assert any((out / "assets").glob("*.png"))


def test_rejects_unsupported_extension(tmp_path: Path) -> None:
    document = tmp_path / "contrato.docx"
    document.write_bytes(b"not supported")
    result = runner.invoke(app, ["convert", str(document), "-o", str(tmp_path / "out")])
    assert result.exit_code == 1


def test_rejects_corrupt_image(tmp_path: Path) -> None:
    image = tmp_path / "scan.png"
    image.write_bytes(b"not really a png")
    result = runner.invoke(app, ["convert", str(image), "-o", str(tmp_path / "out")])
    assert result.exit_code == 1


def test_models_list() -> None:
    result = runner.invoke(app, ["models", "list"])
    assert result.exit_code == 0
    assert "rapidocr" in result.stdout
    assert "docling" in result.stdout


def test_models_download_unknown_id() -> None:
    result = runner.invoke(app, ["models", "download", "does-not-exist"])
    assert result.exit_code == 2


def test_models_verify_fails_when_model_is_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LATEXSCANNER_MODELS_DIR", str(tmp_path / "empty-models"))
    result = runner.invoke(app, ["models", "verify", "docling"])
    assert result.exit_code == 1
    assert "no está instalado" in result.stdout


def test_models_verify_unknown_id() -> None:
    result = runner.invoke(app, ["models", "verify", "does-not-exist"])
    assert result.exit_code == 2


def test_models_remove_unknown_id() -> None:
    result = runner.invoke(app, ["models", "remove", "does-not-exist"])
    assert result.exit_code == 2


def test_convert_reports_missing_docling_models(
    sample_pdf: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LATEXSCANNER_MODELS_DIR", str(tmp_path / "empty-models"))
    result = runner.invoke(
        app,
        [
            "convert",
            str(sample_pdf),
            "-o",
            str(tmp_path / "out"),
            "--engine",
            "docling",
        ],
    )
    assert result.exit_code == 1
    assert "Docling" in result.stderr or "Docling" in result.output
