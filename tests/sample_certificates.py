"""Made-up certificates, with their keys, and the files that hold them: made by GnuTLS while the tests run.

They sign for real, but no one trusts them: their authorities are made up too, and no key is kept.
"""

import functools
import hashlib
import hmac
from collections.abc import Sequence
from ctypes import POINTER, c_char_p, c_int, c_int64, c_size_t, c_uint, c_void_p
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from penfold.signing.gnutls import (
    DATUM,
    DIG_SHA256,
    FMT_DER,
    HANDLE,
    KEY_DIGITAL_SIGNATURE,
    KEY_NON_REPUDIATION,
    NEW,
    PK_ECDSA,
    PK_RSA,
    PK_RSA_PSS,
    Datum,
    Gnutls,
)
from tests.sample_signatures import DATA, integer, octets, oid, sequence

PASSWORD = "contraseña €"
HOLDER = "Ana Pérez"
AUTHORITY = "Autoridad de prueba"
# gnutls.h and x509.h: what is only used to make certificates.
PK_ED25519 = 7
KEY_ENCIPHERMENT = 32
KEY_CERT_SIGN = 4
FMT_PEM = 1
PLAIN = 1
OLD_ENCRYPTION = 1 << 1  # Triple DES, with SHA-1.
OLDER_ENCRYPTION = 1 << 3  # RC2 of 40 bits.
ENCRYPTION = 1 << 7  # AES of 256 bits.
MAC_SHA1 = 3
MAC_SHA256 = 6
KEY_BAG = "1.2.840.113549.1.12.10.1.1"
ENCRYPTED_KEY_BAG = "1.2.840.113549.1.12.10.1.2"
SHA1 = "1.3.14.3.2.26"
NULL = b"\x05\x00"
# Each kind of key, with its size; the curves, as GNUTLS_CURVE_TO_BITS says them, by their place in gnutls_ecc_curve_t.
KEYS = {
    "rsa": (PK_RSA, 2048),
    "rsa-pss": (PK_RSA_PSS, 2048),
    "p-256": (PK_ECDSA, 1 << 31 | 2),
    "p-384": (PK_ECDSA, 1 << 31 | 3),
    "p-521": (PK_ECDSA, 1 << 31 | 4),
    "ed25519": (PK_ED25519, 256),
}

FUNCTIONS: dict[str, tuple[type, ...]] = {
    "gnutls_x509_privkey_init": (NEW,),
    "gnutls_x509_privkey_generate": (HANDLE, c_int, c_uint, c_uint),
    "gnutls_x509_privkey_export2_pkcs8": (HANDLE, c_int, c_char_p, c_uint, DATUM),
    "gnutls_x509_crt_set_version": (HANDLE, c_uint),
    "gnutls_x509_crt_set_serial": (HANDLE, c_char_p, c_size_t),
    "gnutls_x509_crt_set_activation_time": (HANDLE, c_int64),
    "gnutls_x509_crt_set_expiration_time": (HANDLE, c_int64),
    "gnutls_x509_crt_set_dn": (HANDLE, c_char_p, POINTER(c_char_p)),
    "gnutls_x509_crt_set_key": (HANDLE, HANDLE),
    "gnutls_x509_crt_set_key_usage": (HANDLE, c_uint),
    "gnutls_x509_crt_set_key_purpose_oid": (HANDLE, c_char_p, c_uint),
    "gnutls_x509_crt_set_basic_constraints": (HANDLE, c_uint, c_int),
    "gnutls_x509_crt_sign2": (HANDLE, HANDLE, HANDLE, c_int, c_uint),
    "gnutls_pkcs12_bag_set_crt": (HANDLE, HANDLE),
    "gnutls_pkcs12_bag_set_privkey": (HANDLE, HANDLE, c_char_p, c_uint),
    "gnutls_pkcs12_bag_encrypt": (HANDLE, c_char_p, c_uint),
    "gnutls_pkcs12_set_bag": (HANDLE, HANDLE),
    "gnutls_pkcs12_generate_mac2": (HANDLE, c_int, c_char_p),
    "gnutls_pkcs12_export2": (HANDLE, c_int, DATUM),
}


@functools.cache
def gnutls() -> Gnutls:
    """GnuTLS, also with the functions that make certificates."""
    loaded = Gnutls()
    for name, arguments in FUNCTIONS.items():
        function = getattr(loaded.library, name)
        function.restype = c_int
        function.argtypes = arguments
    return loaded


@dataclass(frozen=True)
class MadeCertificate:
    """A certificate and its key, as GnuTLS has them, with those of its authorities up to the one signed by itself."""

    certificate: c_void_p
    key: c_void_p
    authorities: tuple["MadeCertificate", ...] = ()

    def encoded(self) -> bytes:
        """The certificate as it is written (DER)."""
        return gnutls().encoded(self.certificate)

    def as_text(self) -> bytes:
        """The certificate, its key and the certificates of its authorities, in text (PEM), as OpenSSL takes them."""
        written = [Datum() for _each in range(2 + len(self.authorities))]
        gnutls().call("x509_privkey_export2_pkcs8", self.key, FMT_PEM, None, PLAIN, written[0])
        for made, place in zip((self, *self.authorities), written[1:], strict=True):
            gnutls().call("x509_crt_export2", made.certificate, FMT_PEM, place)
        return b"".join(map(gnutls().taken, written))


def make_certificate(  # noqa: PLR0913 (each thing a certificate may say)
    name: str = f"CN={HOLDER},O=Empresa de prueba,C=ES",
    *,
    kind: str = "p-256",
    usage: int | None = KEY_DIGITAL_SIGNATURE | KEY_NON_REPUDIATION,
    purposes: Sequence[str] = (),
    is_critical: bool = True,
    starts: timedelta = timedelta(days=-30),
    ends: timedelta = timedelta(days=365),
    authority: MadeCertificate | None = None,
    is_authority: bool = False,
) -> MadeCertificate:
    """A certificate for a name, given by an authority or, without one, by itself.

    When it starts and stops being valid is counted from now. Without a usage, it does not say what it is for; with
    purposes, it says that it is only for them, and whether that is critical.
    """
    call = gnutls().call
    key, made = gnutls().new("x509_privkey"), gnutls().new("x509_crt")
    algorithm, bits = KEYS[kind]
    call("x509_privkey_generate", key, algorithm, bits, 0)
    now = datetime.now(UTC)
    serial = now.strftime("%H%M%S%f").encode()
    call("x509_crt_set_version", made, 3)
    call("x509_crt_set_serial", made, serial, len(serial))
    call("x509_crt_set_activation_time", made, int((now + starts).timestamp()))
    call("x509_crt_set_expiration_time", made, int((now + ends).timestamp()))
    call("x509_crt_set_dn", made, name.encode(), None)
    call("x509_crt_set_key", made, key)
    call("x509_crt_set_basic_constraints", made, int(is_authority), -1)
    if usage is not None:
        call("x509_crt_set_key_usage", made, usage)
    for purpose in purposes:
        call("x509_crt_set_key_purpose_oid", made, purpose.encode(), int(is_critical))
    issuer = authority or MadeCertificate(made, key)
    call("x509_crt_sign2", made, issuer.certificate, issuer.key, DIG_SHA256, 0)
    return MadeCertificate(made, key, () if authority is None else (authority, *authority.authorities))


@functools.cache
def authority() -> MadeCertificate:
    """The made-up authority that gives certificates: another one, above it, gave it its own."""
    top = make_certificate("CN=Raíz de prueba,O=Entidad de prueba,C=ES", usage=KEY_CERT_SIGN, is_authority=True)
    name = f"CN={AUTHORITY},O=Entidad de prueba,C=ES"
    return make_certificate(name, usage=KEY_CERT_SIGN, authority=top, is_authority=True)


@functools.cache
def certificate(kind: str = "p-256") -> MadeCertificate:
    """A certificate of Ana Pérez's, given by the made-up authority, with a kind of key."""
    return make_certificate(kind=kind, authority=authority())


def certificate_file(  # noqa: PLR0913 (each thing a file may lack or have otherwise)
    path: Path,
    made: MadeCertificate | None = None,
    password: str = PASSWORD,
    *,
    certificates: Sequence[MadeCertificate] | None = None,
    has_key: bool = True,
    has_mac: bool = True,
    encryption: int = ENCRYPTION,
    mac: int = MAC_SHA256,
) -> Path:
    """Write a certificate file (PKCS #12) with a certificate, Ana Pérez's by default; return its path.

    It has its key and the certificates of its authorities, unless others are given.
    """
    call = gnutls().call
    made = made or certificate()
    secret = password.encode()
    file, bag = gnutls().new("pkcs12"), gnutls().new("pkcs12_bag")
    certificates = (made, *made.authorities) if certificates is None else certificates
    for each in certificates:
        call("pkcs12_bag_set_crt", bag, each.certificate)
    if certificates:
        call("pkcs12_bag_encrypt", bag, secret, encryption)
        call("pkcs12_set_bag", file, bag)
    if has_key:
        bag = gnutls().new("pkcs12_bag")
        call("pkcs12_bag_set_privkey", bag, made.key, secret, encryption)
        call("pkcs12_set_bag", file, bag)
    call("pkcs12_generate_mac2", file, mac, secret)
    written = Datum()
    call("pkcs12_export2", file, FMT_DER, written)
    encoded = gnutls().taken(written)
    path.write_bytes(encoded if has_mac else without_mac(encoded))
    return path


def without_mac(file: bytes) -> bytes:
    """A certificate file without what its password is checked with, which it may lack.

    PFX ::= SEQUENCE { version, authSafe ContentInfo, macData MacData OPTIONAL }, the first and the second with headers
    of four bytes, and the version, of three.
    """
    end = 11 + int.from_bytes(file[9:11])
    return sequence(file[4:end])


def plain_file(path: Path, made: MadeCertificate | None = None) -> Path:
    """Write a certificate file with nothing encrypted, which needs no password; return its path.

    It is also the fastest to open: GnuTLS makes opening what it encrypts slow on purpose.
    """
    call = gnutls().call
    made = made or certificate()
    file = gnutls().new("pkcs12")
    certificates, key = gnutls().new("pkcs12_bag"), gnutls().new("pkcs12_bag")
    for each in (made, *made.authorities):
        call("pkcs12_bag_set_crt", certificates, each.certificate)
    call("pkcs12_bag_set_privkey", key, made.key, None, PLAIN)
    for bag in (certificates, key):
        call("pkcs12_set_bag", file, bag)
    call("pkcs12_generate_mac2", file, MAC_SHA256, b"")
    written = Datum()
    call("pkcs12_export2", file, FMT_DER, written)
    # GnuTLS says of the key that it is encrypted, though it is not.
    encoded = without_mac(gnutls().taken(written))
    path.write_bytes(encoded.replace(oid(ENCRYPTED_KEY_BAG), oid(KEY_BAG)))
    return path


def file_without_password(path: Path) -> Path:
    """Write a certificate file with no password at all, which is not an empty one (RFC 7292, appendix B): GnuTLS reads
    them, but does not write them. Return its path.
    """  # noqa: D205 (the summary does not fit in one line)
    file = plain_file(path).read_bytes()
    # What is checked is what the ContentInfo has, up to the end of the file, behind the type of data it is and two
    # headers of four bytes.
    kind = oid(DATA)
    checked = file[file.index(kind) + len(kind) + 8 :]
    salt = b"12345678"
    # The key of the check, derived once: 64 bytes that say what it is for, the salt repeated up to 64, and no password.
    key = hashlib.sha1(b"\x03" * 64 + salt * 8, usedforsecurity=False).digest()
    digest = hmac.digest(key, checked, "sha1")
    mac = sequence(sequence(sequence(oid(SHA1), NULL), octets(digest)), octets(salt), integer(b"\x01"))
    path.write_bytes(sequence(file[4:], mac))
    return path
