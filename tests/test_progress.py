from __future__ import annotations

from pathlib import Path

import pytest

from latexscanner.errors import ProcessingCancelledError
from latexscanner.ingest import extract
from latexscanner.ir.schema import Document, Page
from latexscanner.progress import ProgressEvent, RunContext


def test_run_context_reports_and_checks_cancel() -> None:
    events: list[ProgressEvent] = []
    cancelled = False
    context = RunContext(
        total_pages=2,
        progress=events.append,
        should_cancel=lambda: cancelled,
    )
    context.report("extract", 1, 2, "Página 1 de 2")
    assert events[-1].stage == "extract"
    assert events[-1].current == 1
    assert events[-1].total == 2
    context.check_cancelled()
    cancelled = True
    with pytest.raises(ProcessingCancelledError):
        context.check_cancelled()


def test_digital_extract_progress_cancel_and_resume(sample_pdf: Path) -> None:
    produced: list[Page] = []
    events: list[ProgressEvent] = []

    def should_cancel() -> bool:
        return len(produced) >= 1

    context = RunContext(
        progress=events.append, on_page=produced.append, should_cancel=should_cancel
    )
    with pytest.raises(ProcessingCancelledError):
        extract(sample_pdf, engine="digital", context=context)

    assert len(produced) == 1
    assert produced[0].index == 0
    assert context.total_pages == 2
    assert context.state["chars_per_page"] and len(context.state["chars_per_page"]) == 1
    assert any(event.current == 0 and event.total == 2 for event in events)
    assert any(event.current == 1 and event.total == 2 for event in events)

    resumed_pages: list[Page] = []
    resumed_events: list[ProgressEvent] = []
    resumed = RunContext(
        progress=resumed_events.append,
        on_page=resumed_pages.append,
        completed_pages=produced,
        state=context.state,
    )
    document = extract(sample_pdf, engine="digital", context=resumed)
    assert isinstance(document, Document)
    assert document.page_count == 2
    assert [page.index for page in document.pages] == [0, 1]
    assert len(resumed_pages) == 1
    assert resumed_pages[0].index == 1
    assert resumed.state["chars_per_page"] and len(resumed.state["chars_per_page"]) == 2
    assert any(event.current == 1 and event.total == 2 for event in resumed_events)
    assert document.engine == "digital"
    assert document.is_digital is True


def test_extract_without_context_is_unchanged(sample_pdf: Path) -> None:
    document = extract(sample_pdf, engine="digital")
    assert document.page_count == 2
    assert document.metadata.language == "spanish"
    assert document.block_count >= 2
