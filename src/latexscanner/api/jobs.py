"""Persistent local conversion jobs with page progress, cancellation and resume."""

from __future__ import annotations

import contextlib
import json
import logging
import os
import re
import shutil
import tempfile
import threading
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

from latexscanner.api.models import (
    CompileInfo,
    DocumentSummary,
    DoubtInfo,
    JobInfo,
    JobOptions,
    JobState,
    JobStatus,
    LatexErrorInfo,
    ProgressInfo,
    TexEditorInfo,
    TexSource,
)
from latexscanner.config import jobs_dir
from latexscanner.errors import LaTeXScannerError, ProcessingCancelledError
from latexscanner.ingest import extract
from latexscanner.ir.schema import Document, Page
from latexscanner.latex.emitter import EmitResult, OutputMode, emit
from latexscanner.preprocess.render import SUPPORTED_SUFFIXES, pdf_page_count
from latexscanner.progress import ProgressEvent, RunContext
from latexscanner.review import relocate
from latexscanner.verify import CompileError, VerifyResult, compile_tex, verify_tex

logger = logging.getLogger(__name__)

_MAX_SOURCE_NAME = 180


class JobNotFoundError(LookupError):
    """The requested job id does not exist."""


class JobStateError(RuntimeError):
    """The requested transition is not valid for the current job state."""


class ExtractFn(Protocol):
    def __call__(
        self,
        path: Path,
        *,
        engine: str = "auto",
        dpi: int = 200,
        assets_dir: Path | None = None,
        context: RunContext | None = None,
    ) -> Document: ...


class EmitFn(Protocol):
    def __call__(
        self,
        document: Document,
        out_dir: Path,
        mode: OutputMode = OutputMode.HYBRID,
        *,
        assets_dir: Path | None = None,
    ) -> EmitResult: ...


class VerifyFn(Protocol):
    def __call__(
        self,
        tex_path: Path,
        *,
        offline: bool = False,
        max_rounds: int = 3,
        timeout: float = 300.0,
    ) -> VerifyResult: ...


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _safe_name(name: str) -> str:
    cleaned = Path(name.replace("\\", "/")).name.strip()
    cleaned = "".join(char for char in cleaned if char.isprintable())
    if not cleaned:
        cleaned = "documento"
    if len(cleaned) > _MAX_SOURCE_NAME:
        suffix = Path(cleaned).suffix
        stem = Path(cleaned).stem[: _MAX_SOURCE_NAME - len(suffix)]
        cleaned = stem + suffix
    return cleaned


def _atomic_write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(content, encoding="utf-8")
    os.replace(temp, path)


_NOT_CACHED = re.compile(r"(?:File [`'](?P<name>[^`']+)' not found|not (?:yet )?cached)")


def _error_info(error: CompileError) -> LatexErrorInfo:
    message = error.message
    if error.package or _NOT_CACHED.search(message):
        name = f"«{error.package}» " if error.package else ""
        message = (
            f"El paquete o archivo {name}no está incluido en la aplicación, "
            f"que compila sin conexión. ({error.message})"
        )
    return LatexErrorInfo(message=message, line=error.line, file=error.file, kind=error.kind.value)


class JobManager:
    """Owns job directories, worker threads and persisted metadata."""

    def __init__(
        self,
        root: Path | None = None,
        *,
        extract_fn: ExtractFn | None = None,
        emit_fn: EmitFn | None = None,
        verify_fn: VerifyFn | None = None,
    ) -> None:
        self.root = Path(root) if root is not None else jobs_dir()
        self.root.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._jobs: dict[str, JobState] = {}
        self._events: dict[str, threading.Event] = {}
        self._threads: dict[str, threading.Thread] = {}
        self._extract: ExtractFn = extract_fn or extract
        self._emit: EmitFn = emit_fn or emit
        self._verify: VerifyFn = verify_fn or verify_tex
        self._compile = compile_tex
        self._compiling: set[str] = set()
        self._load()

    # ------------------------------------------------------------------ storage
    def job_dir(self, job_id: str) -> Path:
        return self.root / job_id

    def input_path(self, job_id: str) -> Path:
        state = self.get(job_id)
        return self.job_dir(job_id) / state.source_file

    def output_dir(self, job_id: str) -> Path:
        return self.job_dir(job_id) / "output"

    def tex_path(self, job_id: str) -> Path:
        return self.output_dir(job_id) / "main.tex"

    def pdf_path(self, job_id: str) -> Path:
        return self.output_dir(job_id) / "main.pdf"

    def _doubts_path(self, job_id: str) -> Path:
        return self.job_dir(job_id) / "review.json"

    def _original_path(self, job_id: str) -> Path:
        return self.job_dir(job_id) / "original.json"

    def _checkpoint_dir(self, job_id: str) -> Path:
        return self.job_dir(job_id) / "checkpoint"

    def _pages_path(self, job_id: str) -> Path:
        return self._checkpoint_dir(job_id) / "pages.jsonl"

    def _state_path(self, job_id: str) -> Path:
        return self._checkpoint_dir(job_id) / "state.json"

    def _persist(self, state: JobState) -> None:
        path = self.job_dir(state.id) / "job.json"
        _atomic_write_text(path, state.model_dump_json(indent=2))

    def _load(self) -> None:
        for child in sorted(self.root.iterdir()):
            if not child.is_dir():
                continue
            meta = child / "job.json"
            if not meta.is_file():
                continue
            try:
                state = JobState.model_validate_json(meta.read_text(encoding="utf-8"))
            except Exception:
                logger.warning("Ignoring unreadable job metadata: %s", meta)
                continue
            if state.id != child.name:
                continue
            changed = False
            if state.status in {JobStatus.QUEUED, JobStatus.RUNNING}:
                state.status = JobStatus.INTERRUPTED
                state.stage = "interrupted"
                state.error = "La aplicación se cerró durante el trabajo; puedes reanudarlo."
                state.progress.message = "Trabajo interrumpido"
                state.can_resume = (child / state.source_file).is_file()
                changed = True
                self._cleanup_verify_outputs(state.id, state)
            state.checkpoint_pages = self._count_checkpoint_pages(state.id)
            if changed:
                self._persist(state)
            self._events[state.id] = threading.Event()
            self._jobs[state.id] = state

    def _count_checkpoint_pages(self, job_id: str) -> int:
        pages_path = self._pages_path(job_id)
        if not pages_path.is_file():
            return 0
        count = 0
        try:
            with pages_path.open("r", encoding="utf-8") as handle:
                for line in handle:
                    if line.strip():
                        count += 1
        except OSError:
            return 0
        return count

    def _load_checkpoint(self, job_id: str) -> tuple[list[Page], dict[str, Any]]:
        pages: list[Page] = []
        pages_path = self._pages_path(job_id)
        if pages_path.is_file():
            try:
                with pages_path.open("r", encoding="utf-8") as handle:
                    for raw_line in handle:
                        line = raw_line.strip()
                        if not line:
                            continue
                        try:
                            page = Page.model_validate_json(line)
                        except Exception:
                            break
                        if page.index != len(pages):
                            break
                        pages.append(page)
            except OSError:
                pages = []
        state: dict[str, Any] = {}
        state_path = self._state_path(job_id)
        if state_path.is_file():
            try:
                loaded = json.loads(state_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                loaded = {}
            if isinstance(loaded, dict):
                state = loaded
        return pages, state

    def _save_checkpoint_page(self, job_id: str, page: Page, context_state: dict[str, Any]) -> None:
        checkpoint = self._checkpoint_dir(job_id)
        checkpoint.mkdir(parents=True, exist_ok=True)
        with self._pages_path(job_id).open("a", encoding="utf-8") as handle:
            handle.write(page.model_dump_json() + "\n")
            handle.flush()
        _atomic_write_text(
            self._state_path(job_id),
            json.dumps(context_state, ensure_ascii=False),
        )
        count = self._count_checkpoint_pages(job_id)

        def mutate(state: JobState) -> None:
            state.checkpoint_pages = count

        self._update(job_id, mutate)

    def _save_checkpoint_state(self, job_id: str, context_state: dict[str, Any]) -> None:
        if not self._checkpoint_dir(job_id).is_dir():
            return
        _atomic_write_text(
            self._state_path(job_id),
            json.dumps(context_state, ensure_ascii=False),
        )

    def _cleanup_checkpoint(self, job_id: str) -> None:
        checkpoint = self._checkpoint_dir(job_id)
        if checkpoint.is_dir():
            shutil.rmtree(checkpoint, ignore_errors=True)

    def _cleanup_verify_outputs(self, job_id: str, state: JobState) -> None:
        pdf = self.pdf_path(job_id)
        if pdf.is_file() and state.status in {JobStatus.CANCELLED, JobStatus.INTERRUPTED}:
            with contextlib.suppress(OSError):
                pdf.unlink()
        state.has_pdf = pdf.is_file()
        state.pdf_page_count = None
        if state.has_pdf:
            try:
                state.pdf_page_count = pdf_page_count(pdf)
            except Exception:
                state.has_pdf = False
        state.has_tex = self.tex_path(job_id).is_file()

    # ----------------------------------------------------------------- helpers
    def _update(self, job_id: str, mutate: Callable[[JobState], None]) -> JobState | None:
        with self._lock:
            state = self._jobs.get(job_id)
            if state is None:
                return None
            mutate(state)
            state.updated_at = _now()
            self._persist(state)
            return state.model_copy(deep=True)

    def _copy_state(self, state: JobState) -> JobState:
        return state.model_copy(deep=True)

    def get(self, job_id: str) -> JobState:
        with self._lock:
            state = self._jobs.get(job_id)
            if state is None:
                raise JobNotFoundError(job_id)
            return self._copy_state(state)

    def get_info(self, job_id: str) -> JobInfo:
        return JobInfo.model_validate(self.get(job_id).model_dump())

    def list_jobs(self) -> list[JobInfo]:
        with self._lock:
            states = [state.model_copy(deep=True) for state in self._jobs.values()]
        states.sort(key=lambda state: state.created_at, reverse=True)
        return [JobInfo.model_validate(state.model_dump()) for state in states]

    def _event(self, job_id: str) -> threading.Event:
        with self._lock:
            return self._events.setdefault(job_id, threading.Event())

    def _is_cancelled(self, job_id: str) -> bool:
        return self._event(job_id).is_set()

    def _check_cancelled(self, job_id: str) -> None:
        if self._is_cancelled(job_id):
            raise ProcessingCancelledError("Operación cancelada por el usuario.")

    # ------------------------------------------------------------ public API
    def create_job(self, source: Path, source_name: str, options: JobOptions) -> JobInfo:
        display_name = _safe_name(source_name or source.name)
        suffix = Path(display_name).suffix.lower()
        if suffix not in SUPPORTED_SUFFIXES:
            supported = ", ".join(sorted(SUPPORTED_SUFFIXES))
            raise ValueError(
                f"Formato no soportado: '{suffix or display_name}'. Soportados: {supported}."
            )
        if not source.is_file():
            raise FileNotFoundError(str(source))

        job_id = uuid.uuid4().hex
        directory = self.job_dir(job_id)
        input_dir = directory / "input"
        input_dir.mkdir(parents=True, exist_ok=False)
        destination = input_dir / display_name
        shutil.copy2(source, destination)
        now = _now()
        state = JobState(
            id=job_id,
            source_name=display_name,
            source_file=f"input/{display_name}",
            status=JobStatus.QUEUED,
            stage="queued",
            progress=ProgressInfo(stage="queued", message="En cola…"),
            options=options,
            created_at=now,
            updated_at=now,
            can_resume=True,
        )
        with self._lock:
            self._jobs[job_id] = state
            self._events[job_id] = threading.Event()
            self._persist(state)
            info = JobInfo.model_validate(state.model_dump())
        self._start_worker(job_id)
        return info

    def _start_worker(self, job_id: str) -> None:
        thread = threading.Thread(
            target=self._run_job,
            args=(job_id,),
            name=f"latexscanner-job-{job_id[:8]}",
            daemon=True,
        )
        with self._lock:
            self._threads[job_id] = thread
        thread.start()

    def wait(self, job_id: str, timeout: float | None = None) -> JobInfo:
        """Wait until the worker thread finishes (mainly useful in tests)."""

        with self._lock:
            thread = self._threads.get(job_id)
        if thread is not None:
            thread.join(timeout=timeout)
        return self.get_info(job_id)

    def cancel_job(self, job_id: str) -> JobInfo:
        with self._lock:
            state = self._jobs.get(job_id)
            if state is None:
                raise JobNotFoundError(job_id)
            if state.status in {JobStatus.QUEUED, JobStatus.RUNNING}:
                self._event(job_id).set()
                state.progress.message = "Cancelando…"
                state.updated_at = _now()
                self._persist(state)
            return JobInfo.model_validate(state.model_dump())

    def resume_job(self, job_id: str) -> JobInfo:
        with self._lock:
            state = self._jobs.get(job_id)
            if state is None:
                raise JobNotFoundError(job_id)
            old_thread = self._threads.get(job_id)
            if old_thread is not None and old_thread.is_alive():
                if state.status in {JobStatus.QUEUED, JobStatus.RUNNING}:
                    raise JobStateError("El trabajo sigue en ejecución.")
                # The worker already published a terminal state; wait for it to exit.
                pass
            else:
                old_thread = None
        if old_thread is not None:
            old_thread.join(timeout=5.0)
            if old_thread.is_alive():
                raise JobStateError("El trabajo aún se está deteniendo; inténtalo de nuevo.")

        with self._lock:
            state = self._jobs.get(job_id)
            if state is None:
                raise JobNotFoundError(job_id)
            if state.status not in {
                JobStatus.CANCELLED,
                JobStatus.INTERRUPTED,
                JobStatus.FAILED,
            }:
                raise JobStateError("Solo se pueden reanudar trabajos cancelados o interrumpidos.")
            if state.edited:
                raise JobStateError(
                    "Has editado el LaTeX. Recupera el original antes de repetir la conversión."
                )
            source = self.job_dir(job_id) / state.source_file
            if not source.is_file():
                raise JobStateError("El archivo de entrada del trabajo ya no existe.")
            state.status = JobStatus.QUEUED
            state.stage = "queued"
            state.error = None
            state.latex_errors = []
            state.warnings = []
            state.fixes = []
            state.can_resume = True
            state.progress = ProgressInfo(stage="queued", message="Reanudando…")
            state.updated_at = _now()
            self._events[job_id] = threading.Event()
            self._persist(state)
            info = JobInfo.model_validate(state.model_dump())
        self._start_worker(job_id)
        return info

    def delete_job(self, job_id: str) -> None:
        """Erase a finished job: the copied document, its results and its history."""

        with self._lock:
            state = self._jobs.get(job_id)
            if state is None:
                raise JobNotFoundError(job_id)
            thread = self._threads.get(job_id)
            if job_id in self._compiling:
                raise JobStateError("Espera a que termine la compilación para eliminarlo.")
            if state.status in {JobStatus.QUEUED, JobStatus.RUNNING} or (
                thread is not None and thread.is_alive()
            ):
                raise JobStateError("Cancela el trabajo y espera a que se detenga para eliminarlo.")
            try:
                shutil.rmtree(self.job_dir(job_id))
            except FileNotFoundError:
                pass
            except OSError as exc:
                raise JobStateError(
                    "No se pudieron borrar todos los archivos; inténtalo de nuevo."
                ) from exc
            del self._jobs[job_id]
            self._events.pop(job_id, None)
            self._threads.pop(job_id, None)

    # -------------------------------------------------------------- editor
    def _editable(self, job_id: str) -> JobState:
        state = self.get(job_id)
        if state.status in {JobStatus.QUEUED, JobStatus.RUNNING}:
            raise JobStateError("Espera a que termine la conversión para editar el LaTeX.")
        if not self.tex_path(job_id).is_file():
            raise JobStateError("Este trabajo aún no tiene LaTeX.")
        return state

    def _read_source(self, job_id: str) -> TexSource:
        tex = self.tex_path(job_id).read_text(encoding="utf-8")
        try:
            saved = TexSource.model_validate_json(
                self._doubts_path(job_id).read_text(encoding="utf-8")
            )
        except (OSError, ValueError):
            return TexSource(tex=tex)
        # The positions only make sense for the text they were taken from.
        return TexSource(tex=tex, doubts=saved.doubts if saved.tex == tex else [])

    def _write_source(self, job_id: str, source: TexSource) -> None:
        _atomic_write_text(self.tex_path(job_id), source.tex)
        _atomic_write_text(self._doubts_path(job_id), source.model_dump_json())

    def get_source(self, job_id: str) -> TexEditorInfo:
        with self._lock:
            state = self._editable(job_id)
            return TexEditorInfo(edited=state.edited, **self._read_source(job_id).model_dump())

    def save_source(self, job_id: str, source: TexSource) -> JobInfo:
        """Keep the changes of the user, and once the LaTeX as it was generated."""

        with self._lock:
            state = self._editable(job_id)
            current = self._read_source(job_id)
            # Text areas and Windows use other line endings.
            source.tex = source.tex.replace("\r\n", "\n")
            if source == current:
                return self.get_info(job_id)
            if not state.edited:
                _atomic_write_text(self._original_path(job_id), current.model_dump_json())
            self._write_source(job_id, source)
            self._update(job_id, lambda item: setattr(item, "edited", True))
            return self.get_info(job_id)

    def restore_source(self, job_id: str) -> TexEditorInfo:
        """Go back to the LaTeX that the conversion produced."""

        with self._lock:
            state = self._editable(job_id)
            if state.edited:
                original = self._original_path(job_id)
                self._write_source(
                    job_id, TexSource.model_validate_json(original.read_text(encoding="utf-8"))
                )
                self._update(job_id, lambda item: setattr(item, "edited", False))
                original.unlink()
            return self.get_source(job_id)

    def compile_source(self, job_id: str) -> CompileInfo:
        """Compile the saved LaTeX offline; the last good PDF survives an error."""

        self._editable(job_id)
        with self._lock:
            if job_id in self._compiling:
                raise JobStateError("Ya se está compilando este documento.")
            self._compiling.add(job_id)
        try:
            with tempfile.TemporaryDirectory(
                prefix=".build-", dir=self.job_dir(job_id), ignore_cleanup_errors=True
            ) as build:
                result = self._compile(
                    self.tex_path(job_id),
                    offline=True,
                    untrusted=True,
                    output_dir=Path(build),
                    timeout=120.0,
                )
                if result.ok and result.pdf_path is not None:
                    os.replace(result.pdf_path, self.pdf_path(job_id))
                    pages = pdf_page_count(self.pdf_path(job_id))
        finally:
            with self._lock:
                self._compiling.discard(job_id)

        ok = result.ok and result.pdf_path is not None
        errors = [_error_info(error) for error in result.errors]
        if not ok and not errors:
            errors = [LatexErrorInfo(message="El documento no produjo ningún PDF.")]

        def mutate(state: JobState) -> None:
            state.latex_errors = errors
            if ok:
                state.has_pdf = True
                state.pdf_page_count = pages
                if state.status is JobStatus.FAILED:
                    state.status = JobStatus.COMPLETED
                    state.stage = "done"
                    state.error = None
                    state.can_resume = False

        self._update(job_id, mutate)
        return CompileInfo(
            ok=ok, errors=errors, duration_s=result.duration_s, job=self.get_info(job_id)
        )

    # -------------------------------------------------------------- worker
    def _run_job(self, job_id: str) -> None:
        context: RunContext | None = None
        try:
            self._update(
                job_id,
                lambda state: self._begin_running(state),
            )
            state = self.get(job_id)
            input_path = self.job_dir(job_id) / state.source_file
            output = self.output_dir(job_id)
            assets = output / "assets"
            output.mkdir(parents=True, exist_ok=True)
            assets.mkdir(parents=True, exist_ok=True)
            self._check_cancelled(job_id)

            completed_pages, saved_state = self._load_checkpoint(job_id)
            ctx_box: list[RunContext] = []

            def on_page(page: Page) -> None:
                self._save_checkpoint_page(job_id, page, ctx_box[0].state)

            def on_progress(event: ProgressEvent) -> None:
                self._handle_progress(job_id, event)

            context = RunContext(
                total_pages=len(completed_pages),
                progress=on_progress,
                should_cancel=lambda: self._is_cancelled(job_id),
                on_page=on_page,
                completed_pages=completed_pages,
                state=saved_state,
            )
            ctx_box.append(context)
            if completed_pages:
                self._update(
                    job_id,
                    lambda current: self._set_progress(
                        current,
                        stage="extract",
                        current=len(completed_pages),
                        total=max(current.page_count or 0, len(completed_pages)),
                        message=f"Reanudando desde la página {len(completed_pages) + 1}…",
                    ),
                )

            document = self._extract(
                input_path,
                engine=state.options.engine,
                dpi=state.options.dpi,
                assets_dir=assets,
                context=context,
            )
            self._check_cancelled(job_id)
            summary = self._summarize(document)
            page_total = len(document.pages)
            self._update(
                job_id,
                lambda current: self._set_extracted(current, document, summary),
            )

            self._check_cancelled(job_id)
            pdf_path = self.pdf_path(job_id)
            if pdf_path.is_file():
                pdf_path.unlink()
            mode = OutputMode(state.options.mode)
            emit_result = self._emit(document, output, mode, assets_dir=assets)
            emitted = emit_result.tex_path.read_text(encoding="utf-8")
            self._save_doubts(job_id, emitted, emit_result)
            self._check_cancelled(job_id)
            self._update(
                job_id,
                lambda current: self._set_emit_result(current, emit_result, page_total),
            )

            if state.options.verify:
                self._update(
                    job_id,
                    lambda current: self._set_progress(
                        current,
                        stage="verify",
                        current=page_total,
                        total=page_total,
                        message="Compilando con Tectonic (sin red)…",
                    ),
                )
                try:
                    verification = self._verify(emit_result.tex_path, offline=True)
                except ProcessingCancelledError:
                    raise
                except LaTeXScannerError:
                    raise
                self._check_cancelled(job_id)
                self._save_doubts(job_id, emitted, emit_result)
                self._apply_verification(job_id, verification, page_total)
                if verification.ok:
                    self._complete_job(job_id, emit_result, verification)
                else:
                    self._fail_verification(job_id)
            else:
                self._complete_job(job_id, emit_result, None)
        except ProcessingCancelledError:
            if context is not None:
                self._save_checkpoint_state(job_id, context.state)
            self._update(
                job_id,
                lambda state: self._mark_cancelled(state, self._has_input(job_id, state)),
            )
        except LaTeXScannerError as exc:
            if context is not None:
                self._save_checkpoint_state(job_id, context.state)
            logger.info("Job %s failed: %s", job_id, exc)
            message = str(exc)
            self._update(
                job_id,
                lambda state: self._mark_failed(
                    state,
                    message,
                    self._has_input(job_id, state),
                ),
            )
        except Exception as exc:  # pragma: no cover - defensive worker boundary
            logger.exception("Unexpected error in job %s", job_id)
            if context is not None:
                self._save_checkpoint_state(job_id, context.state)
            unexpected = f"Error inesperado: {exc}"
            self._update(
                job_id,
                lambda state: self._mark_failed(
                    state,
                    unexpected,
                    self._has_input(job_id, state),
                ),
            )
        finally:
            with self._lock:
                current_thread = self._threads.get(job_id)
                if current_thread is threading.current_thread():
                    self._threads.pop(job_id, None)

    def _save_doubts(self, job_id: str, emitted: str, result: EmitResult) -> None:
        """Store what to check, following the changes of the automatic corrections."""

        tex = result.tex_path.read_text(encoding="utf-8")
        doubts = [
            DoubtInfo.model_validate(doubt.as_dict())
            for doubt in relocate(emitted, tex, result.doubts)
        ]
        _atomic_write_text(
            self._doubts_path(job_id), TexSource(tex=tex, doubts=doubts).model_dump_json()
        )

    def _has_input(self, job_id: str, state: JobState) -> bool:
        return (self.job_dir(job_id) / state.source_file).is_file()

    def _begin_running(self, state: JobState) -> None:
        state.status = JobStatus.RUNNING
        state.stage = "classify"
        state.error = None
        state.can_resume = False
        state.progress = ProgressInfo(
            stage="classify",
            current=state.progress.current,
            total=state.progress.total,
            message="Preparando documento…",
        )

    def _handle_progress(self, job_id: str, event: ProgressEvent) -> None:
        def mutate(state: JobState) -> None:
            total = event.total if event.total > 0 else state.progress.total
            state.stage = event.stage
            state.progress = ProgressInfo(
                stage=event.stage,
                current=event.current,
                total=total,
                message=event.message,
            )
            if event.total > 0:
                state.page_count = max(state.page_count or 0, event.total)
            state.checkpoint_pages = self._count_checkpoint_pages(job_id)

        self._update(job_id, mutate)

    def _set_progress(
        self,
        state: JobState,
        *,
        stage: str,
        current: int,
        total: int,
        message: str,
    ) -> None:
        state.stage = stage
        state.progress = ProgressInfo(
            stage=stage,
            current=current,
            total=total,
            message=message,
        )

    def _summarize(self, document: Document) -> DocumentSummary:
        return DocumentSummary(
            title=document.metadata.title,
            language=document.metadata.language,
            doc_type=document.doc_type.value,
            engine=document.engine,
            page_count=document.page_count,
            block_count=document.block_count,
            char_count=document.char_count,
            is_digital=document.is_digital,
        )

    def _set_extracted(
        self,
        state: JobState,
        document: Document,
        summary: DocumentSummary,
    ) -> None:
        state.engine = document.engine
        state.page_count = document.page_count
        state.summary = summary
        state.checkpoint_pages = self._count_checkpoint_pages(state.id)
        state.progress = ProgressInfo(
            stage="emit",
            current=document.page_count,
            total=document.page_count,
            message="Generando LaTeX…",
        )
        state.stage = "emit"

    def _set_emit_result(
        self,
        state: JobState,
        result: EmitResult,
        page_total: int,
    ) -> None:
        state.warnings = list(result.warnings)
        state.has_tex = result.tex_path.is_file()
        state.progress = ProgressInfo(
            stage="emit",
            current=page_total,
            total=page_total,
            message="LaTeX generado",
        )

    def _apply_verification(
        self,
        job_id: str,
        verification: VerifyResult,
        page_total: int,
    ) -> None:
        errors = [_error_info(error) for error in verification.errors]

        def mutate(state: JobState) -> None:
            state.fixes = list(verification.fixes)
            state.latex_errors = errors
            state.has_tex = verification.tex_path.is_file()
            state.progress = ProgressInfo(
                stage="verify",
                current=page_total,
                total=page_total,
                message="Verificación completada"
                if verification.ok
                else "LaTeX no compila tras el autofix",
            )

        self._update(job_id, mutate)

    def _complete_job(
        self,
        job_id: str,
        emit_result: EmitResult,
        verification: VerifyResult | None,
    ) -> None:
        pdf = self.pdf_path(job_id)
        pdf_pages: int | None = None
        if pdf.is_file():
            try:
                pdf_pages = pdf_page_count(pdf)
            except Exception:
                pdf_pages = None
        self._cleanup_checkpoint(job_id)

        def mutate(state: JobState) -> None:
            state.status = JobStatus.COMPLETED
            state.stage = "done"
            state.error = None
            state.fixes = list(verification.fixes) if verification is not None else []
            state.latex_errors = []
            state.warnings = list(emit_result.warnings)
            state.has_tex = emit_result.tex_path.is_file()
            state.has_pdf = pdf.is_file()
            state.pdf_page_count = pdf_pages
            state.checkpoint_pages = 0
            state.can_resume = False
            state.progress = ProgressInfo(
                stage="done",
                current=state.page_count or 0,
                total=state.page_count or 0,
                message="Conversión completada",
            )

        self._update(job_id, mutate)

    def _fail_verification(self, job_id: str) -> None:
        def mutate(state: JobState) -> None:
            state.status = JobStatus.FAILED
            state.stage = "verify"
            state.error = "LaTeX no compila tras el autofix."
            state.has_pdf = False
            state.pdf_page_count = None
            state.can_resume = self._has_input(job_id, state)
            state.progress = ProgressInfo(
                stage="verify",
                current=state.progress.current,
                total=state.progress.total,
                message="LaTeX no compila tras el autofix",
            )

        self._update(job_id, mutate)

    def _mark_cancelled(self, state: JobState, has_input: bool) -> None:
        state.status = JobStatus.CANCELLED
        state.error = None
        state.can_resume = has_input
        state.progress = ProgressInfo(
            stage=state.stage,
            current=state.progress.current,
            total=state.progress.total,
            message="Cancelado; puedes reanudar la conversión.",
        )

    def _mark_failed(self, state: JobState, message: str, has_input: bool) -> None:
        state.status = JobStatus.FAILED
        state.error = message
        state.can_resume = has_input
        state.progress = ProgressInfo(
            stage=state.stage,
            current=state.progress.current,
            total=state.progress.total,
            message="El trabajo falló",
        )


__all__ = [
    "EmitFn",
    "ExtractFn",
    "JobManager",
    "JobNotFoundError",
    "JobStateError",
    "VerifyFn",
]
