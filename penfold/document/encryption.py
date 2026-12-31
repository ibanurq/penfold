"""Encrypting what is added to a PDF that has passwords or permissions, as the rest of it is (ISO 32000-1, 7.6).

pikepdf gives the objects of such a PDF already decrypted, and encrypts them when it writes the whole file. When only a
few are written behind it (appending.py), their texts and the data of their streams are encrypted here, each with a key
that comes from that of the file and, but for the newest encryption, from the number of the object.

The old encryption (RC4) is done here. That of now (AES) is asked of whoever has a library for it: in Penfold, the
process that signs (penfold/signing/).
"""

import copy
import hashlib
import secrets
from collections.abc import Callable

import pikepdf

from penfold.errors import AppendError

# Encrypts with AES, its blocks chained (CBC): with a key, the block that goes before the first, and whole blocks.
type AesCbc = Callable[[bytes, bytes, bytes], bytes]

AES_BLOCK = 16
# What the key of an object encrypted with AES comes from too, and the most bytes it has (7.6.2, algorithm 1).
AES_MARK = b"sAlT"
LONGEST_OBJECT_KEY = 16
# The versions of the encryption (/V) from which the PDF says with what each thing is encrypted (before, all of it with
# RC4), and from which everything is with the key of the file (PDF 2.0).
FIRST_WITH_METHODS = 4
FIRST_WITH_ONE_KEY = 5

NONE = "none"
RC4 = "rc4"
AES_METHODS = ("aes", "aesv3")


class Encryption:
    """How a PDF is encrypted, to encrypt more objects in the same way."""

    def __init__(self, pdf: pikepdf.Pdf, aes: AesCbc) -> None:
        """Take it from an encrypted PDF, already opened, and what encrypts with AES.

        Raises:
            AppendError: it is encrypted in a way that is not known.
        """
        self._file_key, self._has_one_key = pdf.encryption.encryption_key, pdf.encryption.V >= FIRST_WITH_ONE_KEY
        self._of_texts, self._of_streams, self._of_files = encryption_methods(pdf)
        self._aes = aes

    def object(self, item: pikepdf.Object, key: tuple[int, int]) -> pikepdf.Object:
        """A copy of an object, known by its number and its generation, with its texts encrypted."""
        if isinstance(item, pikepdf.String):
            return pikepdf.String(self._encrypted(bytes(item), key, self._of_texts))
        encrypted = copy.copy(item)
        places: list[str] | range = []
        if isinstance(item, pikepdf.Dictionary):
            places = [entry for entry, _value in item.items() if not _is_signature(item, entry)]
        elif isinstance(item, pikepdf.Array):
            places = range(len(item))
        for place in places:
            value = item[place]
            # One that is an object apart is encrypted where it is written.
            if isinstance(value, pikepdf.String | pikepdf.Dictionary | pikepdf.Array) and not value.is_indirect:
                encrypted[place] = self.object(value, key)
        return encrypted

    def stream(self, data: bytes, key: tuple[int, int], *, is_file: bool) -> bytes:
        """The data of a stream, compressed or not, encrypted; that of an attached file may be in another way."""
        return self._encrypted(data, key, self._of_files if is_file else self._of_streams)

    def _encrypted(self, data: bytes, key: tuple[int, int], method: str) -> bytes:
        if method == NONE:
            return data
        if method == RC4:
            return rc4(self._key_of(key), data)
        first = secrets.token_bytes(AES_BLOCK)
        missing = AES_BLOCK - len(data) % AES_BLOCK
        return first + self._aes(self._key_of(key, AES_MARK), first, data + bytes([missing]) * missing)

    def _key_of(self, key: tuple[int, int], mark: bytes = b"") -> bytes:
        """The key of an object (7.6.2, algorithm 1), or that of the file, if everything is encrypted with it."""
        if self._has_one_key:
            return self._file_key
        number, generation = key
        of_object = number.to_bytes(3, "little") + generation.to_bytes(2, "little")
        size = min(len(self._file_key) + len(of_object), LONGEST_OBJECT_KEY)
        return hashlib.md5(self._file_key + of_object + mark, usedforsecurity=False).digest()[:size]


def encryption_methods(pdf: pikepdf.Pdf) -> tuple[str, str, str]:
    """With what the texts of an encrypted PDF are encrypted, with what its streams, and with what its attached files.

    Raises:
        AppendError: with something that is not known.
    """
    found = pdf.encryption
    if found.V < FIRST_WITH_METHODS:
        return RC4, RC4, RC4
    methods = found.string_method.name, found.stream_method.name, found.file_method.name
    for method in methods:
        if method not in (NONE, RC4, *AES_METHODS):
            message = f"encrypted in a way that is not known ({method})"
            raise AppendError(message)
    return methods


def _is_signature(dictionary: pikepdf.Object, entry: str) -> bool:
    """Whether an entry of a dictionary is a signature, the only text that is never encrypted (ISO 32000-2, 7.6.2).

    pikepdf tells it by the same entries, and gives it as it is in the file.
    """
    return (
        entry == "/Contents"
        and dictionary.get("/Type") == pikepdf.Name.Sig
        and "/ByteRange" in dictionary
        and isinstance(dictionary[entry], pikepdf.String)
    )


def rc4(key: bytes, data: bytes) -> bytes:
    """Encrypt with RC4, or decrypt, which is the same."""
    state = list(range(256))
    swapped = 0
    for place in range(256):
        swapped = (swapped + state[place] + key[place % len(key)]) % 256
        state[place], state[swapped] = state[swapped], state[place]
    encrypted = bytearray()
    place = swapped = 0
    for byte in data:
        place = (place + 1) % 256
        swapped = (swapped + state[place]) % 256
        state[place], state[swapped] = state[swapped], state[place]
        encrypted.append(byte ^ state[(state[place] + state[swapped]) % 256])
    return bytes(encrypted)
