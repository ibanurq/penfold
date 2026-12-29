"""A certificate opened to sign, wherever it comes from, as the process apart that signs has it (worker.py)."""

import enum
from collections.abc import Callable
from ctypes import c_uint, c_void_p
from dataclasses import dataclass

from penfold.signing.gnutls import (
    E_REQUESTED_DATA_NOT_AVAILABLE,
    KEY_DIGITAL_SIGNATURE,
    KEY_NON_REPUDIATION,
    PK_ECDSA,
    PK_RSA,
    PK_RSA_PSS,
    Gnutls,
    GnutlsError,
)

# The kinds of keys that sign as PDFs take (ISO 32000-1 and 32002): RSA, the same with PSS, and elliptic curves.
SIGNING_KEYS = frozenset({PK_RSA, PK_RSA_PSS, PK_ECDSA})


class Problem(enum.StrEnum):
    """Why a certificate cannot be used to sign."""

    UNREADABLE = "unreadable"  # It is not a certificate file, or it is damaged.
    PASSWORD = "password"  # The password is not that.
    NO_KEY = "no-key"  # It has the certificate, but not the key.
    NOT_FOR_SIGNING = "not-for-signing"  # The certificate is for other uses, such as encrypting.
    UNKNOWN_KEY = "unknown-key"  # The key is of a kind that Penfold does not sign with.


class Unusable(Exception):  # noqa: N818 — an answer to give, not a fault
    """The certificate cannot be used to sign."""

    def __init__(self, problem: Problem) -> None:
        """Keep why."""
        super().__init__(problem)
        self.problem = problem


@dataclass(frozen=True)
class OpenedCertificate:
    """What signing takes from a certificate.

    Attributes:
        chain: the certificate, and then those of its authorities that come with it, each with the next one's signature,
            without the last one of all, which signs itself; as GnuTLS has them.
        algorithm: the kind of its key (gnutls_pk_algorithm_t).
        bits: the size of its key.
        sign_hash: signs with its key a hash, as an algorithm (gnutls_sign_algorithm_t) says; the signature is as it
            goes in a CMS. It raises GnutlsError or CertificateStoreError if it cannot.
    """

    chain: tuple[c_void_p, ...]
    algorithm: int
    bits: int
    sign_hash: Callable[[int, bytes], bytes]


def is_for_signing(gnutls: Gnutls, certificate: c_void_p) -> bool:
    """Whether a certificate is for signing, or does not say what it is for (RFC 5280, 4.2.1.3)."""
    usage, is_critical = c_uint(), c_uint()
    try:
        gnutls.call("x509_crt_get_key_usage", certificate, usage, is_critical)
    except GnutlsError as error:
        return error.code == E_REQUESTED_DATA_NOT_AVAILABLE
    return bool(usage.value & (KEY_DIGITAL_SIGNATURE | KEY_NON_REPUDIATION))
