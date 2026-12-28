from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

pytest.importorskip("uvicorn")


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def _is_listening(port: int) -> bool:
    with socket.socket() as probe:
        probe.settimeout(0.5)
        return probe.connect_ex(("127.0.0.1", port)) == 0


def test_backend_ends_when_the_desktop_shell_disappears(tmp_path: Path) -> None:
    port = _free_port()
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "latexscanner.api.server",
            "--port",
            str(port),
            "--jobs-dir",
            str(tmp_path),
        ],
        stdin=subprocess.PIPE,
        env={**os.environ, "LATEXSCANNER_EXIT_WITH_PARENT": "1"},
    )
    try:
        deadline = time.monotonic() + 30
        while not _is_listening(port):
            assert process.poll() is None, "the backend ended while its parent was alive"
            assert time.monotonic() < deadline, "the backend did not start"
            time.sleep(0.1)
        assert process.stdin is not None
        process.stdin.close()
        assert process.wait(timeout=10) == 0
    finally:
        process.kill()
        process.wait()
