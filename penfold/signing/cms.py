"""The signature itself: a CMS SignedData (RFC 5652) as PAdES asks (ETSI EN 319 142-1), built by GnuTLS.

It does not hold what it signs, only its hash (SHA-256). It says which certificate signs (signing-certificate-v2, RFC
5035), and comes with it and those of its authorities. The time stated is not in it but in the PDF (/M), as PAdES asks.

A timestamp goes in the signature once it is made, as it is the timestamp of its value. GnuTLS cannot add it to a
signature built: it is built again. The key is used only once: with an elliptic curve, signing again would give
another value, which would not be that of the timestamp.

Only the process apart that signs (worker.py) builds them.
"""

import ctypes
import hashlib
import itertools
from ctypes import c_size_t, c_uint, c_void_p

from penfold.errors import CertificateStoreError
from penfold.signing.gnutls import (
    DIG_SHA256,
    E_INTERNAL_ERROR,
    E_REQUESTED_DATA_NOT_AVAILABLE,
    FMT_DER,
    HANDLE,
    KEY_INFO,
    SIGN_HASH,
    Datum,
    DatumPlace,
    Gnutls,
    GnutlsError,
    datum,
)
from penfold.signing.opened import OpenedCertificate

# The attributes added to the signature: which certificate signs, and the timestamp (RFC 3161, appendix A).
SIGNING_CERTIFICATE_V2 = b"1.2.840.113549.1.9.16.2.47"
TIMESTAMP_TOKEN = b"1.2.840.113549.1.9.16.2.14"
# pkcs7.h: the certificate that signs, with the signature.
PKCS7_INCLUDE_CERT = 1 << 2
# What the certificate that signs a timestamp says it is for, and nothing else (RFC 3161, 2.3), and the most that such a
# name takes.
TIME_STAMPING = b"1.3.6.1.5.5.7.3.8"
LONGEST_OID = 256
# abstract.h: what GnuTLS asks of a key that is not its own.
PRIVKEY_INFO_PK_ALGO = 1
PRIVKEY_INFO_SIGN_ALGO = 1 << 1
PRIVKEY_INFO_HAVE_SIGN_ALGO = 1 << 2
PRIVKEY_INFO_PK_ALGO_BITS = 1 << 3
# What the hash of the certificate that signs goes in (DER, ITU-T X.690): SigningCertificateV2 ::= SEQUENCE { certs
# SEQUENCE OF ESSCertIDv2 }; ESSCertIDv2 ::= SEQUENCE { certHash OCTET STRING }, whose hash, if none is named, is
# SHA-256: three sequences, one in another, and the 32 bytes.
SIGNING_CERTIFICATE_START = bytes.fromhex("3026 3024 3022 0420")


class CmsSignature:
    """The signature of some bytes with a certificate, built as many times as needed: its key is only used once."""

    def __init__(self, gnutls: Gnutls, certificate: OpenedCertificate, covered: Datum) -> None:
        """Sign.

        Raises:
            GnutlsError: it could not be done.
            CertificateStoreError: the system, which has the key, could not sign.
        """
        self._gnutls = gnutls
        self._certificate = certificate
        self._signed_hash: tuple[int, bytes] | None = None
        self.value = b""
        # Why the key could not sign, which GnuTLS cannot be told.
        self._failure: CertificateStoreError | None = None
        # What GnuTLS calls has to last as long as the key that has it.
        self._functions = (SIGN_HASH(self._sign_hash), KEY_INFO(self._key_info))
        self._key = gnutls.new("privkey")
        gnutls.call("privkey_import_ext4", self._key, None, None, self._functions[0], None, None, self._functions[1], 0)
        try:
            self.encoded = self._build(covered)
        except GnutlsError as error:
            raise self._failure or error from error

    def with_timestamp(self, covered: Datum, token: bytes) -> bytes:
        """The same signature of the same bytes, with the timestamp of its value (a TimeStampToken).

        Raises:
            GnutlsError: it could not be done, also because the bytes are not the same.
        """
        return self._build(covered, token)

    def _build(self, covered: Datum, token: bytes | None = None) -> bytes:
        """The signature as it goes in a PDF (DER), with a timestamp if given."""
        call = self._gnutls.call
        signer, *authorities = self._certificate.chain
        signed, unsigned = HANDLE(), HANDLE()
        call("pkcs7_add_attr", signed, SIGNING_CERTIFICATE_V2, datum(self._signing_certificate()), 0)
        if token is not None:
            call("pkcs7_add_attr", unsigned, TIMESTAMP_TOKEN, datum(token), 0)
        built = self._gnutls.new("pkcs7")
        call("pkcs7_sign", built, signer, self._key, covered, signed, unsigned, DIG_SHA256, PKCS7_INCLUDE_CERT)
        for authority in authorities:
            call("pkcs7_set_crt", built, authority)
        written = Datum()
        call("pkcs7_export2", built, FMT_DER, written)
        return self._gnutls.taken(written)

    def _signing_certificate(self) -> bytes:
        """Which certificate signs, as the signature says it."""
        encoded = self._gnutls.encoded(self._certificate.chain[0])
        return SIGNING_CERTIFICATE_START + hashlib.sha256(encoded).digest()

    def _sign_hash(
        self,
        _key: int,
        algorithm: int,
        _userdata: int | None,
        _flags: int,
        hashed: DatumPlace,
        signature: DatumPlace,
    ) -> int:
        """Sign the hash GnuTLS gives, the first time; from then on, answer the same, if the hash is the same."""
        asked = (algorithm, hashed.contents.value())
        if self._signed_hash is None:
            try:
                self.value = self._certificate.sign_hash(*asked)
            except GnutlsError as error:
                return error.code
            except CertificateStoreError as error:
                self._failure = error
                return E_INTERNAL_ERROR
            self._signed_hash = asked
        elif asked != self._signed_hash:
            return E_INTERNAL_ERROR
        self._gnutls.give(self.value, signature.contents)
        return 0

    def _key_info(self, _key: int, asked: int, _userdata: int | None) -> int:
        """What GnuTLS asks of the key: its kind, its size, or whether it signs with an algorithm (any of its kind)."""
        answers = {
            PRIVKEY_INFO_PK_ALGO: self._certificate.algorithm,
            PRIVKEY_INFO_SIGN_ALGO: 0,  # None in particular.
            PRIVKEY_INFO_HAVE_SIGN_ALGO: 1,
            PRIVKEY_INFO_PK_ALGO_BITS: self._certificate.bits,
        }
        # The algorithm asked about, if any, goes in the upper bits.
        return next((answer for question, answer in answers.items() if asked & question), -1)


def is_good(gnutls: Gnutls, signature: bytes, signer: c_void_p, covered: Datum) -> bool:
    """Whether a signature is that of a certificate over some bytes; whether to trust the certificate is not looked at.

    The certificate is said, not taken from the signature, where it may come behind those of its authorities.
    """
    try:
        read = gnutls.new("pkcs7")
        gnutls.call("pkcs7_import", read, datum(signature), FMT_DER)
        gnutls.call("pkcs7_verify_direct", read, signer, 0, covered, 0)
    except GnutlsError:
        return False
    return True


def is_timestamp_good(gnutls: Gnutls, token: bytes) -> bool:
    """Whether a timestamp (a TimeStampToken) is signed with one of the certificates that it brings, for that use.

    As with any other, whether to trust that certificate is not looked at.
    """
    try:
        read = gnutls.new("pkcs7")
        gnutls.call("pkcs7_import", read, datum(token), FMT_DER)
        count = gnutls.call("pkcs7_get_crt_count", read)
    except GnutlsError:
        return False
    return any(_is_stamped_with(gnutls, read, place) for place in range(count))


def _is_stamped_with(gnutls: Gnutls, token: c_void_p, place: int) -> bool:
    """Whether a timestamp is signed with the certificate that has this place in it, which is only for that use."""
    try:
        encoded = Datum()
        gnutls.call("pkcs7_get_crt_raw2", token, place, encoded)
        certificate = gnutls.certificate(gnutls.taken(encoded))
        # Only for that, and in a way that no program may overlook (critical): others do not take it otherwise.
        if _purposes(gnutls, certificate) != [(TIME_STAMPING, True)]:
            return False
        # Without other bytes, those that the signature has in it.
        gnutls.call("pkcs7_verify_direct", token, certificate, 0, None, 0)
    except GnutlsError:
        return False
    return True


def _purposes(gnutls: Gnutls, certificate: c_void_p) -> list[tuple[bytes, bool]]:
    """What a certificate says that it is for (extKeyUsage: RFC 5280, 4.2.1.12); nothing if it does not say.

    Each, with whether it is critical: not to be overlooked by whoever does not know it.

    Raises:
        GnutlsError: it cannot be read.
    """
    found: list[tuple[bytes, bool]] = []
    for place in itertools.count():
        purpose, size, is_critical = ctypes.create_string_buffer(LONGEST_OID), c_size_t(LONGEST_OID), c_uint()
        try:
            gnutls.call("x509_crt_get_key_purpose_oid", certificate, place, purpose, size, is_critical)
        except GnutlsError as error:
            if error.code == E_REQUESTED_DATA_NOT_AVAILABLE:  # There are no more.
                break
            raise
        found.append((purpose.value, bool(is_critical.value)))
    return found
