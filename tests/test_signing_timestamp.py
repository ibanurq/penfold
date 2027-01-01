"""The timestamp in the dialogue that signs: the servers, adding one, waiting for it, and what if it cannot be had.

The servers are in the tests themselves (timestamp_server.py): nothing here connects to the internet.
"""

import re
import shutil
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from gi.repository import Adw, Gio, Gtk

from penfold import config
from penfold.errors import InvalidTimestampError, NoTimestampAnswerError, SigningError
from penfold.signing.signed_copy import SigningPlan
from penfold.signing.signer import Signer
from tests.gtk_helpers import process_pending_events, wait_until
from tests.test_document_window import window
from tests.test_signing import FakeChooser, ana, choosers, load, ready_to_sign, shown, sign_dialog
from tests.timestamp_server import HAS_OPENSSL, TimestampAuthority, TimestampServer, serving

if TYPE_CHECKING:
    from penfold.ui.dialogs.sign_dialog import PenfoldSignDialog
    from penfold.ui.window import PenfoldWindow

__all__ = ["ana", "choosers", "shown", "window"]

SETTING = "timestamp-servers"
LAST_USED_SETTING = "last-timestamp-server"
needs_openssl = pytest.mark.skipif(not HAS_OPENSSL, reason="openssl is not installed")


@pytest.fixture(autouse=True)
def settings(settings_schemas: Path) -> Iterator[Gio.Settings]:  # noqa: ARG001
    """The settings, without any server added or used at the end."""
    kept = Gio.Settings(schema_id=config.APP_ID)
    yield kept
    for setting in (SETTING, LAST_USED_SETTING):
        kept.reset(setting)


@pytest.fixture
def server(tmp_path: Path) -> Iterator[TimestampServer]:
    """A server that gives good timestamps, if OpenSSL is there to make them."""
    authority = TimestampAuthority(tmp_path / "authority")
    with serving(authority.answer) as answering:
        yield answering


def last_used() -> str:
    """The address of the server that is to be proposed, as it is kept; "" if none."""
    return Gio.Settings(schema_id=config.APP_ID).get_string(LAST_USED_SETTING)


def names(dialog: "PenfoldSignDialog") -> list[str]:
    """The servers that can be chosen."""
    model = dialog.server_row.get_model()
    assert isinstance(model, Gtk.StringList)
    return [model.get_string(place) or "" for place in range(model.get_n_items())]


def rows(dialog: "PenfoldSignDialog") -> list[tuple[str, str, bool]]:
    """The servers in the page: the name, the address, and whether it has a bin."""
    found: list[tuple[str, str, bool]] = []

    def look(widget: Gtk.Widget) -> None:
        if isinstance(widget, Adw.ActionRow):
            found.append((widget.get_title(), widget.get_subtitle() or "", bin_of(widget) is not None))
            return
        child = widget.get_first_child()
        while child is not None:
            look(child)
            child = child.get_next_sibling()

    look(dialog.servers.servers_group)
    return found


def bin_of(widget: Gtk.Widget) -> Gtk.Button | None:
    """The first button there is in something."""
    if isinstance(widget, Gtk.Button):
        return widget
    child = widget.get_first_child()
    while child is not None:
        if (found := bin_of(child)) is not None:
            return found
        child = child.get_next_sibling()
    return None


INCLUDED = [
    ("Sectigo", "http://timestamp.sectigo.com/qualified", False),
    ("DigiCert", "http://timestamp.digicert.com", False),
]


def write(dialog: "PenfoldSignDialog", name: str, url: str) -> None:
    """Write a server to add."""
    dialog.servers.name_row.set_text(name)
    dialog.servers.address_row.set_text(url)


def question_on(window: "PenfoldWindow") -> Adw.AlertDialog:
    """The question that asks what to do without the timestamp."""
    wait_until(lambda: isinstance(window.get_visible_dialog(), Adw.AlertDialog))
    question = window.get_visible_dialog()
    assert isinstance(question, Adw.AlertDialog)
    return question


# The options.


def test_it_is_off_at_first(shown: "PenfoldWindow") -> None:
    dialog = sign_dialog(shown)
    assert names(dialog) == ["Sectigo", "DigiCert"]
    assert (dialog.stamp_row.get_active(), dialog.stamp_row.is_sensitive()) == (False, True)
    assert not dialog.server_row.is_sensitive()
    assert not dialog.permission_note.get_visible()
    chosen = [dialog.server]
    dialog.stamp_row.set_active(True)
    assert dialog.server_row.is_sensitive()
    chosen.append(dialog.server)
    dialog.server_row.set_selected(1)
    chosen.append(dialog.server)
    assert [server and server.name for server in chosen] == [None, "Sectigo", "DigiCert"]


def test_without_permission_to_connect_it_is_greyed_out(
    shown: "PenfoldWindow", monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("penfold.ui.signing.may_connect", lambda: False)
    dialog = sign_dialog(shown)
    assert not dialog.stamp_row.is_sensitive()
    assert not dialog.server_row.is_sensitive()
    assert dialog.permission_note.get_visible()
    assert dialog.server is None


# The servers.


@needs_openssl
def test_a_server_that_gives_timestamps_is_added_and_chosen(
    shown: "PenfoldWindow", server: TimestampServer, settings: Gio.Settings
) -> None:
    dialog = sign_dialog(shown)
    page = dialog.servers
    dialog.stamp_row.set_active(True)
    dialog.navigation.push(page)
    assert rows(dialog) == INCLUDED
    assert not page.add_row.get_sensitive()
    write(dialog, "  <b>Mine</b> & Co ", f" {server.url} ")
    assert page.add_row.get_sensitive()
    page.add_row.emit("activated")
    assert page.spinner.get_visible()
    assert (page.name_row.get_editable(), page.add_row.get_sensitive()) == (False, False)
    # They would lose the focus, and GTK complains.
    assert page.name_row.is_sensitive()
    wait_until(lambda: len(rows(dialog)) == 3)
    assert rows(dialog) == [*INCLUDED, ("<b>Mine</b> & Co", server.url, True)]
    assert (page.name_row.get_text(), page.address_row.get_text()) == ("", "")
    assert (page.spinner.get_visible(), page.error_label.get_visible()) == (False, False)
    assert page.name_row.get_editable()
    assert settings.get_value(SETTING).unpack() == [("<b>Mine</b> & Co", server.url)]
    assert names(dialog) == ["Sectigo", "DigiCert", "<b>Mine</b> & Co"]
    assert dialog.server is not None
    assert dialog.server.url == server.url
    # It is there the next time, and not twice.
    write(dialog, "Again", server.url)
    assert not page.add_row.get_sensitive()
    dialog.force_close()
    process_pending_events()
    assert len(rows(sign_dialog(shown))) == 3


def test_a_server_that_does_not_give_them_is_not_added(shown: "PenfoldWindow", settings: Gio.Settings) -> None:
    """What was written stays, to correct it; writing takes away what went wrong."""
    dialog = sign_dialog(shown)
    page = dialog.servers
    dialog.navigation.push(page)
    with serving(lambda _query: b"<html>") as wrong:
        write(dialog, "Mine", wrong.url)
        page.address_row.emit("entry-activated")
        wait_until(page.error_label.get_visible)
    assert rows(dialog) == INCLUDED
    assert settings.get_value(SETTING).unpack() == []
    assert (page.name_row.get_text(), page.address_row.get_text()) == ("Mine", wrong.url)
    assert (page.spinner.get_visible(), page.add_row.get_sensitive()) == (False, True)
    page.address_row.set_text("http://127.0.0.1:1/")
    assert not page.error_label.get_visible()


@pytest.mark.parametrize(
    ("name", "url"),
    [
        ("", ""),
        ("Mine", " "),
        (" ", "http://127.0.0.1:1/"),
        ("Mine", "http://timestamp.digicert.com"),
    ],
)
def test_what_is_missing_or_already_there_is_not_tried(shown: "PenfoldWindow", name: str, url: str) -> None:
    dialog = sign_dialog(shown)
    write(dialog, name, url)
    assert not dialog.servers.add_row.get_sensitive()
    dialog.servers.name_row.emit("entry-activated")
    assert not dialog.servers.spinner.get_visible()


@pytest.mark.parametrize("closes", [True, False])
def test_leaving_the_page_stops_trying(shown: "PenfoldWindow", settings: Gio.Settings, closes: bool) -> None:
    dialog = sign_dialog(shown)
    page = dialog.servers
    dialog.navigation.push(page)
    wait_until(page.get_mapped)
    with serving(lambda _query: b"") as slow:

        def wait(_query: bytes) -> bytes:
            slow.release.wait(10)
            return b""

        slow.answer = wait
        write(dialog, "Mine", slow.url)
        page.add_row.emit("activated")
        wait_until(lambda: bool(slow.asked))
        if closes:
            dialog.close()
        else:
            dialog.navigation.pop()
        wait_until(lambda: not page.spinner.get_visible())
        wait_until(lambda: not any(thread.name == "penfold-server-trial" for thread in threading.enumerate()))
        process_pending_events()
    assert not page.error_label.get_visible()
    assert settings.get_value(SETTING).unpack() == []


def test_one_added_can_be_removed(shown: "PenfoldWindow", settings: Gio.Settings) -> None:
    """If it was the one chosen, the first is; if not, the one chosen stays."""
    from penfold.ui.timestamp_servers import TimestampServer as Server
    from penfold.ui.timestamp_servers import TimestampServers

    for each in ("One", "Two"):
        TimestampServers().add(Server(each, f"http://{each}.example.com"))
    dialog = sign_dialog(shown)
    dialog.stamp_row.set_active(True)
    dialog.server_row.set_selected(3)
    for left, chosen in ((["Two"], "Two"), ([], "Sectigo")):
        button = bin_of(dialog.servers.servers_group)
        assert button is not None
        assert button.get_tooltip_text() == "Remove"
        button.emit("clicked")
        assert names(dialog) == ["Sectigo", "DigiCert", *left]
        assert [name for name, _url, _has_bin in rows(dialog)] == names(dialog)
        assert dialog.server is not None
        assert dialog.server.name == chosen
    assert settings.get_value(SETTING).unpack() == []


def test_the_last_one_used_is_proposed(shown: "PenfoldWindow") -> None:
    """Also one the user added, while it is there; the timestamp is still off."""
    from penfold.ui.timestamp_servers import INCLUDED as PROVIDED
    from penfold.ui.timestamp_servers import TimestampServer as Server
    from penfold.ui.timestamp_servers import TimestampServers

    def proposed() -> list[Server | None]:
        """The server with the timestamp off, as it is at first, and with it on."""
        dialog = sign_dialog(shown)
        chosen = [dialog.server]
        dialog.stamp_row.set_active(True)
        chosen.append(dialog.server)
        dialog.force_close()
        process_pending_events()
        return chosen

    servers, mine = TimestampServers(), Server("Mine", "http://mine.example.com")
    servers.add(mine)
    sectigo, digicert = PROVIDED
    assert proposed() == [None, sectigo]
    for server in (digicert, mine):
        servers.propose(server)
        assert proposed() == [None, server]
    servers.remove(mine)
    assert proposed() == [None, sectigo]


def test_many_servers_do_not_change_the_height(shown: "PenfoldWindow") -> None:
    from penfold.ui.timestamp_servers import TimestampServer as Server
    from penfold.ui.timestamp_servers import TimestampServers

    def height() -> int:
        dialog = sign_dialog(shown)
        wait_until(dialog.options.get_mapped)
        measured = dialog.navigation.measure(Gtk.Orientation.VERTICAL, 440)[1]
        dialog.force_close()
        process_pending_events()
        return measured

    before = height()
    for place in range(30):
        TimestampServers().add(Server(str(place), f"http://{place}.example.com"))
    assert height() == before


# Signing.


def ready_with_server(
    shown: "PenfoldWindow", choosers: list[FakeChooser], certificate: Path, url: str
) -> "PenfoldSignDialog":
    """The dialogue with a certificate and this server chosen."""
    from penfold.ui.timestamp_servers import TimestampServer as Server
    from penfold.ui.timestamp_servers import TimestampServers

    TimestampServers().add(Server("Mine", url))
    dialog = sign_dialog(shown)
    load(dialog, choosers, certificate)
    dialog.stamp_row.set_active(True)
    dialog.server_row.set_selected(2)
    return dialog


@needs_openssl
def test_the_copy_has_the_timestamp(
    shown: "PenfoldWindow", choosers: list[FakeChooser], ana: Path, server: TimestampServer
) -> None:
    document = shown.document
    dialog = ready_with_server(shown, choosers, ana, server.url)
    dialog.sign_button.emit("clicked")
    assert dialog.views.get_visible_child_name() == "options"  # Until it is known where to write the copy.
    choosers[-1].choose(choosers[-1].proposed)
    assert dialog.views.get_visible_child_name() == "progress"
    wait_until(lambda: shown.document is not document)
    assert shown.document is not None
    [signature] = shown.document.signatures
    assert signature.timestamp is not None
    assert signature.timestamp.issuer == "Sellos de prueba"
    assert len(server.asked) == 1


@pytest.mark.parametrize("stamped", [True, False])
def test_the_server_is_remembered_once_it_gives_the_timestamp(
    shown: "PenfoldWindow", choosers: list[FakeChooser], monkeypatch: pytest.MonkeyPatch, stamped: bool
) -> None:
    """Not before, and not if the document is signed without one, whichever is chosen."""
    document = shown.document
    assert document is not None
    original = document.path

    def copy(plan: SigningPlan, _signer: Signer, ask: object) -> None:
        assert (ask is not None) == stamped
        assert last_used() == ""
        shutil.copy(original, plan.saving.target)

    monkeypatch.setattr("penfold.ui.signing.sign_document", copy)
    dialog, _signer = ready_to_sign(shown, choosers, monkeypatch)
    dialog.server_row.set_selected(1)
    dialog.stamp_row.set_active(stamped)
    choosers[-1].choose(choosers[-1].proposed)
    wait_until(lambda: shown.document is not document)
    assert last_used() == ("http://timestamp.digicert.com" if stamped else "")


def test_without_it_nothing_is_signed_unless_the_user_says_so(
    shown: "PenfoldWindow",
    tmp_path: Path,
    choosers: list[FakeChooser],
    ana: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    document, copy = shown.document, tmp_path / "contract_signed.pdf"
    with serving(lambda _query: b"") as gone:
        pass
    dialog = ready_with_server(shown, choosers, ana, gone.url)
    for response in ("back", "sign"):
        dialog.sign_button.emit("clicked")
        choosers[-1].choose(copy)
        question = question_on(shown)
        assert (question.get_heading(), question.get_body()) == (
            "Could not get the timestamp",
            "The server “Mine” does not respond. The document has not been signed yet.",
        )
        assert question.get_close_response() == "back"
        assert not copy.exists()
        assert dialog.views.get_visible_child_name() == "options"
        assert dialog.sign_button.get_sensitive()
        question.set_close_response(response)
        question.close()
        wait_until(lambda question=question: shown.get_visible_dialog() is not question)  # type: ignore[misc]
    wait_until(lambda: shown.document is not document)
    assert shown.document is not None
    assert shown.document.path == copy
    [signature] = shown.document.signatures
    assert signature.timestamp is None
    assert last_used() == ""
    # Why, in a line each time: a server that is not there is nothing odd.
    logged = [record for record in caplog.records if record.name == "penfold.ui.signing"]
    assert len(logged) == 2
    assert all(gone.url in record.getMessage() and record.exc_info is None for record in logged)


@pytest.mark.parametrize(
    ("error", "says"), [(NoTimestampAnswerError(), "does not respond"), (InvalidTimestampError(), "a valid timestamp")]
)
def test_why_there_is_no_timestamp(
    shown: "PenfoldWindow",
    choosers: list[FakeChooser],
    monkeypatch: pytest.MonkeyPatch,
    error: SigningError,
    says: str,
) -> None:
    def fail(_plan: SigningPlan, _signer: Signer, ask: object) -> None:
        assert ask is not None
        raise error

    monkeypatch.setattr("penfold.ui.signing.sign_document", fail)
    dialog, signer = ready_to_sign(shown, choosers, monkeypatch)
    dialog.stamp_row.set_active(True)
    choosers[-1].choose(choosers[-1].proposed)
    question = question_on(shown)
    assert re.fullmatch(rf"The server “Sectigo” .*{says}\. The document has not been signed yet\.", question.get_body())
    question.close()
    wait_until(lambda: shown.get_visible_dialog() is dialog)
    assert signer.closed == 0


def test_cancelling_while_it_is_asked_for_stops_it(
    shown: "PenfoldWindow", tmp_path: Path, choosers: list[FakeChooser], ana: Path
) -> None:
    """At once, though the server does not answer, and nothing is said."""
    document = shown.document
    with serving(lambda _query: b"") as slow:

        def wait(_query: bytes) -> bytes:
            slow.release.wait(10)
            return b""

        slow.answer = wait
        dialog = ready_with_server(shown, choosers, ana, slow.url)
        dialog.sign_button.emit("clicked")
        choosers[-1].choose(choosers[-1].proposed)
        wait_until(lambda: bool(slow.asked))
        dialog.close()
        wait_until(lambda: not any(thread.name == "penfold-sign" for thread in threading.enumerate()))
        wait_until(lambda: shown.document_saving.may_close)
    wait_until(lambda: shown.get_visible_dialog() is None)
    assert shown.document is document
    assert [path.name for path in tmp_path.glob("*.pdf")] == ["contract.pdf"]
