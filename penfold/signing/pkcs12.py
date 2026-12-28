"""Opening a certificate file (PKCS #12, ".p12" or ".pfx"): the certificate, those of its authorities and its key.

Only the process apart that signs (worker.py) opens them.
"""

import enum
import itertools
from ctypes import POINTER, c_uint, c_void_p
from dataclasses import dataclass

from penfold.signing.gnutls import (
    E_MAC_VERIFY_FAILED,
    E_REQUESTED_DATA_NOT_AVAILABLE,
    FMT_DER,
    HANDLE,
    KEY_DIGITAL_SIGNATURE,
    KEY_NON_REPUDIATION,
    PK_ECDSA,
    PK_RSA,
    PK_RSA_PSS,
    Gnutls,
    GnutlsError,
    datum,
)

# pkcs12.h: what the bags of a file hold.
BAG_CERTIFICATE = 3
BAG_ENCRYPTED = 10
# The kinds of keys that sign as PDFs take (ISO 32000-1 and 32002): RSA, the same with PSS, and elliptic curves.
SIGNING_KEYS = frozenset({PK_RSA, PK_RSA_PSS, PK_ECDSA})


class Problem(enum.StrEnum):
    """Why a certificate file cannot be used to sign."""

    UNREADABLE = "unreadable"  # It is not a certificate file, or it is damaged.
    PASSWORD = "password"  # The password is not that.
    NO_KEY = "no-key"  # It has the certificate, but not the key.
    NOT_FOR_SIGNING = "not-for-signing"  # The certificate is for other uses, such as encrypting.
    UNKNOWN_KEY = "unknown-key"  # The key is of a kind that Penfold does not sign with.


class Unusable(Exception):  # noqa: N818 — an answer to give, not a fault
    """The certificate file cannot be used to sign."""

    def __init__(self, problem: Problem) -> None:
        """Keep why."""
        super().__init__(problem)
        self.problem = problem


@dataclass(frozen=True)
class OpenedCertificate:
    """What signing takes from a certificate file, as GnuTLS has it.

    Attributes:
        chain: the certificate, and then those of its authorities that the file has, each with the next one's signature,
            without the last one of all, which signs itself.
        key: the key of the certificate.
        algorithm: the kind of the key (gnutls_pk_algorithm_t).
        bits: its size.
    """

    chain: tuple[c_void_p, ...]
    key: c_void_p
    algorithm: int
    bits: int


def open_certificate(gnutls: Gnutls, data: bytes, password: str) -> OpenedCertificate:
    """Open a certificate file with its password.

    Raises:
        Unusable: it cannot be used to sign.
        GnutlsError: GnuTLS failed in a way not expected.
    """
    file = gnutls.new("pkcs12")
    try:
        gnutls.call("pkcs12_import", file, datum(data), FMT_DER, 0)
    except GnutlsError as error:
        raise Unusable(Problem.UNREADABLE) from error
    given, is_sure = _check_password(gnutls, file, password)
    try:
        chain, key = _chain_and_key(gnutls, file, given)
    except GnutlsError as error:
        raise Unusable(_why_not(gnutls, file, given, error, is_sure=is_sure)) from error
    bits = c_uint()
    algorithm = gnutls.call("privkey_get_pk_algorithm", key, bits)
    if algorithm not in SIGNING_KEYS:
        raise Unusable(Problem.UNKNOWN_KEY)
    if not _is_for_signing(gnutls, chain[0]):
        raise Unusable(Problem.NOT_FOR_SIGNING)
    return OpenedCertificate(chain, key, algorithm, bits.value)


def _check_password(gnutls: Gnutls, file: c_void_p, password: str) -> tuple[bytes | None, bool]:
    """The password as GnuTLS takes it, and whether it is surely that: the file may not say it.

    Without a password, some programs write the file with an empty one, and others with none at all.

    Raises:
        Unusable: it is not that.
    """
    for given in [password.encode()] if password else [b"", None]:
        try:
            gnutls.call("pkcs12_verify_mac", file, given)
        except GnutlsError as error:
            if error.code != E_MAC_VERIFY_FAILED:
                # The file has nothing to check the password with, or in a way GnuTLS does not know.
                return given, False
        else:
            return given, True
    raise Unusable(Problem.PASSWORD)


def _chain_and_key(gnutls: Gnutls, file: c_void_p, password: bytes | None) -> tuple[tuple[c_void_p, ...], c_void_p]:
    """The certificate of the key of a file, with those of its authorities, in order, and the key.

    Raises:
        GnutlsError: they are not there, or cannot be read.
    """
    key = HANDLE()
    chain, others = POINTER(c_void_p)(), POINTER(c_void_p)()
    count, others_count = c_uint(), c_uint()
    gnutls.call("pkcs12_simple_parse", file, password, key, chain, count, others, others_count, None, 0)
    signing = gnutls.new("privkey")
    gnutls.call("privkey_import_x509", signing, key, 0)
    return tuple(HANDLE(chain[place]) for place in range(count.value)), signing


def _why_not(gnutls: Gnutls, file: c_void_p, password: bytes | None, error: GnutlsError, *, is_sure: bool) -> Problem:
    """Why the certificate and the key of a file could not be read (error, from _chain_and_key).

    If the password cannot be checked, what cannot be read is taken for a wrong one: it is what happens most.
    """
    try:
        contents = _contents(gnutls, file, password)
    except GnutlsError:
        return Problem.UNREADABLE if is_sure else Problem.PASSWORD
    if BAG_CERTIFICATE not in contents:
        return Problem.UNREADABLE
    if error.code == E_REQUESTED_DATA_NOT_AVAILABLE:  # There is no key, or it is that of another certificate.
        return Problem.NO_KEY
    # The key is there, but cannot be read: with the right password, GnuTLS does not know its kind.
    return Problem.UNKNOWN_KEY if is_sure else Problem.PASSWORD


def _contents(gnutls: Gnutls, file: c_void_p, password: bytes | None) -> set[int]:
    """The kinds of what a file holds.

    Raises:
        GnutlsError: some of it cannot be read.
    """
    found: set[int] = set()
    for place in itertools.count():
        bag = gnutls.new("pkcs12_bag")
        try:
            gnutls.call("pkcs12_get_bag", file, place, bag)
        except GnutlsError as error:
            if error.code == E_REQUESTED_DATA_NOT_AVAILABLE:  # There are no more.
                break
            raise
        if gnutls.call("pkcs12_bag_get_type", bag, 0) == BAG_ENCRYPTED:
            gnutls.call("pkcs12_bag_decrypt", bag, password)
        count = gnutls.call("pkcs12_bag_get_count", bag)
        found.update(gnutls.call("pkcs12_bag_get_type", bag, inside) for inside in range(count))
    return found


def _is_for_signing(gnutls: Gnutls, certificate: c_void_p) -> bool:
    """Whether a certificate is for signing, or does not say what it is for (RFC 5280, 4.2.1.3)."""
    usage, is_critical = c_uint(), c_uint()
    try:
        gnutls.call("x509_crt_get_key_usage", certificate, usage, is_critical)
    except GnutlsError as error:
        return error.code == E_REQUESTED_DATA_NOT_AVAILABLE
    return bool(usage.value & (KEY_DIGITAL_SIGNATURE | KEY_NON_REPUDIATION))
