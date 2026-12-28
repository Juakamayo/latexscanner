"""Entry point for the local desktop API server (loopback only)."""

from __future__ import annotations

import argparse
import os
import threading
from pathlib import Path

from latexscanner.config import JOBS_DIR_ENV

#: Set by the desktop shell, which keeps the other end of our stdin open.
EXIT_WITH_PARENT_ENV = "LATEXSCANNER_EXIT_WITH_PARENT"

_LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


def _exit_with_parent() -> None:
    """End this process when the desktop shell goes away, however it ends.

    The operating system closes the pipe even if the shell crashes or is killed.
    Jobs in progress are reported as interrupted on the next start.
    """

    pipe = os.dup(0)
    # Children such as Tectonic must not inherit the watched pipe.
    null = os.open(os.devnull, os.O_RDONLY)
    os.dup2(null, 0)
    os.close(null)

    def watch() -> None:
        try:
            while os.read(pipe, 1024):
                pass
        except OSError:
            pass
        os._exit(0)

    threading.Thread(target=watch, name="parent-watch", daemon=True).start()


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
    if os.environ.get(EXIT_WITH_PARENT_ENV) == "1":
        _exit_with_parent()
    run_server(port=args.port, token=args.token, jobs_root=args.jobs_dir)


if __name__ == "__main__":  # pragma: no cover - CLI entry point
    main()


__all__ = ["main", "run_server"]
