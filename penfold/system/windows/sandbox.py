"""Windows runs Penfold without a sandbox: nothing is taken away from it, and there is no document portal."""

import sys
from pathlib import Path

# Only for Windows, where penfold/system/ picks it: checking the types for Linux skips the rest of this file.
assert sys.platform == "win32"


def can_reopen_documents() -> bool:
    """Whether documents can be opened again after a restart: always."""
    return True


def from_document_portal(path: Path) -> bool:  # noqa: ARG001
    """Whether a file came through a document portal: there is none."""
    return False


def may_connect() -> bool:
    """Whether Penfold may connect to the internet: always."""
    return True
