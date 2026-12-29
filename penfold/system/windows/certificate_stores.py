"""The certificates Windows keeps for the user, to sign with them: those of the "Personal" store of certmgr.

A key may be in the computer, in a card or in a chip of it. It never comes here: Windows signs with it, and asks the
user for what it needs, a PIN or a password, in a window of its own, on top of Penfold's. The certificates are only
read: nothing in the store changes, and the network is not used to look for those of their authorities.

There are two kinds of keys: those of now, which Windows signs with by its "next generation" functions (CNG), and the
old ones, which only sign with RSA, as PKCS #1 says (CAPI).
"""

import ctypes
import sys
from ctypes import c_size_t
from ctypes.wintypes import BOOL, DWORD, HWND

from penfold.errors import CertificateStoreError
from penfold.system.shared.stored_certificates import CertificateStore, Scheme, StoredKey
from penfold.system.windows import crypto

# Only for Windows, where penfold/system/ picks it: checking the types for Linux skips the rest of this file.
assert sys.platform == "win32"

# The store with the user's own certificates, as Windows calls it.
PERSONAL_STORE = "MY"
# wincrypt.h: a store of the system by its name (CERT_STORE_PROV_SYSTEM_W), and of the user, only to be read.
SYSTEM_STORE = 10
OF_THE_USER = 1 << 16
ONLY_READ = 0x8000
# Where the key of a certificate is (CERT_KEY_PROV_INFO_PROP_ID): those that have it can sign.
KEY_PLACE = 2
# CertGetCertificateChain: the authorities are only looked for in the computer.
CHAIN_CACHE_ONLY_URL_RETRIEVAL = 0x4
CHAIN_DISABLE_AUTH_ROOT_AUTO_UPDATE = 0x100
CHAIN_DISABLE_AIA = 0x2000
WITHOUT_NETWORK = CHAIN_CACHE_ONLY_URL_RETRIEVAL | CHAIN_DISABLE_AUTH_ROOT_AUTO_UPDATE | CHAIN_DISABLE_AIA
# CryptAcquireCertificatePrivateKey: as a key of now, if it can be, or as an old one; and on top of which window to ask.
ACQUIRING = 0x20000
WITH_WINDOW = 0x80
NEW_KEY = 0xFFFFFFFF
# bcrypt.h and ncrypt.h: how RSA signs.
SHA256 = "SHA256"
PAD_PKCS1 = 0x2
PAD_PSS = 0x8
SALT_LENGTH = 32
# wincrypt.h: signing with an old key, which may be of the user or, for all of its users, of the computer.
CALG_SHA_256 = 0x800C
HP_HASHVAL = 2
NTE_BAD_ALGID = 0x80090008
PROV_RSA_AES = 24
OF_THE_COMPUTER = 0x20
# The most bytes a signature takes: that of the longest keys of RSA Windows has, of 16384 bits.
LONGEST_SIGNATURE = 2048


def certificate_stores() -> list[str]:
    """Where there are certificates of the user's: the names of the stores."""
    return [PERSONAL_STORE]


def open_store(place: str) -> CertificateStore:
    """Open a store of the user by its name (certificate_stores).

    Raises:
        CertificateStoreError: it cannot be opened.
    """
    return WindowsStore(place)


class WindowsStore:
    """A store of certificates of Windows, open to read it."""

    def __init__(self, name: str) -> None:
        """Open the one the user has with this name.

        Raises:
            CertificateStoreError: it cannot be opened.
        """
        self._store = crypto.call("CertOpenStore", SYSTEM_STORE, 0, 0, OF_THE_USER | ONLY_READ, name)
        if not self._store:
            raise crypto.failure("CertOpenStore", crypto.last_error())

    @property
    def is_locked(self) -> bool:
        """It is not: what a key needs, Windows asks for once it signs."""
        return False

    def unlock(self, _password: str) -> bool:
        """Nothing to do."""
        return True

    def certificates(self) -> list[bytes]:
        """The certificates that have their key in this computer, or in a card (DER)."""
        return [each.contents.encoded() for each in self._with_key()]

    def key(self, certificate: bytes, window: int) -> StoredKey:
        """The key of one of its certificates; what it needs, Windows asks for on top of a window (its HWND), if any.

        Raises:
            CertificateStoreError: it is not there, or cannot be used.
        """
        for each in self._with_key():
            if each.contents.encoded() == certificate:
                return WindowsKey(each, window)
        message = "the certificate is no longer in its store"
        raise CertificateStoreError(message)

    def _with_key(self) -> list["ctypes._Pointer[crypto.CertificateContext]"]:
        found = []
        each = crypto.call("CertEnumCertificatesInStore", self._store, None)
        while each:
            if crypto.call("CertGetCertificateContextProperty", each, KEY_PLACE, None, DWORD()):
                found.append(crypto.call("CertDuplicateCertificateContext", each))
            # It takes back the one it is given.
            each = crypto.call("CertEnumCertificatesInStore", self._store, each)
        return found


class WindowsKey:
    """The key of a certificate that Windows keeps."""

    def __init__(self, certificate: "ctypes._Pointer[crypto.CertificateContext]", window: int) -> None:
        """Take the key of a certificate of an open store; it is not looked for until it signs.

        Raises:
            CertificateStoreError: its authorities cannot be looked for.
        """
        self._certificate = certificate
        self._window = HWND(window)
        # What signs, once it is found, and its kind.
        self._found: tuple[c_size_t, int] | None = None
        self._chain = _chain_of(certificate)

    @property
    def chain(self) -> list[bytes]:
        """Its certificate and, behind it, those of its authorities that Windows has, in order (DER)."""
        return self._chain

    def sign(self, hashed: bytes, scheme: Scheme) -> bytes:
        """The signature of a hash (SHA-256). Windows may ask the user for a PIN, a password or a card, and waits.

        Raises:
            KeyCancelledError: the user did not give it.
            CertificateStoreError: it could not be signed.
        """
        if self._found is None:
            self._found = self._find()
        key, kind = self._found
        if kind == NEW_KEY:
            return _signed_with_new_key(key, hashed, scheme)
        if scheme is not Scheme.RSA:
            message = f"an old key does not sign with {scheme.name}"
            raise CertificateStoreError(message)
        return self._signed_with_old_key(key, kind, hashed)

    def _find(self) -> tuple[c_size_t, int]:
        """What signs with the key, and its kind: NEW_KEY, or that of an old one.

        Raises:
            KeyCancelledError: the user did not give what it needs.
            CertificateStoreError: it is not there.
        """
        key, kind = c_size_t(), DWORD()
        flags, window = ACQUIRING, None
        if self._window:
            flags, window = ACQUIRING | WITH_WINDOW, ctypes.addressof(self._window)
        crypto.do("CryptAcquireCertificatePrivateKey", self._certificate, flags, window, key, kind, BOOL())
        return key, kind.value

    def _signed_with_old_key(self, provider: c_size_t, kind: int, hashed: bytes) -> bytes:
        """The signature of a hash with an old key, from what has it (a provider).

        Raises:
            CertificateStoreError: it could not be signed.
        """
        hashing = c_size_t()
        if not crypto.call("CryptCreateHash", provider, CALG_SHA_256, 0, 0, hashing):
            if crypto.last_error() != NTE_BAD_ALGID:
                raise crypto.failure("CryptCreateHash", crypto.last_error())
            provider = self._newer_provider()
            crypto.do("CryptCreateHash", provider, CALG_SHA_256, 0, 0, hashing)
        crypto.do("CryptSetHashParam", hashing, HP_HASHVAL, hashed, 0)
        made, size = ctypes.create_string_buffer(LONGEST_SIGNATURE), DWORD(LONGEST_SIGNATURE)
        crypto.do("CryptSignHashW", hashing, kind, None, 0, made, size)
        # These functions write numbers starting at their end.
        return made.raw[: size.value][::-1]

    def _newer_provider(self) -> c_size_t:
        """The same key, from the provider of Windows that knows SHA-256: its oldest ones do not, and share the keys.

        Raises:
            CertificateStoreError: that one does not have it: it is of a card, for example.
        """
        size = DWORD()
        crypto.do("CertGetCertificateContextProperty", self._certificate, KEY_PLACE, None, size)
        written = ctypes.create_string_buffer(size.value)
        crypto.do("CertGetCertificateContextProperty", self._certificate, KEY_PLACE, written, size)
        place = crypto.KeyPlace.from_buffer(written)
        provider = c_size_t()
        crypto.do("CryptAcquireContextW", provider, place.container, None, PROV_RSA_AES, place.flags & OF_THE_COMPUTER)
        return provider


def _signed_with_new_key(key: c_size_t, hashed: bytes, scheme: Scheme) -> bytes:
    """The signature of a hash with a key of now.

    Raises:
        KeyCancelledError: the user did not give what the key needs.
        CertificateStoreError: it could not be signed.
    """
    padding: ctypes.Structure | None = None
    flags = 0
    if scheme is Scheme.RSA:
        padding, flags = crypto.Pkcs1Padding(SHA256), PAD_PKCS1
    elif scheme is Scheme.RSA_PSS:
        padding, flags = crypto.PssPadding(SHA256, SALT_LENGTH), PAD_PSS
    made, size = ctypes.create_string_buffer(LONGEST_SIGNATURE), DWORD()
    how = None if padding is None else ctypes.addressof(padding)
    error = crypto.call("NCryptSignHash", key, how, hashed, len(hashed), made, len(made), size, flags)
    if error:
        raise crypto.failure("NCryptSignHash", error)
    return made.raw[: size.value]


def _chain_of(certificate: "ctypes._Pointer[crypto.CertificateContext]") -> list[bytes]:
    """A certificate and, behind it, those of its authorities that Windows has, in order (DER).

    Raises:
        CertificateStoreError: they cannot be looked for.
    """
    asked = crypto.ChainParameters(size=ctypes.sizeof(crypto.ChainParameters))
    found = ctypes.POINTER(crypto.ChainContext)()
    store = certificate.contents.store
    crypto.do("CertGetCertificateChain", None, certificate, None, store, asked, WITHOUT_NETWORK, None, found)
    chain = found.contents.chains[0].contents
    return [chain.elements[place].contents.certificate.contents.encoded() for place in range(chain.count)]
