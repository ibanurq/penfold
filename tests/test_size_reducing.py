"""The "Reduce Size" dialogue and reducing the document from its window."""

import threading
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import TYPE_CHECKING

import pikepdf
import pytest
from gi.repository import Adw, GLib

from penfold.document import size_reduction
from penfold.document.commands.size import ReduceSize
from penfold.document.document import OpenDocument
from penfold.document.saving import save
from penfold.document.size_reduction import ReducedDocument, ReducePlan, SizeChange, SizeReductionError
from penfold.document.smaller_images import ImageColor, ImageQuality, Reduction
from tests.gtk_helpers import process_pending_events, wait_until
from tests.sample_pdfs import make_pdf, make_pdf_with_permissions, make_pdf_with_photos, make_signed_pdf
from tests.test_document_window import action_enabled, open_and_wait
from tests.test_open_windows import toasts_of

if TYPE_CHECKING:
    from penfold.application import PenfoldApplication
    from penfold.ui.dialogs.reduce_size_dialog import PenfoldReduceSizeDialog
    from penfold.ui.window import PenfoldWindow

MEDIUM = Reduction(ImageColor.COLOR, ImageQuality.MEDIUM)


@pytest.fixture
def window(application: "PenfoldApplication") -> Iterator["PenfoldWindow"]:
    from penfold.ui.window import PenfoldWindow

    new_window = PenfoldWindow(application)
    new_window.set_default_size(1100, 750)
    new_window.present()
    yield new_window
    dialog = new_window.get_visible_dialog()
    if dialog is not None:
        dialog.force_close()
    new_window.destroy()
    process_pending_events()


def make_dialog() -> "PenfoldReduceSizeDialog":
    from penfold.ui.dialogs.reduce_size_dialog import PenfoldReduceSizeDialog

    return PenfoldReduceSizeDialog()


# The dialogue.


@pytest.mark.usefixtures("application")
def test_it_starts_in_color_with_the_medium_quality_and_tells_what_is_chosen() -> None:
    dialog = make_dialog()
    assert dialog.chosen == MEDIUM
    changes: list[Reduction] = []
    dialog.connect("choice-changed", lambda _dialog: changes.append(dialog.chosen))
    for button in (
        dialog.grayscale_check,
        dialog.black_and_white_check,
        dialog.high_check,
        dialog.low_check,
        dialog.color_check,
    ):
        button.set_active(True)
    color, quality = ImageColor, ImageQuality
    assert changes == [  # Once each.
        Reduction(color.GRAYSCALE, quality.MEDIUM),
        Reduction(color.BLACK_AND_WHITE, quality.MEDIUM),
        Reduction(color.BLACK_AND_WHITE, quality.HIGH),
        Reduction(color.BLACK_AND_WHITE, quality.LOW),
        Reduction(color.COLOR, quality.LOW),
    ]


@pytest.mark.usefixtures("application")
def test_the_size_is_told_until_something_else_is_chosen() -> None:
    dialog = make_dialog()
    assert dialog.size_label.get_label() == "Calculating…"
    dialog.show_size(SizeChange(20_000_000, 3_800_000))
    assert dialog.size_label.get_label() == f"{GLib.format_size(3_800_000)} (-81%)"
    dialog.high_check.set_active(True)
    assert dialog.size_label.get_label() == "Calculating…"


@pytest.mark.parametrize(
    ("after", "percentage"), [(1_000_000, "0%"), (999_000, "0%"), (1_020_000, "+2%"), (980_000, "-2%")]
)
def test_the_percentage_says_whether_it_takes_less_or_more(after: int, percentage: str) -> None:
    from penfold.ui.dialogs.reduce_size_dialog import described

    assert described(SizeChange(1_000_000, after)) == f"{GLib.format_size(after)} ({percentage})"


@pytest.mark.usefixtures("application")
def test_it_is_asked_once_and_then_shows_how_far_it_went() -> None:
    dialog = make_dialog()
    requests: list[Reduction] = []
    dialog.connect("reduce-requested", lambda _dialog, reduction: requests.append(reduction))
    dialog.low_check.set_active(True)
    dialog.reduce_button.emit("clicked")
    assert requests == [Reduction(ImageColor.COLOR, ImageQuality.LOW)]
    assert not dialog.reduce_button.get_sensitive()
    assert not dialog.options.get_sensitive()
    dialog.show_progress(11, 20)
    assert dialog.views.get_visible_child_name() == "progress"
    assert dialog.progress.image_label.get_label() == "Image 12 of 20"
    assert dialog.progress.progress_bar.get_fraction() == pytest.approx(0.55)
    dialog.show_progress(20, 20)  # Reduced: only writing the document is left.
    assert dialog.progress.image_label.get_label() == "Image 20 of 20"
    dialog.show_progress(0, 0)  # Without images, there is none to name.
    assert not dialog.progress.image_label.get_visible()
    dialog.show_done()
    assert dialog.progress.progress_bar.get_fraction() == 1


# From the window.


def reduce_dialog(window: "PenfoldWindow") -> "PenfoldReduceSizeDialog":
    from penfold.ui.dialogs.reduce_size_dialog import PenfoldReduceSizeDialog

    window.activate_action("win.reduce-size")
    dialog = window.get_visible_dialog()
    assert isinstance(dialog, PenfoldReduceSizeDialog)
    return dialog


def is_told(dialog: "PenfoldReduceSizeDialog") -> bool:
    """Whether the dialogue says the size already."""
    return dialog.size_label.get_label() != "Calculating…"


def photo_sides(window: "PenfoldWindow") -> list[int]:
    """The pixels a side of the photo of each page, as the document is now."""
    assert window.document is not None
    pdf: pikepdf.Pdf = window.document.sources.pdf(0)
    return [int(page.Resources.XObject.Photo.Width) for page in pdf.pages]


def is_modified(window: "PenfoldWindow") -> bool:
    assert window.document is not None
    return window.document.is_modified


def test_the_document_is_reduced_about_as_much_as_was_told_and_undone_at_once(
    window: "PenfoldWindow", tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    open_and_wait(window, make_pdf_with_photos(tmp_path / "photos.pdf", 3))
    toasts = toasts_of(monkeypatch, window)
    dialog = reduce_dialog(window)
    wait_until(lambda: is_told(dialog))
    told = dialog.size_label.get_label()
    assert told.endswith("%)")
    dialog.reduce_button.emit("clicked")
    wait_until(lambda: dialog.progress.progress_bar.get_fraction() == 1)
    wait_until(lambda: window.get_visible_dialog() is None)
    assert photo_sides(window) == [150] * 3
    [toast] = toasts
    # As told, more or less: the size told was worked out without writing the reduced document.
    title = toast.get_title() or ""
    assert title.startswith("New document size: ")
    assert title.endswith(told[told.index("(") :])
    assert toast.get_button_label() == "_Undo"
    assert is_modified(window)
    # The pages are drawn from the reduced document.
    assert window.renderer is not None
    assert window.document is not None
    assert window.renderer.sources == window.document.sources.spans
    toast.emit("button-clicked")
    assert photo_sides(window) == [600] * 3
    assert not is_modified(window)


def test_a_size_told_already_is_said_at_once(window: "PenfoldWindow", tmp_path: Path) -> None:
    open_and_wait(window, make_pdf_with_photos(tmp_path / "photos.pdf", 2))
    dialog = reduce_dialog(window)
    wait_until(lambda: is_told(dialog))
    told = dialog.size_label.get_label()
    dialog.low_check.set_active(True)
    assert not is_told(dialog)
    wait_until(lambda: is_told(dialog))
    assert dialog.size_label.get_label() != told
    dialog.medium_check.set_active(True)
    assert dialog.size_label.get_label() == told


def reduced_already(path: Path) -> Path:
    """Reduce a PDF, and save it over itself."""
    document = OpenDocument.open(path)
    reduced = size_reduction.reduce_size(document.reduce_plan(), MEDIUM)
    assert reduced is not None
    document.execute(ReduceSize(document, reduced))
    save(document.save_plan())
    document.close()
    return path


def test_with_nothing_to_reduce_it_says_so_and_there_is_nothing_to_undo(
    window: "PenfoldWindow", tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    open_and_wait(window, reduced_already(make_pdf_with_photos(tmp_path / "photos.pdf", 2)))
    toasts = toasts_of(monkeypatch, window)
    dialog = reduce_dialog(window)
    dialog.reduce_button.emit("clicked")  # Without waiting for the size.
    wait_until(lambda: window.get_visible_dialog() is None)
    [toast] = toasts
    assert (toast.get_title() or "").endswith("(0%)")
    assert toast.get_button_label() is None
    assert not is_modified(window)


class HeldReduction:
    """A reduction that waits, once started, until it is let go."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Put it in the place of the real one."""
        self.started, self.go = threading.Event(), threading.Event()
        self.made: list[ReducedDocument] = []
        monkeypatch.setattr("penfold.ui.size_reducing.reduce_size", self.reduce)

    def reduce(
        self,
        plan: ReducePlan,
        reduction: Reduction,
        progress: Callable[[int, int], object],
        _stopped: Callable[[], bool],
    ) -> ReducedDocument | None:
        """Reduce the document, held, and to its end even if it is stopped: as if that came too late."""
        progress(1, 3)
        self.started.set()
        self.go.wait(10)
        reduced = size_reduction.reduce_size(plan, reduction)
        assert reduced is not None
        self.made.append(reduced)
        return reduced


@pytest.mark.parametrize("how", ["cancel", "esc", "document"])
def test_cancelled_the_document_stays_as_it_was(
    window: "PenfoldWindow", tmp_path: Path, monkeypatch: pytest.MonkeyPatch, how: str
) -> None:
    held = HeldReduction(monkeypatch)
    open_and_wait(window, make_pdf_with_photos(tmp_path / "photos.pdf", 3))
    toasts = toasts_of(monkeypatch, window)
    dialog = reduce_dialog(window)
    dialog.reduce_button.emit("clicked")
    wait_until(lambda: dialog.progress.image_label.get_label() == "Image 2 of 3")
    if how == "cancel":
        dialog.progress.cancel_button.emit("clicked")
    elif how == "esc":
        dialog.close()
    else:
        window.page_actions.stop_background_work()
        dialog.force_close()
    wait_until(lambda: window.get_visible_dialog() is None)
    held.go.set()
    wait_until(lambda: bool(held.made) and not held.made[0].versions[0].path.exists())  # What was made is removed.
    assert photo_sides(window) == [600] * 3
    assert not is_modified(window)
    assert toasts == []


def test_cancelled_while_the_bar_shows_full_it_stays_as_it_was_too(window: "PenfoldWindow", tmp_path: Path) -> None:
    open_and_wait(window, make_pdf_with_photos(tmp_path / "photos.pdf", 1))
    dialog = reduce_dialog(window)
    dialog.reduce_button.emit("clicked")
    wait_until(
        lambda: (
            dialog.progress.progress_bar.get_fraction() == 1
            and dialog.progress.image_label.get_label() == "Image 1 of 1"
        )
    )
    dialog.progress.cancel_button.emit("clicked")
    wait_until(lambda: window.get_visible_dialog() is None)
    for _ in range(80):
        GLib.usleep(10_000)
        process_pending_events()
    assert photo_sides(window) == [600]
    assert not is_modified(window)


@pytest.mark.parametrize("failing", ["reduce_size", "SizeEstimator.estimate"])
def test_what_goes_wrong_is_told(
    window: "PenfoldWindow", tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failing: str
) -> None:
    def fail(*_arguments: object) -> None:
        message = "it cannot be read"
        raise SizeReductionError(message)

    open_and_wait(window, make_pdf_with_photos(tmp_path / "photos.pdf"))
    monkeypatch.setattr(f"penfold.ui.size_reducing.{failing}", fail)
    dialog = reduce_dialog(window)
    dialog.reduce_button.emit("clicked")
    wait_until(lambda: isinstance(window.get_visible_dialog(), Adw.AlertDialog))
    message = window.get_visible_dialog()
    assert isinstance(message, Adw.AlertDialog)
    assert message.get_heading() == "Could not reduce the size"
    assert photo_sides(window) == [600]


def test_it_is_off_without_a_document_or_if_it_may_not_be_changed(window: "PenfoldWindow", tmp_path: Path) -> None:
    assert not action_enabled(window, "reduce-size")
    open_and_wait(window, make_pdf(tmp_path / "blank.pdf"))
    assert action_enabled(window, "reduce-size")
    for path in (
        make_signed_pdf(tmp_path / "signed.pdf"),
        make_pdf_with_permissions(tmp_path / "locked.pdf", "print_highres", "modify_assembly"),
    ):
        open_and_wait(window, path)
        assert not action_enabled(window, "reduce-size")
