"""The certificates Windows keeps: signing with those of a store of the tests', never those of the user.

They are put there as Windows does when it opens a certificate file: its functions, called here, are not in Penfold,
which only reads. Their keys are taken away at the end, and the store too.
"""

import ctypes
import shutil
import subprocess
import sys
from collections.abc import Callable, Iterator
from ctypes import c_size_t, c_void_p
from ctypes.wintypes import BOOL, DWORD, LONG, LPCWSTR
from datetime import timedelta
from pathlib import Path

import pytest
from gi.repository import Gtk

from penfold.errors import CertificateStoreError, KeyCancelledError, SigningError
from penfold.signing import signer
from penfold.signing.cms import CmsSignature, is_good
from penfold.signing.gnutls import datum
from penfold.signing.signer import FoundCertificate, find_certificates, open_found_certificate
from penfold.signing.stored import open_stored
from penfold.system import focus
from penfold.system.shared.stored_certificates import Scheme, StoredKey
from penfold.system.windows import certificate_stores, crypto
from tests.gtk_helpers import process_pending_events
from tests.sample_certificates import (
    HOLDER,
    KEY_ENCIPHERMENT,
    MAC_SHA1,
    OLD_ENCRYPTION,
    MadeCertificate,
    certificate,
    certificate_file,
    gnutls,
    make_certificate,
)
from tests.test_signer import file_to_sign, put

# Only for Windows (tests/conftest.py leaves this folder out on Linux): checking the types for Linux skips the rest of
# this file.
assert sys.platform == "win32"

STORE = "PenfoldTests"
PASSWORD = "clave 1"
# wincrypt.h: PFXImportCertStore, whether the key can be taken out, and whether it is kept as one of now or an old one.
CAN_BE_TAKEN_OUT = 0x1
AS_A_NEW_KEY = 0x200
ADD_ALWAYS = 4
DELETE_THE_STORE = 0x10
DELETE_THE_KEY = 0x10
# CryptAcquireCertificatePrivateKey: only as an old key, as nothing else is asked for.
ONLY_OLD = 0
# The kinds of keys Windows signs with, by how they are kept.
KINDS = {
    "rsa": ("rsa", AS_A_NEW_KEY),
    "rsa that can be taken out": ("rsa", AS_A_NEW_KEY | CAN_BE_TAKEN_OUT),
    "old rsa": ("rsa", 0),
    "p-256": ("p-256", AS_A_NEW_KEY),
    "p-384": ("p-384", AS_A_NEW_KEY),
    "p-521": ("p-521", AS_A_NEW_KEY),
}

type Import = Callable[..., bytes]


class Blob(ctypes.Structure):
    """CRYPT_DATA_BLOB: some bytes."""

    _fields_ = (("size", DWORD), ("data", c_void_p))


crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
crypt32.PFXImportCertStore.restype = c_void_p
crypt32.PFXImportCertStore.argtypes = (ctypes.POINTER(Blob), LPCWSTR, DWORD)
crypt32.CertAddCertificateContextToStore.restype = BOOL
crypt32.CertAddCertificateContextToStore.argtypes = (c_void_p, crypto.CERTIFICATE, DWORD, c_void_p)
crypt32.CertCloseStore.restype = BOOL
crypt32.CertCloseStore.argtypes = (c_void_p, DWORD)
ncrypt = ctypes.WinDLL("ncrypt")
ncrypt.NCryptOpenStorageProvider.restype = LONG
ncrypt.NCryptOpenStorageProvider.argtypes = (ctypes.POINTER(c_size_t), LPCWSTR, DWORD)
ncrypt.NCryptOpenKey.restype = LONG
ncrypt.NCryptOpenKey.argtypes = (c_size_t, ctypes.POINTER(c_size_t), LPCWSTR, DWORD, DWORD)
ncrypt.NCryptDeleteKey.restype = LONG
ncrypt.NCryptDeleteKey.argtypes = (c_size_t, DWORD)


def opened_store(flags: int = 0) -> int | None:
    """The store of the tests, made if it is not there."""
    flags |= certificate_stores.OF_THE_USER
    store: int | None = crypto.call("CertOpenStore", certificate_stores.SYSTEM_STORE, 0, 0, flags, STORE)
    return store


def each_in(store: int | None) -> Iterator["ctypes._Pointer[crypto.CertificateContext]"]:
    """The certificates of a store."""
    each = crypto.call("CertEnumCertificatesInStore", store, None)
    while each:
        yield each
        each = crypto.call("CertEnumCertificatesInStore", store, each)


def place_of(found: "ctypes._Pointer[crypto.CertificateContext]") -> tuple[str, str, int] | None:
    """Where the key of a certificate is, if it has it: its container, what has it (a provider), and its type."""
    size = DWORD()
    if not crypto.call("CertGetCertificateContextProperty", found, certificate_stores.KEY_PLACE, None, size):
        return None
    written = ctypes.create_string_buffer(size.value)
    crypto.do("CertGetCertificateContextProperty", found, certificate_stores.KEY_PLACE, written, size)
    place = crypto.KeyPlace.from_buffer(written)
    return place.container, place.provider, place.provider_type


def delete_key(container: str, provider: str, provider_type: int) -> None:
    """Take a key away from the computer."""
    if provider_type:
        crypto.do("CryptAcquireContextW", c_size_t(), container, provider, provider_type, DELETE_THE_KEY)
        return
    storage, key = c_size_t(), c_size_t()
    assert ncrypt.NCryptOpenStorageProvider(storage, provider, 0) == 0
    assert ncrypt.NCryptOpenKey(storage, key, container, 0, 0) == 0
    assert ncrypt.NCryptDeleteKey(key, 0) == 0


@pytest.fixture
def import_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Import]:
    """Put a certificate in the store of the tests, the only one Penfold looks at, with its key kept in some way."""
    monkeypatch.setattr(signer, "certificate_stores", lambda: [STORE])

    def put_in(made: MadeCertificate, kept: int = AS_A_NEW_KEY, *, has_key: bool = True) -> bytes:
        # As Windows itself writes them: all its versions read it.
        file = certificate_file(
            tmp_path / "each.p12", made, PASSWORD, has_key=has_key, encryption=OLD_ENCRYPTION, mac=MAC_SHA1
        )
        data = file.read_bytes()
        kept_data = ctypes.create_string_buffer(data, len(data))
        imported = crypt32.PFXImportCertStore(Blob(len(data), ctypes.addressof(kept_data)), PASSWORD, kept)
        assert imported, f"PFXImportCertStore: 0x{ctypes.get_last_error() & 0xFFFFFFFF:08X}"
        store = opened_store()
        for each in each_in(imported):
            assert crypt32.CertAddCertificateContextToStore(store, each, ADD_ALWAYS, None)
        crypt32.CertCloseStore(store, 0)
        crypt32.CertCloseStore(imported, 0)
        return made.encoded()

    yield put_in
    store = opened_store()
    places = [place for each in each_in(store) if (place := place_of(each)) is not None]
    crypt32.CertCloseStore(store, 0)
    for place in places:
        delete_key(*place)
    opened_store(DELETE_THE_STORE)


def key_of(encoded: bytes) -> StoredKey:
    """The key of a certificate of the store of the tests."""
    return certificate_stores.open_store(STORE).key(encoded, 0)


@pytest.mark.parametrize("kind", KINDS)
def test_each_kind_of_key_signs_from_the_process_apart(kind: str, tmp_path: Path, import_file: Import) -> None:
    key, kept = KINDS[kind]
    encoded = import_file(certificate(key), kept)
    # The certificates of the authorities are there too, but without a key.
    [found] = find_certificates()
    assert (found.encoded, found.is_locked, found.problem) == (encoded, False, None)
    assert found.certificate.holder == HOLDER
    room = file_to_sign(tmp_path / "file")
    with open_found_certificate(found) as opened:
        put(room, opened.sign(room))
        assert opened.is_signed(room)


@pytest.mark.parametrize("kind", ["rsa", "old rsa"])
def test_it_is_told_on_top_of_which_window_to_ask(kind: str, tmp_path: Path, import_file: Import) -> None:
    """These keys ask for nothing, but Windows takes the window."""
    key, kept = KINDS[kind]
    import_file(certificate(key), kept)
    [found] = find_certificates()
    window = Gtk.Window()
    window.present()
    process_pending_events()
    number = focus.window_number(window)
    assert number
    room = file_to_sign(tmp_path / "file")
    with open_found_certificate(found, window=number) as opened:
        put(room, opened.sign(room))
        assert opened.is_signed(room)
    window.destroy()
    process_pending_events()


def test_an_old_key_signs_as_an_old_key(import_file: Import, monkeypatch: pytest.MonkeyPatch) -> None:
    """Windows gives many of them as those of now, but not all: this is the way of the others."""
    encoded = import_file(certificate("rsa"), 0)
    monkeypatch.setattr(certificate_stores, "ACQUIRING", ONLY_OLD)
    opened = open_stored(gnutls(), STORE, encoded, "", 0)
    signature = CmsSignature(gnutls(), opened, datum(b"what is signed"))
    assert is_good(gnutls(), signature.encoded, opened.chain[0], datum(b"what is signed"))
    with pytest.raises(CertificateStoreError, match="ECDSA"):
        key_of(encoded).sign(b"h" * 32, Scheme.ECDSA)


def test_the_oldest_keys_sign_with_the_provider_that_can(import_file: Import, monkeypatch: pytest.MonkeyPatch) -> None:
    """The one Windows had first does not know SHA-256; that it says so is made up, whatever the one here knows."""
    encoded = import_file(certificate("rsa"), 0)
    monkeypatch.setattr(certificate_stores, "ACQUIRING", ONLY_OLD)
    expected = key_of(encoded).sign(b"h" * 32, Scheme.RSA)
    create, asked = crypto.FUNCTIONS["CryptCreateHash"], []

    def fail_first(*arguments: object) -> int:
        asked.append(arguments[0])
        if len(asked) == 1:
            ctypes.set_last_error(certificate_stores.NTE_BAD_ALGID - (1 << 32))
            return 0
        answer: int = create(*arguments)
        return answer

    monkeypatch.setitem(crypto.FUNCTIONS, "CryptCreateHash", fail_first)
    assert key_of(encoded).sign(b"h" * 32, Scheme.RSA) == expected
    assert len(asked) == 2


@pytest.mark.skipif(shutil.which("openssl") is None, reason="openssl is not installed")
def test_another_program_says_a_signature_with_pss_is_good(import_file: Import, tmp_path: Path) -> None:
    encoded = import_file(certificate("rsa"))
    hashed = bytes(range(32))
    (tmp_path / "signature").write_bytes(key_of(encoded).sign(hashed, Scheme.RSA_PSS))
    (tmp_path / "hash").write_bytes(hashed)
    (tmp_path / "certificate").write_bytes(encoded)
    command = ["openssl", "pkeyutl", "-verify", "-certin", "-keyform", "DER", "-inkey", "certificate"]
    options = ("digest:sha256", "rsa_padding_mode:pss", "rsa_pss_saltlen:32", "rsa_mgf1_md:sha256")
    command += ["-in", "hash", "-sigfile", "signature", *(part for each in options for part in ("-pkeyopt", each))]
    done = subprocess.run(command, cwd=tmp_path, capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stdout + done.stderr


def test_the_authorities_go_behind_the_certificate(import_file: Import) -> None:
    made = certificate("rsa")
    encoded = import_file(made)
    chain = key_of(encoded).chain
    assert chain == [each.encoded() for each in (made, *made.authorities)]


def test_only_those_for_signing_with_their_key_are_found(import_file: Import) -> None:
    import_file(make_certificate(usage=KEY_ENCIPHERMENT))
    import_file(make_certificate("CN=Without its key"), has_key=False)
    import_file(make_certificate("CN=Expired", ends=timedelta(days=-1)))
    assert [found.certificate.holder for found in find_certificates()] == ["Expired"]


def test_one_that_is_no_longer_there_says_so(import_file: Import) -> None:
    import_file(certificate("p-256"))
    [found] = find_certificates()
    gone = FoundCertificate(found.certificate, certificate("p-384").encoded(), STORE, is_locked=False, problem=None)
    with pytest.raises(SigningError, match="no longer in its store"):
        open_found_certificate(gone)


def test_nothing_in_the_store_changes(import_file: Import) -> None:
    encoded = import_file(certificate("p-256"))
    store = certificate_stores.open_store(STORE)
    assert isinstance(store, certificate_stores.WindowsStore)
    [found] = store._with_key()
    assert not crypt32.CertAddCertificateContextToStore(store._store, found, ADD_ALWAYS, None)
    assert store.certificates() == [encoded]


def test_penfold_looks_at_that_of_the_user() -> None:
    """It is not opened here: no test looks at the certificates of whoever runs it."""
    assert certificate_stores.certificate_stores() == ["MY"]


@pytest.mark.parametrize("code", [0x8010006E, 0x80090036, 0x800704C7])
def test_who_cancels_the_pin_is_told_apart(import_file: Import, monkeypatch: pytest.MonkeyPatch, code: int) -> None:
    encoded = import_file(certificate("p-256"))
    monkeypatch.setitem(crypto.FUNCTIONS, "NCryptSignHash", lambda *_arguments: code - (1 << 32))
    with pytest.raises(KeyCancelledError, match=f"0x{code:08X}"):
        key_of(encoded).sign(b"h" * 32, Scheme.ECDSA)


def test_an_error_says_its_number(import_file: Import, monkeypatch: pytest.MonkeyPatch) -> None:
    encoded = import_file(certificate("p-256"))
    monkeypatch.setitem(crypto.FUNCTIONS, "NCryptSignHash", lambda *_arguments: 0x80090029 - (1 << 32))
    with pytest.raises(CertificateStoreError, match="NCryptSignHash: 0x80090029") as raised:
        key_of(encoded).sign(b"h" * 32, Scheme.ECDSA)
    assert not isinstance(raised.value, KeyCancelledError)
