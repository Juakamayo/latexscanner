"""Local model catalog and download manager."""

from latexscanner.models.catalog import CATALOG, ModelSpec, get_spec
from latexscanner.models.manager import (
    download_bundle,
    download_file,
    import_archive,
    install_path,
    installed_bytes,
    is_installed,
    remove_bundle,
    sha256_file,
    verify_bundle,
    write_manifest,
)

__all__ = [
    "CATALOG",
    "ModelSpec",
    "download_bundle",
    "download_file",
    "get_spec",
    "import_archive",
    "install_path",
    "installed_bytes",
    "is_installed",
    "remove_bundle",
    "sha256_file",
    "verify_bundle",
    "write_manifest",
]
