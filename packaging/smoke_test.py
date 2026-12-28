"""Convert real documents with a packaged backend, without Python or TeX on PATH.

Only uses the standard library: ``python packaging/smoke_test.py <backend>``.
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
import uuid
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "benchmarks" / "fixtures" / "files"
#: Document -> text expected in the generated LaTeX.
CASES = {
    FIXTURES / "digital-en-01.pdf": r"\section",
    FIXTURES / "scanned-es-01.pdf": "Temas tratados",
    # Tables and handwriting: needs OpenCV and more TeX packages.
    ROOT / "tests" / "data" / "scanned-form.pdf": r"\manuscrito{",
}
TOKEN = uuid.uuid4().hex


def call(url: str, data: bytes | None = None, content_type: str = "", timeout: float = 30) -> bytes:
    headers = {"X-LaTeXScanner-Token": TOKEN}
    if content_type:
        headers["Content-Type"] = content_type
    request = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return bytes(response.read())


def upload(base: str, path: Path) -> dict[str, Any]:
    boundary = uuid.uuid4().hex
    head = (
        f"--{boundary}\r\nContent-Disposition: form-data; "
        f'name="file"; filename="{path.name}"\r\n'
        "Content-Type: application/pdf\r\n\r\n"
    )
    body = head.encode() + path.read_bytes() + f"\r\n--{boundary}--\r\n".encode()
    job: dict[str, Any] = json.loads(
        call(f"{base}/api/jobs", body, f"multipart/form-data; boundary={boundary}")
    )
    return job


def wait_ready(base: str, process: subprocess.Popen[bytes]) -> None:
    deadline = time.monotonic() + 90
    while True:
        try:
            call(f"{base}/api/health")
            return
        except OSError:
            if process.poll() is not None:
                raise SystemExit(f"El motor terminó con código {process.returncode}") from None
            if time.monotonic() > deadline:
                raise SystemExit("El motor no respondió a tiempo") from None
            time.sleep(0.2)


def convert(base: str, path: Path, expected: str) -> None:
    name = path.name
    job = upload(base, path)
    url = f"{base}/api/jobs/{job['id']}"
    deadline = time.monotonic() + 180
    while job["status"] in {"queued", "running"}:
        if time.monotonic() > deadline:
            raise SystemExit(f"{name}: la conversión no terminó a tiempo")
        time.sleep(0.3)
        job = json.loads(call(url))
    if job["status"] != "completed" or not job["has_pdf"]:
        raise SystemExit(f"{name}: {json.dumps(job, ensure_ascii=False, indent=1)}")
    if expected not in call(f"{url}/tex").decode():
        raise SystemExit(f"{name}: falta {expected!r} en el LaTeX")
    if not call(f"{url}/pdf").startswith(b"%PDF"):
        raise SystemExit(f"{name}: el PDF compilado no es válido")
    # The editor: the packages for writing are in the offline cache as well.
    source = json.loads(call(f"{url}/source"))
    source["tex"] = source["tex"].replace(
        r"\begin{document}", "\\usepackage{xcolor,enumitem,tikz}\n\\begin{document}", 1
    )
    call(f"{url}/source", json.dumps(source).encode(), "application/json")
    compiled = json.loads(call(f"{url}/compile", b"", timeout=150))
    if not compiled["ok"]:
        raise SystemExit(f"{name}: el editor no compila: {compiled['errors']}")
    print(f"OK {name} (motor {job.get('engine')})")


def main() -> None:
    backend = Path(sys.argv[1]).resolve()
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    base = f"http://127.0.0.1:{port}"
    keep = {"SYSTEMROOT", "TEMP", "TMP", "TMPDIR", "HOME", "USERPROFILE", "LOCALAPPDATA"}
    env = {key: value for key, value in os.environ.items() if key.upper() in keep}
    env.update(
        LATEXSCANNER_API_TOKEN=TOKEN, LATEXSCANNER_EXIT_WITH_PARENT="1", PATH=str(backend.parent)
    )
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as jobs:
        started = time.monotonic()
        process = subprocess.Popen(
            [str(backend), "--port", str(port), "--jobs-dir", jobs],
            stdin=subprocess.PIPE,
            env=env,
        )
        try:
            wait_ready(base, process)
            print(f"Arranque: {time.monotonic() - started:.1f} s")
            for path, expected in CASES.items():
                convert(base, path, expected)
            assert process.stdin is not None
            process.stdin.close()
            process.wait(timeout=15)
            print("OK cierre con la ventana")
        finally:
            process.kill()
            process.wait()


if __name__ == "__main__":
    main()
