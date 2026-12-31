"""Signing a document from its window: the dialogue, the certificate file, the copy, and what goes wrong."""

import threading
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

import pikepdf
import pytest
from gi.repository import Adw, Gio, GLib, Gtk

from penfold import config
from penfold.document.annotations import Kind, new_annotation
from penfold.document.commands.annotations import AddAnnotations
from penfold.document.commands.protection import ChangeProtectionAndView
from penfold.document.document import OpenDocument, PdfToMerge
from penfold.document.protection import Protection
from penfold.document.signature_limits import signing_limit
from penfold.document.signatures import Certificate, read_signatures
from penfold.errors import (
    CertificateFileError,
    CertificatePasswordError,
    ExpiredCertificateError,
    FileInUseError,
    FutureCertificateError,
    MissingKeyError,
    NotForSigningError,
    SigningCancelledError,
    SigningError,
    UnknownKeyError,
)
from penfold.signing.signed_copy import SigningPlan
from penfold.signing.signer import FoundCertificate, Signer
from tests.gtk_helpers import process_pending_events, wait_until
from tests.sample_certificates import AUTHORITY, HOLDER, plain_file
from tests.sample_pdfs import OWNER_PASSWORD, USER_PASSWORD, make_pdf, make_pdf_with_password, make_pdf_with_permissions
from tests.sample_signatures import sign_pdf
from tests.test_document_window import action_enabled, open_and_wait, window
from tests.test_open_windows import toasts_of
from tests.test_password_question import answer, parts

if TYPE_CHECKING:
    from penfold.ui.dialogs.sign_dialog import PenfoldSignDialog
    from penfold.ui.window import PenfoldWindow

__all__ = ["window"]

UNUSABLE = "Invalid Certificate"
MOMENT = datetime(2027, 5, 3, 12, tzinfo=UTC)


class FakeChooser:
    """A file chooser that answers as the test says: with a file, or cancelled (None)."""

    def __init__(self, proposed: Path | None = None) -> None:
        self.proposed = proposed
        self.answer: Path | None = None
        self.callback: Callable[[FakeChooser, None], None] | None = None

    def open(self, _window: object, _cancellable: object, callback: Callable[["FakeChooser", None], None]) -> None:
        self.callback = callback

    save = open

    def open_finish(self, _result: object) -> Gio.File:
        if self.answer is None:
            raise GLib.Error("Dismissed by user")
        return Gio.File.new_for_path(str(self.answer))

    save_finish = open_finish

    def choose(self, path: Path | None) -> None:
        self.answer = path
        assert self.callback is not None
        self.callback(self, None)


@pytest.fixture(autouse=True)
def choosers(monkeypatch: pytest.MonkeyPatch) -> list[FakeChooser]:
    """The file choosers opened, the last at the end; no test shows the system's."""
    opened: list[FakeChooser] = []

    def choose_certificate() -> FakeChooser:
        opened.append(FakeChooser())
        return opened[-1]

    def choose_target(_title: str, proposed: Gio.File) -> FakeChooser:
        opened.append(FakeChooser(Path(proposed.get_path() or "")))
        return opened[-1]

    monkeypatch.setattr("penfold.ui.certificate_choice.certificate_file_dialog", choose_certificate)
    monkeypatch.setattr("penfold.ui.signing.pdf_file_dialog", choose_target)
    return opened


@pytest.fixture
def shown(window: "PenfoldWindow", tmp_path: Path) -> "PenfoldWindow":
    """The window with a document that can be signed."""
    open_and_wait(window, make_pdf(tmp_path / "contract.pdf"))
    return window


@pytest.fixture
def settings() -> Iterator[Gio.Settings]:
    """Penfold's settings, with "Respect Permissions" turned back on afterwards."""
    settings = Gio.Settings(schema_id=config.APP_ID)
    yield settings
    settings.reset("respect-permissions")
    process_pending_events()


@pytest.fixture
def ana(tmp_path: Path) -> Path:
    """A certificate file of Ana Pérez's, without a password."""
    return plain_file(tmp_path / "ana.p12")


class FakeSigner(Signer):
    """A certificate opened that signs nothing, and counts how many times it is closed."""

    def __init__(self) -> None:
        """Say it is Ana Pérez's."""
        self.certificate = Certificate(HOLDER, "Entidad", AUTHORITY, None, MOMENT, "", "")
        self.closed = 0

    @property
    def is_closed(self) -> bool:
        """Whether it was closed."""
        return self.closed > 0

    def close(self) -> None:
        """Count it."""
        self.closed += 1


def sign_dialog(window: "PenfoldWindow") -> "PenfoldSignDialog":
    from penfold.ui.dialogs.sign_dialog import PenfoldSignDialog

    window.activate_action("win.sign")
    dialog = window.get_visible_dialog()
    assert isinstance(dialog, PenfoldSignDialog)
    return dialog


def load(dialog: "PenfoldSignDialog", choosers: list[FakeChooser], path: Path) -> None:
    """Choose a certificate file, as the user does, and wait until it is opened."""
    dialog.select_row.emit("activated")
    dialog.certificates.file_row.emit("activated")
    choosers[-1].choose(path)
    wait_until(dialog.certificates.file_row.is_sensitive)


def message_on(window: "PenfoldWindow") -> tuple[str, str]:
    """The heading and the body of the message shown; it is closed."""
    wait_until(lambda: isinstance(window.get_visible_dialog(), Adw.AlertDialog))
    message = window.get_visible_dialog()
    assert isinstance(message, Adw.AlertDialog)
    message.force_close()
    process_pending_events()
    return message.get_heading() or "", message.get_body()


# The dialogue.


@pytest.mark.usefixtures("application")
def test_it_opens_without_a_certificate_and_without_limits() -> None:
    from penfold.ui.dialogs.sign_dialog import PenfoldSignDialog
    from penfold.ui.timestamp_servers import TimestampServers

    dialog = PenfoldSignDialog(TimestampServers(), may_limit=True, may_connect=True)
    assert dialog.select_row.get_visible()
    assert not dialog.certificate_row.get_visible()
    assert not dialog.sign_button.get_sensitive()
    assert dialog.limit is None
    levels: list[int | None] = []
    for check in (dialog.annotating_check, dialog.filling_in_check, dialog.nothing_check, dialog.no_limit_check):
        check.set_active(True)
        levels.append(dialog.limit)
    assert levels == [3, 2, 1, None]


def test_the_dialogue_keeps_its_height_when_its_pages_slide(shown: "PenfoldWindow") -> None:
    """The page of the certificates has less in it; with another height, the dialogue jumped at the end."""
    dialog = sign_dialog(shown)

    def height() -> int:
        return dialog.navigation.measure(Gtk.Orientation.VERTICAL, 440)[1]

    wait_until(dialog.options.get_mapped)
    before = height()
    dialog.select_row.emit("activated")
    wait_until(lambda: not dialog.options.get_mapped())  # The other page is all there is to see.
    assert dialog.certificates.file_row.get_mapped()
    assert height() == before


@pytest.mark.usefixtures("application")
def test_the_certificate_chosen_is_shown_as_it_is_written() -> None:
    from penfold.ui.dialogs.properties_dialog import format_day
    from penfold.ui.dialogs.sign_dialog import PenfoldSignDialog
    from penfold.ui.timestamp_servers import TimestampServers

    dialog = PenfoldSignDialog(TimestampServers(), may_limit=True, may_connect=True)
    dialog.show_certificate(Certificate("Ana & <b>Co</b>", "Entidad", "CA & Co", None, MOMENT, "", ""))
    row = dialog.certificate_row
    assert (row.get_title(), row.get_subtitle()) == ("Ana & <b>Co</b>", f"CA & Co\nValid until {format_day(MOMENT)}")
    assert not row.get_use_markup()
    assert dialog.sign_button.get_sensitive()
    dialog.set_busy(True)
    assert (dialog.sign_button.get_sensitive(), dialog.options.get_sensitive()) == (False, False)
    dialog.set_busy(False)
    assert dialog.sign_button.get_sensitive()
    dialog.show_certificate(Certificate("Ana", "", "", None, None, "", ""))
    assert dialog.certificate_row.get_subtitle() == ""
    dialog.show_certificate(None)
    assert dialog.select_row.get_visible()
    assert not dialog.sign_button.get_sensitive()


def test_a_document_already_signed_cannot_be_limited(window: "PenfoldWindow", tmp_path: Path) -> None:
    open_and_wait(window, sign_pdf(make_pdf(tmp_path / "contract.pdf")))
    dialog = sign_dialog(window)
    assert "already signed" in (dialog.limits_group.get_description() or "")
    assert not dialog.annotating_check.is_sensitive()
    assert dialog.limit is None


# From the window.


def test_signing_leaves_the_file_as_it_was_and_goes_on_with_the_copy(
    window: "PenfoldWindow",
    tmp_path: Path,
    choosers: list[FakeChooser],
    ana: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With the changes not saved, and where it was being read."""
    path = make_pdf(tmp_path / "contract.pdf", page_count=8)
    before = path.read_bytes()
    open_and_wait(window, path)
    toasts = toasts_of(monkeypatch, window)
    document = window.document
    assert document is not None
    square = new_annotation(Kind.RECTANGLE, 4, (50, 60, 170, 180), (0.8, 0.0, 0.0), "Alex")
    document.execute(AddAnnotations(document, [square]))
    window.document_view.go_to(5)
    window.activate_action("win.two-pages")
    window.split_view.set_show_sidebar(False)
    process_pending_events()
    dialog = sign_dialog(window)
    load(dialog, choosers, ana)
    assert dialog.certificate_row.get_title() == HOLDER
    assert (dialog.certificate_row.get_subtitle() or "").startswith(f"{AUTHORITY}\nValid until ")
    dialog.annotating_check.set_active(True)
    dialog.sign_button.emit("clicked")
    copy = tmp_path / "contract_signed.pdf"
    assert choosers[-1].proposed == copy
    choosers[-1].choose(copy)
    wait_until(lambda: window.document is not document)
    assert window.document is not None
    assert window.document.path == copy
    with pikepdf.open(copy) as pdf:
        assert signing_limit(pdf) == 3
    assert (window.document.is_modified, len(window.document.annotations)) == (False, 1)
    assert path.read_bytes() == before
    assert [toast.get_title() for toast in toasts] == ["Document signed"]
    wait_until(lambda: window.get_visible_dialog() is None)
    wait_until(lambda: window.document_view.current_page in {4, 5})
    assert not window.split_view.get_show_sidebar()
    action = window.lookup_action("two-pages")
    assert action is not None
    state = action.get_state()
    assert state is not None
    assert state.get_boolean()


def test_the_copy_may_take_the_place_of_the_file_itself(
    shown: "PenfoldWindow", tmp_path: Path, choosers: list[FakeChooser], ana: Path
) -> None:
    """If the user chooses so: the window goes on with it, and it can be signed again."""
    path = tmp_path / "contract.pdf"
    for turn in (1, 2):
        document = shown.document
        dialog = sign_dialog(shown)
        load(dialog, choosers, ana)
        dialog.sign_button.emit("clicked")
        choosers[-1].choose(path)
        wait_until(lambda document=document: shown.document is not document)  # type: ignore[misc]
        assert shown.document is not None
        assert (shown.document.path, len(shown.document.signatures)) == (path, turn)
        wait_until(lambda: shown.get_visible_dialog() is None)


def test_a_signed_document_is_signed_again_beside_it(
    window: "PenfoldWindow", tmp_path: Path, choosers: list[FakeChooser], ana: Path
) -> None:
    path = sign_pdf(make_pdf(tmp_path / "contract_signed.pdf"))
    open_and_wait(window, path)
    document = window.document
    dialog = sign_dialog(window)
    load(dialog, choosers, ana)
    dialog.sign_button.emit("clicked")
    assert choosers[-1].proposed == tmp_path / "contract_signed (2).pdf"
    choosers[-1].choose(choosers[-1].proposed)
    wait_until(lambda: window.document is not document)
    assert window.document is not None
    assert len(window.document.signatures) == 2


def test_cancelling_a_file_chooser_leaves_all_as_it_was(
    window: "PenfoldWindow", tmp_path: Path, choosers: list[FakeChooser], ana: Path
) -> None:
    open_and_wait(window, make_pdf(tmp_path / "contract.pdf"))
    dialog = sign_dialog(window)
    dialog.certificates.file_row.emit("activated")
    choosers[-1].choose(None)
    assert not dialog.sign_button.get_sensitive()
    load(dialog, choosers, ana)
    dialog.sign_button.emit("clicked")
    choosers[-1].choose(None)
    assert dialog.sign_button.get_sensitive()
    assert window.get_visible_dialog() is dialog


# The password, with an opening that answers as the test says.


class FakeOpening:
    """What opens a certificate file: it needs a password, and waits while the test says so."""

    def __init__(self) -> None:
        self.may_go_on = threading.Event()
        self.may_go_on.set()
        self.passwords: list[str] = []
        self.signers: list[FakeSigner] = []

    def __call__(self, _path: Path, password: str = "") -> Signer:
        self.passwords.append(password)
        assert self.may_go_on.wait(10)
        if password != "right":
            raise CertificatePasswordError
        self.signers.append(FakeSigner())
        return self.signers[-1]


@pytest.fixture
def opening(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeOpening]:
    fake = FakeOpening()
    monkeypatch.setattr("penfold.ui.certificate_choice.open_certificate_file", fake)
    yield fake
    fake.may_go_on.set()


def password_asked(
    window: "PenfoldWindow", choosers: list[FakeChooser], tmp_path: Path
) -> tuple["PenfoldSignDialog", Adw.AlertDialog]:
    """The dialogue with a certificate file chosen that has a password, and the one that asks for it."""
    open_and_wait(window, make_pdf(tmp_path / "contract.pdf"))
    dialog = sign_dialog(window)
    load(dialog, choosers, tmp_path / "ana.p12")
    question = window.get_visible_dialog()
    assert isinstance(question, Adw.AlertDialog)
    return dialog, question


def test_the_password_is_asked_until_it_is_right(
    window: "PenfoldWindow", tmp_path: Path, choosers: list[FakeChooser], opening: FakeOpening
) -> None:
    dialog, question = password_asked(window, choosers, tmp_path)
    assert (question.get_heading(), question.get_body()) == (
        "Protected Certificate",
        "Using “ana.p12” requires its password.",
    )
    entry, wrong = parts(question)
    opening.may_go_on.clear()
    answer(question, "wrong")
    assert (entry.get_editable(), question.get_response_enabled("open"), wrong.get_visible()) == (False,) * 3
    # It is not greyed out: it would lose the focus while being written in, and GTK complains in the terminal.
    assert entry.is_sensitive()
    opening.may_go_on.set()
    wait_until(wrong.get_visible)
    assert (entry.get_editable(), entry.get_text()) == (True, "")
    answer(question, "right")
    wait_until(lambda: window.get_visible_dialog() is dialog)
    assert opening.passwords == ["", "wrong", "right"]
    assert dialog.certificate_row.get_title() == HOLDER
    # Another chosen takes its place.
    dialog.certificates.file_row.emit("activated")
    choosers[-1].choose(tmp_path / "ana.p12")
    wait_until(lambda: isinstance(window.get_visible_dialog(), Adw.AlertDialog))
    another = window.get_visible_dialog()
    assert isinstance(another, Adw.AlertDialog)
    answer(another, "right")
    wait_until(lambda: len(opening.signers) == 2 and opening.signers[0].closed == 1)
    assert opening.signers[1].closed == 0
    dialog.close()
    wait_until(lambda: opening.signers[1].closed == 1)


def test_a_password_cancelled_while_it_is_tried_chooses_nothing(
    window: "PenfoldWindow", tmp_path: Path, choosers: list[FakeChooser], opening: FakeOpening
) -> None:
    dialog, question = password_asked(window, choosers, tmp_path)
    opening.may_go_on.clear()
    answer(question, "right")
    question.emit("response", "cancel")
    wait_until(lambda: window.get_visible_dialog() is dialog)
    opening.may_go_on.set()
    wait_until(lambda: bool(opening.signers) and opening.signers[0].closed == 1)
    assert not dialog.certificate_row.get_visible()


def test_a_certificate_opened_after_closing_the_dialogue_is_closed(
    window: "PenfoldWindow", tmp_path: Path, choosers: list[FakeChooser], opening: FakeOpening
) -> None:
    dialog, question = password_asked(window, choosers, tmp_path)
    opening.may_go_on.clear()
    answer(question, "right")
    question.force_close()
    dialog.force_close()
    process_pending_events()
    opening.may_go_on.set()
    wait_until(lambda: bool(opening.signers) and opening.signers[0].closed == 1)
    assert window.get_visible_dialog() is None


# Those the system keeps.


def found_certificate(
    holder: str = HOLDER, problem: CertificateFileError | None = None, *, is_locked: bool = False
) -> FoundCertificate:
    """One that a store has, made up."""
    certificate = Certificate(holder, "Entidad", AUTHORITY, MOMENT, MOMENT, "", holder)
    return FoundCertificate(certificate, holder.encode(), "a store", is_locked, problem)


def with_found(
    shown: "PenfoldWindow", monkeypatch: pytest.MonkeyPatch, *found: FoundCertificate
) -> "PenfoldSignDialog":
    """The dialogue, at the page of the certificates, once those found are shown."""
    monkeypatch.setattr("penfold.ui.certificate_choice.find_certificates", lambda: list(found))
    dialog = sign_dialog(shown)
    dialog.select_row.emit("activated")
    wait_until(lambda: len(dialog.certificates.rows) == len(found))
    return dialog


def test_those_found_are_listed_and_why_one_cannot_sign(
    shown: "PenfoldWindow", monkeypatch: pytest.MonkeyPatch
) -> None:
    from penfold.ui.dialogs.properties_dialog import format_day

    dialog = with_found(
        shown,
        monkeypatch,
        found_certificate("Ana & <b>Co</b>"),
        found_certificate(problem=ExpiredCertificateError(MOMENT)),
        found_certificate(problem=FutureCertificateError(MOMENT)),
        found_certificate(problem=UnknownKeyError()),
    )
    day = format_day(MOMENT)
    rows = dialog.certificates.rows
    assert [(row.get_title(), row.get_subtitle(), row.get_sensitive()) for row in rows] == [
        ("Ana & <b>Co</b>", f"{AUTHORITY}\nValid until {day}", True),
        (HOLDER, f"{AUTHORITY}\nExpired on {day}", False),
        (HOLDER, f"{AUTHORITY}\nIts validity starts on {day}", False),
        (HOLDER, f"{AUTHORITY}\nUnsupported type", False),
    ]
    assert not rows[0].get_use_markup()
    assert not dialog.certificates.found_group.get_description()


def test_if_none_is_found_it_says_so(shown: "PenfoldWindow", monkeypatch: pytest.MonkeyPatch) -> None:
    dialog = with_found(shown, monkeypatch)
    wait_until(lambda: dialog.certificates.found_group.get_description() == "None were found")
    assert dialog.certificates.file_row.is_sensitive()


def test_if_they_cannot_be_found_there_is_still_that_of_a_file(
    shown: "PenfoldWindow", monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def fail() -> list[FoundCertificate]:
        raise OSError("private")

    monkeypatch.setattr("penfold.ui.certificate_choice.find_certificates", fail)
    dialog = sign_dialog(shown)
    wait_until(lambda: dialog.certificates.found_group.get_description() == "None were found")
    assert "OSError" in caplog.text
    assert "private" not in caplog.text


def test_many_certificates_do_not_change_the_height(shown: "PenfoldWindow", monkeypatch: pytest.MonkeyPatch) -> None:
    may_be_found = threading.Event()

    def find() -> list[FoundCertificate]:
        assert may_be_found.wait(10)
        return [found_certificate(str(count)) for count in range(40)]

    monkeypatch.setattr("penfold.ui.certificate_choice.find_certificates", find)
    dialog = sign_dialog(shown)

    def height() -> int:
        return dialog.navigation.measure(Gtk.Orientation.VERTICAL, 440)[1]

    wait_until(dialog.options.get_mapped)
    before = height()
    may_be_found.set()
    wait_until(lambda: len(dialog.certificates.rows) == 40)
    assert height() == before


def test_one_found_is_chosen_and_marked(shown: "PenfoldWindow", monkeypatch: pytest.MonkeyPatch) -> None:
    """It is opened with no password, as its store has none, and the options come back."""
    ana, luis = found_certificate(), found_certificate("Luis")
    asked: list[tuple[str, str, int]] = []
    signers: list[FakeSigner] = []

    def open_it(found: FoundCertificate, password: str, window: int) -> Signer:
        asked.append((found.certificate.holder, password, window))
        signers.append(FakeSigner())
        signers[-1].certificate = found.certificate
        return signers[-1]

    monkeypatch.setattr("penfold.ui.certificate_choice.open_found_certificate", open_it)
    # On Windows, the PIN is asked for on top of the window.
    monkeypatch.setattr("penfold.ui.certificate_choice.window_number", lambda window: 5678 if window is shown else 0)
    dialog = with_found(shown, monkeypatch, ana, luis)
    rows = dialog.certificates.rows

    def marked() -> list[bool]:
        return [row.mark.get_visible() for row in rows]

    assert marked() == [False, False]
    for row, marks in ((rows[1], [False, True]), (rows[0], [True, False])):
        row.emit("activated")
        wait_until(lambda row=row: dialog.certificate_row.get_title() == row.get_title())  # type: ignore[misc]
        assert dialog.navigation.get_visible_page_tag() == "options"
        assert marked() == marks
    assert asked == [("Luis", "", 5678), (HOLDER, "", 5678)]
    assert [signer.closed for signer in signers] == [1, 0]
    dialog.show_certificate(None)
    assert marked() == [False, False]


def test_the_password_of_a_store_is_asked_at_once(shown: "PenfoldWindow", monkeypatch: pytest.MonkeyPatch) -> None:
    """Without trying before, nor any explanation."""
    asked: list[str] = []

    def open_it(_found: FoundCertificate, password: str, _window: int) -> Signer:
        asked.append(password)
        if password != "right":
            raise CertificatePasswordError
        return FakeSigner()

    monkeypatch.setattr("penfold.ui.certificate_choice.open_found_certificate", open_it)
    dialog = with_found(shown, monkeypatch, found_certificate(is_locked=True))
    dialog.certificates.rows[0].emit("activated")
    question = shown.get_visible_dialog()
    assert isinstance(question, Adw.AlertDialog)
    assert (question.get_heading(), question.get_body()) == ("Protected Certificate", "")
    _entry, wrong = parts(question)
    answer(question, "wrong")
    wait_until(wrong.get_visible)
    answer(question, "right")
    wait_until(lambda: shown.get_visible_dialog() is dialog)
    assert asked == ["wrong", "right"]
    assert dialog.certificate_row.get_title() == HOLDER


def test_one_no_longer_there_says_so(shown: "PenfoldWindow", monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(_found: FoundCertificate, _password: str, _window: int) -> Signer:
        raise SigningError("CertificateStoreError: the certificate is no longer in its store")

    monkeypatch.setattr("penfold.ui.certificate_choice.open_found_certificate", fail)
    dialog = with_found(shown, monkeypatch, found_certificate())
    dialog.certificates.rows[0].emit("activated")
    assert message_on(shown) == ("Could not sign the document", "")
    assert dialog.certificates.rows[0].is_sensitive()
    assert not dialog.sign_button.get_sensitive()


# What goes wrong.


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (CertificateFileError(), ("Could not read the file", "It is not a certificate or it is damaged.")),
        (OSError(), ("Could not read the file", "It is not a certificate or it is damaged.")),
        (MissingKeyError(), ("Missing Private Key", "The file has the certificate, but not the key needed to sign.")),
        (
            ExpiredCertificateError(MOMENT),
            ("Expired Certificate", "It expired on {day} and cannot be used to sign."),
        ),
        (FutureCertificateError(MOMENT), (UNUSABLE, "Its validity starts on {day}")),
        (NotForSigningError(), (UNUSABLE, "It cannot be used to sign digitally")),
        (UnknownKeyError(), (UNUSABLE, "Unsupported type")),
        (SigningError(), ("Could not sign the document", "")),
    ],
)
def test_a_certificate_that_cannot_be_used_says_why(
    shown: "PenfoldWindow",
    choosers: list[FakeChooser],
    monkeypatch: pytest.MonkeyPatch,
    error: Exception,
    message: tuple[str, str],
) -> None:
    from penfold.ui.dialogs.properties_dialog import format_day

    def fail(_path: Path, _password: str) -> Signer:
        raise error

    monkeypatch.setattr("penfold.ui.certificate_choice.open_certificate_file", fail)
    dialog = sign_dialog(shown)
    load(dialog, choosers, Path("ana.p12"))
    heading, body = message
    assert message_on(shown) == (heading, body.format(day=format_day(MOMENT)))
    assert not dialog.sign_button.get_sensitive()
    assert dialog.certificates.file_row.is_sensitive()


def ready_to_sign(
    shown: "PenfoldWindow", choosers: list[FakeChooser], monkeypatch: pytest.MonkeyPatch
) -> tuple["PenfoldSignDialog", FakeSigner]:
    """The dialogue with a certificate chosen, that signs nothing, once Sign is pressed."""
    signer = FakeSigner()
    monkeypatch.setattr("penfold.ui.certificate_choice.open_certificate_file", lambda _path, _password: signer)
    dialog = sign_dialog(shown)
    load(dialog, choosers, Path("ana.p12"))
    dialog.sign_button.emit("clicked")
    return dialog, signer


@pytest.mark.parametrize(("cause", "ends"), [(None, False), (FileInUseError(), False), (None, True)])
def test_a_signature_that_fails_is_told_and_the_dialogue_stays(
    shown: "PenfoldWindow",
    choosers: list[FakeChooser],
    monkeypatch: pytest.MonkeyPatch,
    cause: Exception | None,
    ends: bool,
) -> None:
    """If the process of the certificate ended, it has to be chosen again, and the window can be used.

    Windows disables it while the PIN is asked for.
    """
    enabled: list[object] = []
    monkeypatch.setattr("penfold.ui.certificate_choice.enable", enabled.append)

    def fail(_plan: SigningPlan, signer: Signer, _ask: object) -> None:
        if ends:
            signer.close()
        raise SigningError from cause

    monkeypatch.setattr("penfold.ui.signing.sign_document", fail)
    dialog, _signer = ready_to_sign(shown, choosers, monkeypatch)
    document = shown.document
    choosers[-1].choose(choosers[-1].proposed)
    body = "Another program has it open. Close it in that program and save again." if cause is not None else ""
    assert message_on(shown) == ("Could not sign the document", body)
    assert shown.document is document
    assert shown.get_visible_dialog() is dialog
    assert dialog.sign_button.get_sensitive() == (not ends)
    assert dialog.select_row.get_visible() == ends
    assert enabled == ([shown] if ends else [])


def test_cancelling_the_pin_goes_back_to_the_dialogue(
    shown: "PenfoldWindow", choosers: list[FakeChooser], monkeypatch: pytest.MonkeyPatch
) -> None:
    """With nothing said, as whoever cancels it knows, and with the same certificate."""
    asked: list[Path] = []

    def cancelled(plan: SigningPlan, _signer: Signer, _ask: object) -> None:
        asked.append(plan.saving.target)
        raise SigningCancelledError

    monkeypatch.setattr("penfold.ui.signing.sign_document", cancelled)
    dialog, signer = ready_to_sign(shown, choosers, monkeypatch)
    document, target = shown.document, choosers[-1].proposed
    choosers[-1].choose(target)
    wait_until(lambda: asked == [target] and dialog.sign_button.get_sensitive())
    assert shown.get_visible_dialog() is dialog
    assert dialog.certificate_row.get_title() == HOLDER
    assert signer.closed == 0
    assert shown.document is document


def test_cancelling_while_it_is_signed_stops_it(
    shown: "PenfoldWindow", choosers: list[FakeChooser], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The certificate is closed, so nothing is signed; closing the window waits until that ends."""
    signing, may_end = threading.Event(), threading.Event()

    def slow(_plan: SigningPlan, _signer: Signer, _ask: object) -> None:
        signing.set()
        assert may_end.wait(10)
        raise SigningError

    monkeypatch.setattr("penfold.ui.signing.sign_document", slow)
    dialog, signer = ready_to_sign(shown, choosers, monkeypatch)
    document = shown.document
    choosers[-1].choose(choosers[-1].proposed)
    assert signing.wait(10)
    assert not dialog.sign_button.get_sensitive()
    assert not shown.document_saving.may_close
    dialog.close()
    wait_until(lambda: signer.closed > 0 and shown.get_visible_dialog() is None)
    went_on: list[bool] = []
    shown.document_saving.confirm_discard(went_on.append)
    assert went_on == []
    may_end.set()
    wait_until(lambda: went_on == [True])
    assert shown.get_visible_dialog() is None
    assert shown.document is document


# When it is offered.


def test_it_is_off_for_what_cannot_be_signed(window: "PenfoldWindow", tmp_path: Path, settings: Gio.Settings) -> None:
    assert not action_enabled(window, "sign")
    for path, can_be_signed in (
        (make_pdf(tmp_path / "blank.pdf"), True),
        (sign_pdf(make_pdf(tmp_path / "signed.pdf"), certification=2), True),
        (sign_pdf(make_pdf(tmp_path / "closed.pdf"), certification=1), False),
        (make_pdf_with_permissions(tmp_path / "open.pdf", "modify_annotation", "modify_other"), True),
        (make_pdf_with_permissions(tmp_path / "locked.pdf", "print_highres"), False),
    ):
        open_and_wait(window, path)
        assert action_enabled(window, "sign") == can_be_signed
    settings.set_boolean("respect-permissions", False)
    process_pending_events()
    assert action_enabled(window, "sign")


def test_a_password_is_not_asked_for_again_to_go_on_with_the_copy(
    window: "PenfoldWindow", tmp_path: Path, choosers: list[FakeChooser], ana: Path
) -> None:
    """Neither the one the document was opened with, nor one just set."""
    permissions = ("modify_annotation", "modify_other")
    document = OpenDocument.open(make_pdf_with_password(tmp_path / "secret.pdf", *permissions), USER_PASSWORD)
    assert window.show_document(document)
    for password in (USER_PASSWORD, "1234"):
        if password != USER_PASSWORD:
            document = OpenDocument.open(make_pdf(tmp_path / "contract.pdf"))
            assert window.show_document(document)
            document.execute(ChangeProtectionAndView(document, protection=Protection(password, "")))
        process_pending_events()
        dialog = sign_dialog(window)
        load(dialog, choosers, ana)
        dialog.sign_button.emit("clicked")
        choosers[-1].choose(tmp_path / "copy.pdf")
        wait_until(lambda document=document: window.document is not document)  # type: ignore[misc]
        assert window.document is not None
        assert (window.document.path, len(window.document.signatures)) == (tmp_path / "copy.pdf", 1)
        assert window.document.protection.opening_password == password
        wait_until(lambda: window.get_visible_dialog() is None)


def test_who_knows_the_permissions_password_still_does_with_the_copy(
    window: "PenfoldWindow", tmp_path: Path, choosers: list[FakeChooser], ana: Path
) -> None:
    """It can be signed again, though its permissions do not let others."""
    open_and_wait(window, make_pdf_with_permissions(tmp_path / "locked.pdf", "print_highres"))
    document = window.document
    assert document is not None
    assert document.unlock_protection(OWNER_PASSWORD)
    process_pending_events()
    dialog = sign_dialog(window)
    load(dialog, choosers, ana)
    dialog.sign_button.emit("clicked")
    choosers[-1].choose(tmp_path / "copy.pdf")
    wait_until(lambda: window.document is not document)
    assert window.document is not None
    assert (window.document.path, window.document.opened_by_owner) == (tmp_path / "copy.pdf", True)
    assert window.document.protection == Protection("", OWNER_PASSWORD, window.document.protection.allowed)
    assert action_enabled(window, "sign")


def test_a_merged_document_can_be_signed(tmp_path: Path, ana: Path) -> None:
    """Without a file of its own yet: it is written whole, as Save does."""
    from penfold.signing.signed_copy import sign_document
    from penfold.signing.signer import open_certificate_file
    from penfold.ui.signed_document import signed_path

    files = [PdfToMerge(make_pdf(tmp_path / f"{name}.pdf")) for name in ("one", "two")]
    document = OpenDocument.merge(
        files, tmp_path / "merged.pdf", bookmark_per_file=False, keep_bookmarks=False, respect_permissions=True
    )
    target = signed_path(document)
    assert target == tmp_path / "merged_signed.pdf"
    with open_certificate_file(ana) as signer:
        sign_document(SigningPlan.take(document, target), signer)
    document.close()
    with pikepdf.open(target) as pdf:
        assert (len(pdf.pages), len(read_signatures(pdf))) == (6, 1)


def test_the_certificates_are_shown_by_their_endings() -> None:
    from penfold.ui.file_dialogs import certificate_file_dialog

    shown = certificate_file_dialog().get_default_filter()
    assert shown is not None
    for name, matches in (("ana.p12", True), ("ANA.PFX", True), ("ana.pdf", False)):
        info = Gio.FileInfo()
        info.set_display_name(name)
        assert shown.match(info) == matches
