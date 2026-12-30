"""Making pages of images from a dialogue ("Merge Files", "Add Pages"): the work in the background, and its progress.

The dialogue that asked waits, without letting anything else be chosen in it. If the pages take a moment it shows how
far they went; if they are ready at once, only its closing is seen. Closing it before then stops the work.
"""

import logging
import shutil
import tempfile
import threading
import weakref
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Protocol

from gi.repository import GLib

from penfold.document.document import PdfToMerge
from penfold.document.geometry import Size
from penfold.document.image_pages import ImageToMerge, make_image_pages
from penfold.errors import PenfoldError

logger = logging.getLogger(__name__)

# How long the pages may take before the progress is shown: for less, it would only flicker.
PROGRESS_DELAY_MILLISECONDS = 300
# How long the bar shows full at the end, before the dialogue closes (as when reducing the size).
FULL_BAR_MILLISECONDS = 500


class WaitingDialog(Protocol):
    """The dialogue that asked for the pages, and shows how far they went."""

    def show_progress(self, done: int, count: int) -> None:
        """Show the progress view, with how many images are done of how many."""

    def show_done(self) -> None:
        """Show the bar full."""

    def finish(self) -> None:
        """Close the dialogue."""

    def connect(self, signal: str, handler: Callable[..., object], /) -> int:
        """Listen to a signal: "closed"."""

    def disconnect(self, handler: int, /) -> None:
        """Stop listening to it."""


class ImageConversion:
    """Makes the pages of some images in a thread of its own, once.

    At the end the dialogue is closed, and one of two functions is called in the main thread: finished, with the files
    in order and each image as a PDF of its pages, which are removed when it returns; or failed, with the error. If the
    dialogue is closed before, neither.
    """

    def __init__(
        self,
        dialog: WaitingDialog,
        files: Sequence[PdfToMerge | ImageToMerge],
        *,
        before: Size | None = None,
        finished: Callable[[list[PdfToMerge]], None],
        failed: Callable[[Exception], None],
    ) -> None:
        """Prepare to make the pages of the images among some files, to go after a page of a size (before), if any."""
        self._dialog = dialog
        self._files = list(files)
        self._before = before
        self._finished = finished
        self._failed = failed
        folder = Path(tempfile.mkdtemp(prefix="penfold-"))
        self._folder = folder
        self._remove_folder = weakref.finalize(self, shutil.rmtree, folder, ignore_errors=True)
        self._is_stopped = False
        # How many images are done, and of how many; and whether the dialogue shows it.
        self._done = (0, 0)
        self._is_shown = False
        self._closed = dialog.connect("closed", lambda _dialog: self.stop())
        self._thread = threading.Thread(target=self._work, name="penfold-images", daemon=True)

    def start(self) -> None:
        """Start the work; the dialogue shows its progress if it is not done in a moment."""
        GLib.timeout_add(PROGRESS_DELAY_MILLISECONDS, self._show)
        self._thread.start()

    def stop(self) -> None:
        """Stop as soon as possible: the dialogue was closed, also with the window."""
        self._is_stopped = True

    def _work(self) -> None:
        try:
            made = make_image_pages(
                self._files,
                self._folder,
                before=self._before,
                progress=self._tell_progress,
                stopped=lambda: self._is_stopped,
            )
        except PenfoldError as error:
            logger.warning("Could not make the pages of the images (%s)", type(error).__name__)
            GLib.idle_add(self._end, None, error)
        except Exception as error:
            # Whatever goes wrong, the dialogue must know: it waits for it.
            logger.exception("Could not make the pages of the images")
            GLib.idle_add(self._end, None, error)
        else:
            GLib.idle_add(self._end, made, None)

    def _show(self) -> bool:
        """Show the progress, if the work still goes on."""
        if not self._is_stopped:
            self._is_shown = True
            self._dialog.show_progress(*self._done)
        return GLib.SOURCE_REMOVE

    def _tell_progress(self, done: int, count: int) -> None:
        """Keep how far the work went, in its thread, and have it shown if the progress is."""
        self._done = (done, count)
        GLib.idle_add(self._show_again)

    def _show_again(self) -> bool:
        if self._is_shown and not self._is_stopped:
            self._dialog.show_progress(*self._done)
        return GLib.SOURCE_REMOVE

    def _end(self, made: list[PdfToMerge] | None, error: Exception | None) -> bool:
        """The work is over: show the bar full a moment, if it was shown, and give what was made."""
        if made is not None and self._is_shown and not self._is_stopped:
            self._dialog.show_done()
            GLib.timeout_add(FULL_BAR_MILLISECONDS, self._give, made, error)
        else:
            self._give(made, error)
        return GLib.SOURCE_REMOVE

    def _give(self, made: list[PdfToMerge] | None, error: Exception | None) -> bool:
        """Close the dialogue and give what was made, or why it was not; nothing, if it was closed meanwhile."""
        if not self._is_stopped:
            self._is_stopped = True
            self._dialog.disconnect(self._closed)
            self._dialog.finish()
            if error is not None:
                self._failed(error)
            elif made is not None:
                self._finished(made)
        self._remove_folder()
        return GLib.SOURCE_REMOVE
