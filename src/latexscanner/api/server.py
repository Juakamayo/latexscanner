"""Entry point for the local desktop API server (loopback only)."""

from __future__ import annotations

import argparse
import os
from pathlib import Path

from latexscanner.config import JOBS_DIR_ENV

_LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


def run_server(
    *,
    host: str = "127.0.0.1",
    port: int = 8765,
    token: str | None = None,
    jobs_root: Path | None = None,
) -> None:
    """Start the local API with uvicorn. Network exposure is rejected."""

    if host not in _LOOPBACK_HOSTS:
        raise ValueError("La API de LaTeXScanner solo puede escuchar en loopback.")
    if not 1024 <= port <= 65535:
        raise ValueError("El puerto debe estar entre 1024 y 65535.")
    try:
        import uvicorn
    except ImportError as exc:  # pragma: no cover - depends on optional extra
        raise RuntimeError(
            "Faltan las dependencias del escritorio. Instálalas con: uv sync --extra desktop"
        ) from exc
    from latexscanner.api.app import create_app

    application = create_app(jobs_root=jobs_root, api_token=token)
    uvicorn.run(
        application,
        host=host,
        port=port,
        log_level="warning",
        access_log=False,
    )


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="API local de LaTeXScanner (solo loopback)")
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("LATEXSCANNER_PORT", "8765")),
    )
    parser.add_argument(
        "--jobs-dir",
        type=Path,
        default=None,
        help=f"Directorio de trabajos (o variable {JOBS_DIR_ENV}).",
    )
    parser.add_argument("--token", default=None, help="Token local opcional.")
    args = parser.parse_args(argv)
    run_server(port=args.port, token=args.token, jobs_root=args.jobs_dir)


if __name__ == "__main__":  # pragma: no cover - CLI entry point
    main()


__all__ = ["main", "run_server"]
