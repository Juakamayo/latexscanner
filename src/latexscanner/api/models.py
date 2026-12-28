"""Pydantic models exchanged by the local desktop API."""

from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field


class JobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    CANCELLED = "cancelled"
    INTERRUPTED = "interrupted"
    COMPLETED = "completed"
    FAILED = "failed"


class JobOptions(BaseModel):
    """Conversion settings. Verification is always offline in the desktop app."""

    mode: Literal["hybrid", "semantic", "faithful"] = "hybrid"
    engine: Literal["auto", "digital", "ocr", "docling"] = "auto"
    dpi: int = Field(default=200, ge=72, le=600)
    verify: bool = True


class CreateJobFromPath(BaseModel):
    """Create a job from a local file path (used by the native shell)."""

    path: str = Field(min_length=1)
    options: JobOptions = Field(default_factory=JobOptions)


class ProgressInfo(BaseModel):
    stage: str = "queued"
    current: int = 0
    total: int = 0
    message: str = ""


class LatexErrorInfo(BaseModel):
    message: str
    line: int | None = None
    file: str | None = None
    kind: str = "other"


class DoubtInfo(BaseModel):
    """Part of the LaTeX that may be wrong; offsets count UTF-16 units."""

    start: int = Field(ge=0)
    end: int = Field(ge=0)
    level: Literal["error", "check", "handwriting"]
    reason: str
    text: str = ""
    score: float | None = None
    page: int | None = None
    box: tuple[float, float, float, float] | None = None
    suggestion: str | None = None


class TexSource(BaseModel):
    """LaTeX in the editor and the doubts that remain in it."""

    tex: str = Field(max_length=10_000_000)
    doubts: list[DoubtInfo] = Field(default_factory=list)


class TexEditorInfo(TexSource):
    edited: bool = False


class DocumentSummary(BaseModel):
    title: str | None = None
    language: str = "english"
    doc_type: str = "unknown"
    engine: str = "digital"
    page_count: int = 0
    block_count: int = 0
    char_count: int = 0
    is_digital: bool = False


class JobInfo(BaseModel):
    id: str
    source_name: str
    status: JobStatus = JobStatus.QUEUED
    stage: str = "queued"
    progress: ProgressInfo = Field(default_factory=ProgressInfo)
    options: JobOptions = Field(default_factory=JobOptions)
    created_at: str
    updated_at: str
    engine: str | None = None
    page_count: int | None = None
    checkpoint_pages: int = 0
    can_resume: bool = False
    error: str | None = None
    warnings: list[str] = Field(default_factory=list)
    fixes: list[str] = Field(default_factory=list)
    latex_errors: list[LatexErrorInfo] = Field(default_factory=list)
    summary: DocumentSummary | None = None
    has_tex: bool = False
    has_pdf: bool = False
    pdf_page_count: int | None = None
    #: The user has changed the generated LaTeX.
    edited: bool = False


class CompileInfo(BaseModel):
    ok: bool
    errors: list[LatexErrorInfo] = Field(default_factory=list)
    duration_s: float = 0.0
    job: JobInfo


class JobState(JobInfo):
    """Persisted state; includes the job-relative input path."""

    source_file: str


class EngineCapability(BaseModel):
    name: str
    available: bool
    models_ready: bool = True


class TectonicCapability(BaseModel):
    available: bool
    version: str | None = None
    cache_ready: bool = False
    cache_files: int = 0


class CapabilitiesInfo(BaseModel):
    version: str
    offline_only: bool = True
    engines: list[EngineCapability]
    modes: list[str]
    tectonic: TectonicCapability
    formula_ready: bool = False


class HealthInfo(BaseModel):
    status: Literal["ok"] = "ok"
    version: str
    offline_only: bool = True
