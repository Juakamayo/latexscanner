"""Reproducible, offline quality benchmark: versioned fixtures and metrics."""

from __future__ import annotations

from latexscanner.benchmark.fixtures import Fixture, FixtureSet, GroundTruth, load_fixtures
from latexscanner.benchmark.metrics import (
    METRIC_VERSIONS,
    cer_metric,
    compile_offline_metric,
    speed_metric,
    teds_struct_metric,
)

__all__ = [
    "METRIC_VERSIONS",
    "Fixture",
    "FixtureSet",
    "GroundTruth",
    "cer_metric",
    "compile_offline_metric",
    "load_fixtures",
    "speed_metric",
    "teds_struct_metric",
]
