"""Progress reporting and cooperative cancellation for long-running work.

Engines receive an optional :class:`RunContext`; they call
:meth:`RunContext.check_cancelled` between pages and :meth:`RunContext.page_done`
after each page so the desktop API can stream progress and save checkpoints.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from latexscanner.errors import ProcessingCancelledError
from latexscanner.ir.schema import Page


@dataclass(frozen=True)
class ProgressEvent:
    """A single progress update.

    ``stage`` is one of ``classify``, ``extract``, ``formulas``, ``emit`` or
    ``verify``. ``current``/``total`` refer to pages for extraction stages.
    """

    stage: str
    current: int = 0
    total: int = 0
    message: str = ""


ProgressCallback = Callable[[ProgressEvent], None]
CancelCheck = Callable[[], bool]
PageCallback = Callable[[Page], None]


class RunContext:
    """Cooperative context shared by the pipeline and a job runner."""

    def __init__(
        self,
        *,
        total_pages: int = 0,
        progress: ProgressCallback | None = None,
        should_cancel: CancelCheck | None = None,
        on_page: PageCallback | None = None,
        completed_pages: Sequence[Page] = (),
        state: dict[str, Any] | None = None,
    ) -> None:
        self.total_pages = total_pages
        self.progress = progress
        self.should_cancel = should_cancel
        self.on_page = on_page
        self.completed_pages: list[Page] = list(completed_pages)
        self.state: dict[str, Any] = dict(state or {})

    def check_cancelled(self) -> None:
        if self.should_cancel is not None and self.should_cancel():
            raise ProcessingCancelledError("Operación cancelada por el usuario.")

    def report(
        self,
        stage: str,
        current: int = 0,
        total: int | None = None,
        message: str = "",
    ) -> None:
        if self.progress is not None:
            self.progress(
                ProgressEvent(
                    stage=stage,
                    current=current,
                    total=self.total_pages if total is None else total,
                    message=message,
                )
            )

    def page_done(self, page: Page, message: str = "") -> None:
        if self.on_page is not None:
            self.on_page(page)
        total = max(self.total_pages, page.index + 1)
        detail = message or f"Página {page.index + 1} de {total}"
        self.report("extract", page.index + 1, total, detail)


__all__ = [
    "CancelCheck",
    "PageCallback",
    "ProgressCallback",
    "ProgressEvent",
    "RunContext",
]
