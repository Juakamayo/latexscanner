"""Versioned benchmark fixtures: manifest, ground truth and integrity checks."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from latexscanner.errors import BenchmarkError

type Sha256 = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
type FixtureId = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9-]*$")]
type RelativePath = Annotated[str, Field(pattern=r"^[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+)*$")]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class TruthBlock(_Strict):
    type: Literal[
        "title",
        "section",
        "paragraph",
        "list_item",
        "table",
        "caption",
        "figure",
        "formula",
        "unknown",
    ]
    text: str | None = None
    html: str | None = None
    rows: list[list[str]] | None = None
    latex: str | None = None

    @model_validator(mode="after")
    def _table_has_structure(self) -> Self:
        if self.type == "table" and self.html is None and self.rows is None:
            raise ValueError("una tabla necesita 'html' o 'rows'")
        return self


class TruthPage(_Strict):
    page: int = Field(ge=1)
    blocks: list[TruthBlock]


class GroundTruth(_Strict):
    fixture_id: FixtureId
    schema_version: Literal["1.0"]
    pages: list[TruthPage] = Field(min_length=1)

    @model_validator(mode="after")
    def _pages_are_contiguous(self) -> Self:
        if [page.page for page in self.pages] != list(range(1, len(self.pages) + 1)):
            raise ValueError("las páginas deben ser 1..N, sin huecos ni duplicados")
        return self


class FixtureEntry(_Strict):
    id: FixtureId
    title: str = Field(min_length=1)
    language: Literal["es", "en"]
    kind: Literal["digital", "scanned", "table", "formula", "mixed"]
    source_path: RelativePath
    source_size_bytes: int = Field(ge=1)
    source_sha256: Sha256
    page_count: int = Field(ge=1)
    ground_truth_path: RelativePath
    ground_truth_sha256: Sha256
    license: str | None = Field(default=None, min_length=1)
    notes: str | None = None


class FixtureManifest(_Strict):
    fixture_set_version: str = Field(pattern=r"^[0-9]+\.[0-9]+\.[0-9]+$")
    license: str = Field(min_length=1)
    created_date: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
    generator: str = Field(min_length=1)
    generator_version: str = Field(min_length=1)
    seed: int
    fixtures: list[FixtureEntry] = Field(min_length=1)

    @model_validator(mode="after")
    def _ids_are_unique(self) -> Self:
        ids = [fixture.id for fixture in self.fixtures]
        if len(ids) != len(set(ids)):
            raise ValueError("hay identificadores de fixture repetidos")
        return self


class Fixture(_Strict):
    """A fixture whose files were read and matched against the manifest."""

    entry: FixtureEntry
    source: Path
    truth: GroundTruth


class FixtureSet(_Strict):
    manifest: FixtureManifest
    manifest_sha256: Sha256
    fixtures: list[Fixture]


def _read(root: Path, relative: str) -> tuple[Path, bytes]:
    path = (root / relative).resolve()
    if not path.is_relative_to(root):
        raise BenchmarkError(f"Ruta fuera del directorio de fixtures: {relative}")
    try:
        return path, path.read_bytes()
    except OSError as exc:
        raise BenchmarkError(f"No se pudo leer el fixture '{relative}'.") from exc


def _check_hash(content: bytes, expected: str, relative: str) -> None:
    if hashlib.sha256(content).hexdigest() != expected:
        raise BenchmarkError(f"El SHA-256 de '{relative}' no coincide con el manifiesto.")


def _parse[T: BaseModel](model: type[T], content: bytes, name: str) -> T:
    try:
        return model.model_validate_json(content)
    except ValidationError as exc:
        problems = "; ".join(
            f"{'.'.join(map(str, error['loc'])) or 'raíz'}: {error['msg']}"
            for error in exc.errors(include_input=False)[:3]
        )
        raise BenchmarkError(f"'{name}' no es válido: {problems}") from exc


def load_fixtures(directory: Path) -> FixtureSet:
    """Load a fixture set, rejecting any file that differs from the manifest."""

    root = directory.resolve()
    _, manifest_bytes = _read(root, "manifest.json")
    manifest = _parse(FixtureManifest, manifest_bytes, "manifest.json")

    fixtures: list[Fixture] = []
    for entry in manifest.fixtures:
        source, source_bytes = _read(root, entry.source_path)
        if len(source_bytes) != entry.source_size_bytes:
            raise BenchmarkError(
                f"El tamaño de '{entry.source_path}' no coincide con el manifiesto."
            )
        _check_hash(source_bytes, entry.source_sha256, entry.source_path)
        _, truth_bytes = _read(root, entry.ground_truth_path)
        _check_hash(truth_bytes, entry.ground_truth_sha256, entry.ground_truth_path)
        truth = _parse(GroundTruth, truth_bytes, entry.ground_truth_path)
        if truth.fixture_id != entry.id or len(truth.pages) != entry.page_count:
            raise BenchmarkError(
                f"'{entry.ground_truth_path}' no corresponde al fixture '{entry.id}'."
            )
        fixtures.append(Fixture(entry=entry, source=source, truth=truth))

    return FixtureSet(
        manifest=manifest,
        manifest_sha256=hashlib.sha256(manifest_bytes).hexdigest(),
        fixtures=fixtures,
    )


__all__ = [
    "Fixture",
    "FixtureEntry",
    "FixtureManifest",
    "FixtureSet",
    "GroundTruth",
    "TruthBlock",
    "TruthPage",
    "load_fixtures",
]
