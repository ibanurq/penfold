"""What each system gives of the certificates it keeps, to sign with them (penfold/signing/): stores and keys."""

import enum
from typing import Protocol


class Scheme(enum.Enum):
    """How a key signs a hash (SHA-256), and what the signature is."""

    RSA = enum.auto()  # PKCS #1 v1.5: a number as long as the key.
    RSA_PSS = enum.auto()  # The same, with PSS: its hash and that of its mask are SHA-256, and its salt, 32 bytes.
    ECDSA = enum.auto()  # An elliptic curve: its two numbers, one behind the other, each as long as the curve.


class StoredKey(Protocol):
    """The key of a certificate of a store, which signs without leaving it."""

    @property
    def chain(self) -> list[bytes]:
        """Its certificate and, behind it, those of its authorities that there are, in order (DER)."""

    def sign(self, hashed: bytes, scheme: Scheme) -> bytes:
        """The signature of a hash (SHA-256). The system may ask the user for what the key needs, and wait for it.

        Raises:
            KeyCancelledError: the user did not give it.
            CertificateStoreError: it could not be signed.
        """


class CertificateStore(Protocol):
    """A store of certificates, open to read it."""

    @property
    def is_locked(self) -> bool:
        """Whether it needs its password, to sign: without it, its certificates are seen, but not their keys."""

    def unlock(self, password: str) -> bool:
        """Give it its password; whether it is that."""

    def certificates(self) -> list[bytes]:
        """The certificates that have their key in it (DER).

        Raises:
            CertificateStoreError: they cannot be read.
        """

    def key(self, certificate: bytes, window: int) -> StoredKey:
        """The key of one of its certificates; the store has to be unlocked.

        If the system asks the user for something, it does it on top of a window, by its number
        (penfold/system/focus.py); 0, of none.

        Raises:
            CertificateStoreError: it is not there, or cannot be used.
        """
