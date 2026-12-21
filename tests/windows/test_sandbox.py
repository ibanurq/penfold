"""Windows runs Penfold without a sandbox: nothing is taken away from it."""

import sys
from pathlib import Path

from penfold.system.windows import sandbox

# Only for Windows (tests/conftest.py leaves this folder out on Linux): checking the types for Linux skips the rest of
# this file.
assert sys.platform == "win32"


def test_nothing_is_taken_away_from_penfold(tmp_path: Path) -> None:
    assert sandbox.can_reopen_documents()
    assert sandbox.may_connect()
    assert not sandbox.from_document_portal(tmp_path / "document.pdf")
