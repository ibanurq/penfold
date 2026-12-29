"""The certificates the browsers keep on Linux, to sign with them: those of Chrome and others like it, and of Firefox.

Each keeps them in a folder, with a base of NSS (nss.py): one for all programs in the user's home, that of Chrome, and
one for each profile of Firefox. They are only read: nothing in them changes. A store may have a password, which Firefox
calls primary: its certificates are seen without it, but not their keys.
"""

import os
import sys
from ctypes import c_void_p
from pathlib import Path

from penfold.errors import CertificateStoreError
from penfold.system.linux import nss
from penfold.system.shared.stored_certificates import CertificateStore, Scheme, StoredKey

# Only for Linux, where penfold/system/ picks it: checking the types for Windows (mypy --platform win32) skips
# the rest of this file.
assert sys.platform != "win32"

# Where they are in the home folder: the one of all programs, before and since Chrome 146, and the folders with the
# profiles of Firefox, before and since Firefox 147.
SHARED_STORES = (".pki/nssdb", ".local/share/pki/nssdb")
FIREFOX_PROFILES = (".mozilla/firefox", ".config/mozilla/firefox")
# The file with the certificates of a store.
CERTIFICATES_FILE = "cert9.db"

# secoidt.h: SHA-256. pkcs11t.h: the ways of signing, and the hashes of PSS.
OID_SHA256 = 191
CKM_RSA_PKCS_PSS = 0x0D
CKM_ECDSA = 0x1041
CKM_SHA256 = 0x250
CKG_MGF1_SHA256 = 2
SALT_LENGTH = 32
# certt.h: what a certificate is wanted for, to find those of its authorities: signing.
USAGE_EMAIL_SIGNER = 4


def certificate_stores() -> list[str]:
    """Where there are certificates of the user's: the folders of the stores that there are."""
    home = Path.home()
    folders = [home / store for store in SHARED_STORES]
    for profiles in FIREFOX_PROFILES:
        try:
            folders.extend(sorted((home / profiles).iterdir()))
        except OSError:
            continue  # There is no Firefox there, or its folder cannot be read.
    return [str(folder) for folder in folders if _has_certificates(folder)]


def _has_certificates(folder: Path) -> bool:
    try:
        return (folder / CERTIFICATES_FILE).is_file()
    except OSError:
        return False


def open_store(place: str) -> CertificateStore:
    """Open the store in a folder (certificate_stores).

    Raises:
        CertificateStoreError: it cannot be opened.
    """
    return NssStore(place)


class NssStore:
    """A store of NSS, open to read it."""

    def __init__(self, folder: str) -> None:
        """Open the one in a folder.

        Raises:
            CertificateStoreError: it cannot be opened.
        """
        self._nss = nss.Nss()
        escaped = "".join(f"\\{each}" if each in "\\'" else each for each in folder)
        self._slot = self._nss.get("SECMOD_OpenUserDB", os.fsencode(f"configDir='sql:{escaped}' flags=readOnly"))

    @property
    def is_locked(self) -> bool:
        """Whether it needs its password, to sign: without it, its certificates are seen, but not their keys."""
        return bool(self._nss.library.PK11_NeedLogin(self._slot))

    def unlock(self, password: str) -> bool:
        """Give it its password; whether it is that."""
        return bool(self._nss.library.PK11_CheckUserPassword(self._slot, password.encode()) == nss.SUCCESS)

    def certificates(self) -> list[bytes]:
        """The certificates that have their key in it (DER).

        Raises:
            CertificateStoreError: they cannot be read.
        """
        return [self._nss.encoded(certificate) for certificate in self._with_key()]

    def key(self, certificate: bytes, window: int) -> StoredKey:  # noqa: ARG002 (it asks the user for nothing)
        """The key of one of its certificates; the store has to be unlocked.

        Raises:
            CertificateStoreError: it is not there, or cannot be used.
        """
        for each in self._with_key():
            if self._nss.encoded(each) == certificate:
                return NssKey(self._nss, self._slot, each)
        message = "the certificate is no longer in its store"
        raise CertificateStoreError(message)

    def _with_key(self) -> list[c_void_p]:
        listed = self._nss.get("PK11_ListCertsInSlot", self._slot)
        self._nss.do("CERT_FilterCertListForUserCerts", listed)
        return list(self._nss.certificates(listed))


class NssKey:
    """The key of a certificate of a store of NSS."""

    def __init__(self, library: nss.Nss, slot: c_void_p, certificate: c_void_p) -> None:
        """Take the key of a certificate of an open store (its slot).

        Raises:
            CertificateStoreError: it is not there.
        """
        self._nss = library
        self._key = library.get("PK11_FindPrivateKeyFromCert", slot, certificate, None)
        chain = library.get("CERT_GetCertChainFromCert", certificate, library.now(), USAGE_EMAIL_SIGNER)
        self._chain = [library.encoded(each) for each in library.certificates(chain)]

    @property
    def chain(self) -> list[bytes]:
        """Its certificate and, behind it, those of its authorities that the store has, in order (DER)."""
        return self._chain

    def sign(self, hashed: bytes, scheme: Scheme) -> bytes:
        """The signature of a hash (SHA-256).

        Raises:
            CertificateStoreError: it could not be signed.
        """
        if scheme is Scheme.RSA:
            made = nss.Item()
            self._nss.do("SGN_Digest", self._key, OID_SHA256, made, nss.item(hashed))
            return made.value()
        mechanism, parameters = CKM_ECDSA, None
        if scheme is Scheme.RSA_PSS:
            pss = nss.PssParameters(CKM_SHA256, CKG_MGF1_SHA256, SALT_LENGTH)
            mechanism, parameters = CKM_RSA_PKCS_PSS, nss.item(bytes(pss))
        length = self._nss.library.PK11_SignatureLen(self._key)
        if length <= 0:
            raise CertificateStoreError(self._nss.error())
        # With room for the signature, whose length is then what it takes.
        made = nss.item(bytes(length))
        self._nss.do("PK11_SignWithMechanism", self._key, mechanism, parameters, made, nss.item(hashed))
        return made.value()
