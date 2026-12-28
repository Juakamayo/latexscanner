"""The LaTeX of a job can be edited, compiled offline and restored."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from latexscanner.api.app import create_app
from latexscanner.api.jobs import JobManager
from latexscanner.api.models import JobOptions, JobStatus
from latexscanner.verify import CompileError, CompileResult


class Editor:
    def __init__(self, root: Path, source: Path) -> None:
        self.manager = JobManager(root / "jobs")
        self.client = TestClient(create_app(manager=self.manager))
        job = self.manager.create_job(source, source.name, JobOptions(verify=False))
        self.id = job.id
        assert self.manager.wait(job.id, timeout=60).status is JobStatus.COMPLETED

    def get(self) -> dict[str, Any]:
        response = self.client.get(f"/api/jobs/{self.id}/source")
        assert response.status_code == 200, response.text
        data: dict[str, Any] = response.json()
        return data

    def post(self, action: str, body: Any = None, status: int = 200) -> dict[str, Any]:
        response = self.client.post(f"/api/jobs/{self.id}/{action}", json=body)
        assert response.status_code == status, response.text
        data: dict[str, Any] = response.json()
        return data


@pytest.fixture
def editor(tmp_path: Path, sample_pdf: Path) -> Editor:
    return Editor(tmp_path, sample_pdf)


DOUBT = {"start": 0, "end": 5, "level": "check", "reason": "Prueba", "text": "nuevo"}


def test_changes_are_kept_and_can_be_undone(editor: Editor) -> None:
    original = editor.get()
    assert original["edited"] is False
    # Digital documents are copied, not read: there is nothing to doubt.
    assert original["doubts"] == []

    assert editor.post("source", {"tex": original["tex"], "doubts": []})["edited"] is False
    assert editor.post("source", {"tex": "nuevo\r\ntexto", "doubts": [DOUBT]})["edited"] is True
    saved = editor.get()
    assert saved["tex"] == "nuevo\ntexto"
    assert saved["doubts"][0]["reason"] == "Prueba"
    assert editor.client.get(f"/api/jobs/{editor.id}/tex").text == "nuevo\ntexto"

    # A second change does not replace the original.
    editor.post("source", {"tex": "otro", "doubts": []})
    assert JobManager(editor.manager.root).get(editor.id).edited is True
    assert editor.post("source/restore")["tex"] == original["tex"]
    assert editor.get() == original


def test_an_error_keeps_the_last_pdf(
    editor: Editor, sample_pdf: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    results = [
        CompileResult(ok=True, returncode=0),
        CompileResult(
            ok=False,
            returncode=1,
            errors=[CompileError("File `raro.sty' not found", line=3, package="raro")],
        ),
    ]

    def compile_fake(tex: Path, *, output_dir: Path, **options: Any) -> CompileResult:
        assert options["offline"] is True
        assert options["untrusted"] is True
        result = results.pop(0)
        if result.ok:
            result.pdf_path = output_dir / "main.pdf"
            shutil.copy(sample_pdf, result.pdf_path)
        return result

    monkeypatch.setattr(editor.manager, "_compile", compile_fake)
    good = editor.post("compile")
    assert good["ok"] is True
    assert good["job"]["pdf_page_count"] == 2

    bad = editor.post("compile")
    assert bad["ok"] is False
    assert bad["errors"][0]["line"] == 3
    assert "«raro» no está incluido" in bad["errors"][0]["message"]
    assert bad["job"]["has_pdf"] is True
    assert bad["job"]["status"] == "completed"
    assert editor.client.get(f"/api/jobs/{editor.id}/pdf").status_code == 200
    assert not list(editor.manager.job_dir(editor.id).glob(".build-*"))


def test_repeating_the_conversion_does_not_destroy_changes(editor: Editor) -> None:
    editor.post("source", {"tex": "mío", "doubts": []})
    editor.manager._update(editor.id, lambda job: setattr(job, "status", JobStatus.FAILED))
    assert "Has editado" in editor.post("resume", status=409)["detail"]
    assert editor.get()["tex"] == "mío"


def test_unknown_or_running_jobs_cannot_be_edited(editor: Editor) -> None:
    assert editor.client.get("/api/jobs/nada/source").status_code == 404
    editor.manager._update(editor.id, lambda job: setattr(job, "status", JobStatus.RUNNING))
    editor.post("source", {"tex": "x", "doubts": []}, status=409)
    editor.post("compile", status=409)
