"""GnuTLS, the library that opens certificate files and makes signatures, as Python calls it (ctypes).

Only the process apart that signs (worker.py) loads it. It is used to open a certificate file, read a certificate, sign,
build and check that same signature, check its timestamp, and encrypt what signing adds to a PDF with a password: never
to connect, nor to decide whether a certificate can be trusted.

What each function takes and returns is as GnuTLS's own headers say (gnutls.h, x509.h, abstract.h, crypto.h, pkcs12.h,
pkcs7.h): a mistake there would not raise an error but break the process.

What GnuTLS gives is not freed: the process opens one certificate, signs with it and ends, and its memory goes with it.
"""

import ctypes
from ctypes import CFUNCTYPE, POINTER, c_char_p, c_int, c_size_t, c_uint, c_void_p

from penfold.system.own_processes import load_gnutls

# gnutls.h: the errors told apart.
E_REQUESTED_DATA_NOT_AVAILABLE = -56
E_INTERNAL_ERROR = -59
E_MAC_VERIFY_FAILED = -100
# gnutls.h: how the data of a certificate is written (gnutls_x509_crt_fmt_t), and the algorithms.
FMT_DER = 0
DIG_SHA256 = 6
PK_RSA = 1
PK_ECDSA = 4
PK_RSA_PSS = 6
# gnutls.h: AES with its blocks chained (CBC), by the bytes of its key (gnutls_cipher_algorithm_t).
AES_CBC = {16: 4, 32: 5}
# gnutls.h: what a certificate says its key is for.
KEY_DIGITAL_SIGNATURE = 128
KEY_NON_REPUDIATION = 64


class Datum(ctypes.Structure):
    """gnutls_datum_t: some bytes, by where they are in memory and how many."""

    _fields_ = (("data", c_void_p), ("size", c_uint))

    def value(self) -> bytes:
        """A copy of the bytes."""
        return ctypes.string_at(self.data, self.size) if self.size else b""


def datum(value: bytes) -> Datum:
    """Some bytes as GnuTLS takes them, which it does not change."""
    kept = ctypes.create_string_buffer(value, len(value))
    given = Datum(ctypes.addressof(kept), len(value))
    # The bytes last as long as what says where they are.
    given.kept = kept
    return given


# What GnuTLS makes, only known by where it is; and what takes the place of one it is to make.
HANDLE = c_void_p
NEW = POINTER(c_void_p)
DATUM = POINTER(Datum)
NUMBER = POINTER(c_uint)

# Where a function of Penfold's that GnuTLS calls is given some bytes, or has to give them.
type DatumPlace = ctypes._Pointer[Datum]

# abstract.h: gnutls_privkey_sign_hash_func(key, algorithm, userdata, flags, hash, signature) and
# gnutls_privkey_info_func(key, flags, userdata).
SIGN_HASH = CFUNCTYPE(c_int, HANDLE, c_int, c_void_p, c_uint, DATUM, DATUM)
KEY_INFO = CFUNCTYPE(c_int, HANDLE, c_uint, c_void_p)
# gnutls.h: gnutls_alloc_function and gnutls_free_function.
_ALLOCATE = CFUNCTYPE(c_void_p, c_size_t)
_FREE = CFUNCTYPE(None, c_void_p)

# What each function returns, almost always 0 or an error (less than 0), and what it takes.
_FUNCTIONS: dict[str, tuple[type | None, tuple[type, ...]]] = {
    "gnutls_strerror_name": (c_char_p, (c_int,)),
    # x509.h
    "gnutls_x509_crt_init": (c_int, (NEW,)),
    "gnutls_x509_crt_import": (c_int, (HANDLE, DATUM, c_int)),
    "gnutls_x509_crt_get_pk_algorithm": (c_int, (HANDLE, NUMBER)),
    "gnutls_x509_crt_check_issuer": (c_uint, (HANDLE, HANDLE)),
    "gnutls_x509_crt_get_key_purpose_oid": (c_int, (HANDLE, c_uint, c_char_p, POINTER(c_size_t), NUMBER)),
    "gnutls_x509_crt_export2": (c_int, (HANDLE, c_int, DATUM)),
    "gnutls_x509_crt_get_key_usage": (c_int, (HANDLE, NUMBER, NUMBER)),
    # pkcs12.h
    "gnutls_pkcs12_init": (c_int, (NEW,)),
    "gnutls_pkcs12_import": (c_int, (HANDLE, DATUM, c_int, c_uint)),
    "gnutls_pkcs12_verify_mac": (c_int, (HANDLE, c_char_p)),
    "gnutls_pkcs12_get_bag": (c_int, (HANDLE, c_int, HANDLE)),
    "gnutls_pkcs12_bag_init": (c_int, (NEW,)),
    "gnutls_pkcs12_bag_get_type": (c_int, (HANDLE, c_uint)),
    "gnutls_pkcs12_bag_get_count": (c_int, (HANDLE,)),
    "gnutls_pkcs12_bag_decrypt": (c_int, (HANDLE, c_char_p)),
    "gnutls_pkcs12_simple_parse": (
        c_int,
        (HANDLE, c_char_p, NEW, POINTER(NEW), NUMBER, POINTER(NEW), NUMBER, NEW, c_uint),
    ),
    # abstract.h
    "gnutls_privkey_init": (c_int, (NEW,)),
    "gnutls_privkey_import_x509": (c_int, (HANDLE, HANDLE, c_uint)),
    "gnutls_privkey_import_ext4": (
        c_int,
        (HANDLE, c_void_p, c_void_p, SIGN_HASH, c_void_p, c_void_p, KEY_INFO, c_uint),
    ),
    "gnutls_privkey_get_pk_algorithm": (c_int, (HANDLE, NUMBER)),
    "gnutls_privkey_sign_hash2": (c_int, (HANDLE, c_int, c_uint, DATUM, DATUM)),
    # crypto.h
    "gnutls_encode_rs_value": (c_int, (DATUM, DATUM, DATUM)),
    "gnutls_cipher_init": (c_int, (NEW, c_int, DATUM, DATUM)),
    "gnutls_cipher_encrypt2": (c_int, (HANDLE, c_void_p, c_size_t, c_void_p, c_size_t)),
    # pkcs7.h
    "gnutls_pkcs7_init": (c_int, (NEW,)),
    "gnutls_pkcs7_import": (c_int, (HANDLE, DATUM, c_int)),
    "gnutls_pkcs7_export2": (c_int, (HANDLE, c_int, DATUM)),
    "gnutls_pkcs7_set_crt": (c_int, (HANDLE, HANDLE)),
    "gnutls_pkcs7_add_attr": (c_int, (NEW, c_char_p, DATUM, c_uint)),
    "gnutls_pkcs7_sign": (c_int, (HANDLE, HANDLE, HANDLE, DATUM, HANDLE, HANDLE, c_int, c_uint)),
    "gnutls_pkcs7_get_crt_count": (c_int, (HANDLE,)),
    "gnutls_pkcs7_get_crt_raw2": (c_int, (HANDLE, c_uint, DATUM)),
    "gnutls_pkcs7_verify_direct": (c_int, (HANDLE, HANDLE, c_uint, DATUM, c_uint)),
}


class GnutlsError(Exception):
    """A function of GnuTLS failed."""

    def __init__(self, code: int, name: str) -> None:
        """Keep the error GnuTLS gave: its number and its name ("GNUTLS_E_…"), nothing of what it was given."""
        super().__init__(name)
        self.code = code


class Gnutls:
    """GnuTLS, loaded and ready to be called."""

    def __init__(self) -> None:
        """Load it.

        Raises:
            OSError: it is not there.
            AttributeError: it lacks a function: it is older than the ones Penfold supports.
        """
        self.library = load_gnutls()
        for name, (result, arguments) in _FUNCTIONS.items():
            function = getattr(self.library, name)
            function.restype = result
            function.argtypes = arguments
        # The functions with which GnuTLS takes and gives back memory are variables of its own.
        self._allocate = _ALLOCATE(c_void_p.in_dll(self.library, "gnutls_malloc").value or 0)
        self._free = _FREE(c_void_p.in_dll(self.library, "gnutls_free").value or 0)

    def call(self, function: str, *arguments: object) -> int:
        """Call a function, by its name without "gnutls_"; what it returns, if it did not fail.

        Raises:
            GnutlsError: it failed.
        """
        result: int = getattr(self.library, f"gnutls_{function}")(*arguments)
        if result < 0:
            raise GnutlsError(result, self.library.gnutls_strerror_name(result).decode())
        return result

    def new(self, kind: str) -> c_void_p:
        """Something new of a kind GnuTLS has ("pkcs7"), empty.

        Raises:
            GnutlsError: it could not be made.
        """
        made = HANDLE()
        self.call(f"{kind}_init", made)
        return made

    def give(self, value: bytes, place: Datum) -> None:
        """Put some bytes in memory GnuTLS can free, as it does with what it is answered."""
        address = self._allocate(len(value))
        if not address:
            raise MemoryError
        ctypes.memmove(address, value, len(value))
        place.data, place.size = address, len(value)

    def taken(self, given: Datum) -> bytes:
        """The bytes GnuTLS gave, which it no longer has to keep."""
        value = given.value()
        self._free(given.data)
        return value

    def encrypted(self, key: bytes, first: bytes, data: bytes) -> bytes:
        """Some whole blocks encrypted with AES, chained (CBC), with the block that goes before the first.

        Raises:
            GnutlsError: the key, or the blocks, do not have the bytes they should.
        """
        cipher = HANDLE()
        self.call("cipher_init", cipher, AES_CBC.get(len(key), 0), datum(key), datum(first))
        encrypted = ctypes.create_string_buffer(len(data))
        self.call("cipher_encrypt2", cipher, data, len(data), encrypted, len(data))
        return encrypted.raw

    def certificate(self, encoded: bytes) -> c_void_p:
        """A certificate, from how it is written (DER).

        Raises:
            GnutlsError: it could not be read.
        """
        read = self.new("x509_crt")
        self.call("x509_crt_import", read, datum(encoded), FMT_DER)
        return read

    def encoded(self, certificate: c_void_p) -> bytes:
        """A certificate as it is written (DER).

        Raises:
            GnutlsError: it could not be written.
        """
        written = Datum()
        self.call("x509_crt_export2", certificate, FMT_DER, written)
        return self.taken(written)
