"""NSS, the library in which the browsers keep certificates on Linux, as Python calls it (ctypes).

Only the process apart that signs loads it (penfold/signing/worker.py). What each function takes and returns is as NSS's
own headers say (nss.h, cert.h, certt.h, pk11pub.h, cryptohi.h, seccomon.h, pkcs11t.h): a mistake there would not raise
an error but break the process. What NSS gives is not freed: the process ends soon, and its memory goes with it.

NSS is started with no certificates of its own. Started with those of a browser, as is usual, it would also load the
modules that browser has for smart cards: programs of others, which Penfold does not need.
"""

import ctypes
import sys
from collections.abc import Iterator
from ctypes import POINTER, c_char_p, c_int, c_int64, c_uint, c_ulong, c_void_p

from penfold.errors import CertificateStoreError

# Only for Linux, where penfold/system/ picks it: checking the types for Windows (mypy --platform win32) skips
# the rest of this file.
assert sys.platform != "win32"

# NSS 3 and the library under it, which says the errors: Poppler needs them, in Debian and in the GNOME runtime.
NSS = "libnss3.so"
NSPR = "libnspr4.so"
# seccomon.h: what a function that does something returns.
SUCCESS = 0


class Item(ctypes.Structure):
    """SECItem: some bytes, by where they are in memory and how many."""

    _fields_ = (("type", c_int), ("data", c_void_p), ("len", c_uint))

    def value(self) -> bytes:
        """A copy of the bytes."""
        return ctypes.string_at(self.data, self.len) if self.len else b""


class Links(ctypes.Structure):
    """PRCList: what is before and after in a list that ends where it starts."""

    _fields_ = (("next", c_void_p), ("previous", c_void_p))


class Node(ctypes.Structure):
    """CERTCertListNode: a certificate in a list."""

    _fields_ = (("links", Links), ("certificate", c_void_p), ("data", c_void_p))


class PssParameters(ctypes.Structure):
    """CK_RSA_PKCS_PSS_PARAMS: how RSA signs with PSS."""

    _fields_ = (("hash", c_ulong), ("mask", c_ulong), ("salt_length", c_ulong))


ITEM = POINTER(Item)

# What each function returns and what it takes.
_FUNCTIONS: dict[str, tuple[type | None, tuple[type, ...]]] = {
    # nss.h
    "NSS_NoDB_Init": (c_int, (c_char_p,)),
    # cert.h
    "CERT_GetCertificateDer": (c_int, (c_void_p, ITEM)),
    "CERT_FilterCertListForUserCerts": (c_int, (c_void_p,)),
    "CERT_GetCertChainFromCert": (c_void_p, (c_void_p, c_int64, c_int)),
    # pk11pub.h
    "SECMOD_OpenUserDB": (c_void_p, (c_char_p,)),
    "PK11_NeedLogin": (c_int, (c_void_p,)),
    "PK11_CheckUserPassword": (c_int, (c_void_p, c_char_p)),
    "PK11_ListCertsInSlot": (c_void_p, (c_void_p,)),
    "PK11_FindPrivateKeyFromCert": (c_void_p, (c_void_p, c_void_p, c_void_p)),
    "PK11_SignatureLen": (c_int, (c_void_p,)),
    "PK11_SignWithMechanism": (c_int, (c_void_p, c_ulong, ITEM, ITEM, ITEM)),
    # cryptohi.h
    "SGN_Digest": (c_int, (c_void_p, c_int, ITEM, ITEM)),
}


def item(value: bytes) -> Item:
    """Some bytes as NSS takes them; it may also write in them."""
    kept = ctypes.create_string_buffer(value, len(value))
    given = Item(0, ctypes.addressof(kept), len(value))
    # The bytes last as long as what says where they are.
    given.kept = kept
    return given


class Nss:
    """NSS, loaded and started."""

    def __init__(self) -> None:
        """Load it and start it.

        Raises:
            CertificateStoreError: it is not there, lacks a function or does not start.
        """
        try:
            self.library, self._under = ctypes.CDLL(NSS), ctypes.CDLL(NSPR)
            for name, (result, arguments) in _FUNCTIONS.items():
                function = getattr(self.library, name)
                function.restype = result
                function.argtypes = arguments
            self._under.PR_GetError.restype, self._under.PR_GetError.argtypes = c_int, ()
            self._under.PR_ErrorToName.restype, self._under.PR_ErrorToName.argtypes = c_char_p, (c_int,)
            self._under.PR_Now.restype, self._under.PR_Now.argtypes = c_int64, ()
        except (OSError, AttributeError) as error:
            message = f"NSS could not be loaded: {error}"
            raise CertificateStoreError(message) from error
        self.do("NSS_NoDB_Init", None)

    def do(self, function: str, *arguments: object) -> None:
        """Call a function that does something.

        Raises:
            CertificateStoreError: it failed.
        """
        if getattr(self.library, function)(*arguments) != SUCCESS:
            raise CertificateStoreError(self.error())

    def get(self, function: str, *arguments: object) -> c_void_p:
        """Call a function that gives something, only known by where it is.

        Raises:
            CertificateStoreError: it gave nothing.
        """
        given = getattr(self.library, function)(*arguments)
        if not given:
            raise CertificateStoreError(self.error())
        return c_void_p(given)

    def error(self) -> str:
        """The name of the last error ("SEC_ERROR_…"), which says nothing of what the function was given."""
        name = self._under.PR_ErrorToName(self._under.PR_GetError())
        return name.decode() if name else "an unknown error of NSS"

    def now(self) -> int:
        """The time, as NSS counts it."""
        moment: int = self._under.PR_Now()
        return moment

    def certificates(self, listed: c_void_p) -> Iterator[c_void_p]:
        """The certificates of a list (CERTCertList), which starts with where its first and last ones are."""
        following = ctypes.cast(listed, POINTER(Links)).contents.next
        while following != listed.value:
            node = ctypes.cast(following, POINTER(Node)).contents
            yield c_void_p(node.certificate)
            following = node.links.next

    def encoded(self, certificate: c_void_p) -> bytes:
        """A certificate as it is written (DER).

        Raises:
            CertificateStoreError: it could not be read.
        """
        written = Item()
        self.do("CERT_GetCertificateDer", certificate, written)
        return written.value()
