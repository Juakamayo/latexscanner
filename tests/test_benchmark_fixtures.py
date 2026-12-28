from __future__ import annotations

import importlib.util
import json
import shutil
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from latexscanner.benchmark import load_fixtures
from latexscanner.errors import BenchmarkError
from latexscanner.ingest.classify import is_digital
from latexscanner.ingest.pdf import probe

FIXTURES = Path(__file__).parents[1] / "benchmarks" / "fixtures"


def _generate(target: Path) -> None:
    spec = importlib.util.spec_from_file_location(
        "generate_fixtures", FIXTURES / "generate_fixtures.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
        module.generate(target)
    finally:
        del sys.modules[spec.name]


def _files(root: Path) -> dict[str, bytes]:
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in root.rglob("*")
        if path.is_file() and path.suffix in {".pdf", ".json"}
    }


def test_committed_fixtures_match_manifest_and_cover_every_kind() -> None:
    fixtures = load_fixtures(FIXTURES).fixtures

    assert {fixture.entry.kind for fixture in fixtures} == {
        "digital",
        "scanned",
        "table",
        "formula",
        "mixed",
    }
    digital = {f.entry.language for f in fixtures if f.entry.kind == "digital"}
    assert digital == {"es", "en"}
    assert sum(fixture.entry.source_size_bytes for fixture in fixtures) < 10 * 1024 * 1024
    for fixture in fixtures:
        chars = probe(fixture.source)
        assert len(chars) == fixture.entry.page_count
        assert is_digital(chars) is (fixture.entry.kind != "scanned")


def test_generator_is_reproducible(tmp_path: Path) -> None:
    _generate(tmp_path / "first")
    _generate(tmp_path / "second")
    first = _files(tmp_path / "first")
    assert first == _files(tmp_path / "second")

    # Rasterised scans may depend on the platform's FreeType/JPEG build, so only
    # the platform-independent files are compared with the committed set.
    committed = _files(FIXTURES)
    assert first.keys() == committed.keys()
    portable = [name for name in first if "scanned" not in name and name != "manifest.json"]
    assert {name: first[name] for name in portable} == {name: committed[name] for name in portable}


@pytest.fixture
def fixture_copy(tmp_path: Path) -> Path:
    target = tmp_path / "fixtures"
    shutil.copytree(FIXTURES, target)
    return target


def _edit_manifest(root: Path, edit: Callable[[dict[str, Any]], object]) -> None:
    path = root / "manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    edit(manifest)
    path.write_text(json.dumps(manifest), encoding="utf-8")


def test_modified_files_are_rejected(fixture_copy: Path) -> None:
    truth = fixture_copy / "ground-truth" / "digital-es-01.json"
    original = truth.read_bytes()
    truth.write_bytes(original.replace(b"Memoria", b"Memorla"))
    with pytest.raises(BenchmarkError, match="SHA-256"):
        load_fixtures(fixture_copy)
    truth.write_bytes(original)

    source = fixture_copy / "files" / "digital-es-01.pdf"
    source.write_bytes(source.read_bytes() + b"\n")
    with pytest.raises(BenchmarkError, match="tamaño"):
        load_fixtures(fixture_copy)


@pytest.mark.parametrize("path", ["../secret.pdf", "/etc/hostname", "files/../../x.pdf"])
def test_paths_outside_the_fixture_directory_are_rejected(fixture_copy: Path, path: str) -> None:
    _edit_manifest(fixture_copy, lambda m: m["fixtures"][0].update(source_path=path))
    with pytest.raises(BenchmarkError):
        load_fixtures(fixture_copy)


def test_invalid_manifests_are_rejected(fixture_copy: Path) -> None:
    _edit_manifest(fixture_copy, lambda m: m["fixtures"].append(m["fixtures"][0]))
    with pytest.raises(BenchmarkError, match="repetidos"):
        load_fixtures(fixture_copy)
    (fixture_copy / "manifest.json").unlink()
    with pytest.raises(BenchmarkError, match=r"manifest\.json"):
        load_fixtures(fixture_copy)
