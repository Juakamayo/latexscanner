from __future__ import annotations

import hashlib
import threading
import zipfile
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import ClassVar

import pytest

from latexscanner.errors import ModelInstallError
from latexscanner.models import (
    CATALOG,
    ModelSpec,
    download_file,
    get_spec,
    import_archive,
    install_path,
    installed_bytes,
    is_installed,
    remove_bundle,
    verify_bundle,
    write_manifest,
)

PAYLOAD = bytes(range(256)) * 400  # 102 400 bytes, enough for several chunks
PAYLOAD_SHA = hashlib.sha256(PAYLOAD).hexdigest()


class _Handler(BaseHTTPRequestHandler):
    payload = PAYLOAD
    ranges: ClassVar[list[str]] = []

    def do_GET(self) -> None:
        if self.path.startswith("/missing"):
            self.send_response(404)
            self.end_headers()
            return
        header = self.headers.get("Range")
        type(self).ranges.append(header or "")
        if header and header.startswith("bytes="):
            start = int(header.split("=", 1)[1].split("-", 1)[0])
            body = self.payload[start:]
            self.send_response(206)
            self.send_header(
                "Content-Range", f"bytes {start}-{len(self.payload) - 1}/{len(self.payload)}"
            )
        else:
            body = self.payload
            self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        pass


@pytest.fixture
def server() -> Iterator[str]:
    _Handler.ranges = []
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{httpd.server_address[1]}"
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)


def test_download_file_verifies_hash(server: str, tmp_path: Path) -> None:
    dest = tmp_path / "model.bin"
    seen: list[tuple[int, int | None]] = []

    path = download_file(
        f"{server}/model.bin",
        dest,
        sha256=PAYLOAD_SHA,
        progress=lambda done, total: seen.append((done, total)),
    )

    assert path == dest
    assert dest.read_bytes() == PAYLOAD
    assert not dest.with_name("model.bin.part").exists()
    assert seen and seen[-1] == (len(PAYLOAD), len(PAYLOAD))
    assert _Handler.ranges == [""]


def test_download_file_resumes_partial_download(server: str, tmp_path: Path) -> None:
    dest = tmp_path / "model.bin"
    dest.with_name("model.bin.part").write_bytes(PAYLOAD[:1000])

    download_file(f"{server}/model.bin", dest, sha256=PAYLOAD_SHA)

    assert _Handler.ranges == ["bytes=1000-"]
    assert dest.read_bytes() == PAYLOAD
    assert not dest.with_name("model.bin.part").exists()


def test_download_file_rejects_bad_hash(server: str, tmp_path: Path) -> None:
    dest = tmp_path / "model.bin"
    with pytest.raises(ModelInstallError, match="SHA-256"):
        download_file(f"{server}/model.bin", dest, sha256="0" * 64)
    assert not dest.exists()
    assert not dest.with_name("model.bin.part").exists()


def test_download_file_reports_http_errors(server: str, tmp_path: Path) -> None:
    with pytest.raises(ModelInstallError, match="HTTP 404"):
        download_file(f"{server}/missing", tmp_path / "x.bin")


def test_catalog_entries_are_consistent() -> None:
    ids = [spec.id for spec in CATALOG]
    assert len(ids) == len(set(ids))
    assert get_spec("docling") is not None
    assert get_spec("rapidocr") is not None
    assert get_spec("formula") is not None
    assert get_spec("does-not-exist") is None
    for spec in CATALOG:
        assert spec.license
        assert spec.approx_size_bytes > 0
        assert spec.tier in {"cpu", "gpu"}


def test_install_lifecycle(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LATEXSCANNER_MODELS_DIR", str(tmp_path / "models"))
    spec = ModelSpec(
        id="demo",
        display_name="Demo",
        tier="cpu",
        license="MIT",
        approx_size_bytes=5,
    )

    assert not is_installed(spec)
    target = install_path(spec)
    assert target == tmp_path / "models" / "demo"

    target.mkdir(parents=True)
    (target / "weights.bin").write_bytes(b"12345")
    assert is_installed(spec)
    assert installed_bytes(spec) == 5

    assert remove_bundle(spec) is True
    assert not is_installed(spec)
    assert remove_bundle(spec) is False


def test_bundled_model_cannot_be_removed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LATEXSCANNER_MODELS_DIR", str(tmp_path / "models"))
    spec = get_spec("rapidocr")
    assert spec is not None
    with pytest.raises(ModelInstallError, match="incluido"):
        remove_bundle(spec)


def test_import_archive_extracts_offline(tmp_path: Path) -> None:
    archive = tmp_path / "models.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("docling/model.bin", b"abc")
        bundle.writestr("docling/sub/conf.json", "{}")

    root = tmp_path / "models"
    assert import_archive(archive, dest_root=root) == root
    assert (root / "docling" / "model.bin").read_bytes() == b"abc"
    assert (root / "docling" / "sub" / "conf.json").read_text(encoding="utf-8") == "{}"


def test_import_archive_rejects_path_traversal(tmp_path: Path) -> None:
    archive = tmp_path / "evil.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("../escape.txt", b"nope")

    with pytest.raises(ModelInstallError, match="insegura"):
        import_archive(archive, dest_root=tmp_path / "models")
    assert not (tmp_path / "escape.txt").exists()


def test_manifest_detects_tampering(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LATEXSCANNER_MODELS_DIR", str(tmp_path / "models"))
    spec = ModelSpec(
        id="demo",
        display_name="Demo",
        tier="cpu",
        license="MIT",
        approx_size_bytes=3,
    )
    root = install_path(spec)
    root.mkdir(parents=True)
    (root / "weights.bin").write_bytes(b"abc")
    manifest = write_manifest(root, "demo")
    assert manifest.is_file()
    assert verify_bundle(spec) == []

    (root / "weights.bin").write_bytes(b"abd")
    problems = verify_bundle(spec)
    assert any("hash distinto" in problem for problem in problems)

    (root / "intruder.bin").write_bytes(b"x")
    assert any("no listado" in problem for problem in verify_bundle(spec))


def test_manifest_missing_or_corrupt(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LATEXSCANNER_MODELS_DIR", str(tmp_path / "models"))
    spec = ModelSpec(
        id="demo",
        display_name="Demo",
        tier="cpu",
        license="MIT",
        approx_size_bytes=3,
    )
    assert verify_bundle(spec) == ["'demo' no está instalado."]
    root = install_path(spec)
    root.mkdir(parents=True)
    (root / "weights.bin").write_bytes(b"abc")
    assert any("manifiesto" in problem for problem in verify_bundle(spec))
    (root / "manifest.json").write_text("{not json", encoding="utf-8")
    assert any("corrupto" in problem for problem in verify_bundle(spec))


def test_import_archive_rejects_non_zip(tmp_path: Path) -> None:
    with pytest.raises(ModelInstallError, match="Solo se admiten"):
        import_archive(tmp_path / "models.tar", dest_root=tmp_path / "models")


def test_formula_bundle_download_uses_manifest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import latexscanner.models.manager as manager

    monkeypatch.setenv("LATEXSCANNER_MODELS_DIR", str(tmp_path / "models"))
    spec = get_spec("formula")
    assert spec is not None
    payloads = {"weights.pth": b"weights", "image_resizer.pth": b"resizer"}
    hashes = {name: hashlib.sha256(data).hexdigest() for name, data in payloads.items()}
    monkeypatch.setattr(
        manager,
        "_FORMULA_ASSETS",
        tuple((name, f"https://example.invalid/{name}", hashes[name]) for name in payloads),
    )

    def fake_download(
        url: str,
        dest: Path,
        *,
        sha256: str | None = None,
        resume: bool = True,
        timeout: float = 60.0,
        progress: manager.ProgressCallback | None = None,
    ) -> Path:
        del url, sha256, resume, timeout, progress
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(payloads[dest.name])
        return dest

    monkeypatch.setattr(manager, "download_file", fake_download)
    target = manager.download_bundle(spec, progress=False)
    assert target == install_path(spec)
    assert (target / "manifest.json").is_file()
    assert verify_bundle(spec) == []
