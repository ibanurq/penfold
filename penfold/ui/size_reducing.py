"""Reducing the size of the document from the window: the dialogue, the work in the background and the edit at the end.

While the dialogue is open, the size the document would have with what is chosen is worked out in the background; when
"Reduce" is pressed, its images are reduced there too, while the dialogue shows how far it went. At the end the reduced
document is put in place as one edit, with a notice that says its new size, and Undo. Closing the dialogue before then
stops the work, and the document stays as it was.
"""

import logging
import threading
from collections.abc import Callable
from gettext import gettext as _
from typing import NamedTuple

from gi.repository import GLib, Gtk

from penfold.document.commands.size import ReduceSize
from penfold.document.document import OpenDocument
from penfold.document.history import Command
from penfold.document.size_reduction import (
    ReducedDocument,
    ReducePlan,
    SizeChange,
    SizeEstimator,
    reduce_size,
)
from penfold.document.smaller_images import Reduction
from penfold.ui.dialogs.reduce_size_dialog import PenfoldReduceSizeDialog, described

logger = logging.getLogger(__name__)

# How long the bar shows full at the end, before the dialogue closes (as when recognizing text).
FULL_BAR_MILLISECONDS = 500


class _Job(NamedTuple):
    """What the thread is asked: to tell the size with a reduction or, if reduces, to do it."""

    reduction: Reduction
    reduces: bool


class SizeWork:
    """Tells the size of a document reduced in each way, and reduces it, in a thread of its own.

    What is asked last is what counts: it stops what was being done. The functions it is given are called in the main
    thread: estimated, with a reduction and the size with it; progress, with how many images are reduced and of how
    many; finished, once, with the document reduced, or None if it could not be. Stopped, it calls none of them.
    """

    def __init__(
        self,
        plan: ReducePlan,
        *,
        estimated: Callable[[Reduction, SizeChange], None],
        progress: Callable[[int, int], None],
        finished: Callable[[ReducedDocument | None], None],
    ) -> None:
        """Prepare the work on a document as it is now."""
        self._plan = plan
        self._estimated = estimated
        self._progress = progress
        self._finished = finished
        self._asked = threading.Condition()
        self._job: _Job | None = None
        self._is_stopped = False
        self._thread = threading.Thread(target=self._work, name="penfold-size", daemon=True)

    def start(self) -> None:
        """Start the thread, which waits to be asked something."""
        self._thread.start()

    def estimate(self, reduction: Reduction) -> None:
        """Tell the size the document would have with a reduction."""
        self._ask(_Job(reduction, reduces=False))

    def reduce(self, reduction: Reduction) -> None:
        """Reduce the document; nothing more is to be asked then."""
        self._ask(_Job(reduction, reduces=True))

    def stop(self) -> None:
        """Stop as soon as possible: what is being done is dropped."""
        with self._asked:
            self._is_stopped = True
            self._asked.notify()

    def _ask(self, job: _Job) -> None:
        with self._asked:
            self._job = job
            self._asked.notify()

    def _is_over(self) -> bool:
        """Whether what is being done is no longer wanted: it was stopped, or asked something else."""
        return self._is_stopped or self._job is not None

    def _next_job(self) -> _Job | None:
        """Wait to be asked something; None once it is stopped."""
        with self._asked:
            self._asked.wait_for(self._is_over)
            job, self._job = self._job, None
            return None if self._is_stopped else job

    def _work(self) -> None:
        estimator = SizeEstimator(self._plan)
        try:
            while (job := self._next_job()) is not None:
                if job.reduces:
                    reduced = reduce_size(self._plan, job.reduction, self._tell_progress, self._is_over)
                    if reduced is not None:
                        GLib.idle_add(self._finish, reduced)
                    return
                size = estimator.estimate(job.reduction, self._is_over)
                if size is not None:
                    GLib.idle_add(self._tell, self._estimated, job.reduction, size)
        except Exception:
            # Whatever goes wrong, the window must know: it waits for it.
            logger.exception("Could not reduce the size of the document")
            GLib.idle_add(self._finish, None)
        finally:
            estimator.close()

    def _tell_progress(self, done: int, count: int) -> None:
        GLib.idle_add(self._tell, self._progress, done, count)

    def _tell(self, function: Callable[..., None], *arguments: object) -> bool:
        """Call one of the functions in the main thread, unless it was stopped meanwhile."""
        if not self._is_stopped:
            function(*arguments)
        return GLib.SOURCE_REMOVE

    def _finish(self, reduced: ReducedDocument | None) -> bool:
        if self._is_stopped:
            if reduced is not None:
                reduced.close()
        else:
            self._finished(reduced)
        return GLib.SOURCE_REMOVE


class SizeReducing:
    """Reducing the size of a document from its window."""

    def __init__(
        self,
        window: Gtk.Window,
        document: OpenDocument,
        show_message: Callable[[str, str], None],
        show_toast: Callable[[str, Command | None], None],
    ) -> None:
        """Prepare to reduce a document shown in a window, which shows the messages and notices."""
        self._window = window
        self._document = document
        self._show_message = show_message
        self._show_toast = show_toast
        self._dialog = PenfoldReduceSizeDialog()
        self._work = SizeWork(
            document.reduce_plan(),
            estimated=self._on_estimated,
            progress=self._dialog.show_progress,
            finished=self._on_finished,
        )
        # The sizes told already, to say them at once if their reduction is chosen again.
        self._sizes: dict[Reduction, SizeChange] = {}
        # What was made, while the bar shows full.
        self._reduced: ReducedDocument | None = None

    def open_dialog(self) -> None:
        """Ask how to reduce it, telling the size it would have."""
        dialog = self._dialog
        dialog.connect("choice-changed", lambda _dialog: self._tell_size())
        dialog.connect("reduce-requested", lambda _dialog, reduction: self._work.reduce(reduction))
        dialog.connect("closed", lambda _dialog: self.stop())
        self._work.start()
        self._tell_size()
        dialog.present(self._window)

    def stop(self) -> None:
        """Stop, if it is not done: the dialogue was closed, also with the window, or the document is being closed."""
        self._work.stop()
        if self._reduced is not None:
            self._reduced.close()
            self._reduced = None

    def _tell_size(self) -> None:
        """Say the size with what is chosen: at once, if it is known already."""
        chosen = self._dialog.chosen
        if chosen in self._sizes:
            self._dialog.show_size(self._sizes[chosen])
        else:
            self._work.estimate(chosen)

    def _on_estimated(self, reduction: Reduction, size: SizeChange) -> None:
        self._sizes[reduction] = size
        if reduction == self._dialog.chosen:
            self._dialog.show_size(size)

    def _on_finished(self, reduced: ReducedDocument | None) -> None:
        """Every image reduced, show the bar full a moment; then put the reduced document in place."""
        if reduced is None:
            self._dialog.finish()
            self._show_message(_("Could not reduce the size"), "")
            return
        self._reduced = reduced
        self._dialog.show_done()
        GLib.timeout_add(FULL_BAR_MILLISECONDS, self._put_in_place)

    def _put_in_place(self) -> bool:
        """Close the dialogue, make the edit and say the new size; nothing, if it was cancelled meanwhile."""
        reduced, self._reduced = self._reduced, None
        if reduced is None:
            return GLib.SOURCE_REMOVE
        self._dialog.finish()
        command = None
        if reduced.is_changed:
            command = ReduceSize(self._document, reduced)
            self._document.execute(command)
        self._show_toast(_("New document size: {size}").format(size=described(reduced.size)), command)
        return GLib.SOURCE_REMOVE
