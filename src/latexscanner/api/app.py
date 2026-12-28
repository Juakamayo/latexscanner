"""FastAPI application powering the local LaTeXScanner desktop app.

The server binds to loopback only, never performs network requests at runtime
(verification is forced offline) and keeps every job under ``jobs_dir()``.
"""

from __future__ import annotations

import os
import secrets
import tempfile
import uuid
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import FastAPI, File, Form, HTTPException, Query, Request, UploadFile, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from pydantic import ValidationError
from starlette.background import BackgroundTask
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import Response

from latexscanner import __version__
from latexscanner.api.jobs import JobManager, JobNotFoundError, JobStateError
from latexscanner.api.models import (
    CapabilitiesInfo,
    CompileInfo,
    CreateJobFromPath,
    EngineCapability,
    HealthInfo,
    JobInfo,
    JobOptions,
    TectonicCapability,
    TexEditorInfo,
    TexSource,
)
from latexscanner.config import jobs_dir
from latexscanner.engines.digital import DigitalPdfEngine
from latexscanner.engines.docling_engine import DoclingEngine, docling_models_ready
from latexscanner.engines.formula import formula_models_ready
from latexscanner.engines.ocr import OcrEngine
from latexscanner.errors import LaTeXScannerError
from latexscanner.preprocess.render import (
    SUPPORTED_SUFFIXES,
    load_image,
    pdf_page_count,
    render_pdf_page,
)
from latexscanner.verify import tex_cache_status

_ALLOWED_ORIGIN_REGEX = (
    r"^(https?://(localhost|127\.0\.0\.1)(:\d+)?|https?://tauri\.localhost|tauri://localhost)$"
)
_MAX_UPLOAD_BYTES = 512 * 1024 * 1024
_MAX_PREVIEW_SIDE = 1600


class _TokenMiddleware(BaseHTTPMiddleware):
    def __init__(self, app: Any, token: str) -> None:
        super().__init__(app)
        self.token = token

    async def dispatch(self, request: Request, call_next: Any) -> Response:
        if (
            request.method != "OPTIONS"
            and request.url.path.startswith("/api/")
            and not secrets.compare_digest(
                request.headers.get("X-LaTeXScanner-Token", ""),
                self.token,
            )
        ):
            return JSONResponse(
                {"detail": "Token local inválido o ausente."},
                status_code=status.HTTP_401_UNAUTHORIZED,
            )
        response: Response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        return response


def _validate_source_name(name: str) -> str:
    cleaned = Path(name.replace("\\", "/")).name.strip() or "documento"
    suffix = Path(cleaned).suffix.lower()
    if suffix not in SUPPORTED_SUFFIXES:
        supported = ", ".join(sorted(SUPPORTED_SUFFIXES))
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=f"Formato no soportado: '{suffix or cleaned}'. Soportados: {supported}.",
        )
    return cleaned


def _parse_options(data: dict[str, Any]) -> JobOptions:
    try:
        return JobOptions.model_validate(data)
    except ValidationError as exc:
        messages = "; ".join(error["msg"] for error in exc.errors())
        raise HTTPException(
            status_code=422,
            detail=f"Opciones no válidas: {messages}",
        ) from None


def _job_or_404(manager: JobManager, job_id: str) -> JobInfo:
    try:
        return manager.get_info(job_id)
    except JobNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Trabajo no encontrado.",
        ) from None


@contextmanager
def _conflicts() -> Iterator[None]:
    """Report as a conflict what the state of the job does not allow."""

    try:
        yield
    except (JobStateError, LaTeXScannerError) as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from None


def create_app(
    *,
    jobs_root: Path | None = None,
    api_token: str | None = None,
    manager: JobManager | None = None,
) -> FastAPI:
    """Create the local API application.

    ``jobs_root``, ``manager`` and ``api_token`` are injectable for tests. When
    no token is passed, ``LATEXSCANNER_API_TOKEN`` is honoured if set.
    """

    token = api_token if api_token is not None else os.environ.get("LATEXSCANNER_API_TOKEN")
    token = token or None
    if manager is None:
        manager = JobManager(jobs_root if jobs_root is not None else jobs_dir())

    app = FastAPI(
        title="LaTeXScanner local API",
        version=__version__,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.jobs = manager
    app.state.api_token = token

    @app.middleware("http")
    async def security_headers(request: Request, call_next: Any) -> Response:
        response: Response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        return response

    if token:
        app.add_middleware(_TokenMiddleware, token=token)
    app.add_middleware(
        CORSMiddleware,
        allow_origin_regex=_ALLOWED_ORIGIN_REGEX,
        allow_credentials=False,
        allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "X-LaTeXScanner-Token"],
        expose_headers=["Content-Disposition"],
    )

    # ------------------------------------------------------------------ meta
    @app.get("/api/health", response_model=HealthInfo)
    def health() -> HealthInfo:
        return HealthInfo(status="ok", version=__version__, offline_only=True)

    @app.get("/api/capabilities", response_model=CapabilitiesInfo)
    def capabilities() -> CapabilitiesInfo:
        cache = tex_cache_status()
        engines = [
            EngineCapability(name="auto", available=True),
            EngineCapability(name="digital", available=DigitalPdfEngine().available()),
            EngineCapability(name="ocr", available=OcrEngine().available()),
            EngineCapability(
                name="docling",
                available=DoclingEngine().available(),
                models_ready=docling_models_ready(),
            ),
        ]
        tectonic = TectonicCapability(
            available=cache.tectonic_path is not None,
            version=cache.tectonic_version,
            cache_ready=cache.exists and cache.file_count > 0 and cache.templates_ready,
            cache_files=cache.file_count,
        )
        return CapabilitiesInfo(
            version=__version__,
            offline_only=True,
            engines=engines,
            modes=["hybrid", "semantic", "faithful"],
            tectonic=tectonic,
            formula_ready=formula_models_ready(),
        )

    # ------------------------------------------------------------------ jobs
    @app.get("/api/jobs", response_model=list[JobInfo])
    def list_jobs() -> list[JobInfo]:
        return manager.list_jobs()

    @app.post("/api/jobs", response_model=JobInfo, status_code=status.HTTP_201_CREATED)
    async def create_job(
        file: Annotated[UploadFile, File(description="Documento PDF o imagen")],
        mode: Annotated[str, Form()] = "hybrid",
        engine: Annotated[str, Form()] = "auto",
        dpi: Annotated[int, Form()] = 200,
        verify: Annotated[bool, Form()] = True,
    ) -> JobInfo:
        options = _parse_options({"mode": mode, "engine": engine, "dpi": dpi, "verify": verify})
        name = _validate_source_name(file.filename or "documento")
        suffix = Path(name).suffix.lower()
        upload_dir = manager.root
        upload_dir.mkdir(parents=True, exist_ok=True)
        handle, temp_name = tempfile.mkstemp(prefix=".upload-", suffix=suffix, dir=upload_dir)
        temp_path = Path(temp_name)
        total = 0
        try:
            with os.fdopen(handle, "wb") as destination:
                while True:
                    chunk = await file.read(1024 * 1024)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > _MAX_UPLOAD_BYTES:
                        raise HTTPException(
                            status_code=413,
                            detail="El archivo supera el límite local de 512 MB.",
                        )
                    destination.write(chunk)
            if total == 0:
                raise HTTPException(
                    status_code=422,
                    detail="El archivo está vacío.",
                )
            return manager.create_job(temp_path, name, options)
        finally:
            await file.close()
            if temp_path.exists():
                temp_path.unlink(missing_ok=True)

    @app.post(
        "/api/jobs/from-path",
        response_model=JobInfo,
        status_code=status.HTTP_201_CREATED,
    )
    def create_job_from_path(payload: CreateJobFromPath) -> JobInfo:
        source = Path(payload.path).expanduser()
        if not source.is_file():
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="No existe el archivo indicado.",
            )
        name = _validate_source_name(source.name)
        try:
            return manager.create_job(source, name, payload.options)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail=str(exc),
            ) from None

    @app.get("/api/jobs/{job_id}", response_model=JobInfo)
    def get_job(job_id: str) -> JobInfo:
        return _job_or_404(manager, job_id)

    @app.delete("/api/jobs/{job_id}", status_code=status.HTTP_204_NO_CONTENT)
    def delete_job(job_id: str) -> None:
        try:
            manager.delete_job(job_id)
        except JobNotFoundError:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Trabajo no encontrado.",
            ) from None
        except JobStateError as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=str(exc),
            ) from None

    @app.post("/api/jobs/{job_id}/cancel", response_model=JobInfo)
    def cancel_job(job_id: str) -> JobInfo:
        try:
            return manager.cancel_job(job_id)
        except JobNotFoundError:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Trabajo no encontrado.",
            ) from None

    @app.post("/api/jobs/{job_id}/resume", response_model=JobInfo)
    def resume_job(job_id: str) -> JobInfo:
        try:
            return manager.resume_job(job_id)
        except JobNotFoundError:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Trabajo no encontrado.",
            ) from None
        except JobStateError as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=str(exc),
            ) from None

    # ------------------------------------------------------------- artefacts
    @app.get("/api/jobs/{job_id}/tex", response_class=PlainTextResponse)
    def download_tex(
        job_id: str,
        download: Annotated[bool, Query()] = False,
    ) -> PlainTextResponse:
        _job_or_404(manager, job_id)
        path = manager.tex_path(job_id)
        if not path.is_file():
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="El LaTeX aún no está disponible.",
            )
        headers = {"Content-Disposition": 'attachment; filename="main.tex"'} if download else None
        return PlainTextResponse(
            path.read_text(encoding="utf-8"),
            media_type="text/plain; charset=utf-8",
            headers=headers,
        )

    @app.get("/api/jobs/{job_id}/source", response_model=TexEditorInfo)
    def get_source(job_id: str) -> TexEditorInfo:
        _job_or_404(manager, job_id)
        with _conflicts():
            return manager.get_source(job_id)

    @app.post("/api/jobs/{job_id}/source", response_model=JobInfo)
    def save_source(job_id: str, source: TexSource) -> JobInfo:
        _job_or_404(manager, job_id)
        with _conflicts():
            return manager.save_source(job_id, source)

    @app.post("/api/jobs/{job_id}/source/restore", response_model=TexEditorInfo)
    def restore_source(job_id: str) -> TexEditorInfo:
        _job_or_404(manager, job_id)
        with _conflicts():
            return manager.restore_source(job_id)

    @app.post("/api/jobs/{job_id}/compile", response_model=CompileInfo)
    def compile_source(job_id: str) -> CompileInfo:
        _job_or_404(manager, job_id)
        with _conflicts():
            return manager.compile_source(job_id)

    @app.get("/api/jobs/{job_id}/pdf")
    def download_pdf(job_id: str) -> FileResponse:
        state = _job_or_404(manager, job_id)
        path = manager.pdf_path(job_id)
        if not state.has_pdf or not path.is_file():
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="El PDF compilado aún no está disponible.",
            )
        return FileResponse(
            path,
            media_type="application/pdf",
            headers={"Content-Disposition": 'inline; filename="main.pdf"'},
        )

    @app.get("/api/jobs/{job_id}/project.zip")
    def download_project(job_id: str) -> FileResponse:
        state = _job_or_404(manager, job_id)
        tex_path = manager.tex_path(job_id)
        if not state.has_tex or not tex_path.is_file():
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="El proyecto LaTeX aún no está disponible.",
            )
        zip_dir = manager.job_dir(job_id)
        handle, temp_name = tempfile.mkstemp(prefix=".project-", suffix=".zip", dir=zip_dir)
        os.close(handle)
        zip_path = Path(temp_name)
        try:
            with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                archive.write(tex_path, "main.tex")
                pdf_path = manager.pdf_path(job_id)
                if state.has_pdf and pdf_path.is_file():
                    archive.write(pdf_path, "main.pdf")
                assets_dir = manager.output_dir(job_id) / "assets"
                if assets_dir.is_dir():
                    for asset in sorted(assets_dir.rglob("*")):
                        if asset.is_file():
                            relative = asset.relative_to(assets_dir).as_posix()
                            archive.write(asset, f"assets/{relative}")
        except Exception:
            zip_path.unlink(missing_ok=True)
            raise
        stem = Path(state.source_name).stem or "documento"
        return FileResponse(
            zip_path,
            media_type="application/zip",
            filename=f"{stem}-latex.zip",
            background=BackgroundTask(zip_path.unlink, missing_ok=True),
        )

    @app.get("/api/jobs/{job_id}/preview/{kind}/{page}")
    def preview_page(
        job_id: str,
        kind: Literal["original", "compiled"],
        page: int,
    ) -> FileResponse:
        state = _job_or_404(manager, job_id)
        if page < 1:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Página fuera de rango.",
            )
        cache_dir = manager.job_dir(job_id) / "previews" / kind
        cache_file = cache_dir / f"{page}.png"
        source_path: Path
        if kind == "original":
            source_path = manager.input_path(job_id)
            if not source_path.is_file():
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="El archivo original ya no está disponible.",
                )
        else:
            source_path = manager.pdf_path(job_id)
            if not state.has_pdf or not source_path.is_file():
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="El PDF compilado aún no está disponible.",
                )
            if cache_file.is_file() and cache_file.stat().st_mtime < source_path.stat().st_mtime:
                cache_file.unlink(missing_ok=True)
        if cache_file.is_file():
            return FileResponse(cache_file, media_type="image/png")

        try:
            if source_path.suffix.lower() == ".pdf":
                total = pdf_page_count(source_path)
                if page > total:
                    raise HTTPException(
                        status_code=status.HTTP_404_NOT_FOUND,
                        detail="Página fuera de rango.",
                    )
                image = render_pdf_page(source_path, page - 1, dpi=110)
            else:
                if page != 1:
                    raise HTTPException(
                        status_code=status.HTTP_404_NOT_FOUND,
                        detail="Página fuera de rango.",
                    )
                image = load_image(source_path)
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(
                status_code=422,
                detail=f"No se pudo renderizar la página: {exc}",
            ) from None

        image.thumbnail((_MAX_PREVIEW_SIDE, _MAX_PREVIEW_SIDE))
        cache_dir.mkdir(parents=True, exist_ok=True)
        temp_png = cache_dir / f".{page}.{uuid.uuid4().hex}.tmp.png"
        image.save(temp_png, format="PNG", optimize=True)
        os.replace(temp_png, cache_file)
        return FileResponse(cache_file, media_type="image/png")

    return app


__all__ = ["create_app"]
