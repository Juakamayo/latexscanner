"""Exceptions shared across the package."""

from __future__ import annotations


class LaTeXScannerError(RuntimeError):
    """Base class for all expected, user-facing errors."""


class UnsupportedDocumentError(LaTeXScannerError):
    """The input format or document type is not supported by the chosen engine."""


class EngineNotAvailableError(LaTeXScannerError):
    """The requested engine is not installed in this environment."""


class ModelNotAvailableError(EngineNotAvailableError):
    """The engine is installed but its local models have not been downloaded."""


class DocumentParseError(LaTeXScannerError):
    """The document could not be parsed (corrupt, empty, unreadable...)."""


class ModelInstallError(LaTeXScannerError):
    """A model download, verification or offline import failed."""


class VerificationError(LaTeXScannerError):
    """The generated LaTeX could not be compiled or repaired."""


class TectonicNotAvailableError(VerificationError):
    """Tectonic is required for verification but is not installed."""


class ProcessingCancelledError(LaTeXScannerError):
    """A long-running operation was cancelled and its checkpoint preserved."""


class BenchmarkError(LaTeXScannerError):
    """The benchmark fixtures are missing, malformed or do not match the manifest."""
