"""The history: the documents opened most recently, where each one was left, and documents opening there again."""

import json
import math
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from gi.repository import Gio

from penfold import config
from penfold.document.document import PdfToMerge
from penfold.document.saving import save
from penfold.ui.document_view import Fit, ReadingPosition
from penfold.ui.recent_documents import RecentDocuments, can_remember, recent_documents
from tests.gtk_helpers import process_pending_events, wait_until, wait_until_stable
from tests.sample_pdfs import make_pdf
from tests.test_document_window import open_and_wait, window

if TYPE_CHECKING:
    from penfold.application import PenfoldApplication
    from penfold.ui.window import PenfoldWindow

__all__ = ["window"]

POSITION = ReadingPosition(page=4, depth=0.25, fit=Fit.MANUAL, zoom=1.6)
OTHER_POSITION = ReadingPosition(page=1, depth=0.5, fit=Fit.WIDTH, zoom=1.0)


def history(tmp_path: Path, limit: int = 10) -> RecentDocuments:
    return RecentDocuments(lambda: limit, tmp_path / "data" / "history.json")  # The folder is made when needed.


def test_documents_are_remembered_the_most_recent_first(tmp_path: Path) -> None:
    recent = history(tmp_path)
    assert recent.documents() == []
    for name in ("a", "b", "c", "a"):  # Opened again: first again.
        recent.remember(tmp_path / f"{name}.pdf")
    expected = [tmp_path / name for name in ("a.pdf", "c.pdf", "b.pdf")]
    assert RecentDocuments(lambda: 10, recent.path).documents() == expected  # Read again from the file.


def test_a_position_is_remembered_by_the_documents_path(tmp_path: Path) -> None:
    recent = history(tmp_path)
    recent.remember(tmp_path / "a.pdf", POSITION)
    recent.remember(tmp_path / "b.pdf")
    assert (recent.position(tmp_path / "a.pdf"), recent.position(tmp_path / "b.pdf")) == (POSITION, None)
    assert recent.position(tmp_path / "unknown.pdf") is None


def test_remembering_a_document_without_a_position_keeps_the_one_known(tmp_path: Path) -> None:
    recent = history(tmp_path)
    recent.remember(tmp_path / "a.pdf", POSITION)
    recent.remember(tmp_path / "a.pdf")
    assert recent.position(tmp_path / "a.pdf") == POSITION
    recent.remember(tmp_path / "a.pdf", OTHER_POSITION)
    assert recent.position(tmp_path / "a.pdf") == OTHER_POSITION


def test_only_as_many_documents_as_the_limit_are_remembered_with_their_positions(tmp_path: Path) -> None:
    recent = history(tmp_path, limit=3)
    for name in ("a", "b", "c", "d"):
        recent.remember(tmp_path / f"{name}.pdf", POSITION)
    assert recent.documents() == [tmp_path / name for name in ("d.pdf", "c.pdf", "b.pdf")]
    assert recent.position(tmp_path / "a.pdf") is None


def test_with_a_limit_of_zero_nothing_is_remembered(tmp_path: Path) -> None:
    recent = history(tmp_path, limit=0)
    recent.remember(tmp_path / "a.pdf", POSITION)
    assert (recent.documents(), recent.position(tmp_path / "a.pdf")) == ([], None)


def test_lowering_the_limit_forgets_the_oldest_documents_at_once(tmp_path: Path) -> None:
    limit = 10
    recent = RecentDocuments(lambda: limit, tmp_path / "history.json")
    for name in ("a", "b", "c"):
        recent.remember(tmp_path / f"{name}.pdf", POSITION)
    recent.trim()  # Within the limit: nothing changes.
    assert len(recent.documents()) == 3
    limit = 1
    recent.trim()
    assert (recent.documents(), recent.position(tmp_path / "b.pdf")) == ([tmp_path / "c.pdf"], None)
    limit = 0
    recent.trim()
    assert recent.documents() == []


def test_clearing_forgets_every_document_with_its_position(tmp_path: Path) -> None:
    recent = history(tmp_path)
    recent.clear()  # Nothing to clear yet: nothing happens.
    recent.remember(tmp_path / "a.pdf", POSITION)
    recent.clear()
    assert (recent.documents(), recent.position(tmp_path / "a.pdf"), recent.path.exists()) == ([], None, False)


def test_forgetting_a_document_takes_it_out_with_its_position(tmp_path: Path) -> None:
    recent = history(tmp_path)
    for name in ("a", "b", "c"):
        recent.remember(tmp_path / f"{name}.pdf", POSITION)
    recent.forget(tmp_path / "b.pdf")
    recent.forget(tmp_path / "unknown.pdf")  # Not in the list: nothing happens.
    assert recent.documents() == [tmp_path / "c.pdf", tmp_path / "a.pdf"]
    assert recent.position(tmp_path / "b.pdf") is None
    recent.forget(tmp_path / "c.pdf")
    recent.forget(tmp_path / "a.pdf")
    assert recent.documents() == []


@pytest.mark.parametrize(
    ("path", "remembered"),
    [
        ("/run/user/1000/doc/4a5b6c/report.pdf", False),  # The document portal, on the host.
        ("/run/flatpak/doc/4a5b6c/report.pdf", False),  # The document portal, inside the Flatpak.
        ("/run/media/usb/report.pdf", True),  # A USB stick, outside the Flatpak.
        ("/home/user/doc/report.pdf", True),
        ("/run/user/1000/report.pdf", True),
    ],
)
@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no document portal (tests/windows/test_sandbox.py)")
def test_documents_from_the_portal_are_not_remembered(tmp_path: Path, path: str, remembered: bool) -> None:
    assert can_remember(Path(path)) == remembered
    recent = history(tmp_path)
    recent.remember(Path(path), POSITION)
    assert (recent.documents() == [Path(path)]) == remembered


def test_without_access_to_the_home_folder_nothing_is_offered_nor_changed(tmp_path: Path) -> None:
    kept = history(tmp_path)
    for name in ("a", "b"):
        kept.remember(tmp_path / f"{name}.pdf", POSITION)
    written = kept.path.read_text(encoding="utf-8")
    recent = RecentDocuments(lambda: 1, kept.path, reopens=False)
    assert not recent.reopens
    assert (recent.documents(), recent.position(tmp_path / "a.pdf")) == ([], None)
    recent.remember(tmp_path / "c.pdf", OTHER_POSITION)
    recent.remember(tmp_path / "a.pdf", OTHER_POSITION)
    recent.forget(tmp_path / "b.pdf")
    recent.trim()  # Even with a lower limit, what is kept stays for when the access comes back.
    assert kept.path.read_text(encoding="utf-8") == written
    assert kept.documents() == [tmp_path / "b.pdf", tmp_path / "a.pdf"]
    assert recent.remembers_anything()  # Something to clear.
    recent.clear()
    assert not recent.remembers_anything()
    assert not kept.path.exists()


def test_remembers_anything_says_whether_something_is_kept(tmp_path: Path) -> None:
    recent = history(tmp_path)
    assert recent.reopens
    assert not recent.remembers_anything()
    recent.remember(tmp_path / "a.pdf")
    assert recent.remembers_anything()


@pytest.mark.parametrize("content", ["not json", '["a list"]', '{"documents": 3}'])
def test_a_damaged_file_remembers_nothing_and_is_replaced(tmp_path: Path, content: str) -> None:
    recent = history(tmp_path)
    recent.path.parent.mkdir()
    recent.path.write_text(content)
    assert recent.documents() == []
    recent.remember(tmp_path / "a.pdf", POSITION)
    assert (recent.documents(), recent.position(tmp_path / "a.pdf")) == ([tmp_path / "a.pdf"], POSITION)


def test_invalid_documents_in_the_file_are_left_out(tmp_path: Path) -> None:
    good = {"page": 2, "depth": 0.5, "fit": "width", "zoom": 1}

    def path(name: str) -> str:
        """Where a document is, as the history writes it: a path that is absolute on every system."""
        return str(tmp_path / name)

    documents = [
        {"path": path("good.pdf"), "position": good},
        {"path": path("negative.pdf"), "position": {**good, "page": -1}},
        {"path": path("fit.pdf"), "position": {**good, "fit": "sideways"}},
        {"path": path("zoom.pdf"), "position": {**good, "zoom": 0}},
        {"path": path("missing.pdf"), "position": {"page": 2}},
        {"path": path("good.pdf")},  # Twice: the first one counts.
        {"path": ""},
        {"position": good},
        path("text.pdf"),
    ]
    recent = history(tmp_path)
    recent.path.parent.mkdir()
    recent.path.write_text(json.dumps({"documents": documents}))
    names = ("good.pdf", "negative.pdf", "fit.pdf", "zoom.pdf", "missing.pdf")
    assert recent.documents() == [tmp_path / name for name in names]  # A wrong position leaves only the position out.
    positions = [recent.position(tmp_path / name) for name in names]
    assert positions == [ReadingPosition(2, 0.5, Fit.WIDTH, 1.0)] + [None] * 4


def test_watching_tells_the_changes_of_the_history_and_not_of_others_in_its_folder(tmp_path: Path) -> None:
    recent = history(tmp_path)
    told: list[bool] = []
    monitor = recent.watch(lambda: told.append(True))
    try:
        (recent.path.parent / "other.json").write_text("{}", encoding="utf-8")
        wait_until_stable(lambda: len(told), settle=1.0)
        assert told == []
        recent.remember(tmp_path / "a.pdf")  # The first time: a file takes the place of none.
        wait_until(lambda: bool(told))
        told.clear()
        recent.remember(tmp_path / "b.pdf")  # Then, the place of the one before.
        wait_until(lambda: bool(told))
    finally:
        monitor.cancel()


def test_a_file_that_cannot_be_written_is_only_logged(tmp_path: Path) -> None:
    blocked = tmp_path / "blocked"
    blocked.write_text("a file where the folder should be")
    RecentDocuments(lambda: 10, blocked / "history.json").remember(tmp_path / "a.pdf", POSITION)


def test_lowering_documents_to_remember_forgets_the_oldest_at_once(
    application: "PenfoldApplication",  # noqa: ARG001 (it follows the setting)
    history_file: Path,
    tmp_path: Path,
) -> None:
    history_file.unlink(missing_ok=True)
    settings = Gio.Settings(schema_id=config.APP_ID)
    recent = recent_documents(settings)
    for name in ("a", "b", "c"):
        recent.remember(tmp_path / f"{name}.pdf")
    try:
        settings.set_int("remembered-documents", 2)
        wait_until(lambda: recent.documents() == [tmp_path / "c.pdf", tmp_path / "b.pdf"])
    finally:
        settings.reset("remembered-documents")


@pytest.fixture
def remembering(history_file: Path) -> Iterator[Gio.Settings]:
    """Start with nothing remembered; give the settings, put back to their defaults afterwards."""
    history_file.unlink(missing_ok=True)
    settings = Gio.Settings(schema_id=config.APP_ID)
    yield settings
    settings.reset("remember-position")


def read_on(window: "PenfoldWindow", page: int) -> None:
    """Go to a page and zoom in by hand, as a reader would."""
    view = window.document_view
    view.go_to(page)
    view.zoom_in()
    process_pending_events()


def test_a_document_opens_again_where_it_was_left(
    window: "PenfoldWindow",
    tmp_path: Path,
    remembering: Gio.Settings,  # noqa: ARG001
) -> None:
    report, other = make_pdf(tmp_path / "report.pdf", 12), make_pdf(tmp_path / "other.pdf")
    assert open_and_wait(window, report)
    read_on(window, 6)
    view = window.document_view
    left = view.reading_position()
    assert left is not None
    assert (left.page, left.fit) == (6, Fit.MANUAL)
    assert open_and_wait(window, other)  # Replacing it keeps where it was left.
    assert (view.current_page, view.fit) == (0, Fit.WIDTH)  # Never opened before: from the start.
    assert open_and_wait(window, report)
    wait_until_stable(lambda: (view.current_page, view.zoom))
    shown = view.reading_position()
    assert shown is not None
    assert (shown.page, shown.fit, math.isclose(shown.zoom, left.zoom)) == (6, Fit.MANUAL, True)
    assert math.isclose(shown.depth, left.depth, abs_tol=0.01)
    assert window.document_header.page_entry.entry.get_text() == "7"


def test_without_the_preference_documents_open_from_the_start(
    window: "PenfoldWindow", tmp_path: Path, remembering: Gio.Settings
) -> None:
    report, other = make_pdf(tmp_path / "report.pdf", 12), make_pdf(tmp_path / "other.pdf")
    remembering.set_boolean("remember-position", False)
    assert open_and_wait(window, report)
    read_on(window, 6)
    assert open_and_wait(window, other)
    assert recent_documents(remembering).documents() == [other, report]  # Still in the history, without a position.
    remembering.set_boolean("remember-position", True)
    assert open_and_wait(window, report)  # Nothing was kept while it was off.
    assert window.document_view.current_page == 0


def test_a_remembered_page_beyond_the_end_opens_from_the_start(
    window: "PenfoldWindow", tmp_path: Path, remembering: Gio.Settings
) -> None:
    report = make_pdf(tmp_path / "report.pdf")
    recent_documents(remembering).remember(report, POSITION)  # Page 5 of a PDF that now has 3.
    assert open_and_wait(window, report)
    assert (window.document_view.current_page, window.document_view.fit) == (0, Fit.WIDTH)


def test_a_document_saved_under_another_name_is_remembered_by_its_new_file(
    window: "PenfoldWindow", tmp_path: Path, remembering: Gio.Settings
) -> None:
    report, copy = make_pdf(tmp_path / "report.pdf"), tmp_path / "copy.pdf"
    assert open_and_wait(window, report)
    assert window.document is not None
    window.document_saving._write(window.document.save_plan(copy), None)
    wait_until(lambda: recent_documents(remembering).documents()[:1] == [copy])
    assert recent_documents(remembering).documents() == [copy, report]


def test_a_new_document_is_remembered_once_saved(
    window: "PenfoldWindow", tmp_path: Path, remembering: Gio.Settings
) -> None:
    from penfold.ui.dialogs.merge_dialog import MergeRequest  # Its template needs the resources (conftest).

    files = [PdfToMerge(make_pdf(tmp_path / name)) for name in ("first.pdf", "second.pdf")]
    window.document_opening.merge(files, MergeRequest(files, bookmark_per_file=False, keep_bookmarks=False))
    assert window.document is not None
    assert window.document.is_new
    assert recent_documents(remembering).documents() == []
    plan = window.document.save_plan(tmp_path / "merged.pdf")
    save(plan)
    window.document.mark_saved(plan)
    assert recent_documents(remembering).documents() == [plan.target]
