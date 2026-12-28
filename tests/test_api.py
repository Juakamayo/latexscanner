from __future__ import annotations

import shutil
import threading
import time
import zipfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from latexscanner.api.app import create_app
from latexscanner.api.jobs import JobManager, JobStateError
from latexscanner.api.models import JobOptions
from latexscanner.ir.schema import Block, BlockType, Document, Page
from latexscanner.progress import RunContext

_TERMINAL = {"completed", "failed", "cancelled", "interrupted"}
TECTONIC = shutil.which("tectonic") or ""


def _wait(
    client: TestClient,
    job_id: str,
    statuses: set[str] | None = None,
    timeout: float = 20.0,
) -> dict[str, Any]:
    wanted = statuses or _TERMINAL
    deadline = time.monotonic() + timeout
    last: dict[str, Any] = {}
    while time.monotonic() < deadline:
        last = client.get(f"/api/jobs/{job_id}").json()
        if last.get("status") in wanted:
            return last
        time.sleep(0.02)
    raise AssertionError(f"Job {job_id} did not reach {wanted}: {last}")


def _upload(
    client: TestClient,
    path: Path,
    *,
    filename: str | None = None,
    verify: bool = False,
    mode: str = "hybrid",
    engine: str = "auto",
    dpi: int = 150,
) -> dict[str, Any]:
    with path.open("rb") as handle:
        response = client.post(
            "/api/jobs",
            files={"file": (filename or path.name, handle, "application/pdf")},
            data={
                "mode": mode,
                "engine": engine,
                "dpi": str(dpi),
                "verify": "true" if verify else "false",
            },
        )
    assert response.status_code == 201, response.text
    result: dict[str, Any] = response.json()
    return result


def test_health_and_capabilities(tmp_path: Path) -> None:
    with TestClient(create_app(jobs_root=tmp_path / "jobs")) as client:
        health = client.get("/api/health")
        assert health.status_code == 200
        assert health.json()["status"] == "ok"
        assert health.json()["offline_only"] is True

        caps = client.get("/api/capabilities")
        assert caps.status_code == 200
        data = caps.json()
        assert data["offline_only"] is True
        names = {engine["name"] for engine in data["engines"]}
        assert names == {"auto", "digital", "ocr", "docling"}
        assert data["modes"] == ["hybrid", "semantic", "faithful"]
        assert set(data["tectonic"]) == {"available", "version", "cache_ready", "cache_files"}
        digital = next(engine for engine in data["engines"] if engine["name"] == "digital")
        assert digital["available"] is True


def test_upload_convert_and_download(sample_pdf: Path, tmp_path: Path) -> None:
    with TestClient(create_app(jobs_root=tmp_path / "jobs")) as client:
        created = _upload(client, sample_pdf)
        job_id = str(created["id"])
        final = _wait(client, job_id)
        assert final["status"] == "completed", final
        assert final["engine"] == "digital"
        assert final["page_count"] == 2
        assert final["summary"]["page_count"] == 2
        assert final["progress"]["stage"] == "done"
        assert final["progress"]["current"] == 2
        assert final["checkpoint_pages"] == 0
        assert final["has_tex"] is True
        assert final["has_pdf"] is False
        assert final["can_resume"] is False

        tex = client.get(f"/api/jobs/{job_id}/tex")
        assert tex.status_code == 200
        assert tex.headers["content-type"].startswith("text/plain")
        assert "\\documentclass" in tex.text
        assert "Informe de Prueba" in tex.text

        downloaded = client.get(f"/api/jobs/{job_id}/tex?download=true")
        assert downloaded.status_code == 200
        assert "attachment" in downloaded.headers["content-disposition"]

        project = client.get(f"/api/jobs/{job_id}/project.zip")
        assert project.status_code == 200
        archive_path = tmp_path / "project.zip"
        archive_path.write_bytes(project.content)
        with zipfile.ZipFile(archive_path) as archive:
            assert "main.tex" in archive.namelist()
            assert "\\documentclass" in archive.read("main.tex").decode("utf-8")

        preview = client.get(f"/api/jobs/{job_id}/preview/original/1")
        assert preview.status_code == 200
        assert preview.headers["content-type"] == "image/png"
        assert preview.content.startswith(b"\x89PNG")
        assert client.get(f"/api/jobs/{job_id}/preview/original/2").status_code == 200
        assert client.get(f"/api/jobs/{job_id}/preview/original/3").status_code == 404
        assert client.get(f"/api/jobs/{job_id}/preview/original/0").status_code == 404
        assert client.get(f"/api/jobs/{job_id}/preview/compiled/1").status_code == 404
        assert client.get(f"/api/jobs/{job_id}/pdf").status_code == 404

        listed = client.get("/api/jobs").json()
        assert [item["id"] for item in listed] == [job_id]


def test_upload_rejects_unsupported_and_empty(tmp_path: Path) -> None:
    with TestClient(create_app(jobs_root=tmp_path / "jobs")) as client:
        bad = client.post(
            "/api/jobs",
            files={"file": ("malware.exe", b"not a document", "application/octet-stream")},
        )
        assert bad.status_code == 415
        empty = client.post(
            "/api/jobs",
            files={"file": ("empty.pdf", b"", "application/pdf")},
        )
        assert empty.status_code == 422
        invalid = client.post(
            "/api/jobs",
            files={"file": ("doc.pdf", b"%PDF-1.4", "application/pdf")},
            data={"mode": "unknown"},
        )
        assert invalid.status_code == 422


def test_create_from_path_and_resume_validation(sample_pdf: Path, tmp_path: Path) -> None:
    with TestClient(create_app(jobs_root=tmp_path / "jobs")) as client:
        missing = client.post(
            "/api/jobs/from-path",
            json={"path": str(tmp_path / "missing.pdf"), "options": {"verify": False}},
        )
        assert missing.status_code == 404

        created = client.post(
            "/api/jobs/from-path",
            json={"path": str(sample_pdf), "options": {"verify": False, "mode": "semantic"}},
        )
        assert created.status_code == 201, created.text
        job_id = str(created.json()["id"])
        assert created.json()["options"]["mode"] == "semantic"
        final = _wait(client, job_id)
        assert final["status"] == "completed"

        conflict = client.post(f"/api/jobs/{job_id}/resume")
        assert conflict.status_code == 409
        assert client.get("/api/jobs/does-not-exist").status_code == 404
        assert client.post("/api/jobs/does-not-exist/cancel").status_code == 404
        assert client.post("/api/jobs/does-not-exist/resume").status_code == 404


def test_delete_job_erases_document_and_results(sample_pdf: Path, tmp_path: Path) -> None:
    root = tmp_path / "jobs"
    with TestClient(create_app(jobs_root=root)) as client:
        kept = str(_upload(client, sample_pdf)["id"])
        job_id = str(_upload(client, sample_pdf)["id"])
        _wait(client, kept)
        _wait(client, job_id)
        client.app.state.jobs.wait(job_id, timeout=5)  # type: ignore[attr-defined]

        assert client.delete(f"/api/jobs/{job_id}").status_code == 204
        assert [path.name for path in root.iterdir()] == [kept]
        assert [job["id"] for job in client.get("/api/jobs").json()] == [kept]
        assert client.get(f"/api/jobs/{job_id}").status_code == 404
        assert client.delete(f"/api/jobs/{job_id}").status_code == 404


def test_delete_rejects_running_jobs(sample_pdf: Path, tmp_path: Path) -> None:
    release = threading.Event()

    def slow_extract(*args: Any, **kwargs: Any) -> Document:
        release.wait(10)
        return Document(pages=[Page(index=0, width=595, height=842)])

    manager = JobManager(tmp_path / "jobs", extract_fn=slow_extract)
    job = manager.create_job(sample_pdf, "a.pdf", JobOptions(verify=False))
    try:
        with pytest.raises(JobStateError):
            manager.delete_job(job.id)
        assert manager.input_path(job.id).is_file()
    finally:
        release.set()
        manager.wait(job.id, timeout=10)


def test_token_and_cors(tmp_path: Path) -> None:
    with TestClient(create_app(jobs_root=tmp_path / "jobs", api_token="secreto-local")) as client:
        assert client.get("/api/health").status_code == 401
        assert (
            client.get("/api/health", headers={"X-LaTeXScanner-Token": "incorrecto"}).status_code
            == 401
        )
        assert (
            client.get("/api/health", headers={"X-LaTeXScanner-Token": "secreto-local"}).status_code
            == 200
        )
        preflight = client.options(
            "/api/health",
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": "GET",
            },
        )
        assert preflight.status_code == 200
        assert preflight.headers.get("access-control-allow-origin") == "http://localhost:5173"
        evil = client.options(
            "/api/health",
            headers={
                "Origin": "https://evil.example",
                "Access-Control-Request-Method": "GET",
            },
        )
        assert evil.headers.get("access-control-allow-origin") is None


def _cancel_test_extract(
    path: Path,
    *,
    engine: str = "auto",
    dpi: int = 200,
    assets_dir: Path | None = None,
    context: RunContext | None = None,
) -> Document:
    del engine, dpi, assets_dir
    assert context is not None
    context.total_pages = 3
    if not context.completed_pages:
        context.report("extract", 0, 3, "Inicio")
        first = Page(
            index=0,
            width=200,
            height=200,
            blocks=[Block(id="b1", type=BlockType.PARAGRAPH, text="Página uno")],
        )
        context.page_done(first)
        first_page_ready.set()
        release_page.wait(timeout=10)
        context.check_cancelled()
        raise AssertionError("La cancelación debió detener la extracción")
    pages = list(context.completed_pages)
    for index in range(len(pages), 3):
        context.check_cancelled()
        page = Page(
            index=index,
            width=200,
            height=200,
            blocks=[
                Block(
                    id=f"b{index + 1}",
                    type=BlockType.PARAGRAPH,
                    text=f"Página {index + 1}",
                )
            ],
        )
        pages.append(page)
        context.page_done(page)
    return Document(pages=pages, source_path=str(path), engine="digital")


first_page_ready = threading.Event()
release_page = threading.Event()


def test_cancel_resume_progress_and_persistence(sample_pdf: Path, tmp_path: Path) -> None:
    first_page_ready.clear()
    release_page.clear()
    manager = JobManager(tmp_path / "jobs", extract_fn=_cancel_test_extract)
    client = TestClient(create_app(manager=manager))
    with client:
        created = _upload(client, sample_pdf)
        job_id = str(created["id"])
        assert first_page_ready.wait(timeout=10)

        cancel_response = client.post(f"/api/jobs/{job_id}/cancel")
        assert cancel_response.status_code == 200
        assert cancel_response.json()["status"] in {"running", "cancelled"}
        release_page.set()
        cancelled = _wait(client, job_id, {"cancelled"})
        assert cancelled["checkpoint_pages"] == 1
        assert cancelled["progress"]["current"] == 1
        assert cancelled["progress"]["total"] == 3
        assert cancelled["can_resume"] is True

        # A fresh manager reads the persisted checkpoint from disk.
        second_manager = JobManager(tmp_path / "jobs", extract_fn=_cancel_test_extract)
        stored = second_manager.get_info(job_id)
        assert stored.status == "cancelled"
        assert stored.checkpoint_pages == 1
        resumed = second_manager.resume_job(job_id)
        assert resumed.status == "queued"
        final = second_manager.wait(job_id, timeout=10)
        assert final.status == "completed", final
        assert final.page_count == 3
        assert final.summary is not None and final.summary.page_count == 3
        assert final.checkpoint_pages == 0
        assert final.can_resume is False

        tex = second_manager.tex_path(job_id).read_text(encoding="utf-8")
        assert "Página uno" in tex
        assert "Página 3" in tex

        # Resuming an already completed job is rejected.
        with pytest.raises(JobStateError):
            second_manager.resume_job(job_id)


def test_interrupted_job_is_marked_resumable(sample_pdf: Path, tmp_path: Path) -> None:
    root = tmp_path / "jobs"
    manager = JobManager(root)
    info = manager.create_job(sample_pdf, "sample.pdf", JobOptions(verify=False))
    manager.wait(info.id, timeout=10)
    meta_path = root / info.id / "job.json"
    payload = meta_path.read_text(encoding="utf-8")
    meta_path.write_text(
        payload.replace('"status": "completed"', '"status": "running"'),
        encoding="utf-8",
    )
    reloaded = JobManager(root)
    state = reloaded.get_info(info.id)
    assert state.status == "interrupted"
    assert state.can_resume is True
    assert "reanudar" in (state.error or "")


@pytest.mark.latex
@pytest.mark.skipif(not TECTONIC, reason="tectonic not installed")
def test_upload_verify_produces_compiled_pdf_offline(sample_pdf: Path, tmp_path: Path) -> None:
    from latexscanner.verify import warm_tex_cache

    warm_tex_cache(tectonic_path=TECTONIC, timeout=600)
    with TestClient(create_app(jobs_root=tmp_path / "jobs")) as client:
        created = _upload(client, sample_pdf, verify=True)
        job_id = str(created["id"])
        final = _wait(client, job_id, timeout=120)
        assert final["status"] == "completed", final
        assert final["has_tex"] is True
        assert final["has_pdf"] is True
        assert final["pdf_page_count"] is not None and final["pdf_page_count"] >= 1
        assert final["progress"]["stage"] == "done"

        pdf = client.get(f"/api/jobs/{job_id}/pdf")
        assert pdf.status_code == 200
        assert pdf.headers["content-type"] == "application/pdf"
        assert pdf.content.startswith(b"%PDF")

        preview = client.get(f"/api/jobs/{job_id}/preview/compiled/1")
        assert preview.status_code == 200
        assert preview.headers["content-type"] == "image/png"
        assert preview.content.startswith(b"\x89PNG")

        project = client.get(f"/api/jobs/{job_id}/project.zip")
        assert project.status_code == 200
        archive_path = tmp_path / "compiled.zip"
        archive_path.write_bytes(project.content)
        with zipfile.ZipFile(archive_path) as archive:
            assert "main.tex" in archive.namelist()
            assert "main.pdf" in archive.namelist()


def test_capabilities_does_not_touch_network(tmp_path: Path) -> None:
    # Sanity check that app creation is lazy and local-only.
    app = create_app(jobs_root=tmp_path / "jobs")
    assert app.state.jobs.root == tmp_path / "jobs"


def test_server_only_binds_loopback_and_valid_port() -> None:
    from latexscanner.api.server import run_server

    with pytest.raises(ValueError, match="loopback"):
        run_server(host="0.0.0.0")
    with pytest.raises(ValueError, match="loopback"):
        run_server(host="192.168.1.10")
    with pytest.raises(ValueError, match="puerto"):
        run_server(port=80)
    with pytest.raises(ValueError, match="puerto"):
        run_server(port=70000)


@pytest.fixture(autouse=True)
def _no_external_network(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    # The API tests must never perform outbound calls.
    import socket

    real_create_connection = socket.create_connection

    def guarded(address: tuple[str, int], *args: object, **kwargs: object) -> socket.socket:
        host = address[0]
        if host not in {"127.0.0.1", "localhost", "::1"}:
            raise AssertionError(f"Unexpected outbound connection to {host}")
        return real_create_connection(address, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(socket, "create_connection", guarded)
    yield
