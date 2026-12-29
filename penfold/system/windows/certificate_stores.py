"""The certificates Windows keeps for the user: Penfold does not read them; there it only signs with files."""

import sys

from penfold.errors import CertificateStoreError
from penfold.system.shared.stored_certificates import CertificateStore

# Only for Windows, where penfold/system/ picks it: checking the types for Linux skips the rest of this file.
assert sys.platform == "win32"


def certificate_stores() -> list[str]:
    """Where there are certificates of the user's: nowhere Penfold reads."""
    return []


def open_store(place: str) -> CertificateStore:
    """Open a store of certificates.

    Raises:
        CertificateStoreError: always, as there are none.
    """
    raise CertificateStoreError(place)
