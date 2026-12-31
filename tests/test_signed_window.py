"""A signed PDF in a window: what it says of it, the tools it leaves, and saving its annotations over it."""

from collections.abc import Callable, Iterator
from pathlib import Path
from typing import TYPE_CHECKING

import pikepdf
import pytest
from gi.repository import Gio

from penfold import config
from penfold.document.annotations import Kind, new_annotation
from penfold.document.commands.annotations import AddAnnotations
from penfold.signing.gnutls import Gnutls
from tests.gtk_helpers import process_pending_events, wait_until
from tests.sample_pdfs import allowing, make_pdf, make_signed_pdf
from tests.sample_signatures import sign_pdf
from tests.test_document_window import action_enabled, open_and_wait, window
from tests.test_encryption import make_encrypted_pdf
from tests.test_form_layer import ChosenFile
from tests.test_page_editing import answer, unsaved_question

if TYPE_CHECKING:
    from penfold.ui.window import PenfoldWindow

__all__ = ["window"]

SIGNED = "Document with digital signatures"
ANNOTATING_AND_SIGNING = "Document with digital signatures. Annotating and signing are allowed"
ONLY_ANNOTATING = "Document with digital signatures. Only annotating is allowed"
SIGNING = "Document with digital signatures. Signing is allowed"
NOTHING_ALLOWED = "Document with digital signatures. Changes are not allowed"
# What changes the document but its annotations; with signatures, all of it is greyed out.
CHANGING = ("add-pages", "add-bookmark", "add-attachments", "protection")
# What leaves the document as it is.
KEPT = ("save-as", "print", "extract-pages", "properties", "find")


@pytest.fixture
def settings() -> Iterator[Gio.Settings]:
    """Return Penfold's settings, with the one used here as it starts afterwards."""
    settings = Gio.Settings(schema_id=config.APP_ID)
    yield settings
    settings.reset("respect-permissions")
    process_pending_events()


@pytest.fixture
def contract(tmp_path: Path) -> Path:
    """A signed PDF whose signers say nothing of changing it."""
    return sign_pdf(make_pdf(tmp_path / "contract.pdf", page_count=2))


@pytest.fixture
def altered(tmp_path: Path) -> Path:
    """A signed PDF somebody changed inside afterwards: the file that was signed cannot be got back from it."""
    path = sign_pdf(make_pdf(tmp_path / "altered.pdf", page_count=2))
    data = bytearray(path.read_bytes())
    data[len(b"%PDF-1.")] ^= 1  # Another version of the format: nothing moves.
    path.write_bytes(data)
    return path


@pytest.fixture
def chosen(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ChosenFile:
    """What Save As chooses, without its dialogue."""
    file = ChosenFile(tmp_path / "copy.pdf")
    monkeypatch.setattr("penfold.ui.document_saving.pdf_file_dialog", file)
    return file


def annotate(window: "PenfoldWindow") -> None:
    document = window.document
    assert document is not None
    note = new_annotation(Kind.COMMENT, 0, (50, 60, 70, 80), (1.0, 0.9, 0.2), "Alex", text="A note")
    document.execute(AddAnnotations(document, [note]))
    process_pending_events()


def saved(window: "PenfoldWindow") -> None:
    """Wait until what was asked to be saved is."""
    wait_until(lambda: window.document is None or not window.document.is_modified)
    wait_until(lambda: not window.document_saving._saving)


def enabled(window: "PenfoldWindow", names: tuple[str, ...]) -> set[bool]:
    return {action_enabled(window, name) for name in names}


# What it says and what it leaves on.


def test_a_signed_pdf_says_so_on_top_and_only_lets_annotate(window: "PenfoldWindow", contract: Path) -> None:
    assert open_and_wait(window, contract)
    banner = window.signatures_banner
    assert banner.get_revealed()
    assert banner.get_title() == SIGNED
    assert banner.get_button_label() == "View Signatures"
    assert enabled(window, CHANGING) == {False}
    assert enabled(window, KEPT) == {True}
    assert enabled(window, ("annotate", "save")) == {True}
    assert not window.document_header.protected_icon.get_visible()
    icon = window.document_header.signature_icon
    assert (icon.get_visible(), icon.get_tooltip_text()) == (True, SIGNED)


# How each is made, what is said of it, and whether it can be annotated and signed.
LIMITED: dict[str, tuple[Callable[[Path], Path], str, bool, bool]] = {
    "for annotating": (lambda path: sign_pdf(path, certification=3), ANNOTATING_AND_SIGNING, True, True),
    "for annotating, with its fields locked": (lambda path: sign_pdf(path, lock=3), ONLY_ANNOTATING, True, False),
    "for filling in forms": (lambda path: sign_pdf(path, certification=2), SIGNING, False, True),
    "for nothing": (lambda path: sign_pdf(path, certification=1), NOTHING_ALLOWED, False, False),
    "for nothing, with its fields locked": (lambda path: sign_pdf(path, lock=1), NOTHING_ALLOWED, False, False),
    "not as it should be": (lambda path: with_something_behind(sign_pdf(path)), NOTHING_ALLOWED, False, False),
}


@pytest.mark.parametrize("case", LIMITED)
def test_what_those_who_signed_do_not_allow_is_said_and_off(
    case: str, window: "PenfoldWindow", tmp_path: Path, settings: Gio.Settings
) -> None:
    """Ignoring the permissions of PDFs does not change it."""
    make, notice, annotating, signing = LIMITED[case]
    assert open_and_wait(window, make(make_pdf(tmp_path / "signed.pdf")))
    for respecting in (True, False):
        settings.set_boolean("respect-permissions", respecting)
        process_pending_events()
        assert window.signatures_banner.get_title() == notice
        assert window.document_header.signature_icon.get_tooltip_text() == notice
        assert (action_enabled(window, "annotate"), action_enabled(window, "sign")) == (annotating, signing)
        assert enabled(window, CHANGING) == {False}
        assert enabled(window, KEPT) == {True}
        assert action_enabled(window, "save") == annotating


@pytest.mark.parametrize(
    ("permissions", "allowed"), [(("modify_annotation", "modify_other"), True), (("print_highres",), False)]
)
def test_a_signed_pdf_with_permissions_follows_them_too(
    permissions: tuple[str, ...], allowed: bool, window: "PenfoldWindow", tmp_path: Path, settings: Gio.Settings
) -> None:
    """It can be annotated and signed if its permissions let, or if they are not respected."""
    path = make_pdf(tmp_path / "signed.pdf")
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        pdf.save(path, encryption=pikepdf.Encryption(owner="owner", user="", allow=allowing(*permissions)))
    sign_pdf(path, aes=Gnutls().encrypted)
    assert open_and_wait(window, path)
    for respecting in (True, False):
        settings.set_boolean("respect-permissions", respecting)
        process_pending_events()
        can_change = allowed or not respecting
        assert window.signatures_banner.get_title() == (SIGNED if can_change else NOTHING_ALLOWED)
        assert enabled(window, ("annotate", "sign", "save")) == {can_change}


def test_a_signed_pdf_with_a_password_is_annotated_and_saved_over(window: "PenfoldWindow", tmp_path: Path) -> None:
    """What is added is encrypted too, in a process apart."""
    path = make_encrypted_pdf(tmp_path / "secret.pdf", "AES, 256 bits", user="")
    before = sign_pdf(path, aes=Gnutls().encrypted).read_bytes()
    assert open_and_wait(window, path)
    annotate(window)
    window.activate_action("win.save", None)
    saved(window)
    after = path.read_bytes()
    assert after.startswith(before)
    assert b"A note" not in after
    assert open_and_wait(window, path)
    assert window.document is not None
    assert [item.text for item in window.document.annotations] == ["A note"]


def with_something_behind(path: Path) -> Path:
    """A PDF that does not end as it should: it can be read, not changed."""
    path.write_bytes(path.read_bytes() + b"\nsomething else\n")
    return path


def test_a_pdf_without_signatures_has_no_banner(window: "PenfoldWindow", contract: Path, tmp_path: Path) -> None:
    assert open_and_wait(window, contract)
    window.signatures_banner.emit("button-clicked")
    assert open_and_wait(window, make_pdf(tmp_path / "plain.pdf"))
    assert not window.signatures_banner.get_revealed()
    assert not window.document_header.signature_icon.get_visible()
    assert enabled(window, (*CHANGING, "annotate", "save")) == {True}


def test_seeing_the_signatures_takes_the_banner_away_and_leaves_the_icon(
    window: "PenfoldWindow", contract: Path
) -> None:
    assert open_and_wait(window, contract)
    icon = window.document_header.signature_icon
    window.signatures_banner.emit("button-clicked")
    process_pending_events()
    assert not window.signatures_banner.get_revealed()
    assert (icon.get_visible(), icon.get_tooltip_text()) == (True, SIGNED)
    # Opened again, it is said again.
    assert open_and_wait(window, contract)
    assert window.signatures_banner.get_revealed()
    assert window.signatures_banner.get_title() == SIGNED
    assert (icon.get_visible(), icon.get_tooltip_text()) == (True, SIGNED)


# Saving.


def test_the_changes_are_saved_over_it_and_what_was_signed_stays(
    window: "PenfoldWindow", contract: Path, chosen: ChosenFile
) -> None:
    before = contract.read_bytes()
    assert open_and_wait(window, contract)
    lengths = [len(before)]
    for shortcut in ("win.save", "win.save-shortcut"):
        annotate(window)
        assert action_enabled(window, "save")
        window.activate_action(shortcut, None)
        saved(window)
        after = contract.read_bytes()
        assert after.startswith(before)
        lengths.append(len(after))
    assert lengths == sorted(set(lengths))
    assert chosen.proposed == ""
    # Save As still proposes a file apart for it.
    annotate(window)
    window.activate_action("win.save-as", None)
    saved(window)
    assert chosen.proposed == "contract_annotated.pdf"


def test_opened_annotated_and_saved_several_times_the_signed_file_is_still_in_it(
    window: "PenfoldWindow", contract: Path
) -> None:
    before = contract.read_bytes()
    for count in range(1, 4):
        assert open_and_wait(window, contract)
        annotate(window)
        window.activate_action("win.save", None)
        saved(window)
        document = window.document
        assert document is not None
        assert len(document.annotations) == count
        assert document.keeps_signed_file
    assert contract.read_bytes().startswith(before)


def test_one_whose_signed_file_cannot_be_got_back_is_saved_in_a_copy_and_then_over_it(
    window: "PenfoldWindow", altered: Path, chosen: ChosenFile
) -> None:
    before = altered.read_bytes()
    assert open_and_wait(window, altered)
    wait_until(lambda: not action_enabled(window, "save"))
    assert window.signatures_banner.get_title() == SIGNED
    annotate(window)
    assert not action_enabled(window, "save")
    window.activate_action("win.save-as", None)
    saved(window)
    assert chosen.proposed == "altered_annotated.pdf"
    assert window.document is not None
    assert window.document.path == chosen.path
    first = chosen.path.read_bytes()
    assert first.startswith(before)
    assert action_enabled(window, "save")
    annotate(window)
    window.activate_action("win.save", None)
    saved(window)
    second = chosen.path.read_bytes()
    assert second.startswith(before)
    assert len(second) > len(first)
    assert altered.read_bytes() == before
    # Its own name from now on: it is no longer the PDF that came signed.
    annotate(window)
    window.activate_action("win.save-as", None)
    assert chosen.proposed == "copy.pdf"
    saved(window)


def test_control_s_asks_then_where_to_save_the_changes(
    window: "PenfoldWindow", altered: Path, chosen: ChosenFile
) -> None:
    """Also at once, before it is known whether the signed file can be got back."""
    assert window.document_opening.open_file(altered)
    window.activate_action("win.save-shortcut", None)
    process_pending_events()
    assert (chosen.proposed, chosen.path.exists()) == ("", False)  # Without changes, there is nothing to ask.
    annotate(window)
    window.activate_action("win.save-shortcut", None)
    saved(window)
    assert chosen.proposed == "altered_annotated.pdf"
    chosen.proposed = ""
    annotate(window)
    window.activate_action("win.save-shortcut", None)
    saved(window)
    assert chosen.proposed == ""
    assert window.document is not None
    assert window.document.path == chosen.path


def test_control_s_saves_any_other_pdf(window: "PenfoldWindow", tmp_path: Path, chosen: ChosenFile) -> None:
    plain = make_pdf(tmp_path / "plain.pdf")
    before = plain.read_bytes()
    assert open_and_wait(window, plain)
    annotate(window)
    window.activate_action("win.save-shortcut", None)
    saved(window)
    assert plain.read_bytes() != before
    assert chosen.proposed == ""


def test_saving_it_from_the_question_on_closing_asks_where(
    window: "PenfoldWindow", altered: Path, chosen: ChosenFile
) -> None:
    before = altered.read_bytes()
    assert open_and_wait(window, altered)
    annotate(window)
    window.close()
    answer(unsaved_question(window), "save")
    wait_until(lambda: not window.get_visible())
    assert chosen.proposed == "altered_annotated.pdf"
    assert chosen.path.read_bytes().startswith(before)
    assert altered.read_bytes() == before


def test_its_original_may_be_chosen_in_save_as(window: "PenfoldWindow", altered: Path, chosen: ChosenFile) -> None:
    before = altered.read_bytes()
    assert open_and_wait(window, altered)
    annotate(window)
    chosen.path = altered
    window.activate_action("win.save-as", None)
    saved(window)
    after = altered.read_bytes()
    assert after.startswith(before)
    assert len(after) > len(before)
    assert action_enabled(window, "save")


def test_of_several_signatures_the_last_one_says_whether_it_is_saved_over(
    window: "PenfoldWindow", altered: Path
) -> None:
    """The file of the first cannot be got back; that of the last, made after it was changed, can."""
    assert open_and_wait(window, sign_pdf(altered, "Second"))
    document = window.document
    assert document is not None
    assert [document.has_signed_file(signature) for signature in document.signatures] == [False, True]
    assert window.document_saving._signed_file is not None
    assert window.document_saving._signed_file.is_kept
    process_pending_events()
    assert action_enabled(window, "save")


@pytest.mark.parametrize(
    ("names", "proposed"),
    [
        (["contract.pdf"], "contract_annotated.pdf"),
        (["contract.pdf", "contract_annotated.pdf"], "contract_annotated (2).pdf"),
        (["contract.pdf", "contract_annotated.pdf", "contract_annotated (2).pdf"], "contract_annotated (3).pdf"),
        (["contract (2).pdf"], "contract (2)_annotated.pdf"),
        (["contract_annotated.pdf"], "contract_annotated (2).pdf"),
        (["contract_annotated (2).pdf", "contract_annotated.pdf"], "contract_annotated (3).pdf"),
        (["minutes 2.1.pdf"], "minutes 2.1_annotated.pdf"),
        (["CONTRACT.PDF"], "CONTRACT_annotated.pdf"),
    ],
)
def test_the_name_proposed_for_the_copy(
    names: list[str], proposed: str, window: "PenfoldWindow", tmp_path: Path, chosen: ChosenFile
) -> None:
    """The first is the document; the others are in its folder."""
    folder = tmp_path / "documents"
    folder.mkdir()
    for name in names:
        (folder / name).write_bytes(b"")
    path = sign_pdf(make_pdf(folder / names[0]))
    assert open_and_wait(window, path)
    window.activate_action("win.save-as", None)  # Without changes, an exact copy: its own name, as any other PDF.
    wait_until(lambda: not window.document_saving._saving)
    assert chosen.proposed == names[0]
    assert chosen.path.read_bytes() == path.read_bytes()
    assert open_and_wait(window, path)
    annotate(window)
    window.activate_action("win.save-as", None)
    saved(window)
    assert chosen.proposed == proposed


def test_pages_of_a_signed_pdf_may_be_extracted_but_not_deleted_after(window: "PenfoldWindow", tmp_path: Path) -> None:
    from penfold.ui.dialogs.extract_pages_dialog import PenfoldExtractPagesDialog

    assert open_and_wait(window, make_signed_pdf(tmp_path / "signed.pdf"))
    window.activate_action("win.extract-pages", None)
    process_pending_events()
    dialog = window.get_visible_dialog()
    assert isinstance(dialog, PenfoldExtractPagesDialog)
    assert not dialog.delete_row.get_sensitive()
