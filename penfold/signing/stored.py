"""Signing with a certificate the system keeps (penfold/system/certificate_stores.py): what there is, and opening one.

Its key stays in its store, which signs. Only the process apart that signs (worker.py) opens them.
"""

from ctypes import c_uint

from penfold.errors import CertificateStoreError
from penfold.signing.gnutls import PK_ECDSA, PK_RSA, PK_RSA_PSS, Datum, Gnutls, GnutlsError, datum
from penfold.signing.opened import SIGNING_KEYS, OpenedCertificate, Problem, Unusable, is_for_signing
from penfold.system.certificate_stores import open_store
from penfold.system.shared.stored_certificates import Scheme

# What a hash takes (SHA-256): Penfold signs with no other. For RSA without PSS, GnuTLS gives it behind what says which
# hash it is (DigestInfo: RFC 8017, 9.2, note 1).
HASH_LENGTH = 32
HASH_NAME = bytes.fromhex("3031 300d 0609 608648016503040201 0500 0420")
SCHEMES = {PK_RSA: Scheme.RSA, PK_RSA_PSS: Scheme.RSA_PSS, PK_ECDSA: Scheme.ECDSA}


def certificates_in(gnutls: Gnutls, place: str) -> tuple[list[tuple[bytes, bool]], bool]:
    """The certificates for signing of a store, each with whether its key is of a kind that signs; and if it is locked.

    Raises:
        CertificateStoreError: it cannot be read.
    """
    store = open_store(place)
    found = []
    for encoded in store.certificates():
        try:
            certificate = gnutls.certificate(encoded)
            if is_for_signing(gnutls, certificate):
                found.append((encoded, _algorithm_and_bits(gnutls, encoded)[0] in SIGNING_KEYS))
        except GnutlsError:
            continue  # One that GnuTLS cannot read could not sign either.
    return found, store.is_locked


def open_stored(gnutls: Gnutls, place: str, encoded: bytes, password: str, window: int) -> OpenedCertificate:
    """Open a certificate of a store, with the password of the store, if it has one.

    What the key needs to sign, the system may ask for on top of a window (CertificateStore.key).

    Raises:
        Unusable: it cannot be used to sign: the password is not that, or its key is of another kind.
        CertificateStoreError: it is no longer there, or cannot be read.
        GnutlsError: GnuTLS failed in a way not expected.
    """
    algorithm, bits = _algorithm_and_bits(gnutls, encoded)
    if algorithm not in SIGNING_KEYS:
        raise Unusable(Problem.UNKNOWN_KEY)
    store = open_store(place)
    if store.is_locked and not store.unlock(password):
        raise Unusable(Problem.PASSWORD)
    key = store.key(encoded, window)

    def sign_hash(_algorithm: int, hashed: bytes) -> bytes:
        name = HASH_NAME if algorithm == PK_RSA else b""
        if not hashed.startswith(name) or len(hashed) != len(name) + HASH_LENGTH:
            message = "only SHA-256 hashes are signed"
            raise CertificateStoreError(message)
        signature = key.sign(hashed.removeprefix(name), SCHEMES[algorithm])
        return _two_numbers(gnutls, signature) if algorithm == PK_ECDSA else signature

    signer, *authorities = [gnutls.certificate(each) for each in key.chain]
    chain = [each for each in authorities if not gnutls.call("x509_crt_check_issuer", each, each)]
    return OpenedCertificate((signer, *chain), algorithm, bits, sign_hash)


def _algorithm_and_bits(gnutls: Gnutls, encoded: bytes) -> tuple[int, int]:
    """The kind of the key of a certificate (gnutls_pk_algorithm_t) and its size.

    Raises:
        GnutlsError: it cannot be read.
    """
    bits = c_uint()
    return gnutls.call("x509_crt_get_pk_algorithm", gnutls.certificate(encoded), bits), bits.value


def _two_numbers(gnutls: Gnutls, signature: bytes) -> bytes:
    """The signature of an elliptic curve as a CMS has it (Ecdsa-Sig-Value, RFC 3279, 2.2.3), from its two numbers.

    Raises:
        GnutlsError: it could not be written.
    """
    half = len(signature) // 2
    first, second = (number.lstrip(b"\0") or b"\0" for number in (signature[:half], signature[half:]))
    written = Datum()
    gnutls.call("encode_rs_value", written, datum(first), datum(second))
    return gnutls.taken(written)
