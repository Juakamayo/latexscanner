"""Post-generation verification: compile the .tex and repair recoverable errors."""

from __future__ import annotations

from latexscanner.verify.autofix import (
    VerifyResult,
    autofix_errors,
    balance_environments,
    static_autofix,
    verify_tex,
)
from latexscanner.verify.cache import (
    CACHE_WARM_VERSION,
    WARM_FAITHFUL_TEMPLATE,
    WARM_PLAIN_TEMPLATE,
    WARM_TEMPLATE,
    TexCacheStatus,
    tex_cache_status,
    warm_tex_cache,
)
from latexscanner.verify.compiler import (
    CompileError,
    CompileResult,
    ErrorKind,
    compile_tex,
    find_tectonic,
    parse_tectonic_errors,
    tectonic_version,
)

__all__ = [
    "CACHE_WARM_VERSION",
    "WARM_FAITHFUL_TEMPLATE",
    "WARM_PLAIN_TEMPLATE",
    "WARM_TEMPLATE",
    "CompileError",
    "CompileResult",
    "ErrorKind",
    "TexCacheStatus",
    "VerifyResult",
    "autofix_errors",
    "balance_environments",
    "compile_tex",
    "find_tectonic",
    "parse_tectonic_errors",
    "static_autofix",
    "tectonic_version",
    "tex_cache_status",
    "verify_tex",
    "warm_tex_cache",
]
