"""What Windows has to read the certificates it keeps and to sign with their keys, as Python calls it (ctypes).

Only the process apart that signs calls it (penfold/signing/worker.py). What each function takes and returns is as
Windows' own headers say (wincrypt.h, bcrypt.h, ncrypt.h and winerror.h): a mistake there would not raise an error but
break the process. What Windows gives is not freed: the process ends soon, and its memory goes with it.
"""

import ctypes
import sys
from ctypes import POINTER, c_char_p, c_size_t, c_void_p
from ctypes.wintypes import BOOL, DWORD, LONG, LPCWSTR
from typing import Any

from penfold.errors import CertificateStoreError, KeyCancelledError

# Only for Windows, where penfold/system/ picks it: checking the types for Linux skips the rest of this file.
assert sys.platform == "win32"

# The errors are numbers of 32 bits, which Python may read as negative.
WHOLE_NUMBER = 0xFFFFFFFF
# winerror.h: the user did not give what a key needs: a PIN, a password, a card…
SCARD_W_CANCELLED_BY_USER = 0x8010006E
NTE_USER_CANCELLED = 0x80090036
ERROR_CANCELLED = 1223
# The last one, as the functions that answer with an HRESULT say it.
HRESULT_CANCELLED = 0x80070000 | ERROR_CANCELLED
CANCELLED = frozenset({SCARD_W_CANCELLED_BY_USER, NTE_USER_CANCELLED, ERROR_CANCELLED, HRESULT_CANCELLED})


class CertificateContext(ctypes.Structure):
    """CERT_CONTEXT: a certificate, with it as it is written (DER)."""

    _fields_ = (("encoding", DWORD), ("data", c_void_p), ("size", DWORD), ("info", c_void_p), ("store", c_void_p))

    def encoded(self) -> bytes:
        """The certificate as it is written."""
        return ctypes.string_at(self.data, self.size)


class Usages(ctypes.Structure):
    """CERT_ENHKEY_USAGE: what a certificate is wanted for."""

    _fields_ = (("count", DWORD), ("identifiers", c_void_p))


class UsageMatch(ctypes.Structure):
    """CERT_USAGE_MATCH: whether it has to be for all of it, or for some."""

    _fields_ = (("type", DWORD), ("usages", Usages))


class ChainParameters(ctypes.Structure):
    """CERT_CHAIN_PARA: what is asked of the authorities of a certificate; as made here, nothing."""

    _fields_ = (("size", DWORD), ("usage", UsageMatch))


class ChainElement(ctypes.Structure):
    """CERT_CHAIN_ELEMENT, its start: a certificate of a chain."""

    _fields_ = (("size", DWORD), ("certificate", POINTER(CertificateContext)))


class SimpleChain(ctypes.Structure):
    """CERT_SIMPLE_CHAIN, its start: a certificate and those of its authorities, in order."""

    _fields_ = (
        ("size", DWORD),
        ("errors", DWORD),
        ("information", DWORD),
        ("count", DWORD),
        ("elements", POINTER(POINTER(ChainElement))),
    )


class ChainContext(ctypes.Structure):
    """CERT_CHAIN_CONTEXT, its start: the chains found of a certificate, the first with its own authorities."""

    _fields_ = (
        ("size", DWORD),
        ("errors", DWORD),
        ("information", DWORD),
        ("count", DWORD),
        ("chains", POINTER(POINTER(SimpleChain))),
    )


class KeyPlace(ctypes.Structure):
    """CRYPT_KEY_PROV_INFO: where the key of a certificate is."""

    _fields_ = (
        ("container", LPCWSTR),
        ("provider", LPCWSTR),
        ("provider_type", DWORD),
        ("flags", DWORD),
        ("parameter_count", DWORD),
        ("parameters", c_void_p),
        ("kind", DWORD),
    )


class Pkcs1Padding(ctypes.Structure):
    """BCRYPT_PKCS1_PADDING_INFO: how RSA signs as always."""

    _fields_ = (("hash", LPCWSTR),)


class PssPadding(ctypes.Structure):
    """BCRYPT_PSS_PADDING_INFO: how RSA signs with PSS."""

    _fields_ = (("hash", LPCWSTR), ("salt_length", DWORD))


CERTIFICATE = POINTER(CertificateContext)
NUMBER = POINTER(DWORD)
# What is known by a number as long as an address: a key, or what has it (HCRYPTPROV, HCRYPTHASH, NCRYPT_KEY_HANDLE).
HANDLE = c_size_t
NEW = POINTER(c_size_t)

# By their library, what each function returns and what it takes.
_FUNCTIONS: dict[str, dict[str, tuple[type, tuple[type, ...]]]] = {
    # wincrypt.h
    "crypt32": {
        "CertOpenStore": (c_void_p, (c_void_p, DWORD, HANDLE, DWORD, LPCWSTR)),
        "CertEnumCertificatesInStore": (CERTIFICATE, (c_void_p, CERTIFICATE)),
        "CertDuplicateCertificateContext": (CERTIFICATE, (CERTIFICATE,)),
        "CertGetCertificateContextProperty": (BOOL, (CERTIFICATE, DWORD, c_void_p, NUMBER)),
        "CertGetCertificateChain": (
            BOOL,
            (
                c_void_p,
                CERTIFICATE,
                c_void_p,
                c_void_p,
                POINTER(ChainParameters),
                DWORD,
                c_void_p,
                POINTER(POINTER(ChainContext)),
            ),
        ),
        "CryptAcquireCertificatePrivateKey": (BOOL, (CERTIFICATE, DWORD, c_void_p, NEW, NUMBER, POINTER(BOOL))),
    },
    # wincrypt.h too: the old keys.
    "advapi32": {
        "CryptAcquireContextW": (BOOL, (NEW, LPCWSTR, LPCWSTR, DWORD, DWORD)),
        "CryptCreateHash": (BOOL, (HANDLE, DWORD, HANDLE, DWORD, NEW)),
        "CryptSetHashParam": (BOOL, (HANDLE, DWORD, c_char_p, DWORD)),
        "CryptSignHashW": (BOOL, (HANDLE, DWORD, LPCWSTR, DWORD, c_char_p, NUMBER)),
    },
    # ncrypt.h: those of now.
    "ncrypt": {
        "NCryptSignHash": (LONG, (HANDLE, c_void_p, c_char_p, DWORD, c_char_p, DWORD, NUMBER, DWORD)),
    },
}


def _loaded() -> dict[str, Any]:
    """The functions, by their name, ready to be called."""
    functions = {}
    for library, known in _FUNCTIONS.items():
        loaded = ctypes.WinDLL(library, use_last_error=True)
        for name, (result, arguments) in known.items():
            function = functions[name] = getattr(loaded, name)
            function.restype = result
            function.argtypes = arguments
    return functions


FUNCTIONS = _loaded()


def call(function: str, *arguments: object) -> Any:
    """Call a function; what it returns."""
    return FUNCTIONS[function](*arguments)


def do(function: str, *arguments: object) -> None:
    """Call a function that says whether it did something.

    Raises:
        KeyCancelledError: it did not, as the user did not give what a key needs.
        CertificateStoreError: it did not.
    """
    if not call(function, *arguments):
        raise failure(function, last_error())


def last_error() -> int:
    """The number of the last error of a function that only says that it failed."""
    return ctypes.get_last_error() & WHOLE_NUMBER


def failure(function: str, code: int) -> CertificateStoreError:
    """That a function failed, with its name and the number of the error, which say nothing of what it was given."""
    code &= WHOLE_NUMBER
    kind = KeyCancelledError if code in CANCELLED else CertificateStoreError
    return kind(f"{function}: 0x{code:08X}")
